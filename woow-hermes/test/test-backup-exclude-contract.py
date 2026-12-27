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
# In the fixture's kept list (the 0.1.19 rules kept it); left out since 0.1.21, like **/logs.
DAEMON_LOG = "config/plugin-data/hermes-paseo/daemon/daemon.log"
MEMBER = [(p, k) for p, k in FIXTURE["kept"] if p != DAEMON_LOG]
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


# 0.1.21: Hermes' TMPDIR, the plugin catalogue cache, the Agent Connect daemon log and the stop
# hook's routine copy of state.db. Store install, local install, and the layout before the apps rename.
SLUGS = (SLUG, "local_woow-hermes")
LAYOUTS = ("/data/app_configs", "/data/addon_configs")
LEFT_OUT_0121 = {
    "config/cache/scratch": "config/cache/scratch",
    "config/cache/scratch/tmpk2j1/upload.bin": "config/cache/scratch",
    "config/cache/plugin-catalog.json": "config/cache/plugin-catalog.json",
    DAEMON_LOG: DAEMON_LOG,
    "config/profiles/work/plugin-data/hermes-paseo/daemon/daemon.log":
        "config/profiles/work/plugin-data/hermes-paseo/daemon/daemon.log",
    "config/.woow-wal-rescue/routine": "config/.woow-wal-rescue/routine",
    "config/.woow-wal-rescue/routine/latest/state.db": "config/.woow-wal-rescue/routine",
    "config/.woow-wal-rescue/routine/.staging-41/state.db-wal": "config/.woow-wal-rescue/routine",
}
KEPT_0121 = (
    # The member's media sits next to the caches; never "**/cache".
    "config/cache", "config/cache/images/photo.png", "config/cache/audio/note.ogg",
    "config/cache/documents/report.pdf", "config/cache/videos/clip.mp4", "config/cache/screenshots/s.png",
    # Offline fallback for the model list; kept on purpose.
    "config/models_dev_cache.json",
    # Same names elsewhere: the member's workspace, another plugin, a scratch file at the top.
    "config/workspace/cache/scratch/notes.md", "config/workspace/cache/plugin-catalog.json",
    "config/plugin-data/other/daemon/daemon.log", "config/scratch/a.txt",
    # Agent Connect identity and pairing next to the log.
    "config/plugin-data/hermes-paseo/daemon/daemon-keypair.json",
    "config/plugin-data/hermes-paseo/daemon/config.json",
    "config/plugin-data/hermes-paseo/daemon/server-id",
    # The rescue folder itself and a copy held as evidence of a Hermes quarantine.
    "config/.woow-wal-rescue", "config/.woow-wal-rescue/held/state.db",
    "config/.woow-wal-rescue/held/state.db-wal", "config/.woow-wal-rescue/held/REASON.txt",
    "config/state.db", "config/state.db-wal",
    # Known limit (not a promise): another profile's scratch is not anchored and stays.
    "config/profiles/work/cache/scratch/x",
)


class Patterns0121(unittest.TestCase):
    def roots(self):
        for layout in LAYOUTS:
            for slug in SLUGS:
                yield {"config": PurePosixPath(layout) / slug, "data": PurePosixPath("/data/apps/data") / slug}

    def test_listed_once_and_whole_directories(self):
        for pattern in ("**/*_woow-hermes/cache/scratch", "**/*_woow-hermes/cache/plugin-catalog.json",
                        "**/plugin-data/hermes-paseo/daemon/daemon.log",
                        "**/plugin-data/hermes-paseo/daemon/*-daemon.log",
                        "**/omnigent-plugin/uv/cache",
                        "**/*_woow-hermes/.woow-wal-rescue/routine"):
            self.assertEqual(PATTERNS.count(pattern), 1, pattern)

    def test_left_out(self):
        for roots in self.roots():
            for path, at in LEFT_OUT_0121.items():
                with self.subTest(path=path, root=str(roots["config"])):
                    self.assertEqual(excluded_at(path, roots=roots), at)

    def test_kept(self):
        for roots in self.roots():
            for path in KEPT_0121:
                with self.subTest(path=path, root=str(roots["config"])):
                    self.assertIsNone(excluded_at(path, roots=roots))

    def test_known_limit_a_member_folder_named_like_the_addon(self):
        # Documented in config.yaml: patterns only look at the last segments, so a member folder
        # whose own name ends in "_woow-hermes" is treated like the add-on's folder. Pinned here so a
        # change of this behaviour is seen (and the comment kept true).
        for roots in self.roots():
            self.assertEqual(excluded_at("config/workspace/x_woow-hermes/cache/scratch/a", roots=roots),
                             "config/workspace/x_woow-hermes/cache/scratch")
            self.assertIsNone(excluded_at("config/workspace/x_woow-hermes2/cache/scratch/a", roots=roots))

    def test_not_anchored_to_another_folder_named_like_the_addon(self):
        # Only the add-on's own folder: a different add-on's config folder keeps its cache/scratch.
        roots = {"config": PurePosixPath("/data/app_configs/1b7b4ce7_other-addon"), "data": None}
        self.assertIsNone(excluded_at("config/cache/scratch/x", roots=roots))
        self.assertIsNone(excluded_at("config/.woow-wal-rescue/routine/latest/state.db", roots=roots))


# 0.1.21 review (r13): Paseo's rotated daemon logs and the Omnigent plugin's uv download cache.
ROTATED_LOG = "**/plugin-data/hermes-paseo/daemon/*-daemon.log"
CURRENT_LOG = "**/plugin-data/hermes-paseo/daemon/daemon.log"
OMNIGENT_UV_CACHE = "**/omnigent-plugin/uv/cache"
# rotating-file-stream 3.2.x default name, as Paseo 0.11.2 (scripts/supervisor.js) creates it.
ROTATED = ("config/plugin-data/hermes-paseo/daemon/20261227-1005-01-daemon.log",
           "config/plugin-data/hermes-paseo/daemon/20261227-1342-03-daemon.log",
           "config/profiles/work/plugin-data/hermes-paseo/daemon/20261201-0000-02-daemon.log")
