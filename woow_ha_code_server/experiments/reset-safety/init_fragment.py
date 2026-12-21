"""Run the actual init-woow text from step 3 to its end on synthetic paths.

Every system path the fragment touches is replaced by a path under a fresh
temporary directory; the build fails loudly if a replacement no longer
matches or an absolute system path is left over. Fake executables stand in
for pi-seed, migrate-claude-state, woow-agent-sync and the connector seed;
the real reset helper and the real woow-reset-by-code run unless a test passes
another one. Fakes may fire
a test hook that plays a writer the add-on does not control (it is not a
real concurrent process). Never use a real service, Supervisor or /data.
"""
import os
from pathlib import Path
import re
import subprocess

STEPS = ('pi-seed', 'migrate-claude-state', 'woow-agent-sync', 'seed-extensions')
DONE = 'INFO init-woow: done'
UNKNOWN = 'ERROR init-woow: start stopped for review by the reset_pi_state check (the reset_pi_state message above gives the reason)'
UNAVAILABLE = 'ERROR init-woow: reset option unavailable; start stopped'

REPLACEMENTS = (
    ('/usr/local/bin/woow-reset-pi-state', '"$TEST_HELPER"'),
    ('/usr/local/bin/woow-reset-by-code', '"$TEST_RESET_BY_CODE"'),
    ('/usr/local/bin/pi-seed', '"$FAKE_BIN/pi-seed"'),
    ('/usr/local/bin/migrate-claude-state', '"$FAKE_BIN/migrate-claude-state"'),
    ('/usr/local/bin/woow-agent-sync', '"$FAKE_BIN/woow-agent-sync"'),
    ('node /opt/woow-connectors/seed-extensions.mjs', '"$FAKE_BIN/seed-extensions"'),
    ('VSCODE_SETTINGS_DIR=/data/vscode/User', 'VSCODE_SETTINGS_DIR="$FAKE_ROOT/vscode/User"'),
    ('/root/.code-server/settings.json', '"$FAKE_ROOT/home/.code-server/settings.json"'),
    ('/root/.pi', '"$FAKE_ROOT/home/.pi"'),
    ('/opt/acp-settings.json', '"$ACP_SETTINGS"'),
    ('/run/s6/container_environment', '"$FAKE_ROOT/envdir"'),
)
# Literal strings that stay: a default the fake bashio never returns, and a
# path inside a log message.
ALLOWED_LITERALS = ("'/share/projects'", '/opt/woow-connector-vsix')
SYSTEM_PATH = re.compile(r'(?<![\w}$])/(?:data|root|run|opt|usr|etc|share|tmp|home|var|bin|sbin|lib|proc|sys|dev)\b')

# The fake bashio::config has no cache: reset_pi_state reflects FAKE_SWITCH and
# acknowledge_reset_receipt the content of FAKE_ACK at every call. Real bashio
# (v0.19.0, lib/apps.sh:644-674) caches the options in /tmp/.bashio on the first
# read, so an option change made during a real start is not seen by the later
# checks; option cases here test only the code path. Like real bashio, the fake
# prints null for acknowledge_reset_receipt when it has no value (no FAKE_ACK).
PRELUDE = r'''set -e
bashio::config() {
    case "$1" in
        reset_pi_state)
            [ ! -e "$FAKE_CONFIG_FAIL" ] || return 1
            if [ -e "$FAKE_SWITCH" ]; then printf true; else printf false; fi ;;
        acknowledge_reset_receipt)
            [ ! -e "$FAKE_CONFIG_FAIL" ] && [ ! -e "$FAKE_ACK_FAIL" ] || return 1
            if [ -e "$FAKE_ACK" ]; then cat "$FAKE_ACK"; else echo null; fi ;;
        reset_code)
            [ ! -e "$FAKE_CODE_FAIL" ] || return 1
            if [ -e "$FAKE_CODE" ]; then cat "$FAKE_CODE"; else echo null; fi ;;
        config_path) printf '%s' "$FAKE_CONFIG_PATH" ;;
        *) printf '%s' "${2:-}" ;;
    esac
}
bashio::config.has_value() { return 1; }
bashio::log.info() { printf 'INFO %s\n' "$*"; }
bashio::log.warning() { printf 'WARN %s\n' "$*"; }
bashio::log.error() { printf 'ERROR %s\n' "$*"; }
'''

HOOK = r'''#!/bin/sh
set -eu
[ "$1" = "${HOOK_AT:-}" ] || exit 0
case "${HOOK_ACTION:-}" in
    receipt) printf synthetic-late-receipt > "$WOOW_RESET_RECEIPT" ;;
    option) : > "$FAKE_SWITCH" ;;
    receipt-id) printf '%s\n' "$(cat "$FAKE_ACK")" > "$WOOW_RESET_RECEIPT" ;;
    config-fail) : > "$FAKE_CONFIG_FAIL" ;;
    unsearchable) chmod 000 "$(dirname "$WOOW_RESET_RECEIPT")" ;;
    symlink) ln -s missing-target "$WOOW_RESET_RECEIPT" ;;
    *) echo "unknown hook action" >&2; exit 9 ;;
esac
printf '%s\n' "$1" >> "$FAKE_CALLS/hook-fired"
'''

