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

    def test_speech_models_of_every_shipped_paseo_are_left_out(self):
        # Paseo 0.11.2, 0.17.4, 0.17.5 and 0.18.1 (HA 0.15.5-0.15.43) all use <PASEO_HOME>/models/local-speech,
        # PASEO_HOME = pi-agent/pi-paseo/daemon. A machine upgraded from any of them keeps what it downloaded.
        speech = "pi-agent/pi-paseo/daemon/models/local-speech"
        for rel in (speech,
                    f"{speech}/.downloads",
                    f"{speech}/.downloads/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8.tar.bz2",
                    f"{speech}/.downloads/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8.tar.bz2.tmp-1766640000000",
                    f"{speech}/.downloads/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8.extracting/encoder.int8.onnx",
                    f"{speech}/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8/encoder.int8.onnx",
                    f"{speech}/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8/tokens.txt",
                    f"{speech}/sherpa-onnx-whisper-small/small-encoder.int8.onnx",
                    f"{speech}/vits-piper-en_US-amy-low/espeak-ng-data/phontab",
                    f"{speech}/silero-vad/silero_vad.onnx",
                    # the plugin's own default agent dir (~/.pi/agent) and upstream Paseo's default home (~/.paseo)
                    "pi-agent/home/.pi/agent/pi-paseo/daemon/models/local-speech/.downloads/m.tar.bz2",
                    "pi-agent/home/.paseo/models/local-speech/silero-vad/silero_vad.onnx"):
            with self.subTest(rel=rel):
                self.assertTrue(excluded(rel, self.pats))

    def test_codex_arg0_links_are_left_out(self):
        for rel in ("pi-agent/home/.codex/tmp",
                    "pi-agent/home/.codex/tmp/arg0/codex-arg06kQ2TC/apply_patch",
                    "pi-agent/home/.codex/tmp/arg0/codex-arg06kQ2TC/codex-linux-sandbox",
                    "pi-agent/home/.codex/tmp/arg0/codex-arg06kQ2TC/.lock",
                    "pi-agent/home/.codex/tmp/arg0-linux/codex-arg0XyS54k/codex-execve-wrapper"):
            with self.subTest(rel=rel):
                self.assertTrue(excluded(rel, self.pats))

    def test_paseo_identity_codex_state_and_skill_links_stay(self):
        # names from a real 0.15.43 backup (Agent Connect identity and pairing, Paseo daemon identity)
        for rel in ("pi-agent/pi-paseo/daemon/config.json",
                    "pi-agent/pi-paseo/daemon/server-id",
                    "pi-agent/pi-paseo/daemon/daemon-keypair.json",
                    "pi-agent/pi-paseo/daemon/cli-client-id",
                    "pi-agent/pi-paseo/daemon/.pi-paseo-owner.json",
                    "pi-agent/pi-paseo/daemon/schedules/s1.json",
                    "pi-agent/pi-paseo/daemon/models/other/x.json",
                    "pi-agent/pi-paseo/host-registration.json",
                    "pi-agent/pi-paseo/state.json",
                    "pi-agent/pi-paseo/supervisor.json",
                    "pi-agent/home/.codex/auth.json",
                    "pi-agent/home/.codex/config.toml",
                    "pi-agent/home/.codex/sessions/2026/12/25/rollout-1.jsonl",
                    "pi-agent/home/.codex/state_5.sqlite",
                    "pi-agent/home/.codex/skills/shared-host-memory",
                    "pi-agent/home/.codex/tmpfiles/keep.txt",
                    "pi-agent/home/.claude/projects/p/s.jsonl",
                    "pi-agent/home/.claude/skills/shared-host-memory",
                    "pi-agent/home/.agents/skills/shared-host-memory",
                    "pi-agent/home/.pi/agent/skills",
                    "pi-agent/home/pi-cwd-20261225/models/local-speech/my-notes.md",
                    "pi-agent/home/pi-cwd-20261225/tmp/work.txt",
                    "pi-agent/workspace/notes.md",
                    "pi-agent/workspaces/w1/README.md"):
            with self.subTest(rel=rel):
                self.assertFalse(excluded(rel, self.pats))

    def test_old_cache_pattern_is_gone(self):
        self.assertNotIn("**/home/**/.cache/**", self.pats)
        self.assertFalse(excluded("pi-agent/home/.cache", ["**/home/**/.cache/**"]),
                         "documents why the old pattern was replaced")


if __name__ == "__main__":
    unittest.main()
