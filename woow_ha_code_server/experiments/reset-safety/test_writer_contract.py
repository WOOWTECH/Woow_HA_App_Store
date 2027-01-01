"""Pin the add-on's own writers of the reset resources; synthetic files only.

What this pins: no add-on script except the helper names the receipt;
running the helper never calls Supervisor and changes nothing in a synthetic
tree, with one exception since 0.1.23: with the option false and the
acknowledgement (its second argument) equal to the id inside a receipt in
0.1.21's format, it keeps that receipt under <receipt>.acknowledged-<id> (the
same inode, nothing else changed); rootfs has no unreviewed recursive delete;
every s6 service
in the image that touches /data or runs user commands starts only after
init-woow has finished. It says nothing about writers outside the add-on
(host root, other add-ons or containers, Supervisor, restore).

The two rootfs scans (who names the receipt, recursive deletes) read this
repository's own files under rootfs/. In a git work tree that is git ls-files:
tracked files plus untracked files that the repository's .gitignore files do
not ignore. In an export without .git (git archive) it is every file under
rootfs/ except directories named node_modules; that pruning is used only
while .gitignore ignores node_modules, and in a work tree no tracked rootfs
file may lie under one (test_rootfs_scan_skips_only_ignored_install_output).
Third-party packages that the build installs there (npm ci into
rootfs/opt/woow-agent-tools/node_modules, in CI before this test and in the
image) are out of scope of this source contract.

The upstream half of the s6 graph is the hard-coded UPSTREAM table below, not
read from the image: the test reads only this repository, so it does not
notice an upstream change behind the same base-image tag (the image is pinned
by tag, not digest). test_upstream_table_matches_build_yaml fails when
build.yaml names another base image, so that the table is re-derived.
"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

ROOT = Path(os.environ.get('HA_RESET_SOURCE_ROOT', Path(__file__).resolve().parents[2]))
HELPER_REL = 'rootfs/usr/local/bin/woow-reset-pi-state'
S6 = 'rootfs/etc/s6-overlay/s6-rc.d'

# Reviewed recursive deletes: (file, stripped line) -> why it cannot reach the
# state store or the receipt.
REVIEWED_RECURSIVE_DELETES = {
    ('rootfs/usr/local/bin/migrate-claude-state', 'trap \'rm -rf "$staging"\' EXIT'):
        'removes only its own mktemp staging directory beside the canonical Claude dir',
    ('rootfs/usr/local/bin/woow-reset-by-code', 'shutil.rmtree(entry.path, ignore_errors=True)'):
        'removes only real directories directly inside /data/.woow-maintenance/trash; the trash is opened with '
        'O_NOFOLLOW and rmtree unlinks links instead of following them',
}
RECURSIVE_DELETE = re.compile(r'\brm\s+(?:-[A-Za-z]*[rR]|--recursive)|\brmSync\(|\bfs\.rm\(|rimraf|shutil\.rmtree|rmdirSync\([^)]*recursive')

# Base image services: a hard-coded constant derived from
# hassio-addons/addon-vscode 8549c138 (v7.2.0),
# vscode/rootfs/etc/s6-overlay/s6-rc.d/*/dependencies.d and each run script,
# and hassio-addons/addon-debian-base c25a5862 (v9.5.0); re-derived for
# addon-vscode 01edf545 (v8.0.0) and debian-base f3105c2b (v9.6.0), whose s6
# trees and dependencies.d are the same (v8.0.0 init-code-server also rewrites
# /data/vscode/User/settings.json, still a /data write). Not listed:
# debian-base's base-app-banner, base-app-log-level and base-app-timezone
# (members of `base`; their pinned scripts neither touch /data nor run user
# commands) and s6-overlay's fix-attrs and legacy-cont-init (debian-base
# adds only dependency markers; they act on /etc/fix-attrs.d and
# /etc/cont-init.d, which neither pinned tree ships). Nothing re-reads
# upstream; re-derive this table whenever PINNED_BUILD_FROM changes.
# True = the service writes under /data or runs user-supplied commands.
UPSTREAM = {
    'code-server': ({'init-code-server', 'init-user'}, True),   # --user-data-dir /data/vscode, IDE terminals
    'init-code-server': ({'base'}, True),                       # mkdir/rm -f -r/cp under /data/vscode
    'init-user': ({'base'}, True),                              # /data/.ssh, .zsh_history, git, claude; eval init_commands
    'init-mysql': ({'base'}, False),                            # writes /etc/mysql/conf.d only
    'init-mosquitto': ({'base'}, False),                        # writes /root/.config only
}
# The build.yaml base images UPSTREAM was derived for.
PINNED_BUILD_FROM = {
    'amd64': 'ghcr.io/hassio-addons/vscode/amd64:8.0.0',
    'aarch64': 'ghcr.io/hassio-addons/vscode/aarch64:8.0.0',
}
TOUCHES = re.compile(r'/data|pi-agent|PI_AGENT|/usr/local/bin/|\bnode\b|python|eval|reset_pi_state|\.woow-reset')


# Build-time npm installs (git-ignored); the only directories the export walk skips.
INSTALL_DIR = 'node_modules'
# .gitignore lines that ignore node_modules at every depth.
IGNORES_INSTALL_DIR = {'node_modules', 'node_modules/', '**/node_modules', '**/node_modules/'}


def is_git_work_tree(root):
    return (root / '.git').exists()


def git(root, *args):
    # GIT_DIR, GIT_INDEX_FILE etc. (set inside git hooks) would point git away from root.
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    return subprocess.run(['git', '-C', str(root), *args], env=env, capture_output=True, timeout=120)


def git_rootfs_paths(root, *which):
    r = git(root, 'ls-files', '-z', *which, '--', 'rootfs')
    if r.returncode != 0:
        raise AssertionError(f'git ls-files failed in {root}: {r.stderr.decode("utf-8", "replace").strip()}')
    return sorted({p for p in r.stdout.decode('utf-8', 'surrogateescape').split('\0') if p})


def install_dir_problems(root):
    """Ways skipping node_modules could hide a file of this repository."""
    problems = []
    top = root / '.gitignore'
    lines = [l.strip() for l in top.read_text().splitlines()] if top.is_file() else []
    if not IGNORES_INSTALL_DIR & set(lines):
        problems.append('.gitignore does not ignore node_modules at every depth')
    ignore_files = [top] if top.is_file() else []
    for dirpath, dirnames, filenames in os.walk(root / 'rootfs'):
        dirnames[:] = [d for d in dirnames if d != INSTALL_DIR]
        ignore_files += [Path(dirpath) / '.gitignore'] if '.gitignore' in filenames else []
    for f in ignore_files:
        if any(l.strip().startswith('!') and INSTALL_DIR in l for l in f.read_text().splitlines()):
            problems.append(f'{f.relative_to(root).as_posix()} re-includes a node_modules path')
    if is_git_work_tree(root):
        tracked = [p for p in git_rootfs_paths(root, '--cached') if INSTALL_DIR in p.split('/')]
        if tracked:
            problems.append(f'tracked rootfs files under node_modules: {tracked}')
    return problems


def rootfs_files(root):
    """This repository's own files under rootfs/, as sorted relative POSIX paths."""
    if is_git_work_tree(root):
        return git_rootfs_paths(root, '--cached', '--others', '--exclude-per-directory=.gitignore')
    problems = install_dir_problems(root)
    if problems:
        raise AssertionError('cannot skip node_modules: ' + '; '.join(problems))
    found = []
    for dirpath, dirnames, filenames in os.walk(root / 'rootfs'):
        dirnames[:] = [d for d in dirnames if d != INSTALL_DIR]
        found += [(Path(dirpath) / name).relative_to(root).as_posix() for name in filenames]
    return sorted(found)


