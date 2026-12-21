"""Run init-woow's own timezone and env_vars steps (TZ, LOG_LEVEL) in a synthetic filesystem."""
from pathlib import Path
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / 'rootfs/etc/s6-overlay/scripts/init-woow'
S6 = ROOT / 'rootfs/etc/s6-overlay/s6-rc.d'

STUB = r"""
set -e
bashio::log.info() { printf 'INFO %s\n' "$*"; }
bashio::log.warning() { printf 'WARN %s\n' "$*"; }
bashio::config.has_value() {
    case "$1" in
        timezone) [[ -n "${opt_timezone}" ]] ;;
        env_vars) [[ -n "${opt_env_tz+x}" ]] ;;
    esac
}
bashio::config() {
    case "$1" in
        timezone) printf '%s' "${opt_timezone}" ;;
        'env_vars | length') echo 1 ;;
        'env_vars[0].name') echo "${opt_env_name:-TZ}" ;;
        'env_vars[0].value') printf '%s' "${opt_env_tz}" ;;
    esac
}
"""


def steps(work):
    text = INIT.read_text()
    text = text[text.index("if bashio::config.has_value 'timezone'"):text.index('# Git defaults live')]
    for real in ('/usr/share/zoneinfo', '/etc/localtime', '/etc/timezone', '/run/s6/'):
        assert real in text, real
        text = text.replace(real, f'{work}{real}')
    return text


def start(timezone, env_tz=None):
    """One start: the Supervisor's TZ is Europe/Paris; returns what the start leaves behind."""
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        zones = work / 'usr/share/zoneinfo'
        for zone in ('Asia/Tokyo', 'Europe/Paris', 'America/Argentina/Buenos_Aires', 'Etc/GMT+8', 'UTC'):
            (zones / zone).parent.mkdir(parents=True, exist_ok=True)
            (zones / zone).write_bytes(b'TZif2\0\0\0' + zone.encode())
        (zones / 'zone.tab').write_text('# not a zone\n')
        (zones / 'localtime').symlink_to(work / 'etc/localtime')
        (zones / 'posixrules').symlink_to('Europe/Paris')
        (work / 'secret').write_bytes(b'TZif2 outside the zone directory')
        (work / 'etc').mkdir()
        container = work / 'run/s6/container_environment'
        container.mkdir(parents=True)
        (container / 'TZ').write_text('Europe/Paris')
        (work / 'etc/timezone').write_text('Europe/Paris\n')
        (work / 'etc/localtime').symlink_to(zones / 'Europe/Paris')
        env = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'TZ': 'Europe/Paris', 'opt_timezone': timezone}
        if env_tz is not None:
            env['opt_env_tz'] = env_tz
        run = subprocess.run(['bash', '-c', STUB + steps(work) + '\necho "SELF $TZ"'],
                             env=env, text=True, capture_output=True)
        assert run.returncode == 0, run.stderr
        return {
            'TZ': (container / 'TZ').read_text(),
            'timezone': (work / 'etc/timezone').read_text().strip(),
            'localtime': os.path.relpath(os.readlink(work / 'etc/localtime'), zones),
            'self': run.stdout.split('SELF ')[1].strip(),
            'warned': 'WARN' in run.stdout,
        }


def env_log_level(value):
    """What a LOG_LEVEL entry in env_vars leaves for the services started later, and whether the start warned."""
    with tempfile.TemporaryDirectory() as directory:
        container = Path(directory) / 'run/s6/container_environment'
        container.mkdir(parents=True)
        (container / 'LOG_LEVEL').write_text('5\n')  # written by the base image from log_level
        env = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'opt_timezone': '', 'opt_env_name': 'LOG_LEVEL', 'opt_env_tz': value}
        run = subprocess.run(['bash', '-c', STUB + steps(directory)], env=env, text=True, capture_output=True)
        assert run.returncode == 0, run.stderr
        assert 'WARN' not in run.stdout or 'log_level option' in run.stdout
        return (container / 'LOG_LEVEL').read_text(), 'WARN' in run.stdout


def later_script_starts(level):
    """Whether a bashio script logs and goes on with this LOG_LEVEL (bashio 0.19.0's own files and shell options)."""
    script = '''set -o errexit -o nounset -o pipefail
source "$1/const.sh"
declare __BASHIO_LOG_LEVEL=${LOG_LEVEL:-${__BASHIO_DEFAULT_LOG_LEVEL}} __BASHIO_LOG_FORMAT=${__BASHIO_DEFAULT_LOG_FORMAT}
declare __BASHIO_LOG_TIMESTAMP=${__BASHIO_DEFAULT_LOG_TIMESTAMP}
source "$1/log.sh"; bashio::log.info hello'''
    run = subprocess.run(['bash', '-c', script, '_', str(ROOT / 'tests/fixtures/bashio-0.19.0')],
                         env={'PATH': '/usr/bin:/bin', 'LOG_LEVEL': level}, text=True, capture_output=True)
    return run.returncode == 0 and not run.stderr


def everywhere(zone, warned=False):
    return {'TZ': zone, 'timezone': zone, 'localtime': zone, 'self': zone, 'warned': warned}


# Empty: Home Assistant's own zone stays in place everywhere.
assert start('') == everywhere('Europe/Paris')
# A valid zone reaches the environment later services read, not only the files.
for zone in ('Asia/Tokyo', 'America/Argentina/Buenos_Aires', 'Etc/GMT+8', 'UTC'):
    assert start(zone) == everywhere(zone), zone
# Anything else warns and changes nothing.
for bad in ('Mars/Olympus', 'Asia', 'zone.tab', '../../../secret', '/etc/localtime', 'Asia/../../../../secret',
            'Asia/Tokyo ', 'Asia/Tokyo\nx', 'asia/tokyo', 'localtime', 'posixrules'):
    assert start(bad) == everywhere('Europe/Paris', warned=True), bad
# The user's own TZ in env_vars wins, with and without the option.
assert start('Asia/Tokyo', 'America/Argentina/Buenos_Aires')['TZ'] == 'America/Argentina/Buenos_Aires'
assert start('', 'Asia/Tokyo')['TZ'] == 'Asia/Tokyo'

# LOG_LEVEL in env_vars: bashio needs a number. Text ended the first script after init-woow, and with it the start.
for text in ('trace', 'info', 'DEBUG', '08', '-1', '5.5', '1000', '5 ', 'a[$(id)]'):
    assert env_log_level(text) == ('5\n', True), text
for number in ('0', '5', '7', '999', ''):
    assert env_log_level(number) == (number, False), number
    assert later_script_starts(number), number
assert not later_script_starts('trace') and not later_script_starts('info')

# Order: after the base image's own timezone step, before everything that must see TZ.
assert (S6 / 'init-woow/dependencies.d/base').is_file()
for service in ('init-code-server', 'init-user', 'woow-connectors'):
    assert (S6 / service / 'dependencies.d/init-woow').is_file(), service
print('timezone OK: valid, empty, invalid, env_vars override, start order; LOG_LEVEL in env_vars: numbers only')
