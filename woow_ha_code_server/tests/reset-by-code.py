"""One reset per confirmation code (option reset_code). Synthetic files only.

Most tests run the real program's code in a forked child on a made-up /data, so
that a crash can be a real process end at any system call that changes the
disk, and an error can be injected into any of them. The others run the
executable itself or init-woow's own text (experiments/reset-safety/init_fragment.py).
Not covered here: s6, the real Supervisor, a real power cut.
"""
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import errno
import hashlib
import json
import os
from pathlib import Path, PurePath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import traceback
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = ROOT / 'rootfs/usr/local/bin/woow-reset-by-code'
MIGRATE = ROOT / 'rootfs/usr/local/bin/migrate-claude-state'
sys.path.insert(0, str(ROOT / 'experiments/reset-safety'))
from init_fragment import DONE, UNKNOWN, Harness  # noqa: E402

CODE, OTHER = 'RESET-7K3F-9QXD', 'RESET-AAAA-BBBB'
# Everything a store can hold, by what a reset does with it (the PaaS chart 0.1.16's list; /data/claude is HA's own).
REMOVED = [
    'claude/.credentials.json', 'claude/projects/p.jsonl', 'pi-agent/auth.json', 'pi-agent/settings.json',
    'pi-agent/models.json', 'pi-agent/models-store.json', 'pi-agent/claude/.credentials.json',
    'pi-agent/claude/.claude.json', 'pi-agent/codex/auth.json', 'pi-agent/sessions/s/one.jsonl',
    'pi-agent/shared/registry.json', 'pi-agent/skills/mine/SKILL.md', 'pi-agent/mcp.json',
    'pi-agent/npm-global/bin/tool', 'pi-agent/connectors/paseo/state.json', 'pi-agent/connectors/omnigent/token',
    'pi-agent/.woow-pi-store', 'pi-agent/.hidden', 'pi-agent/..odd', 'pi-agent/an unknown name', 'pi-agent/home/.pi/agent/x',
]
KEPT = [
    '.ssh/id_ed25519', '.zsh_history', 'git/.gitconfig', 'vscode/User/settings.json', 'vscode/extensions/e/package.json',
    'options.json', 'pi-agent/home/.ssh/id', 'pi-agent/home/.local/bin/tool', 'pi-agent/home/.gitconfig',
    'pi-agent/home/project/file', 'pi-agent/extensions/e.js', 'pi-agent/ide-user/settings.json',
    'pi-agent/omnigent/login', 'pi-agent/.velero/marker', 'pi-agent/lost+found/x', 'pi-agent/.woow-maintenance/receipts',
]
CHANGES = ('mkdir', 'rename', 'replace', 'unlink', 'rmdir', 'open')


