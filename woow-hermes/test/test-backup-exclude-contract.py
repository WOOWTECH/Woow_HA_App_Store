"""backup_exclude against a real Agent Connect install, replayed with Supervisor's own rules.

Supervisor 2026.12.4 (supervisor/apps/app.py _is_excluded_by_filter, called from
securetar atomic_contents_add) tests every item as the FULL host path, e.g.
/data/app_configs/<slug>/plugin-data/... for the addon_config folder (archived as
config/...) and /data/apps/data/<slug>/... for /data (archived as data/...), with
PurePath.match(pattern) for each pattern. A relative pattern matches from the right
and "**" stands for exactly one path segment there. A matching directory is skipped
with everything below it; nothing below it is tested.

The fixture lists names and entry types (never contents) of backup e0077eea from
a test HA machine: Hermes 0.1.18 with Agent Connect (hermes-paseo) installed. Its Paseo
runtime carried 21 node_modules/.bin links, and the PaaS import reader refuses a
backup with any link in it (unsafe-entry). The runtime is rebuilt by the plugin on
its next start; everything else under plugin-data is the member's.

Run: python3 test/test-backup-exclude-contract.py
"""
import json
import pathlib
import sys
import unittest
from pathlib import PurePosixPath

import yaml

ADDON = pathlib.Path(__file__).resolve().parent.parent
PATTERNS = yaml.safe_load((ADDON / "config.yaml").read_text())["backup_exclude"]
# backup_exclude as released in 0.1.18, before the runtime pattern.
PATTERNS_0118 = ["**/logs", "**/lazy-packages", "**/.cache", "**/.npm", "**/cache/uv",
                 "**/installs/*/environments", "**/installs/*/facts.json"]
FIXTURE = json.loads((ADDON / "test/fixtures/backup-exclude/agent-connect-runtime.json").read_text())
SLUG = "1b7b4ce7_woow-hermes"
RUNTIME = "config/plugin-data/hermes-paseo/runtime"
# Current Supervisor and the layout before the apps rename; the result must not depend on it.
ROOTS = (
    {"config": PurePosixPath("/data/app_configs") / SLUG, "data": PurePosixPath("/data/apps/data") / SLUG},
    {"config": PurePosixPath("/data/addon_configs") / SLUG, "data": PurePosixPath("/data/addons/data") / SLUG},
)


def excluded_at(archived, patterns=PATTERNS, roots=ROOTS[0]):
    """The archived path of the first item (top down) that Supervisor skips on the way to `archived`, else None.

    Same order as securetar: the area itself ("config" or "data") is tested first, then each
    directory on the way down, then the item; the first match ends the walk."""
    parts = PurePosixPath(archived).parts
    area = roots[parts[0]]
    for depth in range(1, len(parts) + 1):
        full = area.joinpath(*parts[1:depth])  # equals origin_path / item_arcpath.relative_to(arcname)
        if any(full.match(pattern) for pattern in patterns):
            return "/".join(parts[:depth])
    return None


def walk(entries, patterns=PATTERNS, roots=ROOTS[0]):
    """What a backup of a tree made of `entries` ([path, type]) holds: the securetar walk, pruning whole directories."""
    kids = {}
    for path, kind in entries:
        parts = PurePosixPath(path).parts
        for depth in range(1, len(parts)):
            kids.setdefault("/".join(parts[:depth]), {})["/".join(parts[:depth + 1])] = "d"
        kids.setdefault(path, {}) if kind == "d" else None
        kids.setdefault("/".join(parts[:-1]), {})[path] = kind
    kept = []

    def visit(path, kind):
        if excluded_at(path, patterns, roots) is not None:
            return
        kept.append((path, kind))
        if kind == "d":
            for child, child_kind in sorted(kids.get(path, {}).items()):
                visit(child, child_kind)

    visit("config", "d")
    return kept


