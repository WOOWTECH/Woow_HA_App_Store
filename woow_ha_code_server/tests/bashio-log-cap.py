"""Run the Dockerfile's own bashio patch on bashio 0.19.0's files.

bashio traces whole option documents and logs full Supervisor responses at
debug. After the patch no log level may print either, the levels from info
down must work as before, and a changed upstream line must fail the build.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/bashio-0.19.0'
LIB = 'lib=/usr/lib/bashio;'
SECRET = 'made-up-secret'
# The parts of bashio.sh these four files need.
LOADER = '''set -o errexit -o nounset -o pipefail
source "$(dirname "${BASH_SOURCE[0]}")/const.sh"
declare __BASHIO_LOG_LEVEL=${LOG_LEVEL:-${__BASHIO_DEFAULT_LOG_LEVEL}}
declare __BASHIO_LOG_FORMAT=${__BASHIO_DEFAULT_LOG_FORMAT}
declare __BASHIO_LOG_TIMESTAMP=${__BASHIO_DEFAULT_LOG_TIMESTAMP}
for part in log jq string; do source "$(dirname "${BASH_SOURCE[0]}")/$part.sh"; done
'''


def patch_command(lib):
    """The one RUN instruction that patches bashio, pointed at lib."""
    blocks, block = [], None
    for line in (ROOT / 'Dockerfile').read_text().splitlines():
        if block is None and line.startswith('RUN '):
            block = [line[len('RUN '):]]
        elif block is not None:
            block.append(line)
        if block is not None and not line.endswith('\\'):
            blocks.append('\n'.join(block))
            block = None
    found = [b for b in blocks if LIB in b]
    assert len(found) == 1, f'{len(found)} RUN instructions patch bashio'
    return found[0].replace(LIB, f'lib={lib};')


def library(directory):
    lib = Path(directory) / 'bashio'
    shutil.copytree(FIXTURE, lib)
    (lib / 'bashio.sh').write_text(LOADER)
    return lib


def build(lib):
    return subprocess.run(['bash', '-o', 'pipefail', '-c', patch_command(lib)], capture_output=True, text=True)


def log(lib, level, env_level=None):
    """What a startup script prints at this level while it handles a secret."""
    script = f'''source {lib}/bashio.sh
[ -z "$1" ] || bashio::log.level "$1"
[ "$(bashio::jq '{{"direct_password":"{SECRET}"}}' .direct_password)" = {SECRET} ]
bashio::jq.exists '{{"direct_password":"{SECRET}"}}' .direct_password 2>/dev/null || true
bashio::log.trace {SECRET}
bashio::log.debug 'API Response: {SECRET}'
for l in info notice warning error fatal; do bashio::log.$l "line-$l"; done'''
    env = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}
    if env_level is not None:
        env['LOG_LEVEL'] = env_level
    run = subprocess.run(['bash', '-c', script, '_', level], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    return run.stdout + run.stderr


with tempfile.TemporaryDirectory() as directory:
    lib = library(directory)
    # The unpatched library does print them; otherwise this test proves nothing.
    assert SECRET in log(lib, 'trace') and SECRET in log(lib, 'debug')
    before = {level: log(lib, level).count('line-') for level in ('info', 'notice', 'warning', 'error', 'fatal', 'off')}
    assert before == {'info': 5, 'notice': 4, 'warning': 3, 'error': 2, 'fatal': 1, 'off': 0}
    done = build(lib)
    assert done.returncode == 0, done.stderr
    for level, env_level in (('trace', None), ('debug', None), ('all', None), ('', '6'), ('', '7'), ('', '8')):
        printed = log(lib, level, env_level)
        assert SECRET not in printed, (level, env_level)
        assert printed.count('line-') == 5, (level, env_level)
    assert {level: log(lib, level).count('line-') for level in before} == before
    # Applying it twice is a changed upstream line too.
    assert build(lib).returncode != 0

for change in (lambda s: s.replace('-gt "${__BASHIO_LOG_LEVEL}"', '-ge "${__BASHIO_LOG_LEVEL}"'),
               lambda s: s + '\nif false; then\n    if [[ "${level}" -gt "${__BASHIO_LOG_LEVEL}" ]]; then :; fi\nfi\n'
                             '    if [[ "${level}" -gt "${__BASHIO_LOG_LEVEL}" ]]; then\n        :\n    fi\n',
               # The line is still there, but another path prints trace lines.
               lambda s: s.replace('local message=$*\n    bashio::log.log "${__BASHIO_LOG_LEVEL_TRACE}"',
                                   'local message=$*\n    bashio::log "${message}"; bashio::log.log "${__BASHIO_LOG_LEVEL_TRACE}"')):
    with tempfile.TemporaryDirectory() as directory:
        lib = library(directory)
        text = (lib / 'log.sh').read_text()
        assert change(text) != text
        (lib / 'log.sh').write_text(change(text))
        assert build(lib).returncode != 0, 'the build accepts a changed bashio'
print('bashio log cap OK: no trace or debug line at any level, other levels unchanged, upstream drift fails the build')