def put(path, text='synthetic'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def listing(top):
    """{relative path: everything about it} without following links; a directory without size and times."""
    found = {}
    for folder, dirs, files in os.walk(top):
        for name in dirs + files:
            p = Path(folder) / name
            st = p.lstat()
            entry = (stat.S_IFMT(st.st_mode), stat.S_IMODE(st.st_mode), st.st_ino, st.st_uid)
            if stat.S_ISLNK(st.st_mode):
                entry += (os.readlink(p),)
            elif stat.S_ISREG(st.st_mode):
                entry += (st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            found[p.relative_to(top).as_posix()] = entry
    return found


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.number = 0
        self.fresh()

    def fresh(self, fill=True):
        """A new /data; earlier ones of the same test stay where they are."""
        self.number += 1
        self.base = self.top / str(self.number)
        self.data = self.base / 'data'
        self.pi, self.maint = self.data / 'pi-agent', self.data / '.woow-maintenance'
        self.workspace = self.base / 'share/projects'
        self.data.mkdir(parents=True)
        self.workspace.mkdir(parents=True)
        if fill:
            for name in REMOVED + KEPT:
                put(self.data / name, 'synthetic ' + name)

    def issue(self, code=CODE, age=0):
        self.maint.mkdir(mode=0o700, exist_ok=True)
        put(self.maint / 'reset-code', f'{code} {int(time.time()) - age}\n')

    def env(self):
        return {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'TZ': 'Asia/Taipei', 'PI_AGENT_DATA_DIR': str(self.pi)}

    def run_program(self, value, config=None):
        r = subprocess.run([PROGRAM, 'start', value, str(config or self.workspace)], env=self.env(),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, ''), r.stderr)
        for line in r.stderr.splitlines():
            self.assertTrue(line.startswith('reset_code: '), line)
        return r.stderr

    def child(self, value, config=None, crash_at=None, fail=None, prepare=None):
        """`start` in a forked child, the purge inside it. Every call that changes the disk is numbered;
        the process ends before (2n) or after (2n+1) call n = crash_at // 2. fail(name, args) may return an errno.
        Returns (exit status, or None after a crash; log; number of calls)."""
        out, count = self.base / 'child.log', self.base / 'child.count'
        count.write_text('0')
        pid = os.fork()
        if pid == 0:
            status = 99
            try:
                fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                os.dup2(fd, 1); os.dup2(fd, 2)
                sys.stderr = open(2, 'w', buffering=1, closefd=False)
                counter = os.open(count, os.O_WRONLY)
                os.environ.clear(); os.environ.update(self.env()); time.tzset()
                loader = SourceFileLoader('woow_reset_by_code', str(PROGRAM))
                program = module_from_spec(spec_from_loader(loader.name, loader))
                sys.dont_write_bytecode = True
                loader.exec_module(program)
                done = [0]

                def wrap(name, real):
                    def call(*args, **kw):
                        if name == 'open' and not args[1] & os.O_CREAT:
                            return real(*args, **kw)
                        error = fail(name, [str(a) for a in args]) if fail else None
                        if error:
                            raise OSError(error, os.strerror(error))
                        n, done[0] = done[0], done[0] + 1
                        os.pwrite(counter, str(done[0]).encode(), 0)
                        if crash_at == 2 * n:
                            os._exit(77)
                        try:
                            return real(*args, **kw)
                        finally:  # also after a call that failed
                            if crash_at == 2 * n + 1:
                                os._exit(77)
                    return call

                class Inline:
                    def __init__(self, args, **kw):
                        program.main(args[1:])

                    def wait(self, timeout):
                        pass
                program.subprocess = type('subprocess', (), {'Popen': Inline, 'DEVNULL': None, 'TimeoutExpired': subprocess.TimeoutExpired})
                if prepare:
                    prepare(program)
                for name in CHANGES:
                    setattr(os, name, wrap(name, getattr(os, name)))
                status = program.main(['start', value, str(config or self.workspace)])
            except BaseException:
                traceback.print_exc()
            finally:
                os._exit(status)
        _, status = os.waitpid(pid, 0)
        status = os.waitstatus_to_exitcode(status)
        return None if status == 77 else status, out.read_text(), int(count.read_text())

    def receipts(self, code=CODE):
        path = self.maint / 'receipts'
        lines = [l.split() for l in path.read_text().splitlines()] if path.exists() else []
        for l in lines:
            self.assertRegex(' '.join(l), rf'^resetPiState RESET-[0-9A-Z]{{4}}-[0-9A-Z]{{4}}\.\d{{10}} (started|done|failed|interrupted) \d{{4}}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        return [l[2] for l in lines if l[1].startswith(code + '.')]

    def assert_reset(self):
        for name in REMOVED:
            self.assertFalse(os.path.lexists(self.data / name), name)
        self.assertEqual(sorted(p.name for p in self.pi.iterdir()),
                         ['.velero', '.woow-maintenance', 'extensions', 'home', 'ide-user', 'lost+found', 'omnigent'])


class Codes(Case):
    def test_t1_nothing_is_written_while_the_option_is_not_used(self):
        before = listing(self.base)
        for value in ('', 'null', '  ', '""'):
            self.assertEqual(self.run_program(value), '')
        for value in (CODE, 'garbage'):
            self.assertIn('nothing was reset', self.run_program(value))
        self.assertEqual(listing(self.base), before)

    def test_t2_new_issues_one_code_and_shows_it_until_it_expires(self):
        before = listing(self.data)
        first = self.run_program('NEW')
        code = re.search(r'confirmation code: (RESET-\S+) \(valid until \d{4}-\d\d-\d\d \d\d:\d\d CST\)', first)[1]
        after = listing(self.data)
        self.assertEqual({k: v for k, v in after.items() if not k.startswith('.woow-maintenance')}, before)
        self.assertEqual(sorted(p.name for p in self.maint.iterdir()), ['reset-code'])
        self.assertEqual((stat.S_IMODE(self.maint.stat().st_mode), stat.S_IMODE((self.maint / 'reset-code').stat().st_mode)), (0o700, 0o600))
        for value in ('NEW', 'new', ' New \n', '"NEW"', "'new'"):
            self.assertEqual(self.run_program(value), first)
        # What would go is listed; what the add-on does not know is pointed out.
        self.assertIn(f'the reset would delete: {self.data}/claude, {self.pi}/auth.json, ', first)
        self.assertRegex(first, r'WARNING: not created by this add-on itself, and deleted too: [^\n]*an unknown name')
        self.assertNotIn('worktrees', first)
        self.issue(code, age=86400 + 5)
        self.assertNotIn(code, self.run_program('NEW'))

    def test_worktrees_and_odd_names_in_the_warning(self):
        put(self.pi / 'connectors/paseo/daemon/worktrees/p/w/file')
        put(self.pi / 'bad\nreset_code: forged\x1b[2J')
        text = self.run_program('NEW')
        self.assertIn('/connectors/paseo/daemon/worktrees holds Git worktrees that Agent Connect made. The reset deletes them too.', text)
        self.assertNotIn('\nreset_code: forged', text)
        self.assertNotIn('\x1b', text)

    def test_backups_of_the_agent_sync_are_not_pointed_out(self):
        # agent-sync.mjs: write() keeps <file>.before-shared-agents, link() moves a folder to <name>.before-shared-agents-<ms>.
        names = ['mcp.json.before-shared-agents', 'skills.before-shared-agents-1766390400123',
                 'mcp.json.before-shared-agents-1766390400123']
        odd = ['notes.before-shared-agents', 'mcp.json.before-shared-agents-x', 'mcp.json.before-shared-agents.bak']
        for name in names + odd:
            put(self.pi / name)
        text = self.run_program('NEW')
        for name in names + odd:
            self.assertIn(f'{self.pi}/{name}', re.search(r'the reset would delete: ([^\n]*)', text)[1])
        warning = re.search(r'WARNING: not created by this add-on itself, and deleted too: ([^\n]*)', text)[1]
        for name in names:
            self.assertNotIn(f'{self.pi}/{name},', warning + ',')
        for name in odd:
            self.assertIn(f'{self.pi}/{name}', warning)

    def test_t3_scope(self):
        before = listing(self.data)
        self.issue()
        text = self.run_program(CODE)
        self.assertIn(f'reset done with code {CODE}', text)
        self.assert_reset()
        kept = {k: v for k, v in before.items() if any(k == n or n.startswith(k + '/') for n in KEPT)}
        after = listing(self.data)
        self.assertEqual({k: v for k, v in after.items() if not k.startswith('.woow-maintenance')}, kept)
        self.assertEqual(self.receipts(), ['started', 'done'])
        self.assertEqual(sorted(p.name for p in self.maint.iterdir()), ['last-reset', 'receipts'])
        report = (self.maint / 'last-reset').read_text()
        self.assertIn('result: done', report)
        self.assertIn(f'  {self.pi}/home/.pi\nnot removed:\n  nothing\n', report)

    def test_t4_the_same_code_resets_once(self):
        self.issue()
        self.run_program(CODE)
        put(self.pi / 'auth.json', 'new login')
        put(self.data / 'claude/.credentials.json', 'new login')
        before = listing(self.data)
        for _ in range(3):
            self.assertIn(f'code {CODE} was already used (done, ', self.run_program(CODE))
        self.assertEqual(listing(self.data), before)
        # The receipt alone is enough, should the code file ever come back.
        self.issue()
        self.assertIn('was already used', self.run_program(CODE))
        self.assertTrue((self.pi / 'auth.json').exists())
        # And NEW does not hand it out again.
        self.assertNotIn(CODE, self.run_program('NEW'))

    def test_t5_validity(self):
        now = int(time.time())
        for age, valid in ((86400, True), (86401, False), (-3540, True), (-3600, True), (-3601, False), (-3660, False)):
            with self.subTest(age=age):
                self.fresh()
                self.issue()
                put(self.maint / 'reset-code', f'{CODE} {now - age}\n')
                clock = type('time', (), {**{n: getattr(time, n) for n in ('strftime', 'localtime', 'gmtime')}, 'time': staticmethod(lambda: now)})
                status, text, _ = self.child(CODE, prepare=lambda p: setattr(p, 'time', clock))
                self.assertEqual(status, 0, text)
                self.assertEqual((self.pi / 'auth.json').exists(), not valid, text)
                self.assertEqual(self.receipts(), ['started', 'done'] if valid else [])
                self.assertIn('reset done' if valid else 'nothing was reset. Set reset_code to NEW', text)

    def test_t6_wrong_values(self):
        self.issue()
        before = listing(self.data)
        values = [OTHER, 'RESET-7K3F-9QX', 'RESET-7K3F-9QXDD', 'RESET-IIII-LLLL', '12345678', 'true', '../../x', '-rf', '\x1b[2J',
                  f'{CODE}\nreset_code: forged', 'x' * 5000, '；重設', 'null ']
        for value in values:
            with self.subTest(value=value[:40]):
                text = self.run_program(value)
                self.assertRegex(text, 'nothing was reset')
                self.assertIn(f'the current code is {CODE}', text)
                self.assertNotIn('forged', text)
                self.assertNotIn('\x1b', text)
        self.assertEqual(listing(self.data), before)
        # Typed in lower case, with spaces or quotes: the same code.
        self.assertIn('reset done', self.run_program(f' "{CODE.lower()}"\n'))

    def test_nothing_to_reset_still_uses_the_code(self):
        # Otherwise the next restart would remove what was created in the meantime.
        self.fresh(fill=False)
        self.issue()
        self.assertIn('reset done', self.run_program(CODE))
        self.assertEqual(self.receipts(), ['started', 'done'])

    def test_t13_a_restored_backup_does_not_reset(self):
        config = (ROOT / 'config.yaml').read_text()
        excluded = re.findall(r'^  - "([^"]+)"', config[config.index('backup_exclude:'):config.index('\nports:')], re.M)
        for used in (False, True):
            with self.subTest(used=used):
                self.fresh()
                self.issue()
                if used:
                    self.run_program(CODE)
                    put(self.pi / 'auth.json', 'new login')
                put(self.maint / 'trash' / OTHER / 'pi-agent/auth.json', 'old login')
                put(self.maint / 'reset-code.tmp')
                restored = self.base / 'restored'
                shutil.copytree(self.data, restored, ignore=lambda folder, names: [
                    n for n in names if any(PurePath(folder, n).match(p) for p in excluded)])
                self.assertEqual([p.name for p in sorted((restored / '.woow-maintenance').iterdir())], ['last-reset', 'receipts'] if used else [])
                self.data, self.pi, self.maint = restored, restored / 'pi-agent', restored / '.woow-maintenance'
                before = listing(self.data)
                self.assertIn('nothing was reset', self.run_program(CODE))
                self.assertEqual(listing(self.data), before)


class Interrupted(Case):
    def test_t7_cut_off_at_every_change(self):
        self.issue()
        status, text, calls = self.child(CODE)
        self.assertEqual(status, 0, text)
        self.assertGreater(calls, 60)
        seen = set()
        for crash_at in range(2 * calls):
            with self.subTest(crash_at=crash_at):
                self.fresh()
                self.issue()
                status, text, _ = self.child(CODE, crash_at=crash_at)
                self.assertIsNone(status, text)
                left_by_crash = self.receipts()
                started = 'started' in left_by_crash
                if not started:
                    for name in REMOVED + KEPT:
                        self.assertTrue((self.data / name).exists(), name)
                old = {p for p in REMOVED if (self.data / p).exists()}
                # The next start settles it; pi-seed and migrate-claude-state follow, then the IDE writes new data.
                status, text, _ = self.child(CODE)
                self.assertEqual(status, 0, text)
                after = self.receipts()
                self.assertEqual(after.count('started'), 1)
                self.assertEqual(after[-1], 'interrupted' if left_by_crash == ['started'] else 'done', after)
                seen.add((tuple(left_by_crash), after[-1]))
                if after[-1] == 'interrupted':
                    # The report agrees with what is really there.
                    report = (self.maint / 'last-reset').read_text()
                    gone, there = report.split('not removed:')
                    for name in REMOVED:
                        exists = (self.data / name).exists()
                        self.assertEqual(exists, name in old)
                        top = self.data / ('pi-agent/home/.pi' if '/home/' in name else '/'.join(name.split('/')[:1 if name.startswith('claude') else 2]))
                        self.assertIn(f'  {top}', there if exists else gone)
                else:
                    self.assert_reset()
                migrated = subprocess.run(['sh', MIGRATE], env={'PATH': '/usr/bin:/bin', 'CLAUDE_CANONICAL_DIR': str(self.pi / 'claude'),
                                                                'CLAUDE_LEGACY_DIR': str(self.data / 'claude')}, capture_output=True, text=True)
                self.assertIn(migrated.stdout.strip(), ('unchanged', 'retained'), 'an old login came back')
                put(self.pi / 'auth.json', 'new login')
                put(self.pi / 'sessions/new.jsonl', 'new session')
                put(self.pi / 'claude/.credentials.json', 'new login')
                before = {k: v for k, v in listing(self.data).items() if not k.startswith('.woow-maintenance')}
                for _ in range(2):
                    status, text, _ = self.child(CODE)
                    self.assertEqual(status, 0, text)
                self.assertEqual({k: v for k, v in listing(self.data).items() if not k.startswith('.woow-maintenance')}, before)
                self.assertEqual(self.receipts(), after)
                self.assertFalse((self.maint / 'trash').exists())
        self.assertEqual({s for s, _ in seen}, {(), ('started',), ('started', 'done')})

    def test_new_data_is_not_reported_as_old(self):
        # Killed halfway, then a start of a version without this program: its new files are not "not removed".
        self.issue()
        first_rename = lambda name, args: name == 'rename' and args[0].endswith('/codex') and os._exit(77)
        self.assertIsNone(self.child(CODE, fail=first_rename)[0])
        put(self.pi / 'auth.json', 'new login')
        put(self.pi / 'made later')
        text = self.run_program('')
        self.assertRegex(text, rf'removed: {self.data}/claude, {self.pi}/auth.json, {self.pi}/claude\. NOT removed: {self.pi}/codex \(not reached\), ')
        self.assertNotIn('made later', text + (self.maint / 'last-reset').read_text())
        self.assertEqual((self.pi / 'auth.json').read_text(), 'new login')
        self.assertIn('Reset of the agent state', (self.maint / 'last-reset').read_text())
        # A new code finishes the job.
        code = re.search(r'RESET-\S+', self.run_program('NEW').replace(CODE, ''))[0]
        self.assertIn('reset done', self.run_program(code))
        self.assert_reset()

    def test_a_lost_list_is_said_to_be_lost(self):
        self.maint.mkdir()
        put(self.maint / 'receipts', f'resetPiState {CODE}.1700000000 started 2026-12-22T00:00:00Z\n')
        self.assertIn('it is not known what was removed', self.run_program(''))
        self.assertEqual(self.receipts(), ['started', 'interrupted'])
        self.assertEqual(self.run_program(''), '')

    def test_t16_a_large_trash_does_not_hold_up_the_start(self):
        # The wait is cut to 0 and the deletion made to take 3 s, so that no large trash is needed.
        self.issue()
        text = PROGRAM.read_text()
        for old, new in (('PURGE_WAIT = 20 ', 'PURGE_WAIT = 0 '), ("    fd = os.open(TRASH,", "    time.sleep(3)\n    fd = os.open(TRASH,")):
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        program = self.base / 'program'
        put(program, text)
        program.chmod(0o755)
        begin = time.monotonic()
        # run() also waits for the pipes: they must not stay open in the background process.
        r = subprocess.run([program, 'start', CODE, str(self.workspace)], env=self.env(), capture_output=True, text=True, timeout=30)
        self.assertLess(time.monotonic() - begin, 2.5)
        self.assertEqual(r.returncode, 0)
        self.assertTrue((self.maint / 'trash').exists())
        self.assertIn('its deletion goes on in the background', r.stderr)
        self.assertEqual(self.receipts(), ['started', 'done'])
        self.assert_reset()
        while (self.maint / 'trash').exists() and time.monotonic() < begin + 30:
            time.sleep(0.05)
        self.assertFalse((self.maint / 'trash').exists())

    def test_a_half_deleted_trash_is_not_reported_as_a_half_done_reset(self):
        # Everything moved, the result cannot be recorded, and the start is killed while the trash is deleted.
        fail = lambda n, a: n == 'replace' and a[1].endswith('/receipts') and self.receipts() and errno.ENOSPC

        def list_last(program):  # the order inside a directory is the file system's; take the worst one
            real = program.shutil.rmtree

            def rmtree(path, **kw):
                for entry in sorted(p for p in Path(path).iterdir() if p.is_dir()):
                    real(entry, **kw)
                real(path, **kw)
            program.shutil = type('shutil', (), {'rmtree': staticmethod(rmtree)})
        self.issue()
        calls = self.child(CODE, fail=fail, prepare=list_last)[2]
        checked = 0
        for crash_at in range(2 * calls):
            self.fresh()
            self.issue()
            self.child(CODE, fail=fail, crash_at=crash_at, prepare=list_last)
            if self.receipts() == ['started'] and not any(os.path.lexists(self.data / name) for name in REMOVED):
                checked += 1
                with self.subTest(crash_at=crash_at):
                    text = self.child('')[1]
                    self.assertNotIn('not reached', text)
                    self.assertRegex(text, 'everything had been removed already|it is not known what was removed')
        self.assertGreater(checked, 40)


class Failures(Case):
    def test_t8_errors(self):
        self.issue()
        cases = {
            # what fails: (injected into, what is gone, the receipts)
            'started not written': (lambda n, a: n == 'replace' and a[1].endswith('/receipts') and errno.ENOSPC, 'nothing', []),
            'trash not created': (lambda n, a: n == 'mkdir' and errno.EROFS, 'nothing', []),
            'plan not written': (lambda n, a: n == 'open' and a[0].endswith('/plan.tmp') and errno.ENOSPC, 'nothing', []),
            '/data/claude busy': (lambda n, a: n == 'rename' and a[0].endswith('/data/claude') and errno.EBUSY, 'nothing', ['started', 'failed']),
            'sessions busy': (lambda n, a: n == 'rename' and a[0].endswith('/sessions') and errno.EBUSY, 'rest', ['started', 'failed']),
            'sessions elsewhere': (lambda n, a: n == 'rename' and a[0].endswith('/sessions') and errno.EXDEV, 'rest', ['started', 'failed']),
            'code file stays': (lambda n, a: n == 'unlink' and a[0].endswith('/reset-code') and errno.EPERM, 'all', ['started', 'done']),
            'report not written': (lambda n, a: n == 'open' and a[0].endswith('/last-reset.tmp') and errno.EIO, 'all', ['started', 'done']),
            'trash not deleted': (lambda n, a: n in ('unlink', 'rmdir') and not a[0].endswith('.tmp')
                                  and ('trash' in a[0] or '/' not in a[0]) and errno.EPERM, 'all', ['started', 'done']),
        }
        for name, (fail, gone, receipts) in cases.items():
            with self.subTest(name):
                self.fresh()
                self.issue()
                before = listing(self.data)
                status, text, _ = self.child(CODE, fail=fail)
                self.assertEqual(status, 0, text)
                self.assertNotIn('Traceback', text)
                self.assertEqual(self.receipts(), receipts, text)
                now = {k: v for k, v in listing(self.data).items() if not k.startswith('.woow-maintenance')}
                if gone == 'nothing':
                    self.assertEqual(now, {k: v for k, v in before.items() if not k.startswith('.woow-maintenance')})
                    self.assertIn('NOT removed:' if receipts else 'was not run:', text)
                elif gone == 'rest':
                    self.assertTrue((self.pi / 'sessions/s/one.jsonl').exists())
                    self.assertFalse((self.pi / 'auth.json').exists())
                    self.assertRegex(text, r'NOT removed: \S+/sessions \((EBUSY|EXDEV)\)\.')
                    self.assertRegex((self.maint / 'last-reset').read_text(), r'result: failed(.|\n)*not removed:\n  \S+/sessions \((EBUSY|EXDEV)\)\nkept')
                else:
                    self.assert_reset()
                self.assertEqual((self.maint / 'trash').exists(), name == 'trash not deleted')
                # Without the error the next start: never a second reset; a code that was not used still works.
                put(self.pi / 'auth.json', 'new login')
                status, text, _ = self.child(CODE)
                self.assertEqual(status, 0, text)
                self.assertEqual((self.pi / 'auth.json').exists(), bool(receipts))
                self.assertEqual(self.receipts().count('started'), 1)
                self.assertFalse((self.maint / 'trash').exists())

    def test_t8_result_not_recorded(self):
        # The second write of the receipts fails: once (a full disk, until the trash is gone) or for good.
        for lasting in (False, True):
            with self.subTest(lasting=lasting):
                self.fresh()
                self.issue()
                writes = []

                def fail(name, args):
                    if name == 'replace' and args[1].endswith('/receipts'):
                        writes.append(1)
                        return errno.ENOSPC if len(writes) == 2 or lasting and len(writes) > 2 else None
                status, text, _ = self.child(CODE, fail=fail)
                self.assertEqual(status, 0, text)
                self.assert_reset()
                self.assertFalse((self.maint / 'trash').exists())
                self.assertEqual(self.receipts(), ['started'] if lasting else ['started', 'done'])
                put(self.pi / 'auth.json', 'new login')
                text = self.run_program(CODE)
                self.assertEqual(self.receipts(), ['started', 'interrupted' if lasting else 'done'])
                self.assertEqual('it is not known what was removed' in text, lasting)
                self.assertTrue((self.pi / 'auth.json').exists())

    def test_a_step_that_fails_after_started_does_not_say_nothing_was_reset(self):
        # The data is moved, then a check of the disk fails (EIO): the receipt still says started.
        def eio_after_moves(program):
            real_lstat, real_rename, renames = os.lstat, os.rename, []

            def rename(*a, **kw):
                renames.append(1)
                return real_rename(*a, **kw)

            def lstat(*a, **kw):
                if len(renames) >= 3:
                    raise OSError(errno.EIO, os.strerror(errno.EIO))
                return real_lstat(*a, **kw)
            os.rename, os.lstat = rename, lstat
        self.issue()
        status, text, _ = self.child(CODE, prepare=eio_after_moves)
        self.assertEqual(status, 0, text)
        self.assertNotIn('Traceback', text)
        self.assertEqual(self.receipts(), ['started'], text)
        self.assertNotIn('Nothing was reset', text)
        self.assertIn(f'WARNING: the reset with code {CODE} started and then stopped (EIO). What it removed is not known yet: '
                      'the next start of the add-on settles it', text)
        put(self.pi / 'auth.json', 'new login')
        status, text, _ = self.child('')
        self.assertEqual(status, 0, text)
        self.assertEqual(self.receipts(), ['started', 'interrupted'], text)
        self.assertIn('was cut off before it finished', text)
        self.assertTrue((self.pi / 'auth.json').exists())
        self.assertFalse((self.maint / 'trash').exists())

    def test_a_step_that_fails_after_done_says_done(self):
        def broken_delete(program):
            def delete_trash(*code):
                raise OSError(errno.EIO, os.strerror(errno.EIO))
            program.delete_trash = delete_trash
        self.issue()
        status, text, _ = self.child(CODE, prepare=broken_delete)
        self.assertEqual(status, 0, text)
        self.assert_reset()
        self.assertEqual(self.receipts(), ['started', 'done'], text)
        self.assertNotIn('Nothing was reset', text)
        self.assertNotIn('not known', text)
        self.assertIn(f'a step after the reset with code {CODE} failed (EIO); the reset is recorded as done', text)

    def test_the_deletion_cannot_be_started(self):
        # Popen fails (ENOMEM) after the reset: no second, contradicting result. Also on the way to the retry of the receipt.
        def no_process(program):
            def popen(*a, **kw):
                raise OSError(errno.ENOMEM, os.strerror(errno.ENOMEM))
            program.subprocess = type('subprocess', (), {'Popen': staticmethod(popen), 'DEVNULL': None,
                                                         'TimeoutExpired': subprocess.TimeoutExpired})
        for full_once in (False, True):
            with self.subTest(full_once=full_once):
                self.fresh()
                self.issue()
                writes = []

                def fail(name, args):
                    if full_once and name == 'replace' and args[1].endswith('/receipts'):
                        writes.append(1)
                        return errno.ENOSPC if len(writes) == 2 else None
                status, text, _ = self.child(CODE, fail=fail, prepare=no_process)
                self.assertEqual(status, 0, text)
                self.assertNotIn('Traceback', text)
                self.assert_reset()
                self.assertEqual(self.receipts(), ['started', 'done'], text)
                self.assertIn(f'reset done with code {CODE}', text)
                for wrong in ('not available', 'Nothing was reset', 'not known', 'step after'):
                    self.assertNotIn(wrong, text)
                self.assertIn('its deletion could not be started (ENOMEM) and is tried again at the next start', text)
                self.assertTrue((self.maint / 'trash').exists())
                status, text, _ = self.child('')
                self.assertEqual((status, text), (0, ''))
                self.assertFalse((self.maint / 'trash').exists())
                self.assertEqual(self.receipts(), ['started', 'done'])

    def test_t9_links_are_not_followed(self):
        outside = self.base / 'outside'
        put(outside / 'dir/file')
        put(outside / 'file')
        before = listing(outside)
        for name, gone in (('pi-agent/sessions', True), ('pi-agent/claude', True), ('claude', True), ('pi-agent/.velero', True),
                           ('pi-agent/home/.pi', True), ('pi-agent/home', False), ('pi-agent/omnigent', False)):
            for target in (outside / 'dir', outside / 'file', outside / 'missing'):
                with self.subTest(name=name, target=target.name):
                    self.fresh()
                    path = self.data / name
                    shutil.rmtree(path)
                    path.symlink_to(target)
                    self.issue()
                    self.assertIn('reset done', self.run_program(CODE))
                    self.assertEqual(os.path.lexists(path), not gone)
                    self.assertFalse((self.pi / 'auth.json').exists())
                    self.assertFalse((self.maint / 'trash').exists())
                    self.assertEqual(listing(outside), before)
        # A link inside a removed directory is unlinked, not followed.
        self.fresh()
        (self.pi / 'sessions/link').symlink_to(outside / 'dir')
        self.issue()
        self.run_program(CODE)
        self.assertEqual(listing(outside), before)

    def test_t9_t10_odd_places_are_refused(self):
        outside = self.base / 'outside'
        outside.mkdir()

        def linked(path):
            if path.is_dir():
                shutil.move(path, outside / f'{self.number}-{path.name}')
                path.symlink_to(outside / f'{self.number}-{path.name}')
            else:
                path.unlink(missing_ok=True)
                path.symlink_to(outside / 'missing')

        def replaced(make):
            def do(path):
                path.unlink(missing_ok=True)
                make(path)
            return do
        big = lambda p: put(p, 'x' * (256 * 1024 + 1))
        for name, change in (
                ('pi-agent', linked), ('.woow-maintenance', linked),
                ('.woow-maintenance/receipts', linked), ('.woow-maintenance/reset-code', linked), ('.woow-maintenance/trash', linked),
                ('.woow-maintenance/receipts', replaced(os.mkfifo)), ('.woow-maintenance/reset-code', replaced(os.mkfifo)),
                ('.woow-maintenance/receipts', replaced(os.mkdir)), ('.woow-maintenance/reset-code', replaced(os.mkdir)),
                ('.woow-maintenance/trash', replaced(os.mkfifo)), ('.woow-maintenance/receipts', big),
                ('.woow-maintenance/reset-code', replaced(big))):
            for value in (CODE, 'NEW', ''):
                with self.subTest(name=name, change=change, value=value):
                    self.fresh()
                    self.issue()
                    change(self.data / name)
                    text = self.run_program(value)
                    for removed in REMOVED:
                        self.assertTrue((self.data / removed).exists(), removed)
                    self.assertEqual(list(outside.glob('missing')), [])
                    if value == CODE:
                        self.assertRegex(text, 'not available|was not run')

    def test_t11_the_workspace_is_never_removed(self):
        link = self.base / 'share/link'
        for config, refused in (
                (self.pi, True), (self.pi / 'sessions/s', True), (self.pi / 'home/.pi/agent', True), (self.data / 'claude/x', True),
                (link, True), (self.pi / 'jump', True), (self.pi / 'sessions/../auth.json/../claude', True),
                (self.pi / 'home/project', False), (self.data / 'vscode', False), (self.workspace, False), ('', False)):
            for value in ('NEW', CODE):
                with self.subTest(config=str(config), value=value):
                    self.fresh()
                    link = self.base / 'share/link'
                    link.symlink_to(self.pi / 'sessions')
                    (self.pi / 'jump').symlink_to(self.workspace)  # the way there goes through the store
                    config = str(config).replace(str(self.top / re.sub(rf'^{self.top}/(\d+)/.*', r'\1', str(config))), str(self.base))
                    self.issue(OTHER if value == 'NEW' else CODE)
                    r = subprocess.run([PROGRAM, 'start', value, config], env=self.env(), capture_output=True, text=True, timeout=30)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual('choose another workspace first' in r.stderr, refused, r.stderr)
                    self.assertEqual((self.pi / 'auth.json').exists(), refused or value == 'NEW')
                    self.assertTrue((self.pi / 'home/project/file').exists())

    def test_t14_an_old_claude_login_does_not_come_back(self):
        # /data/claude cannot be moved: then nothing is, so the new store never starts empty beside it.
        self.issue()
        fail = lambda n, a: n == 'rename' and a[0].endswith('/data/claude') and errno.EPERM
        _, text, _ = self.child(CODE, fail=fail)
        self.assertRegex(text, r'removed: nothing\. NOT removed: \S+/claude \(EPERM\), \S+/auth.json \(not tried\)')
        env = {'PATH': '/usr/bin:/bin', 'CLAUDE_CANONICAL_DIR': str(self.pi / 'claude'), 'CLAUDE_LEGACY_DIR': str(self.data / 'claude')}
        migrate = lambda: subprocess.run(['sh', MIGRATE], env=env, capture_output=True, text=True).stdout.strip()
        self.assertEqual(migrate(), 'retained')
        # And after a reset the empty directory that the base image creates again changes nothing.
        self.issue(OTHER)
        self.assertIn('reset done', self.run_program(OTHER))
        (self.data / 'claude').mkdir()
        self.assertEqual(migrate(), 'unchanged')
        self.assertNotIn(f'{self.data}/claude', self.run_program('NEW').split('It keeps')[0])


class InInitWoow(Case):
    """init-woow's own text from the first reset check to its end, with the real program."""

    def harness(self, **kw):
        self.fresh(fill=False)
        h = Harness(ROOT, self.base / 'start', **kw)
        self.data, self.pi, self.maint = h.data.parent, h.data, h.data.parent / '.woow-maintenance'
        for name in ('pi-agent/auth.json', 'pi-agent/codex/auth.json', 'pi-agent/sessions/one.jsonl', 'claude/.credentials.json'):
            put(self.data / name, 'old')
        return h

    def test_empty_missing_and_unreadable_option(self):
        for set_up in (lambda h: None, lambda h: put(h.code, ''), lambda h: put(Path(h.env()['FAKE_CODE_FAIL']))):
            h = self.harness()
            set_up(h)
            r = h.run()
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(DONE, r.stdout)
            self.assertNotIn('reset_code:', r.stdout + r.stderr)
            self.assertFalse(self.maint.exists())
            self.assertTrue((self.pi / 'auth.json').exists())

    def test_new_then_the_code_then_restarts(self):
        h = self.harness()
        h.code.write_text('NEW')
        r = h.run()
        self.assertIn(DONE, r.stdout)
        code = re.search(r'confirmation code: (\S+)', r.stderr)[1]
        self.assertTrue((self.pi / 'auth.json').exists())
        h.code.write_text(code)
        r = h.run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(DONE, r.stdout)
        self.assertIn('reset done', r.stderr)
        self.assertFalse((self.pi / 'auth.json').exists())
        self.assertFalse((self.data / 'claude').exists())
        self.assertTrue(h.seeded.exists(), 'pi-seed runs after the reset')
        put(self.pi / 'auth.json', 'new login')
        for _ in range(2):
            r = h.run()
            self.assertIn(DONE, r.stdout)
        self.assertEqual((self.pi / 'auth.json').read_text(), 'new login')

    def test_t12_the_old_checks_come_first(self):
        rid = '2026-12-12T01:02:03Z'
        for set_up in (lambda h: h.receipt.write_text(rid + '\n'), lambda h: put(Path(h.env()['FAKE_SWITCH']))):
            h = self.harness()
            self.issue()
            h.code.write_text(CODE)
            set_up(h)
            before = listing(self.data)
            r = h.run()
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(UNKNOWN, r.stdout)
            self.assertNotIn('reset_code:', r.stderr)
            self.assertEqual(listing(self.data), before, 'neither the data nor the code is touched')
            # Released: the same start goes on to the reset.
            Path(h.env()['FAKE_SWITCH']).unlink(missing_ok=True)
            if h.receipt.exists():
                h.ack.write_text(rid)
            r = h.run()
            self.assertIn(DONE, r.stdout)
            self.assertIn('reset done', r.stderr)

    def test_t15_a_broken_program_does_not_stop_the_start(self):
        broken = {'crash': '#!/bin/sh\nexit 9\n', 'missing': None, 'killed': '#!/bin/sh\nkill -9 $$\n'}
        for name, text in broken.items():
            with self.subTest(name):
                program = self.top / name
                if text:
                    put(program, text)
                    program.chmod(0o755)
                h = self.harness(reset_by_code=program)
                self.issue()
                h.code.write_text(CODE)
                r = h.run()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(DONE, r.stdout)
                self.assertIn('WARN init-woow: the reset_code step did not finish (try 2 of 2)', r.stdout)
                self.assertTrue((self.pi / 'auth.json').exists())

    def test_t15_killed_halfway_is_settled_before_pi_seed(self):
        # The first run is killed at the second rename; the second one of the same start closes the reset.
        program = self.top / 'killed-once'
        text = PROGRAM.read_text().replace('            os.rename(path, os.path.join(trash, place))', '''\
            if moved and not os.path.exists(MAINT + '/killed'):
                open(MAINT + '/killed', 'w').close()
                os.kill(os.getpid(), 9)
            os.rename(path, os.path.join(trash, place))''')
        self.assertIn('killed', text)
        put(program, text)
        program.chmod(0o755)
        h = self.harness(reset_by_code=program)
        self.issue()
        h.code.write_text(CODE)
        r = h.run()
        self.assertIn(DONE, r.stdout)
        self.assertIn('was cut off before it finished', r.stderr)
        self.assertIn(f'removed: {self.data}/claude. NOT removed: {self.pi}/auth.json (not reached)', r.stderr)
        self.assertEqual(self.receipts(), ['started', 'interrupted'])
        r = h.run()  # pi-seed has written by now
        self.assertIn(DONE, r.stdout)
        self.assertNotIn('synthetic-seeded', r.stderr + (self.maint / 'last-reset').read_text())
        self.assertTrue((self.pi / 'auth.json').exists())

    def test_the_step_is_between_the_first_check_and_pi_seed(self):
        text = (ROOT / 'rootfs/etc/s6-overlay/scripts/init-woow').read_text()
        places = [text.index(s) for s in ('\ncheck_reset_guard\n', '# --- 4. Workspace dir', '# --- 4b. reset_code', '# --- 5. pi-seed')]
        self.assertEqual(places, sorted(places))


if __name__ == '__main__':
    unittest.main(verbosity=2)
