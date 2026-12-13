"""acknowledge_reset_receipt (0.1.23): synthetic files and fake executables only.

The helper runs on temporary receipt paths (WOOW_RESET_RECEIPT); a fake curl
on PATH records any Supervisor call. The embedded Python probe also runs with
controlled os.link / os.unlink faults (EIO), and init-woow's actual text from
step 3 to its end runs through init_fragment.Harness. Never use a real
service, Supervisor or /data.

What is pinned: the only write is keeping a receipt in 0.1.21's format under
<receipt>.acknowledged-<id> (same inode, same content), and only when the
option is false and the acknowledgement equals the id exactly; every other
receipt form, a mismatch, an existing target and every lookup or I/O error
stop the start and leave the files as they are; the log shows an id only when
it passed the format check, never the receipt's raw bytes; only init-woow's
first check uses the acknowledgement.
"""
import contextlib
import errno
import hashlib
import io
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from init_fragment import DONE, STEPS, UNAVAILABLE, UNKNOWN, Harness, restore_permissions

ROOT = Path(os.environ.get('HA_RESET_SOURCE_ROOT', Path(__file__).resolve().parents[2]))
HELPER = ROOT / 'rootfs/usr/local/bin/woow-reset-pi-state'
PROBE = HELPER.read_text().split("<<'PY_CHECK'\n", 1)[1].split('\nPY_CHECK\n', 1)[0]
ID = '2026-12-12T01:02:03Z'
OTHER_ID = '2026-12-12T01:02:04Z'
POINTER = 'See the add-on Documentation, section "Recovering from a stopped start".'
ACK_INFO = (f'INFO init-woow: reset receipt {ID} acknowledged and kept under a new name ending in .acknowledged-{ID}; '
            'the start continues. Clear acknowledge_reset_receipt in the add-on configuration.')
ACK_UNUSED = ('WARN init-woow: acknowledge_reset_receipt is set, but there is no reset receipt to acknowledge; the start '
              'continues. Clear acknowledge_reset_receipt in the add-on configuration.')


def messages(receipt, receipt_id=ID):
    """The helper's stop lines for `receipt` (a path) and `receipt_id`."""
    return {
        'present': (f'reset_pi_state: receipt {receipt} is present (receipt id {receipt_id}); start stopped for review. The '
                    f'receipt is left as it is. To acknowledge it, turn reset_pi_state off and set acknowledge_reset_receipt '
                    f'to {receipt_id}. {POINTER}'),
        'mismatch': (f'reset_pi_state: receipt {receipt} is present (receipt id {receipt_id}), but acknowledge_reset_receipt '
                     f'does not match it; start stopped for review. The receipt is left as it is. To acknowledge it, set '
                     f'acknowledge_reset_receipt to exactly {receipt_id}. {POINTER}'),
        'bad-format': (f'reset_pi_state: receipt {receipt} is present, but its content is not a receipt id (the format does '
                       f'not match); start stopped for review. The receipt is left as it is; acknowledge_reset_receipt cannot '
                       f'release it. {POINTER}'),
        'not-regular': (f'reset_pi_state: receipt {receipt} is present, but it is not a regular file; start stopped for '
                        f'review. It is left as it is; acknowledge_reset_receipt cannot release it. {POINTER}'),
        'exists': (f'reset_pi_state: receipt {receipt} (receipt id {receipt_id}) was not acknowledged, because '
                   f'{receipt}.acknowledged-{receipt_id} already exists; start stopped for review. Both are left as they '
                   f'are. {POINTER}'),
        'ack-failed': (f'reset_pi_state: acknowledging receipt {receipt} (receipt id {receipt_id}) failed (state unknown); '
                       f'start stopped for review. No data was deleted; the receipt is under {receipt} or '
                       f'{receipt}.acknowledged-{receipt_id}, or both. {POINTER}'),
        'unknown': (f'reset_pi_state: receipt {receipt} is present, or looking it up failed (state unknown); start stopped '
                    f'for review. The receipt is left as it is. {POINTER}'),
        'option': ('reset_pi_state: the option is on, but the automatic reset is disabled; start stopped. Turn off the '
                   'reset_pi_state option in the add-on configuration, then start the add-on again. ' + POINTER),
    }


