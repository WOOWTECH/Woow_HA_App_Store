"""Exercise the actual embedded probe with controlled os.stat faults; synthetic paths only."""
import contextlib
import errno
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

# HA_RESET_SOURCE_ROOT points the tests at another exported source tree.
ROOT=Path(os.environ.get('HA_RESET_SOURCE_ROOT', Path(__file__).resolve().parents[2]))
source=(ROOT/'rootfs/usr/local/bin/woow-reset-pi-state').read_text()
probe=source.split("<<'PY_CHECK'\n",1)[1].split('\nPY_CHECK\n',1)[0]

class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.parent=Path(self.tmp.name)/'data'; self.parent.mkdir(); self.receipt=self.parent/'receipt'
    def run_probe(self, fake_stat=None):
        real=os.stat
        with patch.object(sys,'argv',['probe',str(self.receipt)]), patch.object(os,'stat',side_effect=fake_stat or real), \
                contextlib.redirect_stdout(io.StringIO()):
            try: exec(compile(probe,'<actual-receipt-probe>','exec'),{})
            except SystemExit as e: return e.code
            return 0
    def test_enoent_is_accepted(self):
        self.assertEqual(self.run_probe(),0)
    def test_absolute_and_relative_errno_fail_closed(self):
        for err in (errno.EIO,errno.EACCES,errno.ESTALE,errno.ENOTDIR):
            for relative in (False,True):
                with self.subTest(err=err,relative=relative):
                    real=os.stat
                    def fake(path,*a,**kw):
                        is_target=(kw.get('dir_fd') is not None) if relative else path==str(self.receipt)
                        if is_target: raise OSError(err,'synthetic')
                        return real(path,*a,**kw)
                    self.assertNotEqual(self.run_probe(fake),0)
    def test_open_directory_errors_fail_closed(self):
        for err in (errno.EACCES,errno.EIO,errno.ENOENT):
            with self.subTest(err=err), patch.object(os,'open',side_effect=OSError(err,'synthetic')):
                self.assertNotEqual(self.run_probe(),0)
    def test_receipt_created_between_checks_is_rejected(self):
        real=os.stat; calls=0
        def fake(path,*a,**kw):
            nonlocal calls
            if path==str(self.receipt):
                calls+=1
                if calls==2: self.receipt.write_text('synthetic')
            return real(path,*a,**kw)
        self.assertNotEqual(self.run_probe(fake),0); self.assertTrue(self.receipt.exists())
    def test_parent_identity_change_is_rejected(self):
        real=os.stat; calls=0
        def fake(path,*a,**kw):
            nonlocal calls
            v=real(path,*a,**kw)
            if path==str(self.parent):
                calls+=1
                if calls==2:
                    values=list(v); values[1]+=1; return os.stat_result(values)
            return v
        self.assertNotEqual(self.run_probe(fake),0)
    def test_parent_symlink_is_rejected(self):
        real_parent=self.parent.with_name('real-data'); self.parent.rename(real_parent); self.parent.symlink_to(real_parent,target_is_directory=True)
        self.assertNotEqual(self.run_probe(),0)

if __name__=='__main__': unittest.main(verbosity=2)