FAKES = {
    'pi-seed': 'mkdir -p "$PI_AGENT_DATA_DIR"\nprintf seeded > "$PI_AGENT_DATA_DIR/synthetic-seeded"\n',
    'migrate-claude-state': '',
    'woow-agent-sync': '',
    'seed-extensions': '',
}


def fragment(source_root):
    text = (Path(source_root) / 'rootfs/etc/s6-overlay/scripts/init-woow').read_text()
    body = text[text.index('# --- 3. reset_pi_state'):]
    for old, new in REPLACEMENTS:
        if old not in body:
            raise AssertionError(f'init-woow no longer contains {old!r}; review the harness')
        body = body.replace(old, new)
    for line in body.splitlines():
        if line.lstrip().startswith('#'):
            continue
        for literal in ALLOWED_LITERALS:
            line = line.replace(literal, '')
        if SYSTEM_PATH.search(line):
            raise AssertionError(f'system path left in the synthetic fragment: {line!r}')
    return PRELUDE + body


class Harness:
    """One synthetic container start directory; call run() once per start."""

    def __init__(self, source_root, base, helper=None, reset_by_code=None):
        self.source_root = Path(source_root)
        self.base = Path(base)
        self.bin = self.base / 'bin'
        self.calls = self.base / 'calls'
        self.fake_root = self.base / 'root'
        self.data = self.base / 'data' / 'pi-agent'
        # The receipt has its own parent so a hook can make it unsearchable
        # without also breaking the seed steps that run before the check.
        self.receipt_parent = self.base / 'receipt-parent'
        self.receipt = self.receipt_parent / '.woow-reset-pi-state'
        # acknowledge_reset_receipt: the content of this file, when it exists.
        self.ack = self.base / 'acknowledge-reset-receipt'
        # reset_code: the content of this file, when it exists.
        self.code = self.base / 'reset-code-option'
        self.seeded = self.data / 'synthetic-seeded'
        for d in (self.bin, self.calls, self.fake_root / 'home', self.fake_root / 'envdir',
                  self.base / 'tmp', self.base / 'workspace', self.receipt_parent):
            d.mkdir(parents=True)
        (self.bin / 'hook').write_text(HOOK)
        for name, body in FAKES.items():
            script = (f'#!/bin/sh\nset -eu\n{body}printf \'x\\n\' >> "$FAKE_CALLS/{name}"\n'
                      f'"$FAKE_BIN/hook" {name}\n')
            if name == 'migrate-claude-state':
                script += 'echo unchanged\n'
            (self.bin / name).write_text(script)
        for f in self.bin.iterdir():
            f.chmod(0o755)
        self.script = self.base / 'init-fragment.sh'
        self.script.write_text(fragment(self.source_root))
        self.helper = Path(helper) if helper else self.source_root / 'rootfs/usr/local/bin/woow-reset-pi-state'

        self.reset_by_code = (Path(reset_by_code) if reset_by_code
                              else self.source_root / 'rootfs/usr/local/bin/woow-reset-by-code')

    def env(self, **extra):
        env = {
            'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'HOME': str(self.fake_root / 'home'),
            'TMPDIR': str(self.base / 'tmp'), 'DATA': str(self.data),
            'TEST_HELPER': str(self.helper), 'FAKE_BIN': str(self.bin),
            'FAKE_ROOT': str(self.fake_root), 'FAKE_CALLS': str(self.calls),
            'FAKE_CONFIG_PATH': str(self.base / 'workspace'),
            'FAKE_SWITCH': str(self.base / 'option-true'),
            'FAKE_CONFIG_FAIL': str(self.base / 'option-unavailable'),
            'FAKE_ACK': str(self.ack), 'FAKE_ACK_FAIL': str(self.base / 'acknowledgement-unavailable'),
            'TEST_RESET_BY_CODE': str(self.reset_by_code), 'FAKE_CODE': str(self.code),
            'FAKE_CODE_FAIL': str(self.base / 'reset-code-unavailable'),
            'ACP_SETTINGS': str(self.source_root / 'rootfs/opt/acp-settings.json'),
            'WOOW_RESET_RECEIPT': str(self.receipt), 'SUPERVISOR_TOKEN': 'SYNTHETIC_ONLY',
        }
        env.update(extra)
        return env

    def run(self, hook_at='', action='', **extra):
        return subprocess.run(['bash', str(self.script)], env=self.env(HOOK_AT=hook_at, HOOK_ACTION=action, **extra),
                              capture_output=True, text=True, timeout=30)

    def count(self, step):
        p = self.calls / step
        return len(p.read_text().splitlines()) if p.exists() else 0


def restore_permissions(path):
    if os.path.lexists(path) and not os.path.islink(path):
        os.chmod(path, 0o700)