def snapshot(top):
    """Every entry under `top` (symlinks not followed): type, mode, inode, link count, size, mtime, and content."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
        for name in [''] + dirnames + filenames:
            p = Path(dirpath) / name if name else Path(dirpath)
            st = os.lstat(p)
            entry = (stat.S_IFMT(st.st_mode), stat.S_IMODE(st.st_mode), st.st_ino, st.st_nlink, st.st_size, st.st_mtime_ns)
            if stat.S_ISLNK(st.st_mode):
                entry += (os.readlink(p),)
            elif stat.S_ISREG(st.st_mode):
                try:
                    entry += (hashlib.sha256(p.read_bytes()).hexdigest(),)
                except PermissionError:
                    entry += ('unreadable',)
            out[p.relative_to(top).as_posix()] = entry
    return out


class Tree(unittest.TestCase):
    """A synthetic /data with pi-agent and claude state, a receipt path and a fake curl."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.data = self.base / 'data'; self.bin = self.base / 'bin'; self.calls = self.base / 'calls'
        for d in (self.data / 'pi-agent/sessions', self.data / 'claude', self.bin):
            d.mkdir(parents=True)
        (self.data / 'pi-agent/auth.json').write_text('synthetic')
        (self.data / 'pi-agent/sessions/one.jsonl').write_text('synthetic')
        (self.data / 'claude/.credentials.json').write_text('synthetic')
        self.receipt = self.data / '.woow-reset-pi-state'
        self.kept = self.data / f'.woow-reset-pi-state.acknowledged-{ID}'
        curl = self.bin / 'curl'
        curl.write_text('#!/bin/sh\necho called >> "$FAKE_CALLS"\nexit 1\n'); curl.chmod(0o755)
        self.env = {'PATH': f'{self.bin}:/usr/bin:/bin', 'LANG': 'C.UTF-8', 'FAKE_CALLS': str(self.calls),
                    'WOOW_RESET_RECEIPT': str(self.receipt), 'SUPERVISOR_TOKEN': 'SYNTHETIC_ONLY'}
        self.msg = messages(self.receipt)

    def helper(self, *args):
        r = subprocess.run(['sh', str(HELPER), *args], env=self.env, capture_output=True, timeout=10)
        self.assertFalse(self.calls.exists(), 'the helper must not call Supervisor')
        return r.returncode, r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')

    def assert_stopped(self, args, message, receipt_id=None):
        """The helper stops with exactly `message` and leaves the tree exactly as it was."""
        before = snapshot(self.data)
        rc, out, err = self.helper(*args)
        self.assertEqual((rc, out, err), (1, '', messages(self.receipt, receipt_id or ID)[message] + '\n'))
        self.assertEqual(snapshot(self.data), before, 'a stop must not create, change or remove anything')
        return err