UV_CACHE = "config/omnigent-plugin/uv/cache"


class RotatedDaemonLogs(unittest.TestCase):
    def matched_by(self, path, roots=ROOTS[0]):
        full = roots["config"].joinpath(*PurePosixPath(path).parts[1:])
        return {pattern for pattern in PATTERNS if full.match(pattern)}

    def test_rotated_logs_are_left_out_by_their_own_pattern(self):
        for roots in ROOTS:
            for path in ROTATED:
                with self.subTest(path=path, root=str(roots["config"])):
                    self.assertEqual(excluded_at(path, roots=roots), path)
                    self.assertEqual(self.matched_by(path, roots), {ROTATED_LOG})

    def test_the_current_log_is_only_the_older_rule(self):
        # The two rules do not overlap: daemon.log has no "-" in front of it.
        for roots in ROOTS:
            self.assertEqual(self.matched_by(DAEMON_LOG, roots), {CURRENT_LOG})
        self.assertFalse(PurePosixPath("/d/plugin-data/hermes-paseo/daemon/daemon.log").match(ROTATED_LOG))

    def test_identity_history_and_other_plugins_stay(self):
        for path in ("config/plugin-data/hermes-paseo/daemon/daemon-keypair.json",
                     "config/plugin-data/hermes-paseo/daemon/daemon.log.txt",
                     "config/plugin-data/hermes-paseo/daemon/20261227-1005-01-daemon.log.gz.keep",
                     "config/plugin-data/hermes-paseo/daemon/schedules/a-daemon.log/job.json",
                     "config/plugin-data/hermes-paseo/20261227-1005-01-daemon.log",
                     "config/plugin-data/other/daemon/20261227-1005-01-daemon.log",
                     "config/workspace/20261227-1005-01-daemon.log"):
            with self.subTest(path=path):
                self.assertIsNone(excluded_at(path))
        # Nothing of the real install's daemon folder goes except daemon.log itself.
        daemon = "config/plugin-data/hermes-paseo/daemon/"
        for path, _kind in MEMBER:
            if path.startswith(daemon):
                self.assertIsNone(excluded_at(path), path)


class OmnigentUvCache(unittest.TestCase):
    def test_the_old_cache_rule_never_matched_it(self):
        # What 468348cc found: "**/cache/uv" needs .../cache/uv, the plugin writes .../uv/cache.
        for roots in ROOTS:
            full = roots["config"] / "omnigent-plugin/uv/cache"
            self.assertFalse(full.match("**/cache/uv"))
            self.assertIsNone(excluded_at(UV_CACHE + "/archive-v0/x/omnigent/__init__.py", PATTERNS_0118, roots))

    def test_the_cache_is_left_out_whole(self):
        for roots in ROOTS:
            for path in (UV_CACHE, UV_CACHE + "/archive-v0/Zk1q/omnigent/__init__.py",
                         UV_CACHE + "/wheels-v5/pypi/omnigent/omnigent-0.20.0-py3-none-any.whl",
                         UV_CACHE + "/CACHEDIR.TAG", UV_CACHE + "/.lock",
                         # A profile's own HERMES_HOME gets its own plugin root.
                         "config/profiles/work/omnigent-plugin/uv/cache/archive-v0/a/b"):
                with self.subTest(path=path, root=str(roots["config"])):
                    at = excluded_at(path, roots=roots)
                    self.assertIsNotNone(at)
                    self.assertTrue(at.endswith("omnigent-plugin/uv/cache"), at)

    def test_the_installed_runtime_state_and_login_stay(self):
        for roots in ROOTS:
            for path in ("config/omnigent-plugin", "config/omnigent-plugin/uv",
                         "config/omnigent-plugin/uv/tools/omnigent/bin/omnigent",
                         "config/omnigent-plugin/uv/tools/omnigent/lib/python3.12/site-packages/omnigent/__init__.py",
                         "config/omnigent-plugin/uv/tools/omnigent/uv-receipt.toml",
                         "config/omnigent-plugin/bin/omnigent", "config/omnigent-plugin/python/x",
                         "config/omnigent-plugin/bootstrap/bin/uv",
                         "config/omnigent-plugin/state.json", "config/omnigent-plugin/activation.json",
                         "config/omnigent-plugin/omnigent/config.json",
                         "config/omnigent-plugin/uv/cache-notes.txt",
                         "config/omnigent-plugin/uv/cachex/a",
                         "config/other-plugin/uv/cache/a",
                         "config/workspace/uv/cache/a"):
                with self.subTest(path=path, root=str(roots["config"])):
                    self.assertIsNone(excluded_at(path, roots=roots))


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
        self.assertEqual(len(MEMBER), len(FIXTURE["kept"]) - 1)
        for roots in ROOTS:
            for path, _kind in MEMBER:
                with self.subTest(path=path, root=str(roots["config"])):
                    self.assertIsNone(excluded_at(path, roots=roots))
            self.assertEqual(excluded_at(DAEMON_LOG, roots=roots), DAEMON_LOG)
        names = {path for path, _ in MEMBER}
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
            for path, _kind in MEMBER:
                self.assertIn(path, kept_names)
            # Nothing else goes: the runtime and (0.1.21) the daemon log are all that is left out.
            self.assertEqual({p for p, _ in FIXTURE["kept"]} - kept_names, {DAEMON_LOG})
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