def rootfs_texts(root):
    for rel in rootfs_files(root):
        p = root / rel
        if p.is_symlink() or not p.is_file():
            continue
        yield rel, p.read_bytes().decode('utf-8', 'replace')


def snapshot(top):
    result = {}
    for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
        for name in [''] + dirnames + filenames:
            p = Path(dirpath) / name if name else Path(dirpath)
            st = os.lstat(p)
            entry = (stat.S_IFMT(st.st_mode), stat.S_IMODE(st.st_mode), st.st_ino, st.st_size, st.st_mtime_ns)
            if stat.S_ISLNK(st.st_mode):
                entry += (os.readlink(p),)
            elif stat.S_ISREG(st.st_mode):
                entry += (hashlib.sha256(p.read_bytes()).hexdigest(),)
            result[p.relative_to(top).as_posix()] = entry
    return result


class WriterContract(unittest.TestCase):
    def test_only_the_helper_names_the_receipt(self):
        hits = sorted(rel for rel, text in rootfs_texts(ROOT)
                      if '.woow-reset-pi-state' in text or 'WOOW_RESET_RECEIPT' in text)
        self.assertEqual(hits, [HELPER_REL])

    def test_helper_source_never_calls_supervisor(self):
        code = '\n'.join(l for l in (ROOT / HELPER_REL).read_text().splitlines() if not l.lstrip().startswith('#'))
        self.assertNotRegex(code, r'curl|wget|SUPERVISOR_TOKEN|https?://')

    def test_helper_run_changes_nothing(self):
        helper = ROOT / HELPER_REL
        for arg in ('true', 'false', '', 'garbage'):
            for state in ('absent', 'file', 'symlink', 'directory'):
                with self.subTest(arg=arg, receipt=state), tempfile.TemporaryDirectory() as d:
                    base = Path(d); data = base / 'data'; fake = base / 'bin'; calls = base / 'calls'
                    for p in (data / 'pi-agent/sessions', data / 'claude', fake):
                        p.mkdir(parents=True)
                    (data / 'pi-agent/auth.json').write_text('synthetic')
                    (data / 'pi-agent/sessions/one.jsonl').write_text('synthetic')
                    (data / 'claude/.credentials.json').write_text('synthetic')
                    receipt = data / '.woow-reset-pi-state'
                    if state == 'file': receipt.write_text('synthetic-old')
                    elif state == 'symlink': receipt.symlink_to('missing-target')
                    elif state == 'directory': receipt.mkdir()
                    for tool in ('curl', 'wget'):
                        (fake / tool).write_text('#!/bin/sh\necho called >> "$FAKE_CALLS"\nexit 1\n'); (fake / tool).chmod(0o755)
                    env = {'PATH': f'{fake}:/usr/bin:/bin', 'LANG': 'C.UTF-8', 'FAKE_CALLS': str(calls),
                           'PI_AGENT_DATA_DIR': str(data / 'pi-agent'), 'CLAUDE_LEGACY_DIR': str(data / 'claude'),
                           'WOOW_RESET_RECEIPT': str(receipt), 'SUPERVISOR_TOKEN': 'SYNTHETIC_ONLY'}
                    before = snapshot(data)
                    r = subprocess.run(['sh', str(helper), arg], env=env, capture_output=True, text=True, timeout=10)
                    self.assertEqual(snapshot(data), before, 'the helper must not create, change or remove anything')
                    self.assertFalse(calls.exists(), 'the helper must not call Supervisor')
                    if arg == 'false' and state == 'absent':
                        self.assertEqual((r.returncode, r.stdout.strip()), (0, 'idle'))
                    else:
                        self.assertNotEqual(r.returncode, 0, 'anything but a clean false must stop the start')

    def test_helper_writes_only_the_acknowledged_rename(self):
        # Every option value, receipt form and acknowledgement: only (false, a receipt in 0.1.21's format, its id)
        # changes the tree, and only by giving the receipt its new name.
        helper = ROOT / HELPER_REL
        rid, other = '2026-12-12T01:02:03Z', '2026-12-12T01:02:04Z'
        for arg in ('true', 'false', '', 'garbage'):
            for state in ('absent', 'file-id', 'file-other', 'symlink-to-id', 'directory'):
                for ack in ('', rid, other):
                    with self.subTest(arg=arg, receipt=state, ack=ack), tempfile.TemporaryDirectory() as d:
                        base = Path(d); data = base / 'data'; fake = base / 'bin'; calls = base / 'calls'
                        for p in (data / 'pi-agent/sessions', data / 'claude', fake):
                            p.mkdir(parents=True)
                        (data / 'pi-agent/auth.json').write_text('synthetic')
                        (data / 'claude/.credentials.json').write_text('synthetic')
                        (data / 'id-target').write_text(rid + '\n')
                        receipt = data / '.woow-reset-pi-state'
                        if state == 'file-id': receipt.write_text(rid + '\n')
                        elif state == 'file-other': receipt.write_text('synthetic-old')
                        elif state == 'symlink-to-id': receipt.symlink_to('id-target')
                        elif state == 'directory': receipt.mkdir()
                        for tool in ('curl', 'wget'):
                            (fake / tool).write_text('#!/bin/sh\necho called >> "$FAKE_CALLS"\nexit 1\n'); (fake / tool).chmod(0o755)
                        env = {'PATH': f'{fake}:/usr/bin:/bin', 'LANG': 'C.UTF-8', 'FAKE_CALLS': str(calls),
                               'WOOW_RESET_RECEIPT': str(receipt), 'SUPERVISOR_TOKEN': 'SYNTHETIC_ONLY'}
                        before = snapshot(data)
                        r = subprocess.run(['sh', str(helper), arg, ack], env=env, capture_output=True, text=True, timeout=10)
                        after = snapshot(data)
                        self.assertFalse(calls.exists(), 'the helper must not call Supervisor')
                        if (arg, state, ack) == ('false', 'file-id', rid):
                            self.assertEqual((r.returncode, r.stdout), (0, 'acknowledged\n'))
                            moved = dict(before)
                            moved[f'.woow-reset-pi-state.acknowledged-{rid}'] = moved.pop('.woow-reset-pi-state')
                            # The data directory's own size and mtime change with the new name; nothing else does.
                            self.assertEqual({k: v for k, v in after.items() if k != '.'}, {k: v for k, v in moved.items() if k != '.'})
                        else:
                            self.assertEqual(after, before, 'only an acknowledged receipt may get a new name')
                            if arg == 'false' and state == 'absent':
                                self.assertEqual((r.returncode, r.stdout.strip()), (0, 'ack-unused' if ack else 'idle'))
                            else:
                                self.assertNotEqual(r.returncode, 0, 'anything but a clean false must stop the start')

    def test_no_unreviewed_recursive_delete_in_rootfs(self):
        hits = {(rel, line.strip()) for rel, text in rootfs_texts(ROOT) for line in text.splitlines()
                if RECURSIVE_DELETE.search(line) and not line.lstrip().startswith('#')}
        self.assertEqual(hits, set(REVIEWED_RECURSIVE_DELETES))

    def test_rootfs_scan_skips_only_ignored_install_output(self):
        # The scans skip build-time npm installs; that must never hide a file of
        # this repository.
        self.assertEqual(install_dir_problems(ROOT), [])
        files = rootfs_files(ROOT)
        self.assertIn(HELPER_REL, files)
        self.assertEqual([p for p in files if INSTALL_DIR in p.split('/')], [])

    def synthetic_tree(self, root):
        own, dep = 'rootfs/usr/bin/own-tool', 'rootfs/opt/tools/node_modules/pkg/index.js'
        for rel, text in ((own, 'rm -rf "$x"\n'), (dep, "rimraf('x')\n"), ('.gitignore', 'node_modules\n')):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        return own, dep

    def test_export_scan_scope_on_a_synthetic_tree(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); own, dep = self.synthetic_tree(root)
            self.assertEqual(rootfs_files(root), [own])
            for gitignore in ('dist\n', 'node_modules\n!rootfs/opt/tools/node_modules/\n'):
                with self.subTest(gitignore=gitignore):
                    (root / '.gitignore').write_text(gitignore)
                    self.assertRaises(AssertionError, rootfs_files, root)

    @unittest.skipIf(shutil.which('git') is None, 'git is not installed')
    def test_work_tree_scan_scope_on_a_synthetic_tree(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); own, dep = self.synthetic_tree(root)
            self.assertEqual(git(root, 'init', '-q').returncode, 0)
            # A new, untracked own file is scanned; the ignored install is not.
            self.assertEqual((rootfs_files(root), install_dir_problems(root)), ([own], []))
            self.assertEqual(git(root, 'add', '-f', '--', dep).returncode, 0)
            self.assertEqual(rootfs_files(root), [dep, own])
            self.assertEqual(len(install_dir_problems(root)), 1, 'a tracked file under node_modules must be reported')

    def test_s6_services_that_touch_data_start_after_init_woow(self):
        s6 = ROOT / S6
        deps = {name: set(spec[0]) for name, spec in UPSTREAM.items()}
        touches = {name: spec[1] for name, spec in UPSTREAM.items()}
        for svc in sorted(p for p in s6.iterdir() if p.is_dir()):
            markers = svc / 'dependencies.d'
            deps.setdefault(svc.name, set())
            if markers.is_dir():
                deps[svc.name].update(m.name for m in markers.iterdir())
            scripts = [svc / n for n in ('run', 'up') if (svc / n).is_file()]
            own = ''.join(p.read_text() for p in scripts)
            if svc.name not in UPSTREAM:
                self.assertTrue(scripts, f'{svc.name}: a service of this add-on needs a run or up script')
                touches[svc.name] = bool(TOUCHES.search(own))
        for legacy in ('cont-init.d', 'services.d', 'fix-attrs.d'):
            self.assertFalse((ROOT / 'rootfs/etc' / legacy).exists(), f'/etc/{legacy} runs outside the s6-rc graph checked here')
        bundle = {p.name for p in (ROOT / 'rootfs/etc/s6-overlay/user-bundles.d/user/contents.d').iterdir()}
        self.assertIn('init-woow', bundle)
        self.assertLessEqual(bundle, set(deps), 'every bundled service must be known')

        def reaches_init_woow(name, seen=()):
            return any(d == 'init-woow' or (d not in seen and reaches_init_woow(d, seen + (name,)))
                       for d in deps.get(name, ()))
        early = sorted(n for n in deps if n != 'init-woow' and touches.get(n) and not reaches_init_woow(n))
        self.assertEqual(early, [], 'these may touch /data or run user commands before init-woow has finished')
        self.assertFalse(reaches_init_woow('init-woow'), 'init-woow must not wait for itself')

    def test_upstream_table_matches_build_yaml(self):
        # A tag tripwire only: it cannot see a re-push behind the same tag.
        text = (ROOT / 'build.yaml').read_text()
        block = re.search(r'^build_from:\n((?:[ \t]+\S.*\n?)+)', text, re.M)
        self.assertIsNotNone(block, 'build.yaml has no build_from block')
        found = dict(re.findall(r'^[ \t]+([\w-]+):[ \t]*(\S+)', block.group(1), re.M))
        self.assertEqual(found, PINNED_BUILD_FROM, 'base image changed: re-derive UPSTREAM from the new upstream s6 tree')


if __name__ == '__main__': unittest.main(verbosity=2)