class Helper(Tree):
    def test_match_keeps_the_receipt_under_the_new_name(self):
        self.receipt.write_bytes(f'{ID}\n'.encode())
        os.chmod(self.receipt, 0o644)
        before = snapshot(self.data)
        rc, out, err = self.helper('false', ID)
        self.assertEqual((rc, out, err), (0, 'acknowledged\n', ''))
        after = snapshot(self.data)
        self.assertFalse(os.path.lexists(self.receipt))
        moved = dict(before)
        moved[self.kept.name] = moved.pop(self.receipt.name)
        # The parent directory itself changes (an entry renamed); everything else is the same, the receipt included:
        # the same inode, one link, the same mode, size, mtime and content under its new name.
        self.assertEqual({k: v for k, v in after.items() if k != '.'}, {k: v for k, v in moved.items() if k != '.'})
        self.assertEqual(self.kept.read_bytes(), f'{ID}\n'.encode())

    def test_trailing_newline_variants(self):
        for content in (ID, ID + '\n'):
            with self.subTest(content=content):
                self.receipt.write_text(content)
                self.assertEqual(self.helper('false', ID)[:2], (0, 'acknowledged\n'))
                self.assertEqual(self.kept.read_text(), content)
                self.kept.unlink()
        for content in (ID + '\n\n', ID + '\r\n', '\n' + ID, ' ' + ID + '\n', ID + ' \n', ID + '\n' + ID + '\n', ID[:-1] + '\n'):
            with self.subTest(content=content):
                self.receipt.write_text(content)
                self.assert_stopped(('false', ID), 'bad-format')
                self.assert_stopped(('false',), 'bad-format')

    def test_without_acknowledgement_the_id_is_shown(self):
        self.receipt.write_text(ID + '\n')
        self.assert_stopped(('false',), 'present')
        self.assert_stopped(('false', ''), 'present')

    def test_mismatch_stops_and_shows_the_right_id(self):
        self.receipt.write_text(ID + '\n')
        for ack in (OTHER_ID, ID + ' ', ' ' + ID, ID.lower(), ID + '\n', ID[:-1], 'x' * 200):
            with self.subTest(ack=ack):
                err = self.assert_stopped(('false', ack), 'mismatch')
                if ID not in ack and ack not in ID:  # the acknowledgement itself is never printed
                    self.assertNotIn(ack, err)

    def test_option_on_stops_even_with_the_right_id(self):
        self.receipt.write_text(ID + '\n')
        self.assert_stopped(('true', ID), 'option')
        self.receipt.unlink()
        self.assert_stopped(('true', ID), 'option')

    def test_symlink_is_never_followed(self):
        target = self.data / 'target'
        target.write_text(ID + '\n')
        for link in ('target', str(target), 'missing'):
            with self.subTest(link=link):
                self.receipt.symlink_to(link)
                self.assert_stopped(('false', ID), 'not-regular')
                self.receipt.unlink()

    def test_directory_and_other_types(self):
        self.receipt.mkdir()
        (self.receipt / ID).write_text(ID + '\n')
        self.assert_stopped(('false', ID), 'not-regular')
        (self.receipt / ID).unlink(); self.receipt.rmdir()
        os.mkfifo(self.receipt)
        self.assert_stopped(('false', ID), 'not-regular')

    def test_oversize_and_empty(self):
        for content in (b'', ID.encode() + b'\n' + b'x' * 43, ID.encode() + b' ' * 44, b'0' * (1 << 20)):
            with self.subTest(size=len(content)):
                self.receipt.write_bytes(content)
                self.assert_stopped(('false', ID), 'bad-format')

    def test_control_characters_are_never_printed(self):
        for content in (ID + '\x1b[31m', '\x1b]0;title\x07' + ID, ID + '\x00', ID + '\t', ID + ' ', '２０２６-12-12T01:02:03Z'):
            with self.subTest(content=content):
                self.receipt.write_bytes(content.encode('utf-8'))
                err = self.assert_stopped(('false', ID), 'bad-format')
                self.assertFalse(any(ch in err for ch in '\x1b\x07\x00\t ２'), repr(err))

    def test_existing_target_stops(self):
        self.receipt.write_text(ID + '\n')
        for kind in ('file', 'symlink', 'directory'):
            with self.subTest(kind=kind):
                if kind == 'file': self.kept.write_text('another file\n')
                elif kind == 'symlink': self.kept.symlink_to('missing')
                else: self.kept.mkdir()
                self.assert_stopped(('false', ID), 'exists')
                self.kept.rmdir() if kind == 'directory' else self.kept.unlink()

    def test_leftover_acknowledgement_without_a_receipt(self):
        before = snapshot(self.data)
        self.assertEqual(self.helper('false', ID), (0, 'ack-unused\n', ''))
        self.assertEqual(self.helper('false', 'anything'), (0, 'ack-unused\n', ''))
        self.assertEqual(self.helper('false', ''), (0, 'idle\n', ''))
        self.assertEqual(snapshot(self.data), before)

    def test_lookup_errors_cannot_be_acknowledged(self):
        self.env['WOOW_RESET_RECEIPT'] = str(self.data / 'missing-parent' / 'receipt')
        rc, out, err = self.helper('false', ID)
        self.assertEqual((rc, out), (1, ''))
        self.assertEqual(err, messages(self.data / 'missing-parent' / 'receipt')['unknown'] + '\n')
        not_a_dir = self.data / 'not-a-dir'
        not_a_dir.write_text(ID + '\n')
        self.env['WOOW_RESET_RECEIPT'] = str(not_a_dir / 'receipt')
        self.assertEqual(self.helper('false', ID)[2], messages(not_a_dir / 'receipt')['unknown'] + '\n')
        self.assertEqual(not_a_dir.read_text(), ID + '\n')

    @unittest.skipIf(os.geteuid() == 0, 'root bypasses file permissions')
    def test_unreadable_receipt_is_unknown(self):
        self.receipt.write_text(ID + '\n')
        self.receipt.chmod(0)
        try:
            self.assert_stopped(('false', ID), 'unknown')
        finally:
            self.receipt.chmod(0o600)


