#!/usr/bin/env python3
"""backup_exclude in config.yaml, checked with Supervisor's own matching.

Supervisor 2026.12 (supervisor/apps/app.py _is_excluded_by_filter with securetar
atomic_contents_add) tests every item under the add-on data directory as the FULL
path /data/apps/data/<slug>/<relative> with PurePath.match(pattern); a matching
directory is skipped with everything under it. PurePath.match matches from the
right and "**" stands for exactly one segment there, so "**/home/**/.cache/**"
never matched home/.cache. Run: python3 -I -B tests/backup-exclude-contract.test.py
"""
from pathlib import Path, PurePosixPath
import re
import unittest

ROOT = Path(__file__).resolve().parent.parent
DATA = PurePosixPath("/data/apps/data/1b7b4ce7_woow_ha_pi_agent")


def patterns():
    text = (ROOT / "config.yaml").read_text(encoding="utf-8")
    block = re.search(r"^backup_exclude:\n((?:[ \t]+(?:-.*|#.*)\n)+)", text, re.M)
    assert block, "backup_exclude list not found"
    found = [m.group(1) for m in re.finditer(r'^[ \t]+-[ \t]+"([^"]+)"', block.group(1), re.M)]
    # This reader only knows double-quoted items in one unbroken block. Supervisor reads the YAML, so an
    # item in another form, or one after a blank line, would apply without being checked here.
    items = [line for line in block.group(1).splitlines() if line.lstrip().startswith("-")]
    assert len(items) == len(found), "every backup_exclude item must be double-quoted"
    rest = text[block.end():]
    assert re.match(r"[A-Za-z_]", rest) or rest == "", "backup_exclude must end at the next top-level key"
    return found


def excluded(relative, pats):
    """True when Supervisor leaves this item out: the item or one of its parent directories matches."""
    parts = PurePosixPath(relative).parts
    for i in range(1, len(parts) + 1):
        full = DATA.joinpath(*parts[:i])
        if any(full.match(p) for p in pats):
            return True
    return False


class BackupExcludeContract(unittest.TestCase):
    pats = patterns()

    def test_rebuildable_caches_are_left_out(self):
        for rel in ("pi-agent/home/.cache",
                    "pi-agent/home/.cache/uv/archive-v0/x/lib.so",
                    "pi-agent/home/.cache/claude-cli-nodejs/-/log.txt",
                    "pi-agent/omnigent-plugin/uv-cache",
                    "pi-agent/omnigent-plugin/uv-cache/archive-v0/y/z.py",
                    "pi-agent/sessions/abc.jsonl.tmp",
                    "pi-agent/home/pi-cwd-20260820/node_modules/left-pad/index.js",
                    "pi-agent/playwright-cache/chromium-1/chrome",
                    "pi-agent/venv/bin/python",
                    "pi-agent/projects/demo/clips/c1.mp4",
                    "pi-agent/projects/demo/segments/s1.ts"):
            with self.subTest(rel=rel):
                self.assertTrue(excluded(rel, self.pats))

    def test_user_data_and_installed_tools_stay_in_the_backup(self):
        for rel in ("pi-agent/sessions/abc.jsonl",
                    "pi-agent/auth.json",
                    "pi-agent/home/.claude/.credentials.json",
                    "pi-agent/home/.claude.json",
                    "pi-agent/home/.codex/auth.json",
                    "pi-agent/home/.omnigent/config.yaml",
                    "pi-agent/models.json",
                    "pi-agent/ai-accounts/claude/a.json",
                    "pi-agent/rclone/rclone.conf",
                    "pi-agent/home/.pi/agent/npm/node_modules/pkg/index.js",
                    "pi-agent/home/.local/share/uv/tools/omnigent/bin/omnigent",
                    "pi-agent/omnigent-plugin/uv/tools/omnigent/bin/omnigent",
                    "pi-agent/home/.config/uv/uv.toml",
                    "pi-agent/home/.cache-keep/notes.txt",
                    "pi-agent/skills/demo/SKILL.md",
                    "pi-agent/projects/demo/final.mp4"):
            with self.subTest(rel=rel):
                self.assertFalse(excluded(rel, self.pats))

    def test_old_cache_pattern_is_gone(self):
        self.assertNotIn("**/home/**/.cache/**", self.pats)
        self.assertFalse(excluded("pi-agent/home/.cache", ["**/home/**/.cache/**"]),
                         "documents why the old pattern was replaced")


if __name__ == "__main__":
    unittest.main()
