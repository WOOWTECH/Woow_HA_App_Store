"""Use real Git and pi-code in a synthetic container filesystem, without starting services."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / 'rootfs/usr/local/bin'


def run(*cmd, env):
    return subprocess.check_output(cmd, cwd=work, text=True, env=env, stderr=subprocess.PIPE).strip()


def start(name='', email='', system=None):
    script = (ROOT / 'rootfs/etc/s6-overlay/scripts/init-woow').read_text()
    startup = script[script.index("if bashio::config.has_value 'env_vars'"):script.index('# --- 2. Sidebar')]
    startup = startup.replace('/run/', f'{work}/run/').replace('/usr/local/bin/', f'{BIN}/')
    # Provide only the options read by this part of init-woow.
    stub = r"""
set -e
bashio::log.info() { :; }
bashio::log.warning() { echo warned > warning; }
bashio::config.has_value() { [[ -n "${!1}" ]]; }
bashio::config() {
    case "$1" in
        'env_vars | length') echo 1 ;;
        'env_vars[0].name') echo GIT_CONFIG_SYSTEM ;;
        'env_vars[0].value') printf '%s' "$env_vars" ;;
        *) printf '%s' "${!1}" ;;
    esac
}
"""
    directory = work / 'run/s6/container_environment'
    directory.mkdir(parents=True, exist_ok=True)
    run('bash', '-c', stub + startup, env=dict(clean, git_user_name=name, git_user_email=email,
                                               env_vars=system or ''))
    pointer = directory / 'GIT_CONFIG_SYSTEM'
    return pointer.read_text() if pointer.exists() else ''


def settings(name='', email=''):
    path = start(name, email)
    if not path:
        return base
    layer = Path(path)
    assert layer.parent in (work, work / 'run')
    assert layer.stat().st_mode & 0o077 == 0
    # Redirect only the read-only system include to this test's synthetic mount.
    config = layer.read_text()
    assert config.count('path = /etc/gitconfig') == 1
    layer.write_text(config.replace('/etc/gitconfig', str(mount)))
    return dict(base, GIT_CONFIG_SYSTEM=path)


def check(env, name, email, *, committer=None):
    for command in (['git'], ['sh', str(BIN / 'pi-code')]):
        for key in ('AUTHOR', 'COMMITTER'):
            who = committer if key == 'COMMITTER' and committer else name
            identity = run(*command, 'var', f'GIT_{key}_IDENT', env=env)
            assert identity.startswith(f'{who} <{email}> '), (key, identity)


with tempfile.TemporaryDirectory() as directory:
    work = Path(directory)
    home = work / 'home'
    home.mkdir()
    (work / 'pi/home').mkdir(parents=True)
    # pi-code still performs its real HOME switch. Its final command probes Git.
    (work / 'pi-acp').write_text('#!/bin/sh\ntest "$HOME" = "$PI_AGENT_DATA_DIR/home" || exit 2\nexec git "$@"\n')
    (work / 'pi-acp').chmod(0o700)
    mount = work / 'mounted.gitconfig'
    original = '[user]\n name = Original\n email = old@example.test\n[demo]\n keep = yes\n'
    mount.write_text(original)
    mount.chmod(0o400)
    clean = dict(HOME=str(home), PATH=f'{work}:/usr/bin:/bin', LANG='C.UTF-8',
                 PI_AGENT_DATA_DIR=str(work / 'pi'))
    base = dict(clean, GIT_CONFIG_SYSTEM=str(mount))
    assert start() == ''
    run('git', 'init', '-q', env=base)
    check(base, 'Original', 'old@example.test')
    check(settings("陳 O'Neil"), "陳 O'Neil", 'old@example.test')
    check(settings('', 'new@example.test'), 'Original', 'new@example.test')
    both = settings('New Name', 'new+dev@example.test')
    check(both, 'New Name', 'new+dev@example.test')
    assert run('git', 'config', '--get', 'demo.keep', env=both) == 'yes'
    check(dict(both, GIT_AUTHOR_NAME='Custom'), 'Custom', 'new+dev@example.test', committer='New Name')
    override = work / 'override.gitconfig'
    override.write_text('[user]\n email = custom@example.test\n')
    check(dict(both, GIT_CONFIG_GLOBAL=str(override)), 'New Name', 'custom@example.test')
    global_file = home / '.gitconfig'
    personal = '[user]\n name = Personal\n'
    global_file.write_text(personal)
    check(both, 'Personal', 'new+dev@example.test')
    run('git', 'config', '--local', 'user.name', 'Project', env=both)
    check(both, 'Project', 'new+dev@example.test')
    run('git', 'config', '--local', '--unset', 'user.name', env=both)
    assert global_file.read_text() == personal
    global_file.unlink()
    assert start() == ''
    assert not Path(both['GIT_CONFIG_SYSTEM']).exists()
    check(base, 'Original', 'old@example.test')
    # A malformed value surviving a restore must not halt startup or retain stale defaults.
    for character in ('\u0085', '\u200B', '\u2028', '\u2029', '\u202E', '\U000E0001'):
        assert start('Prior', 'prior@example.test')
        assert start('A' + character + 'B') == ''
        assert (work / 'warning').read_text().strip() == 'warned'
        (work / 'warning').unlink()
        assert not Path(both['GIT_CONFIG_SYSTEM']).exists()
    assert start('Ignored', 'ignored@example.test', str(mount)) == str(mount)
    assert mount.read_text() == original
    assert not list(home.iterdir())
    for name, email in [('fake\n[user]', ''), ('bad<name>', ''), ('x' * 101, ''), ('', 'bad')]:
        proc = subprocess.run(['/usr/bin/python3', '-I', '-B', BIN / 'woow-git-defaults.py', name, email],
                              env=base, capture_output=True)
        assert proc.returncode and not proc.stdout
print('Git identity OK: terminal + Pi, partial fields, overrides, clear, invalid input')