class ProbeFaults(Tree):
    """The embedded probe with os.link or os.unlink failing (EIO), and its output word."""

    def probe(self, ack, **faults):
        out = io.StringIO()
        patches = [patch.object(sys, 'argv', ['probe', str(self.receipt), ack])]
        patches += [patch.object(os, name, side_effect=OSError(err, 'synthetic')) for name, err in faults.items()]
        with contextlib.ExitStack() as stack, contextlib.redirect_stdout(out):
            for p in patches:
                stack.enter_context(p)
            try:
                exec(compile(PROBE, '<actual-receipt-probe>', 'exec'), {})
                code = 0
            except SystemExit as e:
                code = e.code or 0
        return code, out.getvalue()

    def test_eio_during_link_changes_nothing(self):
        self.receipt.write_text(ID + '\n')
        before = snapshot(self.data)
        self.assertEqual(self.probe(ID, link=errno.EIO), (1, f'ack-failed {ID}\n'))
        self.assertEqual(snapshot(self.data), before)

    def test_eexist_during_link_is_reported_as_existing(self):
        self.receipt.write_text(ID + '\n')
        self.assertEqual(self.probe(ID, link=errno.EEXIST), (1, f'exists {ID}\n'))

    def test_eio_during_unlink_keeps_both_names(self):
        self.receipt.write_text(ID + '\n')
        ino = self.receipt.stat().st_ino
        self.assertEqual(self.probe(ID, unlink=errno.EIO), (1, f'ack-failed {ID}\n'))
        self.assertEqual((self.receipt.stat().st_ino, self.kept.stat().st_ino), (ino, ino))
        self.assertEqual(self.receipt.stat().st_nlink, 2)
        self.assertEqual(self.receipt.read_text(), ID + '\n')

    def test_receipt_reappearing_after_unlink_is_unknown(self):
        # The final "absent twice" check after the unlink: a receipt that is back at its name stops the start.
        self.receipt.write_text(ID + '\n')
        real = os.unlink

        def unlink(path, *a, **kw):
            real(path, *a, **kw)
            self.receipt.write_text('synthetic writer\n')
        with patch.object(os, 'unlink', side_effect=unlink):
            self.assertEqual(self.probe(ID), (1, f'ack-failed {ID}\n'))
        self.assertEqual(self.kept.read_text(), ID + '\n')

    def test_new_name_that_is_another_file_is_never_used(self):
        # Something else is at the new name right after link() (a writer outside the add-on): stop, unlink nothing.
        self.receipt.write_text(ID + '\n')
        real = os.link

        def link(src, dst, **kw):
            real(src, dst, **kw)
            os.unlink(self.kept)
            self.kept.write_text(ID + '\n')
        with patch.object(os, 'link', side_effect=link):
            self.assertEqual(self.probe(ID), (1, f'ack-failed {ID}\n'))
        self.assertEqual(self.receipt.read_text(), ID + '\n')

    def test_old_name_that_is_another_file_is_never_unlinked(self):
        # Something else is put at the receipt's old name right after link() (a writer outside the add-on): stop,
        # unlink nothing; that other file stays, and the receipt is kept under its new name.
        self.receipt.write_text(ID + '\n')
        ino = self.receipt.stat().st_ino
        real = os.link

        def link(src, dst, **kw):
            real(src, dst, **kw)
            os.unlink(self.receipt)
            self.receipt.write_text('another file\n')
        with patch.object(os, 'link', side_effect=link):
            self.assertEqual(self.probe(ID), (1, f'ack-failed {ID}\n'))
        self.assertEqual(self.receipt.read_text(), 'another file\n')
        self.assertNotEqual(self.receipt.stat().st_ino, ino)
        self.assertEqual((self.kept.stat().st_ino, self.kept.read_text()), (ino, ID + '\n'))

    def test_directory_replaced_after_link_unlinks_nothing(self):
        # The receipt's directory is moved away and another one made at its path right after link(): stop, unlink
        # nothing; the opened (moved) directory still holds the receipt under both names.
        self.receipt.write_text(ID + '\n')
        ino = self.receipt.stat().st_ino
        moved = self.base / 'moved-data'
        real = os.link

        def link(src, dst, **kw):
            real(src, dst, **kw)
            os.rename(self.data, moved)
            self.data.mkdir()
        with patch.object(os, 'link', side_effect=link):
            self.assertEqual(self.probe(ID), (1, f'ack-failed {ID}\n'))
        old, new = moved / self.receipt.name, moved / self.kept.name
        self.assertEqual((old.stat().st_ino, old.read_text()), (ino, ID + '\n'))
        self.assertEqual((new.stat().st_ino, old.stat().st_nlink), (ino, 2))
        self.assertEqual(list(self.data.iterdir()), [])

    def reads(self, content, reported_size=None):
        """The probe's result and the byte counts os.read returned while it checked a receipt holding `content`.

        `reported_size` makes fstat of the opened receipt report that size: a receipt that grows after fstat."""
        self.receipt.write_bytes(content)
        ino = self.receipt.stat().st_ino
        real_read, real_fstat = os.read, os.fstat
        got = []

        def read(fd, n):
            self.assertLessEqual(n, 65)
            data = real_read(fd, n)
            got.append(len(data))
            return data

        def fstat(fd):
            st = real_fstat(fd)
            if reported_size is not None and stat.S_ISREG(st.st_mode) and st.st_ino == ino:
                st = os.stat_result(tuple(st)[:6] + (reported_size,) + tuple(st)[7:])
            return st
        with patch.object(os, 'read', side_effect=read), patch.object(os, 'fstat', side_effect=fstat):
            result = self.probe(ID)
        return result, got

    def test_reads_at_most_65_bytes_of_any_receipt(self):
        # The 64-byte limit, seen through what is read: the format check alone rejects anything longer than 21 bytes.
        big = b'0' * (1 << 20)
        for content, reported in ((big, None), (big, 10), (b'0' * 65, None), (b'0' * 65, 10)):
            with self.subTest(size=len(content), reported=reported):
                result, got = self.reads(content, reported)
                self.assertEqual(result, (1, 'bad-format\n'))
                self.assertLessEqual(sum(got), 65)
        # A receipt of exactly 64 bytes is within the limit: it is read in full, then fails the format check.
        result, got = self.reads(b'0' * 64)
        self.assertEqual((result, sum(got)), ((1, 'bad-format\n'), 64))
        result, got = self.reads(f'{ID}\n'.encode())
        self.assertEqual((result, sum(got)), ((0, f'acknowledged {ID}\n'), 21))

    def test_probe_words(self):
        self.assertEqual(self.probe(''), (0, 'idle\n'))
        self.assertEqual(self.probe(ID), (0, 'ack-unused\n'))
        self.receipt.write_text(ID + '\n')
        self.assertEqual(self.probe(''), (1, f'present {ID}\n'))
        self.assertEqual(self.probe(OTHER_ID), (1, f'mismatch {ID}\n'))
        self.assertEqual(self.probe(ID), (0, f'acknowledged {ID}\n'))


