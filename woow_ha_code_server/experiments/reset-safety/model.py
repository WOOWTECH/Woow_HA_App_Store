"""Pure synthetic design: a trusted external durable oracle is assumed, not implemented."""
from dataclasses import dataclass

class FakeOracle:
    """Pretend this state is authenticated, durable, non-rollback and exclusive."""
    def __init__(self, issued=False):
        self.phase = 'fresh' if issued else 'unknown'
    def reserve(self):
        if self.phase != 'fresh': return False
        self.phase = 'reserved'
        return True
    def commit(self, expected, target):
        if self.phase != expected: return False
        self.phase = target
        return True

class FakeStore:
    def __init__(self, fault=None):
        self.value = None
        self.fault = fault
    def save(self, state):
        for stage in ('create','file-fsync','rename','dir-fsync'):
            if stage == 'dir-fsync': self.value = state  # visible, not proven durable
            if self.fault == f'{state}:{stage}': raise OSError('synthetic')
        self.value = state

@dataclass
class FakeSupervisor:
    option: object = True
    mode: str = 'ok'
    calls: int = 0
    def read(self):
        if self.mode == 'read-fail': raise OSError('synthetic')
        return self.option
    def disable(self):
        self.calls += 1
        if self.mode == 'post-fail': raise OSError('synthetic')
        if self.mode != 'no-effect': self.option = False
        if self.mode == 'lost-reply': raise OSError('synthetic')

class Model:
    def __init__(self, oracle, store, supervisor, files):
        self.oracle, self.store, self.supervisor, self.files = oracle, store, supervisor, files
        self.effects = 0
    def run(self, crash=None):
        phase = self.oracle.phase
        if phase == 'fresh':
            if self.store.value is not None or not self.oracle.reserve(): return 'unknown'
            try: self.store.save('intent')
            except OSError: return 'unknown'
            if crash == 'before-effect': return 'unknown'
            for key in ('one','two'):
                if self.files.pop(key, None) is not None: self.effects += 1
                if crash == 'after-'+key: return 'unknown'
            try: self.store.save('done')
            except OSError: return 'unknown'
            if not self.oracle.commit('reserved','done'): return 'unknown'
            phase = 'done'
        if phase == 'done':
            if self.store.value != 'done': return 'unknown'
            try:
                state = self.supervisor.read()
                if type(state) is not bool: return 'unknown'
                if state: self.supervisor.disable()
                if self.supervisor.read() is not False: return 'unknown'
            except OSError: return 'unknown'
            # Reserve the receipt transition *before* any fallible write. A
            # restart in ack-pending cannot infer whether it completed.
            if not self.oracle.commit('done','ack-pending'): return 'unknown'
            try: self.store.save('ack')
            except OSError: return 'unknown'
            if not self.oracle.commit('ack-pending','ack'): return 'unknown'
            return 'ack'
        if phase == 'ack':
            # A single bool cannot prove there was no off/on/off transition.
            return 'unknown'
        return 'unknown'
