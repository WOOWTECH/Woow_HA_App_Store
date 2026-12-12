"""Only synthetic in-memory data, fake supervisor and a stated fake oracle."""
import unittest
from model import FakeOracle, FakeStore, FakeSupervisor, Model

class ModelTests(unittest.TestCase):
    def setup_model(self, fault=None, issued=True, mode='ok'):
        o=FakeOracle(issued); s=FakeStore(fault); sup=FakeSupervisor(mode=mode); files={'one':'fake','two':'fake','keep':'fake'}
        return o,s,sup,files,Model(o,s,sup,files)
    def test_no_trusted_request_never_starts(self):
        o,s,sup,files,m=self.setup_model(issued=False); self.assertEqual(m.run(),'unknown'); self.assertEqual(m.effects,0); self.assertEqual(sup.calls,0)
    def test_success_and_restart(self):
        o,s,sup,files,m=self.setup_model(); self.assertEqual(m.run(),'ack'); self.assertEqual(m.effects,2); self.assertEqual(files,{'keep':'fake'}); n=Model(o,s,sup,files); self.assertEqual(n.run(),'unknown'); self.assertEqual(n.effects,0)
    def test_intent_failure_stays_unknown_after_restart(self):
        for stage in ('create','file-fsync','rename','dir-fsync'):
            with self.subTest(stage=stage):
                o,s,sup,files,m=self.setup_model('intent:'+stage); self.assertEqual(m.run(),'unknown'); s.fault=None; n=Model(o,s,sup,files); self.assertEqual(n.run(),'unknown'); self.assertEqual(n.effects,0); self.assertEqual(len(files),3)
    def test_done_failure_cannot_upgrade_even_when_visible(self):
        for stage in ('create','file-fsync','rename','dir-fsync'):
            with self.subTest(stage=stage):
                o,s,sup,files,m=self.setup_model('done:'+stage); self.assertEqual(m.run(),'unknown'); self.assertEqual(m.effects,2); s.fault=None; n=Model(o,s,sup,files); self.assertEqual(n.run(),'unknown'); self.assertEqual(n.effects,0); self.assertEqual(sup.calls,0)
    def test_effect_interruptions_never_replay(self):
        for point in ('before-effect','after-one','after-two'):
            with self.subTest(point=point):
                o,s,sup,files,m=self.setup_model(); self.assertEqual(m.run(point),'unknown'); n=Model(o,s,sup,files); self.assertEqual(n.run(),'unknown'); self.assertEqual(n.effects,0)
    def test_ack_failure_never_claims_success(self):
        for stage in ('create','file-fsync','rename','dir-fsync'):
            with self.subTest(stage=stage):
                o,s,sup,files,m=self.setup_model('ack:'+stage); self.assertEqual(m.run(),'unknown'); s.fault=None; n=Model(o,s,sup,files); self.assertEqual(n.run(),'unknown'); self.assertEqual(n.effects,0)
    def test_crash_during_ack_write_remains_unknown(self):
        o,s,sup,files,m=self.setup_model(); original=s.save
        class Crash(BaseException): pass
        def crash(state):
            if state == 'ack': raise Crash()
            return original(state)
        s.save=crash
        with self.assertRaises(Crash): m.run()
        s.save=original
        self.assertEqual(Model(o,s,sup,files).run(),'unknown')

    def test_supervisor_reopens_after_ack(self):
        o,s,sup,files,m=self.setup_model(); self.assertEqual(m.run(),'ack'); sup.option=True; n=Model(o,s,sup,files); self.assertEqual(n.run(),'unknown'); self.assertEqual(n.effects,0); sup.option=False; self.assertEqual(Model(o,s,sup,files).run(),'unknown')
    def test_non_boolean_and_forged_done(self):
        o,s,sup,files,m=self.setup_model(); s.value='done'; self.assertEqual(m.run(),'unknown'); self.assertEqual(m.effects,0)
        o,s,sup,files,m=self.setup_model(); s.value=True; self.assertEqual(m.run(),'unknown'); self.assertEqual(m.effects,0)
        o,s,sup,files,m=self.setup_model(); sup.option=0; self.assertEqual(m.run(),'unknown'); self.assertEqual(sup.calls,0)
    def test_supervisor_failure_never_replays_effects(self):
        for mode in ('post-fail','lost-reply','read-fail','no-effect'):
            with self.subTest(mode=mode):
                o,s,sup,files,m=self.setup_model(mode=mode); self.assertEqual(m.run(),'unknown'); self.assertEqual(m.effects,2); n=Model(o,s,sup,files); n.run(); self.assertEqual(n.effects,0)

if __name__ == '__main__': unittest.main(verbosity=2)