class ShellChecksOfTheProbe(Tree):
    """The helper's shell checks the probe's output again: a fake python3, first on PATH, prints what a broken probe could."""

    def setUp(self):
        super().setUp()
        fake = self.bin / 'python3'
        fake.write_text('#!/bin/sh\nprintf \'%s\\n\' "$*" > "$FAKE_ARGS"\ncat > /dev/null\n'
                        'printf \'%s\\n\' "$FAKE_OUT"\nexit "$FAKE_RC"\n')
        fake.chmod(0o755)
        self.env['FAKE_ARGS'] = str(self.base / 'args')
        self.receipt.write_text(ID + '\n')

    def fake(self, rc, out, ack=ID):
        self.env.update(FAKE_RC=str(rc), FAKE_OUT=out)
        before = snapshot(self.data)
        result = self.helper('false', ack)
        self.assertEqual((self.base / 'args').read_text(), f'-I -S - {self.receipt} {ack}\n', 'the fake probe must run')
        self.assertEqual(snapshot(self.data), before)
        self.assertFalse(any(ch in result[2] for ch in '\x1b\x07'), repr(result))
        return result

    def test_what_the_probe_may_say(self):
        self.assertEqual(self.fake(0, f'acknowledged {ID}'), (0, 'acknowledged\n', ''))
        self.assertEqual(self.fake(0, 'ack-unused'), (0, 'ack-unused\n', ''))
        self.assertEqual(self.fake(0, 'idle', ack=''), (0, 'idle\n', ''))
        self.assertEqual(self.fake(1, f'present {ID}'), (1, '', self.msg['present'] + '\n'))
        self.assertEqual(self.fake(1, 'bad-format'), (1, '', self.msg['bad-format'] + '\n'))

    def test_an_id_that_is_not_in_the_format_is_never_printed(self):
        for out in ('present \x1b[31m', f'present {ID}\x1b[31m', f'mismatch \x1b]0;title\x07{ID}', f'present {ID} {ID}',
                    f'present {ID}\nsecond line', f'mismatch {ID[:-1]}', f'exists {ID}x', f'ack-failed x{ID}',
                    f'bad-format {ID}', f'not-regular {ID}'):
            with self.subTest(out=out):
                self.assertEqual(self.fake(1, out), (1, '', self.msg['unknown'] + '\n'))

    def test_only_the_expected_exit_status_and_word_pass(self):
        for rc, out, ack in ((0, f'present {ID}', ID), (0, f'idle {ID}', ''), (0, 'acknowledged', ID), (0, '', ID),
                             (1, 'idle', ''), (1, 'ack-unused', ID), (1, f'acknowledged {ID}', ID), (2, f'present {ID}', ID),
                             (1, '', ID), (1, 'exists', ID), (1, 'ack-failed', ID), (0, f'Acknowledged {ID}', ID)):
            with self.subTest(rc=rc, out=out, ack=ack):
                self.assertEqual(self.fake(rc, out, ack=ack), (1, '', self.msg['unknown'] + '\n'))

    def test_acknowledged_must_name_the_acknowledgement(self):
        # A probe that reports another id than the acknowledgement it was given stops the start.
        for out, ack, shown in ((f'acknowledged {OTHER_ID}', ID, OTHER_ID), (f'acknowledged {ID}', '', ID)):
            with self.subTest(out=out, ack=ack):
                self.assertEqual(self.fake(0, out, ack=ack), (1, '', messages(self.receipt, shown)['ack-failed'] + '\n'))