class AgentConnectRuntime(unittest.TestCase):
    def test_pattern_is_listed_and_prunes_whole_directories(self):
        self.assertIn("**/plugin-data/hermes-paseo/runtime", PATTERNS)
        for pattern in PATTERNS:
            self.assertIsInstance(pattern, str)
            self.assertFalse(pattern.endswith("/**"), pattern)

    def test_every_link_of_the_real_backup_is_left_out_at_the_runtime_directory(self):
        self.assertEqual(len(FIXTURE["symlinks"]), 21)
        for roots in ROOTS:
            for path, _target in FIXTURE["symlinks"]:
                with self.subTest(path=path, root=str(roots["config"])):
                    self.assertTrue(path.startswith(RUNTIME + "/"))
                    # The whole runtime goes, so nothing below it (and no link) is ever reached ...
                    self.assertEqual(excluded_at(path, roots=roots), RUNTIME)
                    # ... and every directory between the runtime and the link goes with it.
                    parts = PurePosixPath(path).parts
                    runtime_depth = len(PurePosixPath(RUNTIME).parts)
                    for depth in range(runtime_depth, len(parts) + 1):
                        self.assertEqual(excluded_at("/".join(parts[:depth]), roots=roots), RUNTIME)

    def test_the_runtime_sample_is_left_out(self):
        for roots in ROOTS:
            for path, _kind in FIXTURE["runtime_sample"]:
                with self.subTest(path=path):
                    self.assertEqual(excluded_at(path, roots=roots), RUNTIME)

    def test_member_data_and_plugin_code_stay(self):
        for roots in ROOTS:
            for path, _kind in FIXTURE["kept"]:
                with self.subTest(path=path, root=str(roots["config"])):
                    self.assertIsNone(excluded_at(path, roots=roots))
        names = {path for path, _ in FIXTURE["kept"]}
        # What the member would lose: the daemon identity and pairing, the plugin state and choices,
        # and the plugin code with the lockfile its next start installs from.
        for path in ("config/plugin-data/hermes-paseo/daemon/daemon-keypair.json",
                     "config/plugin-data/hermes-paseo/daemon/config.json",
                     "config/plugin-data/hermes-paseo/daemon/server-id",
                     "config/plugin-data/hermes-paseo/state.json",
                     "config/plugin-data/hermes-paseo/onboarding.json",
                     "config/plugin-data/hermes-paseo/dashboard-origin.json",
                     "config/plugins/hermes-paseo/hermes_paseo.py",
                     "config/plugins/hermes-paseo/runtime/package-lock.json",
                     "config/plugins/hermes-paseo/runtime/package.json"):
            self.assertIn(path, names)

    def test_other_runtime_directories_stay(self):
        # Same last segment, different place: the plugin's own template, Paseo's daemon runtime, another plugin.
        for path in ("config/plugins/hermes-paseo/runtime",
                     "config/plugins/hermes-paseo/runtime/package-lock.json",
                     "config/plugin-data/hermes-paseo/daemon/runtime/opencode/x.mjs",
                     "config/plugin-data/other-plugin/runtime/state.json",
                     "config/plugin-data/hermes-paseo/runtime.lock.guard",
                     "config/plugin-data/hermes-paseo/runtime-notes/a.txt",
                     "config/runtime/gateway.pid"):
            with self.subTest(path=path):
                self.assertIsNone(excluded_at(path))

    def test_every_install_generation_and_a_profile_runtime_are_left_out(self):
        for path in (RUNTIME + "/releases/0.11.2-r3-523d451cc096/node_modules/.bin/paseo",
                     RUNTIME + "/releases/0.11.2-r2-71709cd7872f/package.json",
                     RUNTIME + "/.manifest-abc123/package.json",
                     "config/profiles/work/plugin-data/hermes-paseo/runtime/releases/x/node_modules/.bin/tsc",
                     # Patterns apply to /data as well; the plugin never writes there.
                     "data/plugin-data/hermes-paseo/runtime/x"):
            with self.subTest(path=path):
                self.assertIsNotNone(excluded_at(path))

    def test_a_backup_of_the_real_tree_has_no_link_and_loses_only_the_runtime(self):
        entries = ([[p, "l"] for p, _ in FIXTURE["symlinks"]] + FIXTURE["runtime_sample"] + FIXTURE["kept"])
        for roots in ROOTS:
            kept = walk(entries, roots=roots)
            self.assertFalse([p for p, kind in kept if kind == "l"])
            self.assertFalse([p for p, _ in kept if p == RUNTIME or p.startswith(RUNTIME + "/")])
            kept_names = {p for p, _ in kept}
            for path, _kind in FIXTURE["kept"]:
                self.assertIn(path, kept_names)
        # With the seven 0.1.18 patterns the same walk keeps all 21 links: the defect this guards
        # against. Compared with that fixed list, so a later unrelated pattern does not break it.
        self.assertEqual(len([p for p, kind in walk(entries, PATTERNS_0118) if kind == "l"]), 21)

    def test_supervisor_matching_rules_as_documented(self):
        # "**" is one segment and a relative pattern matches from the right.
        self.assertTrue(PurePosixPath("/data/app_configs/s/plugin-data/hermes-paseo/runtime")
                        .match("**/plugin-data/hermes-paseo/runtime"))
        self.assertTrue(PurePosixPath("/r/a/runtime").match("/r/**/runtime"))
        self.assertFalse(PurePosixPath("/r/a/b/runtime").match("/r/**/runtime"))
        self.assertFalse(PurePosixPath("/data/app_configs/s/home/.cache").match("**/home/**/.cache/**"))


if __name__ == "__main__":
    print("python", sys.version.split()[0])
    unittest.main()