class InitWoow(unittest.TestCase):
    """init-woow's actual text from step 3 to its end (init_fragment.Harness)."""

    def harness(self, ack=None, receipt=None):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        h = Harness(ROOT, tmp.name)
        self.addCleanup(restore_permissions, h.receipt_parent)
        if ack is not None:
            h.ack.write_text(ack)
        if receipt is not None:
            h.receipt.write_text(receipt)
        return h

    def lines(self, r, prefix):
        return [line for line in r.stdout.splitlines() if line.startswith(prefix)]

    def test_release_at_the_first_check_then_a_normal_start(self):
        h = self.harness(ack=ID, receipt=ID + '\n')
        ino = h.receipt.stat().st_ino
        r = h.run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(DONE, r.stdout)
        self.assertEqual(self.lines(r, 'INFO init-woow: reset receipt'), [ACK_INFO])
        self.assertEqual(self.lines(r, 'WARN'), [])
        kept = h.receipt_parent / f'.woow-reset-pi-state.acknowledged-{ID}'
        self.assertFalse(os.path.lexists(h.receipt))
        self.assertEqual((kept.stat().st_ino, kept.read_text()), (ino, ID + '\n'))
        for step in STEPS:
            self.assertEqual(h.count(step), 1)
        self.assertNotIn('SYNTHETIC_ONLY', r.stdout + r.stderr)
        # The next start, with the option still set: one warning, and it starts.
        again = h.run()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(self.lines(again, 'WARN'), [ACK_UNUSED])
        self.assertEqual(self.lines(again, 'INFO init-woow: reset receipt'), [])
        self.assertEqual(kept.read_text(), ID + '\n')

    def test_leftover_acknowledgement_warns_once(self):
        h = self.harness(ack=ID)
        r = h.run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(DONE, r.stdout)
        self.assertEqual(self.lines(r, 'WARN'), [ACK_UNUSED])

    def test_no_value_is_no_acknowledgement(self):
        for ack in (None, ''):
            with self.subTest(ack=ack):
                h = self.harness(ack=ack)
                r = h.run()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.lines(r, 'WARN'), [])
                h = self.harness(ack=ack, receipt=ID + '\n')
                r = h.run()
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(UNKNOWN, r.stdout)
                self.assertEqual(h.receipt.read_text(), ID + '\n')

    def test_mismatch_and_option_on_stop_before_the_workspace(self):
        for ack, option in ((OTHER_ID, False), (ID, True), ('not an id', False)):
            with self.subTest(ack=ack, option=option):
                h = self.harness(ack=ack, receipt=ID + '\n')
                if option:
                    (h.base / 'option-true').touch()
                r = h.run()
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(UNKNOWN, r.stdout)
                self.assertNotIn('workspace directory', r.stdout)
                self.assertEqual(h.count('pi-seed'), 0)
                self.assertEqual(h.receipt.read_text(), ID + '\n')
                self.assertEqual([p.name for p in h.receipt_parent.iterdir()], [h.receipt.name])

    def test_unavailable_acknowledgement_stops(self):
        h = self.harness(ack=ID, receipt=ID + '\n')
        (h.base / 'acknowledgement-unavailable').touch()
        r = h.run()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(UNAVAILABLE, r.stdout)
        self.assertEqual(h.count('pi-seed'), 0)
        self.assertEqual(h.receipt.read_text(), ID + '\n')

    def test_later_checks_only_detect(self):
        # A receipt with the acknowledged id that appears mid-start is not released by the later checks.
        for step in ('pi-seed', 'seed-extensions'):
            with self.subTest(step=step):
                h = self.harness(ack=ID)
                r = h.run(hook_at=step, action='receipt-id')
                self.assertNotEqual(r.returncode, 0)
                self.assertNotIn(DONE, r.stdout)
                self.assertIn(UNKNOWN, r.stdout)
                self.assertEqual(self.lines(r, 'WARN'), [ACK_UNUSED])  # from the first check, which saw no receipt
                self.assertEqual(self.lines(r, 'INFO init-woow: reset receipt'), [])
                self.assertEqual(h.receipt.read_text(), ID + '\n')
                self.assertEqual([p.name for p in h.receipt_parent.iterdir()], [h.receipt.name])

    def test_only_the_first_check_reads_the_option(self):
        s = (ROOT / 'rootfs/etc/s6-overlay/scripts/init-woow').read_text()
        self.assertEqual(s.count("bashio::config 'acknowledge_reset_receipt'"), 1)
        self.assertIn('if [ "${RESET_CHECKS}" = 1 ]; then', s)


class Source(unittest.TestCase):
    def test_the_only_write_is_link_then_unlink(self):
        code = '\n'.join(l for l in HELPER.read_text().splitlines() if not l.lstrip().startswith('#'))
        for forbidden in ('os.rename', 'os.replace', 'shutil', 'os.remove', 'os.rmdir', 'rm ', 'mv ', 'O_WRONLY', 'O_RDWR',
                          'O_CREAT', 'O_TRUNC', 'open(path', 'chmod', 'utime'):
            self.assertNotIn(forbidden, code)
        self.assertEqual(code.count('os.link('), 1)
        self.assertEqual(code.count('os.unlink('), 1)
        self.assertIn('os.link(name, kept, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)', code)
        self.assertIn('os.unlink(name, dir_fd=fd)', code)
        self.assertLess(code.index('os.link('), code.index('os.unlink('))


if __name__ == '__main__': unittest.main(verbosity=2)
