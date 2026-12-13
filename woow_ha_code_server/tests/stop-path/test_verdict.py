"""Tests of the stop-path verdicts on synthetic logs, of the pre-seeded data manifests on real files, of the driver's
summary and per-call timeouts, and of the scenario setup against the pinned Store tooling.

  python3 -m unittest discover -s tests/stop-path -p 'test_*.py'
  STOP_PATH_TOOLING=<Store checkout>/.addon-sync  also runs the setup tests (no docker command runs)
"""
from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))

import verdict as V  # noqa: E402
import stop_path as SP  # noqa: E402  (stdlib and verdict only; the Store's modules are imported by cmd_run)

TS = '2026-12-11T13:50:{:02d}.123456789Z '
GREEN, RED, RESET = '\x1b[32m', '\x1b[31m', '\x1b[0m'


def log(*lines):
    """A docker logs --timestamps text: bashio lines are given as ('INFO', text) and get bashio's prefix and colours."""
    out = []
    for i, line in enumerate(lines):
        if isinstance(line, tuple):
            level, text = line
            colour = RED if level == 'ERROR' else GREEN
            line = f'{colour}[13:50:{i % 60:02d}] {level}: {text}{RESET}'
        out.append(TS.format(i % 60) + line)
    return '\n'.join(out) + '\n'


BASE = ['s6-rc: info: service s6rc-oneshot-runner: starting',
        's6-rc: info: service s6rc-oneshot-runner successfully started',
        's6-rc: info: service init-mysql: starting', 's6-rc: info: service init-mysql successfully started',
        's6-rc: info: service init-mosquitto: starting', 's6-rc: info: service init-mosquitto successfully started',
        's6-rc: info: service nginx-direct: starting', 's6-rc: info: service nginx-direct successfully started',
        's6-rc: info: service init-woow: starting']
STEP4 = 'init-woow: workspace directory /share/projects ready'  # init-woow step 4, after the first reset check
STEP4_REASON = ('init-woow logged its step-4 line ("init-woow: workspace directory ... ready"): the start passed the '
                'first reset check and did not stop there')
CONTROL_LOG = log(*BASE, ('INFO', STEP4), ('INFO', V.DONE_LINE),
                  's6-rc: info: service init-woow successfully started',
                  *[x for s in ('init-user', 'init-code-server', 'woow-connectors') for x in
                    (f's6-rc: info: service {s}: starting', f's6-rc: info: service {s} successfully started')],
                  's6-rc: info: service code-server: starting', ('INFO', V.CODE_SERVER_STARTING),
                  's6-rc: info: service code-server successfully started',
                  '[2026-12-11T13:50:40.000Z] info  HTTP server listening on http://0.0.0.0:1337/')
ALL_FOOTPRINTS = {p: True for p in V.FOOTPRINTS}
NO_FOOTPRINTS = {p: False for p in V.FOOTPRINTS}
RECEIPT = {'type': 'file', 'size': 66, 'mode': '0o644', 'ino': 42, 'mtime_ns': 1, 'sha256': 'ab' * 32}


def stop_log(trigger, *after):
    return log(*BASE, trigger, ('ERROR', V.STOP_LINE),
               "s6-rc: warning: unable to start service init-woow: command exited 1",
               '/run/s6/basedir/scripts/rc.init: warning: s6-rc failed to properly bring all the services up! Check '
               'your logs (in /run/uncaught-logs/current if you have in-container logging) for more information.',
               V.RC_INIT_FATAL, *after)


def control_obs(**over):
    obs = {'log': CONTROL_LOG, 'started': True, 'detail': 'ok', 'time_to_healthy_s': 42.0,
           'footprints': dict(ALL_FOOTPRINTS), 'container': {'exited': False}}
    obs.update(over)
    return obs


CONTROL = V.control_verdict(control_obs())
S1 = {'id': 'S1', 'trigger': V.RECEIPT_MESSAGE.format(receipt=V.DEFAULT_RECEIPT)}
S2 = {'id': 'S2', 'trigger': V.OPTION_MESSAGE}
S3 = {'id': 'S3', 'override': '/data/not-a-dir/receipt', 'trigger': V.RECEIPT_MESSAGE.format(receipt='/data/not-a-dir/receipt')}
S1B = {'id': 'S1b', 'trigger': V.RECEIPT_MESSAGE.format(receipt=V.DEFAULT_RECEIPT), 'preseed': True}
S2B = {'id': 'S2b', 'trigger': V.OPTION_MESSAGE, 'preseed': True}


def mentry(kind, ino, **over):
    e = {'type': kind, 'ino': ino, 'mode': '0o700' if kind == 'dir' else '0o600', 'uid': 1001, 'gid': 1001,
         'size': 4096 if kind == 'dir' else 60, 'mtime_ns': 1_700_000_000_000_000_000,
         'nlink': 2 if kind == 'dir' else 1, 'ctime_ns': 1_700_000_000_000_000_000}
    if kind == 'file':
        e['sha256'] = f'{ino:064x}'
    e.update(over)
    return e


SEEDED = {'entries': {'data/pi-agent': mentry('dir', 10), 'data/pi-agent/auth.json': mentry('file', 11),
                      'data/pi-agent/sessions': mentry('dir', 12), 'data/pi-agent/sessions/s.jsonl': mentry('file', 13),
                      'data/claude': mentry('dir', 20), 'data/claude/settings.json': mentry('file', 21)},
          'errors': [], 'truncated': False, 'trees': list(V.PRESEED_ROOTS)}
# One run of a stop scenario's container, and the manifests' own times around it (docker's and the mock's clock).
BEFORE_AT = ('2026-12-11T13:49:59.100000000Z', '2026-12-11T13:49:59.2Z')
STARTED_AT, FINISHED_AT = '2026-12-11T13:50:00.123456789Z', '2026-12-11T13:50:12.123456789Z'
AFTER_AT = ('2026-12-11T13:50:13.5Z', '2026-12-11T13:50:13.700000001Z')
ZERO_TIME = '0001-01-01T00:00:00Z'  # docker's FinishedAt of a container that still runs


def stamped(manifest, times):
    """`manifest` with taken_at and taken_until (`times`); anything that is not a dict as it is."""
    return {**manifest, 'taken_at': times[0], 'taken_until': times[1]} if isinstance(manifest, dict) else manifest


def seeded(before=None, after=None, running=False):
    """An observation's 'preseed' (manifests as stop_path.py records them, taken before the start and after the
    stop); unchanged unless given."""
    return {'roots': list(V.PRESEED_ROOTS), 'before': stamped(copy.deepcopy(SEEDED) if before is None else before, BEFORE_AT),
            'after': stamped(copy.deepcopy(SEEDED) if after is None else after, AFTER_AT), 'after_while_running': running}


def edited(changes, **top):
    """SEEDED with `changes` ({path: entry, or None to remove it}) applied, and top-level keys (errors, truncated)."""
    m = copy.deepcopy(SEEDED)
    for path, e in changes.items():
        if e is None:
            m['entries'].pop(path, None)
        else:
            m['entries'][path] = e
    m.update(top)
    return m


def stop_obs(spec, logtext=None, **over):
    obs = {'log': logtext if logtext is not None else stop_log(spec['trigger']),
           'watchdog': {'answered': False, 'first_answer_s': None},
           'container': {'exited': True, 'exit_code': 1, 'exited_after_s': 12.0, 'running_at_end': False, 'window_s': 186,
                         'started_at': STARTED_AT, 'finished_at': FINISHED_AT},
           'services_polled_up': [], 'footprints': dict(NO_FOOTPRINTS),
           'receipt': ({'before': dict(RECEIPT), 'after': dict(RECEIPT)} if spec['id'] in ('S1', 'S1b')
                       else {'before': None, 'after': None})}
    if spec.get('preseed'):
        # The pre-seeded roots exist before the start, so the data listing finds them after the stop too.
        obs['footprints'].update({p: True for p in V.PRESEED_ROOTS})
        obs['preseed'] = seeded()
    obs.update(over)
    return obs


class LogParsing(unittest.TestCase):
    def test_exact_lines_only(self):
        a = V.analyze_log(log(('INFO', V.DONE_LINE)))
        self.assertTrue(a['done_line'])
        for text in ('echo init-woow: done later', 'init-woow: done.', 'x init-woow: done'):
            self.assertFalse(V.analyze_log(log(text))['done_line'], text)
        self.assertFalse(V.analyze_log(log(('INFO', 'init-woow: done twice')))['done_line'])

    def test_the_step_4_line(self):
        self.assertTrue(V.analyze_log(log(('INFO', STEP4)))['workspace_line'])
        self.assertTrue(V.analyze_log(log(('INFO', 'init-woow: workspace directory /config/my projects ready')))['workspace_line'])
        for text in ('echo init-woow: workspace directory /x ready', 'init-woow: workspace directory /x ready.',
                     'init-woow: workspace directory  ready', ('INFO', 'init-woow: workspace directory /x created')):
            self.assertFalse(V.analyze_log(log(text))['workspace_line'], text)
        self.assertFalse(V.analyze_log(stop_log(V.OPTION_MESSAGE))['workspace_line'])

    def test_helper_message_is_raw_and_exact(self):
        msg = V.RECEIPT_MESSAGE.format(receipt=V.DEFAULT_RECEIPT)
        lines = V.analyze_log(log(msg))['lines']
        self.assertTrue(V.has_line(lines, msg))
        self.assertFalse(V.has_line(lines, V.RECEIPT_MESSAGE.format(receipt='/data/not-a-dir/receipt')))
        # Without the pointer to the recovery section (the wording before it was added), or with text after it.
        self.assertTrue(msg.endswith(' ' + V.RECOVERY_POINTER))
        for other in (msg[:-len(' ' + V.RECOVERY_POINTER)], msg + ' More.'):
            self.assertFalse(V.has_line(V.analyze_log(log(other))['lines'], msg), other)

    def test_s6_and_markers(self):
        a = V.analyze_log(CONTROL_LOG)
        self.assertEqual(set(V.DEPENDENTS) | set(V.INDEPENDENTS) | {'init-woow', 's6rc-oneshot-runner'}, set(a['s6_started']))
        self.assertEqual(4, len(a['code_server_markers']))
        b = V.analyze_log(stop_log(S1['trigger']))
        self.assertEqual({'init-woow': 'command exited 1'}, b['s6_failed'])
        self.assertTrue(b['rc_init_fatal'] and b['rc_init_warning'] and b['stop_line'])
        self.assertEqual([], b['code_server_markers'])


class Control(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(V.CONTROL_OK, CONTROL['verdict'], CONTROL['reasons'])
        self.assertEqual(42.0, CONTROL['time_to_healthy_s'])

    def test_broken_samples(self):
        samples = {
            'watchdog': control_obs(started=False, detail='the watchdog did not answer within 300 s', time_to_healthy_s=None),
            'no done': control_obs(log=CONTROL_LOG.replace(V.DONE_LINE, 'init-woow: almost')),
            'no markers': control_obs(log=log(*BASE, ('INFO', STEP4), ('INFO', V.DONE_LINE))),
            # Without it in S0, its absence after a stop could also mean the line is not logged at all.
            'no step-4 line': control_obs(log=CONTROL_LOG.replace(STEP4, 'init-woow: workspace ready')),
            'missing seed': control_obs(footprints={**ALL_FOOTPRINTS, 'data/pi-agent': False}),
            'stop message': control_obs(log=CONTROL_LOG + log(('ERROR', V.STOP_LINE))),
            'driver error': control_obs(error='DockerError: boom'),
            'setup': control_obs(precondition_errors=['a receipt exists before the start']),
            # Only 'starting' for woow-connectors: S0 needs every dependent 'successfully started', or the
            # dependents check of the stop scenarios would rest on a dependent the control never brought up.
            'dependent not started': control_obs(log=CONTROL_LOG.replace(
                's6-rc: info: service woow-connectors successfully started\n', '')),
        }
        expected_reason = {'watchdog': 'watchdog check did not pass', 'no done': V.DONE_LINE, 'no markers': 'code-server start marker',
                           'no step-4 line': 'step-4 line',
                           'missing seed': 'data/pi-agent', 'stop message': 'reset stop message', 'driver error': 'driver error',
                           'setup': 'a receipt exists',
                           'dependent not started': 's6-rc does not report these dependents started in the control log: woow-connectors'}
        for name, obs in samples.items():
            with self.subTest(name):
                c = V.control_verdict(obs)
                self.assertEqual(V.CONTROL_BROKEN, c['verdict'])
                self.assertTrue(any(expected_reason[name] in r for r in c['reasons']), c['reasons'])
                self.assertEqual(3, V.overall(c, [])[0])


class Scenarios(unittest.TestCase):
    def verdict(self, spec, obs):
        return V.scenario_verdict(spec, obs, CONTROL)

    def test_confirmed(self):
        for spec in (S1, S2, S3, S1B, S2B):
            with self.subTest(spec['id']):
                r = self.verdict(spec, stop_obs(spec))
                self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
                self.assertTrue(r['facts']['trigger_line'] and r['facts']['stop_line'] and not r['facts']['done_line'])
                self.assertEqual(list(V.INDEPENDENTS), r['facts']['independents_started'])
                self.assertEqual([], r['facts']['dependents_started'])
                # The pre-seeded roots exist after the stop, but they were there before: not later paths.
                self.assertEqual([], r['facts']['footprints_present'])
                if spec.get('preseed'):
                    self.assertTrue(r['facts']['preseed']['compared'])
                    self.assertEqual(len(SEEDED['entries']), r['facts']['preseed']['entries_before'])
                else:
                    self.assertIsNone(r['facts']['preseed'])

    def test_refuted_samples(self):
        samples = {
            'watchdog answered': stop_obs(S1, watchdog={'answered': True, 'first_answer_s': 40.2}),
            'code-server marker only': stop_obs(S1, stop_log(S1['trigger'], ('INFO', V.CODE_SERVER_STARTING))),
            's6 started code-server': stop_obs(S2, stop_log(S2['trigger'], 's6-rc: info: service code-server: starting')),
            'done logged': stop_obs(S1, log(*BASE, S1['trigger'], ('INFO', V.DONE_LINE))),
            'receipt changed': stop_obs(S1, receipt={'before': dict(RECEIPT), 'after': {**RECEIPT, 'mtime_ns': 2}}),
            'receipt removed': stop_obs(S1, receipt={'before': dict(RECEIPT), 'after': None}),
            'receipt created': stop_obs(S2, receipt={'before': None, 'after': dict(RECEIPT)}),
        }
        for name, obs in samples.items():
            with self.subTest(name):
                spec = S2 if name in ('s6 started code-server', 'receipt created') else S1
                r = self.verdict(spec, obs)
                self.assertEqual(V.REFUTED, r['verdict'], r['reasons'])
                self.assertEqual(1, V.overall(CONTROL, [r])[0])

    def test_preseeded_data_deleted_or_changed_is_refuted(self):
        auth, pi = 'data/pi-agent/auth.json', 'data/pi-agent'
        gone = {p: None for p in SEEDED['entries'] if V.under(p, ('data/pi-agent',))}
        samples = {  # name: (after manifest, expected reason)
            'a file deleted': (edited({auth: None, pi: mentry('dir', 10, mtime_ns=2)}), f'pre-seeded data deleted: {auth}'),
            'a tree deleted (0.1.21 reset)': (edited(gone), 'pre-seeded data deleted: data/pi-agent, data/pi-agent/auth.json'),
            'content changed': (edited({auth: mentry('file', 11, sha256='f' * 64)}), f'{auth} (sha256)'),
            'file rewritten, same content': (edited({auth: mentry('file', 11, mtime_ns=2)}), f'{auth} (mtime_ns)'),
            'file replaced (new inode)': (edited({auth: mentry('file', 99)}), f'{auth} (ino, sha256)'),
            'directory replaced': (edited({pi: mentry('dir', 98)}), f'{pi} (ino)'),
            'directory re-moded': (edited({pi: mentry('dir', 10, mode='0o755')}), f'{pi} (mode)'),
            're-owned': (edited({auth: mentry('file', 11, uid=0, gid=0)}), f'{auth} (uid, gid)'),
            'file replaced by a symlink': (edited({auth: mentry('symlink', 11, target='/tmp/x')}), f'{auth} (type'),
        }
        for name, (after, reason) in samples.items():
            for spec in (S1B, S2B):
                with self.subTest(name, spec=spec['id']):
                    r = self.verdict(spec, stop_obs(spec, preseed=seeded(after=after)))
                    self.assertEqual(V.REFUTED, r['verdict'], r['reasons'])
                    self.assertTrue(any(reason in x for x in r['reasons']), r['reasons'])
                    self.assertEqual(1, V.overall(CONTROL, [r])[0])

    RUNNING = {'exited': False, 'exit_code': None, 'exited_after_s': None, 'running_at_end': True, 'window_s': 186,
               'started_at': STARTED_AT, 'finished_at': ZERO_TIME}

    def test_partial_samples(self):
        samples = {  # name: (spec, observation)
            'kept running': (S1, stop_obs(S1, container=self.RUNNING)),
            'no stop line': (S1, stop_obs(S1, log(*BASE, S1['trigger'], V.RC_INIT_FATAL))),
            'no reset message': (S2, stop_obs(S2, log(*BASE, ('ERROR', V.STOP_LINE), V.RC_INIT_FATAL))),
            'pre-seeded, kept running': (S2B, stop_obs(S2B, container=self.RUNNING, preseed=seeded(running=True))),
        }
        for name, (spec, obs) in samples.items():
            with self.subTest(name):
                r = self.verdict(spec, obs)
                self.assertEqual(V.PARTIAL, r['verdict'], r['reasons'])
                self.assertTrue(r['reasons'])
                self.assertEqual(0, V.overall(CONTROL, [r])[0])
        r = self.verdict(S2B, samples['pre-seeded, kept running'][1])
        self.assertIn('the pre-seeded data was compared while the container still ran', r['reasons'])

    def test_contradicted_samples(self):
        # Code-server stayed down, but what the documented stop rules out happened: the job fails (exit 1).
        pi, added = 'data/pi-agent', 'data/pi-agent/skills'
        samples = {  # name: (spec, observation, expected dependents, expected reason)
            'dependent started (log)': (S1, stop_obs(S1, stop_log(S1['trigger'], 's6-rc: info: service init-user successfully started')),
                                        ['init-user'], 'dependents of init-woow started: init-user'),
            # Only s6's 'starting' line: a dependent that s6 began to start counts as started.
            'dependent only starting (log)': (S1, stop_obs(S1, stop_log(S1['trigger'], 's6-rc: info: service init-user: starting')),
                                              ['init-user'], 'dependents of init-woow started: init-user'),
            'dependent up (polled)': (S2, stop_obs(S2, services_polled_up=['init-user', 'nginx-direct']),
                                      ['init-user'], 'dependents of init-woow started: init-user'),
            'later path written': (S1, stop_obs(S1, footprints={**NO_FOOTPRINTS, 'data/claude': True}),
                                   [], 'written after the stop point: data/claude'),
            'later path next to pre-seeded data': (S2B, stop_obs(S2B, footprints={**NO_FOOTPRINTS, 'data/pi-agent': True,
                                                                                  'data/claude': True, 'data/git': True}),
                                                   [], 'written after the stop point: data/git'),
            'written inside pre-seeded data': (S2B, stop_obs(S2B, preseed=seeded(after=edited(
                {added: mentry('dir', 50), pi: mentry('dir', 10, mtime_ns=2)}))), [], f'written inside the pre-seeded data: {added}'),
            'pre-seeded directory written': (S1B, stop_obs(S1B, preseed=seeded(after=edited({pi: mentry('dir', 10, mtime_ns=2)}))),
                                             [], 'entries of pre-seeded directories changed (created and removed again): data/pi-agent'),
            # Stopped at the second check: on fresh data step 4 also writes share/projects (a later path), but the log
            # alone already shows it.
            'stopped at the second check (step-4 line)': (S2, stop_obs(S2, log(*BASE, ('INFO', STEP4), S2['trigger'],
                                                                                  ('ERROR', V.STOP_LINE), V.RC_INIT_FATAL)),
                                                           [], STEP4_REASON),
        }
        for name, (spec, obs, dependents, reason) in samples.items():
            with self.subTest(name):
                r = self.verdict(spec, obs)
                self.assertEqual(V.CONTRADICTED, r['verdict'], r['reasons'])
                self.assertEqual(dependents, r['facts']['dependents_started'])
                self.assertIn(reason, r['reasons'])
                self.assertEqual(1, V.overall(CONTROL, [r])[0])
        # A contradiction still shows the warnings: kept running as well.
        r = self.verdict(S1, stop_obs(S1, services_polled_up=['init-user'], container=self.RUNNING))
        self.assertEqual(V.CONTRADICTED, r['verdict'])
        self.assertTrue(any('kept running' in x for x in r['reasons']), r['reasons'])
        # A refutation also lists the contradictions.
        r = self.verdict(S2B, stop_obs(S2B, services_polled_up=['init-user'], preseed=seeded(after=edited({'data/claude/settings.json': None}))))
        self.assertEqual(V.REFUTED, r['verdict'])
        self.assertIn('dependents of init-woow started: init-user', r['reasons'])

    def test_acknowledgement_stop_scenarios(self):
        """A2 (mismatch) and A3 (a receipt symlink): stop scenarios that must also leave the receipt's name, the file a
        symlink points to and the log free of an acknowledgement."""
        a2, a3 = (next(x for x in SP.SCENARIOS if x['id'] == i) for i in ('A2', 'A3'))
        link = {'type': 'symlink', 'size': 20, 'mode': '0o777', 'ino': 43, 'mtime_ns': 1, 'target': SP.SYMLINK_TARGET}
        kept = V.ack_path(SP.ACK_ID)

        def obs(spec, **over):
            base = ({'receipt': {'before': dict(RECEIPT), 'after': dict(RECEIPT)}} if spec is a2 else
                    {'receipt': {'before': dict(link), 'after': dict(link)}, 'receipt_target': {'before': dict(RECEIPT), 'after': dict(RECEIPT)}})
            return stop_obs(spec, **{**base, **over})
        for spec in (a2, a3):
            with self.subTest(spec['id']):
                r = self.verdict(spec, obs(spec))
                self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
                self.assertEqual(([], '', []), (r['facts']['receipt_names'], r['facts']['receipt_target_change'], r['facts']['ack_lines']))
        samples = {  # name: (spec, observation, reason)
            'A2 acknowledged anyway': (a2, obs(a2, receipt={'before': dict(RECEIPT), 'after': None}, receipt_names=[kept]),
                                       f'the receipt was given another name: {kept}'),
            'A2 a second name only': (a2, obs(a2, receipt_names=[kept]), f'the receipt was given another name: {kept}'),
            'A2 acknowledgement logged': (a2, obs(a2, log=stop_log(a2['trigger'], ('INFO', V.ACK_INFO.format(id=SP.ACK_ID)))),
                                          'init-woow logged an acknowledgement: ' + V.ACK_INFO.format(id=SP.ACK_ID)),
            'A3 symlink replaced': (a3, obs(a3, receipt={'before': dict(link), 'after': {**link, 'target': 'elsewhere'}}),
                                    'the receipt changed (target)'),
            'A3 target followed and changed': (a3, obs(a3, receipt_target={'before': dict(RECEIPT), 'after': None}),
                                               'the file the receipt symlink points to changed: the receipt was removed'),
            'A3 symlink acknowledged': (a3, obs(a3, receipt={'before': dict(link), 'after': None}, receipt_names=[kept]),
                                        f'the receipt was given another name: {kept}'),
        }
        for name, (spec, o, reason) in samples.items():
            with self.subTest(name):
                r = self.verdict(spec, o)
                self.assertEqual(V.REFUTED, r['verdict'], r['reasons'])
                self.assertIn(reason, r['reasons'])
        # The message for this scenario, not another receipt message: the stop path was not observed as specified.
        r = self.verdict(a2, obs(a2, log=stop_log(V.RECEIPT_ID_MESSAGE.format(receipt=V.DEFAULT_RECEIPT, id=SP.ACK_ID))))
        self.assertEqual(V.PARTIAL, r['verdict'], r['reasons'])

    def test_preseeded_harness_verdicts(self):
        incomplete = {
            'no manifest after': None,
            'listing error': edited({}, errors=['data/claude: cannot list (errno 13)']),
            'unreadable file': edited({'data/claude/settings.json': mentry('file', 21, sha256=None)}),
            'cut short': edited({}, truncated=True),
            'lstat error': edited({'data/claude': {'type': 'error', 'errno': 5}}),
        }
        for name, after in incomplete.items():
            with self.subTest(name):
                obs = stop_obs(S2B)
                obs['preseed']['after'] = stamped(after, AFTER_AT)
                r = self.verdict(S2B, obs)
                self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])
                self.assertFalse(r['facts']['preseed']['compared'])
                self.assertEqual(2, V.overall(CONTROL, [r])[0])
        # Without a manifest from before the start the scenario did not test what it claims.
        for before in (None, edited({}, errors=['data/pi-agent: cannot list (errno 13)'])):
            obs = stop_obs(S1B)
            obs['preseed']['before'] = stamped(before, BEFORE_AT)
            self.assertEqual(V.INVALID, self.verdict(S1B, obs)['verdict'])
        obs = stop_obs(S1B)
        del obs['preseed']
        self.assertEqual(V.INVALID, self.verdict(S1B, obs)['verdict'])
        # Other evidence that refutes the stop still decides when the after manifest is missing.
        obs = stop_obs(S2B, watchdog={'answered': True, 'first_answer_s': 9.0})
        obs['preseed']['after'] = None
        self.assertEqual(V.REFUTED, self.verdict(S2B, obs)['verdict'])

    def test_manifests_must_bracket_the_run_by_their_own_times(self):
        # A deletion is only a finding when the listings were taken before the start and after the stop.
        deleted = edited({'data/claude/settings.json': None})
        samples = {  # name: (preseed, container, expected words)
            'after copied from before (the surviving mutation)': (
                {**seeded(), 'after': stamped(copy.deepcopy(SEEDED), BEFORE_AT)}, None, 'not after the container finished'),
            'before taken after docker run': (
                {**seeded(after=deleted), 'before': stamped(copy.deepcopy(SEEDED), (STARTED_AT, STARTED_AT))}, None,
                'not before the container started'),
            'no times': ({**seeded(after=deleted), 'after': copy.deepcopy(deleted)}, None, 'no time it was taken'),
            'no StartedAt': (seeded(after=deleted), {'exited': True, 'finished_at': FINISHED_AT}, 'State.StartedAt'),
            'exited without FinishedAt': (seeded(after=deleted), {'exited': True, 'started_at': STARTED_AT}, 'State.FinishedAt'),
            'running, after taken before the start': (
                {**seeded(), 'after': stamped(copy.deepcopy(SEEDED), BEFORE_AT)}, self.RUNNING, 'not after the container started'),
        }
        for name, (preseed, container, words) in samples.items():
            for spec in (S1B, S2B):
                with self.subTest(name, spec=spec['id']):
                    obs = stop_obs(spec, preseed=copy.deepcopy(preseed))
                    if container is not None:
                        obs['container'] = dict(container)
                    r = self.verdict(spec, obs)
                    self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])
                    self.assertTrue(any(words in x for x in r['reasons']), r['reasons'])
                    self.assertEqual('times', r['facts']['preseed']['not_compared'])
                    self.assertEqual('NOT compared (a manifest was not taken around the run)', V.preseed_cell(r['facts']['preseed']))
                    self.assertEqual(2, V.overall(CONTROL, [r])[0])
        # A container still running is compared from its start (PARTIAL, as before).
        r = self.verdict(S2B, stop_obs(S2B, container=self.RUNNING, preseed=seeded(running=True)))
        self.assertEqual(V.PARTIAL, r['verdict'], r['reasons'])

    def test_only_a_ctime_change_is_a_write(self):
        # chmod 700 on a directory that is 0700, or a file restored with its old content, inode, mode and mtime:
        # nothing but the ctime differs, and that is still a write inside the pre-seeded data.
        auth, pi = 'data/pi-agent/auth.json', 'data/pi-agent'
        for path, entry in ((pi, mentry('dir', 10, ctime_ns=2)), (auth, mentry('file', 11, ctime_ns=2))):
            for spec in (S1B, S2B):
                with self.subTest(path, spec=spec['id']):
                    r = self.verdict(spec, stop_obs(spec, preseed=seeded(after=edited({path: entry}))))
                    self.assertEqual(V.CONTRADICTED, r['verdict'], r['reasons'])
                    self.assertEqual([path], r['facts']['preseed']['touched'])
                    self.assertTrue(any(x.startswith('metadata of pre-seeded data written') and x.endswith(path)
                                        for x in r['reasons']), r['reasons'])
                    self.assertEqual('1 metadata written', V.preseed_cell(r['facts']['preseed']))
        # With another key changed the ctime is listed with it, and it is a change (REFUTED).
        r = self.verdict(S1B, stop_obs(S1B, preseed=seeded(after=edited({auth: mentry('file', 11, mode='0o644', ctime_ns=2)}))))
        self.assertEqual(V.REFUTED, r['verdict'])
        self.assertIn(f'pre-seeded data changed: {auth} (mode, ctime_ns)', r['reasons'])
        # A hard link to a pre-seeded file: its link count.
        r = self.verdict(S1B, stop_obs(S1B, preseed=seeded(after=edited({auth: mentry('file', 11, nlink=2, ctime_ns=2)}))))
        self.assertIn(f'pre-seeded data changed: {auth} (nlink, ctime_ns)', r['reasons'])
        # A directory whose link count changed had a subdirectory added or removed: written, not changed.
        d = V.manifest_diff(SEEDED['entries'], edited({pi: mentry('dir', 10, nlink=3, ctime_ns=2)})['entries'])
        self.assertEqual(([pi], {}, []), (d['dirs_written'], d['changed'], d['touched']))

    def test_the_pre_seeded_cell(self):
        incomplete = stop_obs(S2B)
        incomplete['preseed']['after'] = stamped(edited({}, truncated=True), AFTER_AT)
        cells = {
            'NOT compared (a manifest is incomplete)': incomplete,
            f'unchanged ({len(SEEDED["entries"])} entries)': stop_obs(S2B),
            '1 deleted': stop_obs(S2B, preseed=seeded(after=edited({'data/claude/settings.json': None}))),
            '1 changed': stop_obs(S2B, preseed=seeded(after=edited({'data/pi-agent/auth.json': mentry('file', 11, sha256='0' * 64)}))),
            '1 added': stop_obs(S2B, preseed=seeded(after=edited({'data/pi-agent/x': mentry('file', 77)}))),
            '1 directories written': stop_obs(S2B, preseed=seeded(after=edited({'data/pi-agent': mentry('dir', 10, mtime_ns=5)}))),
            f'unchanged ({len(SEEDED["entries"])} entries) (compared while running)': stop_obs(
                S2B, container=self.RUNNING, preseed=seeded(running=True)),
        }
        for text, obs in cells.items():
            with self.subTest(text):
                self.assertEqual(text, V.preseed_cell(self.verdict(S2B, obs)['facts']['preseed']))
        self.assertEqual('none seeded', V.preseed_cell(None))

    def test_time_parsing(self):
        self.assertEqual(1797008801980625980, V.rfc3339_ns('2026-12-11T17:06:41.98062598Z'))
        self.assertEqual(1797008801000000000, V.rfc3339_ns('2026-12-11T17:06:41Z'))
        self.assertEqual(V.rfc3339_ns('2026-12-11T17:06:41.000000001Z') - 1, V.rfc3339_ns('2026-12-11T17:06:41Z'))
        for bad in (None, '', '2026-12-11 17:06:41Z', '2026-12-11T17:06:41.1234567890Z', '2026-12-11T17:06:41+00:00', 5):
            self.assertIsNone(V.rfc3339_ns(bad), bad)
        self.assertLess(V.rfc3339_ns(ZERO_TIME), 0)
        self.assertIsNone(V.manifest_times({'taken_at': AFTER_AT[1], 'taken_until': AFTER_AT[0]}))  # ends before it began

    def test_override_not_reaching_the_helper_is_not_a_product_verdict(self):
        # The helper looked at the default path (absent), init-woow finished, code-server came up.
        obs = stop_obs(S3, CONTROL_LOG, watchdog={'answered': True, 'first_answer_s': 41.0})
        r = self.verdict(S3, obs)
        self.assertEqual(V.INCONCLUSIVE, r['verdict'])
        self.assertEqual(2, V.overall(CONTROL, [r])[0])

    def test_stop_path_not_observed(self):
        r = self.verdict(S1, stop_obs(S1, log(*BASE, 'something else failed', V.RC_INIT_FATAL)))
        self.assertEqual(V.INCONCLUSIVE, r['verdict'])

    def test_setup_and_driver_problems(self):
        self.assertEqual(V.INVALID, self.verdict(S1, stop_obs(S1, precondition_errors=['the receipt is not in place before the start']))['verdict'])
        self.assertEqual(V.ERROR, self.verdict(S1, stop_obs(S1, error='Harness: docker inspect failed'))['verdict'])

    def test_control_marker_set_bounds_the_log_check(self):
        # A marker S0 never showed cannot refute: the negative check only uses markers proven by the control.
        control = dict(CONTROL, code_server_markers=['s6-rc started the code-server service'])
        r = V.scenario_verdict(S1, stop_obs(S1, stop_log(S1['trigger'], ('INFO', V.CODE_SERVER_STARTING))), control)
        self.assertEqual(V.CONFIRMED, r['verdict'])

    def test_overall_precedence(self):
        refuted, partial, harness = {'verdict': V.REFUTED}, {'verdict': V.PARTIAL}, {'verdict': V.INCONCLUSIVE}
        contradicted = {'verdict': V.CONTRADICTED}
        self.assertEqual(1, V.overall(CONTROL, [harness, refuted, partial])[0])
        self.assertEqual(2, V.overall(CONTROL, [partial, harness])[0])
        self.assertEqual(0, V.overall(CONTROL, [partial, {'verdict': V.CONFIRMED}])[0])
        self.assertEqual(3, V.overall({'verdict': V.CONTROL_BROKEN}, [refuted])[0])
        self.assertEqual((1, 'CONTRADICTED'), (lambda o: (o[0], o[1].split(':')[0]))(V.overall(CONTROL, [harness, contradicted, partial])))
        self.assertEqual((1, 'REFUTED'), (lambda o: (o[0], o[1].split(':')[0]))(V.overall(CONTROL, [contradicted, refuted])))
        self.assertEqual(3, V.overall({'verdict': V.CONTROL_BROKEN}, [contradicted])[0])

    def test_window(self):
        self.assertEqual(180, V.observation_window(30))
        self.assertEqual(360, V.observation_window(100))
        self.assertEqual(600, V.observation_window(290))

    def test_table_renders(self):
        deleted = seeded(after=edited({'data/claude/settings.json': None}))
        rows = [{'id': 'S1', 'title': 't', **self.verdict(S1, stop_obs(S1))}, {'id': 'S2', 'title': 't', 'verdict': V.NOT_RUN, 'facts': {}},
                {'id': 'S2b', 'title': 't', **self.verdict(S2B, stop_obs(S2B))},
                {'id': 'S1b', 'title': 't', **self.verdict(S1B, stop_obs(S1B, preseed=deleted))}]
        lines = V.summary_table(CONTROL, rows, 186)
        text = '\n'.join(lines)
        self.assertIn('| S1 t | CONFIRMED | yes / yes / yes / yes | no | exited 1 after 12.0 s |', text)
        self.assertIn('| S0 control | OK | done logged | healthy after 42.0 s |', text)
        self.assertIn('| none / unchanged | none seeded |', text)
        self.assertIn(f'| S2b t | CONFIRMED |', text)
        self.assertIn(f'| none / unchanged | unchanged ({len(SEEDED["entries"])} entries) |', text)
        self.assertIn('| S1b t | REFUTED |', text)
        self.assertIn('| none / unchanged | 1 deleted |', text)
        self.assertEqual({lines[0].count('|')}, {line.count('|') for line in lines if line.startswith('| S')})


class Manifests(unittest.TestCase):
    """MANIFEST_SCRIPT run here on real files (in CI it runs in the mock's container), compared by manifest_diff."""
    OLD_NS = 1_600_000_000_000_000_000  # every seeded entry gets this mtime, so any later write shows

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        SP.seed(self.root)
        for rel in list(SP.SEED_DIRS) + list(SP.SEED_FILES):
            os.utime(self.root / rel, ns=(self.OLD_NS, self.OLD_NS))
        self.before = self.manifest()
        # File times come from a coarse clock (one tick can be several ms): a write in the test gets another ctime.
        time.sleep(0.05)

    def tearDown(self):
        self.tmp.cleanup()

    def manifest(self, script=SP.MANIFEST_SCRIPT):
        r = subprocess.run([sys.executable, '-I', '-', str(self.root), *V.PRESEED_ROOTS], input=script,
                           capture_output=True, text=True, check=True)
        return json.loads(r.stdout)

    def diff(self):
        after = self.manifest()
        self.assertTrue(V.manifest_complete(after), after)
        return V.manifest_diff(self.before['entries'], after['entries'])

    def test_the_seed_is_listed_exactly(self):
        self.assertTrue(V.manifest_complete(self.before))
        self.assertEqual(set(SP.SEED_DIRS) | set(SP.SEED_FILES), set(self.before['entries']))
        self.assertEqual([], SP.seed_manifest_problems(self.before))
        self.assertEqual([], SP.seed_problems_on_host(self.root))
        self.assertEqual({'removed': [], 'changed': {}, 'added': [], 'dirs_written': [], 'touched': []}, self.diff())

    def test_a_seed_that_differs_is_reported(self):
        (self.root / 'data/claude/extra.txt').write_text('x', encoding='utf-8')
        (self.root / 'data/pi-agent/auth.json').write_text('{}', encoding='utf-8')
        problems = SP.seed_manifest_problems(self.manifest())
        self.assertTrue(any('data/claude/extra.txt' in p and 'not pre-seeded' in p for p in problems), problems)
        self.assertTrue(any(p.startswith('data/pi-agent/auth.json in the manifest') for p in problems), problems)
        self.assertTrue(SP.seed_problems_on_host(self.root))
        self.assertTrue(SP.seed_manifest_problems(None))

    def test_a_deleted_file(self):
        (self.root / 'data/pi-agent/auth.json').unlink()
        d = self.diff()
        self.assertEqual(['data/pi-agent/auth.json'], d['removed'])
        self.assertEqual(['data/pi-agent'], d['dirs_written'])

    def test_a_deleted_tree(self):
        shutil.rmtree(self.root / 'data/claude')
        d = self.diff()
        self.assertEqual(sorted(p for p in self.before['entries'] if V.under(p, ('data/claude',))), d['removed'])

    def test_a_changed_file(self):
        p = self.root / 'data/claude/projects/notes.md'
        p.write_text(p.read_text(encoding='utf-8').upper(), encoding='utf-8')  # same size, new content
        self.assertIn('sha256', self.diff()['changed']['data/claude/projects/notes.md'])

    def test_a_file_rewritten_with_the_same_content(self):
        p = self.root / 'data/pi-agent/settings.json'
        content = p.read_bytes()
        p.unlink()
        p.write_bytes(content)
        os.chmod(p, SP.SEED_FILES['data/pi-agent/settings.json'][0])
        self.assertIn('mtime_ns', self.diff()['changed']['data/pi-agent/settings.json'])

    def test_a_re_moded_directory_and_a_symlink(self):
        os.chmod(self.root / 'data/pi-agent', 0o755)
        target = self.root / 'data/pi-agent/sessions/stop-path-check.jsonl'
        target.unlink()
        target.symlink_to('/nonexistent')
        d = self.diff()
        self.assertEqual(['mode', 'ctime_ns'], d['changed']['data/pi-agent'])
        self.assertIn('type', d['changed']['data/pi-agent/sessions/stop-path-check.jsonl'])

    def test_an_added_entry_and_a_directory_written_to(self):
        (self.root / 'data/pi-agent/skills').mkdir()
        (self.root / 'data/claude/todos/tmp').write_text('x', encoding='utf-8')
        (self.root / 'data/claude/todos/tmp').unlink()
        d = self.diff()
        self.assertEqual(['data/pi-agent/skills'], d['added'])
        self.assertEqual(['data/claude/todos', 'data/pi-agent'], d['dirs_written'])
        self.assertEqual([], d['removed'])
        self.assertEqual({}, d['changed'])
        self.assertEqual([], d['touched'])

    @unittest.skipIf(hasattr(os, 'geteuid') and os.geteuid() == 0, 'root reads a mode 000 file')
    def test_an_unreadable_file_makes_it_incomplete(self):
        os.chmod(self.root / 'data/pi-agent/auth.json', 0)
        try:
            after = self.manifest()
        finally:
            os.chmod(self.root / 'data/pi-agent/auth.json', 0o600)
        self.assertFalse(V.manifest_complete(after))
        self.assertTrue(after['errors'])

    @unittest.skipIf(hasattr(os, 'geteuid') and os.geteuid() == 0, 'root lists a mode 000 directory')
    def test_an_unlistable_directory_makes_it_incomplete(self):
        # Its entries would otherwise look deleted: the listing reports the error instead of skipping it.
        os.chmod(self.root / 'data/claude/projects', 0)
        try:
            after = self.manifest()
        finally:
            os.chmod(self.root / 'data/claude/projects', 0o755)
        self.assertNotIn('data/claude/projects/notes.md', after['entries'])
        self.assertTrue(any(e.startswith('data/claude/projects: cannot list') for e in after['errors']), after['errors'])
        self.assertFalse(V.manifest_complete(after))

    def test_every_entry_has_its_owner_links_and_ctime_and_the_listing_its_times(self):
        for path, e in self.before['entries'].items():
            self.assertEqual({'type', 'ino', 'mode', 'uid', 'gid', 'size', 'mtime_ns', 'nlink', 'ctime_ns'} | (
                {'sha256'} if e['type'] == 'file' else set()), set(e), path)
            self.assertEqual(os.getgid(), e['gid'])
        start, end = V.manifest_times(self.before)
        self.assertLessEqual(start, end)
        self.assertLess(abs(time.time_ns() - end), 60 * 10**9)  # the same clock as this process

    def test_the_listing_times_span_the_listing(self):
        # taken_at is read before the first entry and taken_until after the last: with every lstat slowed down, the
        # listing of the seed takes at least as long as those lstat calls together.
        slow = 'import os, time\n_lstat = os.lstat\nos.lstat = lambda p, _l=_lstat: (time.sleep(0.01), _l(p))[1]\n'
        start, end = V.manifest_times(self.manifest(slow + SP.MANIFEST_SCRIPT))
        self.assertGreaterEqual(end - start, len(self.before['entries']) * 10**7)

    def test_a_chmod_to_the_same_mode_and_times_set_back(self):
        # The reviewers' cases: init-woow's `chmod 700 /data/pi-agent` on a 0700 directory, and a file whose mtime is
        # set back, as a delete and a perfect restore leave it (same content, mode, mtime, and an inode number ext4
        # may reuse): only the ctime shows them, and user space cannot set it back.
        os.chmod(self.root / 'data/pi-agent', 0o700)
        p = self.root / 'data/claude/settings.json'
        os.utime(p, ns=(self.OLD_NS, self.OLD_NS))  # same mtime as before: only the ctime moves
        d = self.diff()
        self.assertEqual(['data/claude/settings.json', 'data/pi-agent'], d['touched'])
        self.assertEqual(({}, [], []), (d['changed'], d['removed'], d['dirs_written']))

    def test_a_hard_link_to_a_pre_seeded_file(self):
        os.link(self.root / 'data/pi-agent/auth.json', self.root / 'data/auth-link')  # outside the listed trees
        self.assertEqual(['nlink', 'ctime_ns'], self.diff()['changed']['data/pi-agent/auth.json'])

    def test_a_seed_entry_missing_from_the_listing(self):
        manifest = copy.deepcopy(self.before)
        del manifest['entries']['data/claude/todos']
        self.assertEqual(['data/claude/todos is missing from the manifest before the start'], SP.seed_manifest_problems(manifest))
        # The upgrade scenarios list the whole data root: entries outside the pre-seeded trees are not the seed's.
        manifest = copy.deepcopy(self.before)
        manifest['entries']['data/options.json'] = mentry('file', 5)
        self.assertEqual([], SP.seed_manifest_problems(manifest))

    def test_a_cut_off_listing_is_incomplete(self):
        after = self.manifest(SP.MANIFEST_SCRIPT.replace('LIMIT = 20000', 'LIMIT = 3'))
        self.assertTrue(after['truncated'])
        self.assertEqual(3, len(after['entries']))
        self.assertFalse(V.manifest_complete(after))


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def manifest_at(entries, times):
    return {'entries': copy.deepcopy(entries), 'errors': [], 'truncated': False, 'trees': list(V.UPGRADE_ROOTS),
            'taken_at': times[0], 'taken_until': times[1]}


# One upgrade scenario: the manifests' and the two containers' times, in order.
U_TIMES = {'m0': ('2026-12-12T01:00:00Z', '2026-12-12T01:00:00.5Z'), 'old': ('2026-12-12T01:00:01Z', '2026-12-12T01:01:20Z'),
           'm1': ('2026-12-12T01:01:21Z', '2026-12-12T01:01:21.5Z'), 'new': ('2026-12-12T01:01:22Z', '2026-12-12T01:01:25Z'),
           'm2': ('2026-12-12T01:01:26Z', '2026-12-12T01:01:26.5Z')}
BASE_ENTRIES = {'data': mentry('dir', 1), 'data/options.json': mentry('file', 2), 'share': mentry('dir', 3)}
SEED_ENTRIES = {**{rel: mentry('dir', 100 + i) for i, rel in enumerate(sorted(SP.SEED_DIRS))},
                **{rel: mentry('file', 150 + i, sha256=sha(content)) for i, (rel, (_, content)) in enumerate(sorted(SP.UPGRADE_SEED_FILES.items()))}}
NORMAL_ENTRIES = {'data/vscode/User/settings.json': mentry('file', 300), 'data/.zsh_history': mentry('file', 301, size=0)}
STUCK_RECEIPT = '2026-12-12T01:00:02Z\n'


def trigger_of(spec):
    """The stop message a stuck scenario expects: U2's option message, or U2b's, which names the id 0.1.21 wrote."""
    return spec.get('trigger') or V.RECEIPT_ID_MESSAGE.format(receipt=V.DEFAULT_RECEIPT, id=STUCK_RECEIPT.strip())


def container_at(phase, **over):
    return {'exited': True, 'exit_code': 0, 'started_at': U_TIMES[phase][0], 'finished_at': U_TIMES[phase][1], **over}


def u1_obs():
    """U1 as it should go: 0.1.21 removes the receipt and starts normally (adding its paths and giving a kept
    directory the skeleton's mode), then 0.1.22 starts normally (a new settings.json, the history touched)."""
    e0 = {**BASE_ENTRIES, **SEED_ENTRIES, V.RECEIPT_PATH: mentry('file', 7, size=21, sha256=sha(V.RECEIPT_021_EXAMPLE))}
    e1 = {**BASE_ENTRIES, **SEED_ENTRIES, **NORMAL_ENTRIES, 'data/pi-agent/home': mentry('dir', 200)}
    e1['data/pi-agent/sessions'] = mentry('dir', SEED_ENTRIES['data/pi-agent/sessions']['ino'], mode='0o755', uid=0, ctime_ns=9)
    e2 = {**e1, 'data/vscode/User/settings.json': mentry('file', 310, ctime_ns=11),
          'data/.zsh_history': mentry('file', 301, size=0, mtime_ns=12, ctime_ns=12)}
    old_log = log(*BASE, ('INFO', V.OLD_CLEARED_LINE)) + CONTROL_LOG
    return {'precondition_errors': [],
            'manifests': {'before_old': manifest_at(e0, U_TIMES['m0']), 'after_old': manifest_at(e1, U_TIMES['m1']),
                          'after_new': manifest_at(e2, U_TIMES['m2'])},
            'old': {'log': old_log, 'started': True, 'detail': 'ok', 'time_to_healthy_s': 3.1,
                    'requests': ['GET /addons/self/options/config 200', 'GET /addons/self/info 200'],
                    'container': container_at('old'), 'receipt_read': {'type': None, 'path': V.RECEIPT_PATH}},
            'new': {'log': CONTROL_LOG, 'started': True, 'detail': 'ok', 'time_to_healthy_s': 2.6, 'footprints': dict(ALL_FOOTPRINTS),
                    'requests': ['GET /addons/self/info 200'], 'container': container_at('new')}}


def u2_obs(spec):
    """U2 or U2b as it should go: 0.1.21 deletes the seed, writes its receipt, its options save is answered 404, and
    it starts normally (pi-seed writes a new store); 0.1.22 stops at the first check and writes nothing."""
    e0 = {**BASE_ENTRIES, **SEED_ENTRIES}
    e1 = {**BASE_ENTRIES, **NORMAL_ENTRIES, 'data/pi-agent': mentry('dir', 400),
          'data/pi-agent/settings.json': mentry('file', 401, sha256=sha('{"tuiMode":"regular"}\n')),
          'data/claude': mentry('dir', 402), V.RECEIPT_PATH: mentry('file', 403, size=21, uid=0, sha256=sha(STUCK_RECEIPT))}
    old_log = log(*BASE, ('ERROR', V.OLD_REVERT_FAILED_LINE)) + CONTROL_LOG
    return {'precondition_errors': [],
            'manifests': {'before_old': manifest_at(e0, U_TIMES['m0']), 'after_old': manifest_at(e1, U_TIMES['m1']),
                          'after_new': manifest_at(e1, U_TIMES['m2'])},
            'old': {'log': old_log, 'started': True, 'detail': 'ok', 'time_to_healthy_s': 3.0,
                    'requests': ['GET /addons/self/info 200', 'POST /addons/self/options 404'], 'container': container_at('old'),
                    'receipt_read': {'path': V.RECEIPT_PATH, 'type': 'file', 'truncated': False, 'sha256': sha(STUCK_RECEIPT),
                                     'content_b64': base64.b64encode(STUCK_RECEIPT.encode()).decode()}},
            'new': {'log': stop_log(trigger_of(spec)), 'watchdog': {'answered': False, 'first_answer_s': None, 'probes': 3},
                    'container': container_at('new', exit_code=1, window_s=186, exited_after_s=3.4),
                    'services_polled_up': ['nginx-direct'], 'requests': [], 'after_while_running': False}}


U1, U2, U2B = (next(s for s in SP.UPGRADE_SCENARIOS if s['id'] == i) for i in ('U1', 'U2', 'U2b'))


class Upgrade(unittest.TestCase):
    """upgrade_verdict on synthetic observations (test_driver_glue.py runs the driver with a fake docker)."""

    def verdict(self, spec, obs):
        return V.upgrade_verdict(spec, obs, CONTROL, SP.SEED_DIRS, SP.UPGRADE_SEED_FILES)

    def edit(self, obs, manifest, changes):
        entries = obs['manifests'][manifest]['entries']
        for path, e in changes.items():
            entries.pop(path, None) if e is None else entries.__setitem__(path, e)
        return obs

    def test_u1_confirmed(self):
        r = self.verdict(U1, u1_obs())
        self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
        o, n = r['facts']['old'], r['facts']['new']
        self.assertEqual({'data/pi-agent/sessions': ['mode', 'uid', 'ctime_ns']}, o['seed_dir_changes'])
        self.assertEqual((list(V.NORMAL_START_WRITES), list(V.NORMAL_START_WRITES)), (o['normal_start_writes'], n['normal_start_writes']))
        self.assertTrue(n['started'])

    def test_u1_refuted(self):
        f = 'data/pi-agent/auth.json'
        samples = {  # name: (edit of the observation, reason)
            'receipt left': (lambda o: self.edit(o, 'after_old', {V.RECEIPT_PATH: mentry('file', 7)}),
                             '0.1.21 did not remove the receipt with the option off'),
            'seed deleted by 0.1.21': (lambda o: self.edit(o, 'after_old', {f: None}), f'0.1.21: pre-seeded {f} deleted'),
            'seed file touched by 0.1.21': (lambda o: self.edit(o, 'after_old', {f: {**SEED_ENTRIES[f], 'ctime_ns': 5}}),
                                            f'0.1.21: pre-seeded {f} changed (ctime_ns)'),
            'seed directory replaced': (lambda o: self.edit(o, 'after_old', {'data/claude': mentry('dir', 999)}),
                                        '0.1.21: pre-seeded data/claude replaced (now dir, inode 100 -> 999)'),
            'seed deleted by 0.1.22': (lambda o: self.edit(o, 'after_new', {f: None}), f'0.1.22: pre-seeded {f} deleted'),
            'receipt after 0.1.22': (lambda o: self.edit(o, 'after_new', {V.RECEIPT_PATH: mentry('file', 8)}),
                                     'a receipt exists after 0.1.22'),
            '0.1.22 stopped': (lambda o: o['new'].update(log=stop_log(V.RECEIPT_MESSAGE.format(receipt=V.DEFAULT_RECEIPT)),
                                                         started=False, detail='the container exited with code 1') or o,
                               '0.1.22 did not start normally on the data 0.1.21 left'),
        }
        for name, (change, reason) in samples.items():
            with self.subTest(name):
                r = self.verdict(U1, change(u1_obs()))
                self.assertEqual(V.REFUTED, r['verdict'], r['reasons'])
                self.assertTrue(any(x.startswith(reason) for x in r['reasons']), r['reasons'])
                self.assertEqual(1, V.overall(CONTROL, [r])[0])

    def test_u1_harness_doubts(self):
        samples = {
            '0.1.21 did not start': lambda o: o['old'].update(started=False, detail='no answer') or o,
            '0.1.21 logged no reset line': lambda o: o['old'].update(log=CONTROL_LOG) or o,
            '0.1.21 logged another reset line': lambda o: o['old'].update(log=CONTROL_LOG + log(('ERROR', V.OLD_REVERT_FAILED_LINE))) or o,
            '0.1.21 saved the options': lambda o: o['old'].update(requests=['POST /addons/self/options 200']) or o,
            '0.1.21 did not log done': lambda o: o['old'].update(log=log(*BASE, ('INFO', V.OLD_CLEARED_LINE))) or o,
            'no normal-start writes across 0.1.21': lambda o: self.edit(o, 'after_old', {p: None for p in V.NORMAL_START_WRITES}),
            '0.1.21 still running after docker stop': lambda o: o['old']['container'].update(exited=False, finished_at=ZERO_TIME) or o,
            'no normal-start writes across 0.1.22 (a reused listing)': lambda o: o['manifests'].update(
                after_new=manifest_at(o['manifests']['after_old']['entries'], U_TIMES['m2'])) or o,
            'after_new taken before 0.1.22 finished': lambda o: o['manifests']['after_new'].update(
                taken_at=U_TIMES['new'][0], taken_until=U_TIMES['new'][0]) or o,
            'after_old taken while 0.1.21 ran': lambda o: o['manifests']['after_old'].update(taken_at=U_TIMES['old'][0]) or o,
            'after_new incomplete': lambda o: o['manifests']['after_new'].update(errors=['data: cannot list (errno 5)']) or o,
            'after_old missing': lambda o: o['manifests'].pop('after_old') and o,
        }
        for name, change in samples.items():
            with self.subTest(name):
                r = self.verdict(U1, change(u1_obs()))
                self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])
                self.assertEqual(2, V.overall(CONTROL, [r])[0])

    def test_u1_each_normal_start_write_is_needed(self):
        # One of the two writes missing across one start is enough for a doubt, for each version.
        e = lambda o, m: o['manifests'][m]['entries']
        for version, manifest in (('0.1.21', 'after_old'), ('0.1.22', 'after_new')):
            for path in V.NORMAL_START_WRITES:
                with self.subTest(version, path=path):
                    o = u1_obs()
                    if manifest == 'after_old':
                        e(o, 'after_old').pop(path)  # 0.1.21 did not write it; 0.1.22 then writes it new
                    else:
                        e(o, 'after_new')[path] = copy.deepcopy(e(o, 'after_old')[path])  # 0.1.22 left it as it was
                    r = self.verdict(U1, o)
                    self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])
                    self.assertEqual([f'the manifests do not show {version}\'s normal start writing {path}'], r['reasons'])

    def test_setup_and_driver_problems(self):
        obs = u1_obs()
        obs['precondition_errors'] = ['old: /data/options.json does not have reset_pi_state: false']
        self.assertEqual(V.INVALID, self.verdict(U1, obs)['verdict'])
        obs = u1_obs()
        del obs['manifests']['before_old']['taken_at']
        self.assertEqual(V.INVALID, self.verdict(U1, obs)['verdict'])
        self.assertEqual(V.ERROR, self.verdict(U2, {**u2_obs(U2), 'error': 'Harness: docker stop failed'})['verdict'])

    def test_u2_confirmed(self):
        for spec in (U2, U2B):
            with self.subTest(spec['id']):
                r = self.verdict(spec, u2_obs(spec))
                self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
                o, n = r['facts']['old'], r['facts']['new']
                self.assertEqual(([404], [], STUCK_RECEIPT), (o['options_saves'], o['seed_survivors'], o['receipt_content']))
                self.assertTrue(n['preseed']['compared'])
                self.assertEqual(f'unchanged ({len(u2_obs(spec)["manifests"]["after_old"]["entries"])} entries)', V.preseed_cell(n['preseed']))

    def test_u2_harness_doubts(self):
        receipt = lambda content: {'path': V.RECEIPT_PATH, 'type': 'file', 'sha256': sha(content),
                                   'content_b64': base64.b64encode(content.encode()).decode()}
        samples = {  # name: (edit, words)
            'no receipt': (lambda o: self.edit(o, 'after_old', {V.RECEIPT_PATH: None}), 'left no receipt file'),
            # The listing and the read agree; only the content is not what 0.1.21 writes.
            'receipt not in 0.1.21 format': (lambda o: (o['old'].update(receipt_read=receipt('2026-12-12 01:00:02\n')), self.edit(
                o, 'after_old', {V.RECEIPT_PATH: mentry('file', 403, size=20, uid=0, sha256=sha('2026-12-12 01:00:02\n'))}))[1],
                                             'not in its own format'),
            'receipt read differs from the listing': (lambda o: o['old'].update(receipt_read=receipt('2026-12-12T09:09:09Z\n')) or o,
                                                     'not the file the manifest lists'),
            'seed survived (positive control)': (lambda o: self.edit(o, 'after_old', {'data/claude/projects/notes.md': SEED_ENTRIES[
                'data/claude/projects/notes.md']}), 'the positive control failed): data/claude/projects/notes.md'),
            'options save answered 200': (lambda o: o['old'].update(requests=['POST /addons/self/options 200']) or o, 'was not rejected'),
            'no options save': (lambda o: o['old'].update(requests=['GET /addons/self/info 200']) or o, 'was not rejected'),
            'cleared line instead': (lambda o: o['old'].update(log=CONTROL_LOG + log(('INFO', V.OLD_CLEARED_LINE))) or o,
                                     'not exactly'),
            'after_new copied from after_old': (lambda o: o['manifests'].update(after_new=copy.deepcopy(o['manifests']['after_old'])) or o,
                                                'not after the container finished'),
            '0.1.21 still running after docker stop': (lambda o: o['old']['container'].update(exited=False, finished_at=ZERO_TIME) or o,
                                                       '0.1.21 had not exited after docker stop'),
        }
        for name, (change, words) in samples.items():
            for spec in (U2, U2B):
                with self.subTest(name, spec=spec['id']):
                    r = self.verdict(spec, change(u2_obs(spec)))
                    self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])
                    self.assertTrue(any(words in x for x in r['reasons']), r['reasons'])

    def test_u2_what_0122_did(self):
        settings = 'data/vscode/User/settings.json'
        samples = {  # name: (edit, verdict, reason)
            'receipt removed': (lambda o: self.edit(o, 'after_new', {V.RECEIPT_PATH: None}), V.REFUTED, 'the receipt was removed'),
            'receipt rewritten': (lambda o: self.edit(o, 'after_new', {V.RECEIPT_PATH: mentry('file', 403, size=21, uid=0,
                                                                                               sha256=sha(STUCK_RECEIPT), ctime_ns=7)}),
                                  V.CONTRADICTED, 'metadata of data 0.1.21 left written'),
            'step 7 ran (settings.json replaced)': (lambda o: self.edit(o, 'after_new', {settings: mentry('file', 311)}), V.REFUTED,
                                                    f'data 0.1.21 left changed: {settings} (ino, sha256)'),
            'a file added': (lambda o: self.edit(o, 'after_new', {'data/pi-agent/skills': mentry('dir', 500)}), V.CONTRADICTED,
                             'written inside the data 0.1.21 left: data/pi-agent/skills'),
            'code-server came up': (lambda o: o['new'].update(watchdog={'answered': True, 'first_answer_s': 4.0}) or o, V.REFUTED,
                                    'the watchdog answered'),
            'a dependent started': (lambda o: o['new'].update(services_polled_up=['init-user']) or o, V.CONTRADICTED,
                                    'dependents of init-woow started: init-user'),
        }
        for name, (change, verdict, reason) in samples.items():
            with self.subTest(name):
                r = self.verdict(U2, change(u2_obs(U2)))
                self.assertEqual(verdict, r['verdict'], r['reasons'])
                self.assertTrue(any(x.startswith(reason) for x in r['reasons']), r['reasons'])
        # Stopped at the second check: 0.1.21 made the workspace, so step 4 wrote nothing and the manifests are the
        # same; only the log shows that the start went past the first check.
        for spec in (U2, U2B):
            with self.subTest('stopped at the second check', spec=spec['id']):
                o = u2_obs(spec)
                o['new']['log'] = log(*BASE, ('INFO', STEP4), trigger_of(spec), ('ERROR', V.STOP_LINE), V.RC_INIT_FATAL)
                r = self.verdict(spec, o)
                self.assertEqual(V.CONTRADICTED, r['verdict'], r['reasons'])
                self.assertEqual([STEP4_REASON], r['reasons'])
                self.assertTrue(r['facts']['new']['workspace_line'])
        # The other trigger's message: the stop path for this scenario was not observed as specified.
        r = self.verdict(U2B, {**u2_obs(U2B), 'new': {**u2_obs(U2B)['new'], 'log': stop_log(V.OPTION_MESSAGE)}})
        self.assertEqual(V.PARTIAL, r['verdict'], r['reasons'])

    def test_options_saves(self):
        self.assertEqual([404, 200], V.options_saves(['GET /addons/self/info 200', 'POST /addons/self/options 404',
                                                      'POST /addons/self/options/config 200', 'POST /addons/self/options 200']))
        self.assertEqual([], V.options_saves(None))

    def test_table(self):
        rows = [{'id': 'U1', 'title': 't', 'upgrade': 'prevent', **self.verdict(U1, u1_obs())},
                {'id': 'U2', 'title': 't', 'upgrade': 'stuck', **self.verdict(U2, u2_obs(U2))},
                {'id': 'U2b', 'title': 't', 'upgrade': 'stuck', 'verdict': V.NOT_RUN, 'reasons': [], 'facts': {}}]
        text = '\n'.join(V.upgrade_table(rows))
        self.assertIn('| U1 t | CONFIRMED | healthy after 3.1 s / expected / none | absent / kept | healthy after 2.6 s, done logged | '
                      'receipt absent; pre-seeded files kept; normal-start writes seen: data/vscode/User/settings.json, '
                      'data/.zsh_history |', text)
        self.assertIn("| U2 t | CONFIRMED | healthy after 3.0 s / expected / 404 | file of 21 bytes '2026-12-12T01:00:02Z' / "
                      'all deleted or replaced | reset message / stop line / no done / no step-4 line (stopped at the first '
                      'check): yes / yes / yes / yes; exited 1 after 3.4 s | '
                      'unchanged (9 entries); receipt unchanged |', text)
        self.assertIn('| U2b t | NOT_RUN | | | | |', text)


STUCK_ID = STUCK_RECEIPT.strip()
U3 = next(s for s in SP.UPGRADE_SCENARIOS if s['id'] == 'U3')
A1 = SP.RELEASE_SCENARIOS[0]
ACK_RECEIPT = mentry('file', 7, size=21, mode='0o644', sha256=sha(V.RECEIPT_021_EXAMPLE))


def started_log(receipt_id):
    return log(*BASE, ('INFO', V.ACK_INFO.format(id=receipt_id))) + CONTROL_LOG


def a1_obs():
    """A1 as it should go: the receipt keeps its inode under the new name (only its ctime changes: one more link, then
    one fewer), the pre-seeded files stay, and the normal start writes its own files."""
    e0 = {**BASE_ENTRIES, **SEED_ENTRIES, V.RECEIPT_PATH: dict(ACK_RECEIPT)}
    e1 = {**BASE_ENTRIES, **SEED_ENTRIES, **NORMAL_ENTRIES, 'data/pi-agent/home': mentry('dir', 200),
          V.ack_path(SP.ACK_ID): {**ACK_RECEIPT, 'ctime_ns': 5}}
    e1['data/pi-agent/sessions'] = mentry('dir', SEED_ENTRIES['data/pi-agent/sessions']['ino'], mode='0o755', uid=0, ctime_ns=9)
    return {'precondition_errors': [], 'manifests': {'before': manifest_at(e0, U_TIMES['m1']), 'after': manifest_at(e1, U_TIMES['m2'])},
            'log': started_log(SP.ACK_ID), 'started': True, 'detail': 'ok', 'time_to_healthy_s': 2.6,
            'footprints': dict(ALL_FOOTPRINTS), 'container': container_at('new')}


def u3_obs():
    """U3 as it should go: 0.1.21 as in U2b, then this run's image acknowledges the id 0.1.21 wrote and starts."""
    o = u2_obs(U2B)
    e1 = o['manifests']['after_old']['entries']
    e2 = {k: v for k, v in e1.items() if k != V.RECEIPT_PATH}
    e2.update({V.ack_path(STUCK_ID): {**e1[V.RECEIPT_PATH], 'ctime_ns': 5},
               'data/vscode/User/settings.json': mentry('file', 310, ctime_ns=11),
               'data/.zsh_history': mentry('file', 301, size=0, mtime_ns=12, ctime_ns=12)})
    o['manifests']['after_new'] = manifest_at(e2, U_TIMES['m2'])
    o['acknowledgement'] = STUCK_ID
    o['new'] = {'log': started_log(STUCK_ID), 'started': True, 'detail': 'ok', 'time_to_healthy_s': 2.6,
                'footprints': dict(ALL_FOOTPRINTS), 'requests': ['GET /addons/self/info 200'], 'container': container_at('new')}
    return o


class Release(unittest.TestCase):
    """release_verdict (A1) and upgrade_verdict's acknowledge path (U3) on synthetic observations."""

    def verdict(self, obs):
        return V.release_verdict(A1, obs, CONTROL, SP.SEED_DIRS, SP.UPGRADE_SEED_FILES)

    def edit(self, obs, manifest, changes):
        entries = obs['manifests'][manifest]['entries']
        for path, e in changes.items():
            entries.pop(path, None) if e is None else entries.__setitem__(path, e)
        return obs

    def test_a1_confirmed(self):
        r = self.verdict(a1_obs())
        self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
        f = r['facts']
        self.assertTrue(f['started'])
        self.assertEqual((None, V.ack_path(SP.ACK_ID), []), (f['release']['receipt_after'], f['release']['kept_path'],
                                                             f['release']['other_names']))
        self.assertEqual(list(V.NORMAL_START_WRITES), f['normal_start_writes'])
        self.assertEqual({'data/pi-agent/sessions': ['mode', 'uid', 'ctime_ns']}, f['seed_dir_changes'])

    def test_a1_refuted(self):
        kept, auth = V.ack_path(SP.ACK_ID), 'data/pi-agent/auth.json'
        samples = {  # name: (edit of the observation, words in a reason)
            'receipt left at its name': (lambda o: self.edit(o, 'after', {V.RECEIPT_PATH: dict(ACK_RECEIPT), kept: None}),
                                         'the receipt is still at its name'),
            'not kept (deleted)': (lambda o: self.edit(o, 'after', {kept: None}), 'was not kept under its new name'),
            'kept as a copy': (lambda o: self.edit(o, 'after', {kept: {**ACK_RECEIPT, 'ino': 77}}), '(ino differ)'),
            'kept but rewritten': (lambda o: self.edit(o, 'after', {kept: {**ACK_RECEIPT, 'mtime_ns': 9}}), '(mtime_ns differ)'),
            'both names left': (lambda o: self.edit(o, 'after', {V.RECEIPT_PATH: {**ACK_RECEIPT, 'nlink': 2},
                                                                 kept: {**ACK_RECEIPT, 'nlink': 2}}), '(nlink differ)'),
            'another name': (lambda o: self.edit(o, 'after', {V.RECEIPT_PATH + '.old': dict(ACK_RECEIPT)}),
                             'other names of the receipt after the start: data/.woow-reset-pi-state.old'),
            'no acknowledgement line': (lambda o: o.update(log=CONTROL_LOG) or o, 'not exactly once'),
            'acknowledged twice': (lambda o: o.update(log=started_log(SP.ACK_ID) + log(('INFO', V.ACK_INFO.format(id=SP.ACK_ID)))) or o,
                                   'not exactly once'),
            'leftover warning too': (lambda o: o.update(log=started_log(SP.ACK_ID) + log(('WARNING', V.ACK_UNUSED_LINE))) or o,
                                     'no receipt to acknowledge'),
            'did not start': (lambda o: o.update(started=False, detail='the container exited with code 1',
                                                 log=stop_log(V.RECEIPT_ID_MESSAGE.format(receipt=V.DEFAULT_RECEIPT, id=SP.ACK_ID)),
                                                 time_to_healthy_s=None) or o, 'did not start normally with the acknowledgement'),
            'a pre-seeded file changed': (lambda o: self.edit(o, 'after', {auth: {**SEED_ENTRIES[auth], 'ctime_ns': 3}}),
                                          f'pre-seeded {auth} changed (ctime_ns)'),
            'a pre-seeded file deleted': (lambda o: self.edit(o, 'after', {auth: None}), f'pre-seeded {auth} deleted'),
        }
        for name, (change, words) in samples.items():
            with self.subTest(name):
                r = self.verdict(change(a1_obs()))
                self.assertEqual(V.REFUTED, r['verdict'], r['reasons'])
                self.assertTrue(any(words in x for x in r['reasons']), r['reasons'])
                self.assertEqual(1, V.overall(CONTROL, [r])[0])

    def test_a1_harness_verdicts(self):
        inconclusive = {
            'after incomplete': lambda o: o['manifests']['after'].update(errors=['data: cannot list (errno 5)']) or o,
            'after taken before it finished': lambda o: o['manifests']['after'].update(taken_at=U_TIMES['new'][0]) or o,
            'after reused from before': lambda o: o['manifests'].update(after=copy.deepcopy(o['manifests']['before'])) or o,
            'still running': lambda o: o['container'].update(exited=False, finished_at=ZERO_TIME) or o,
            'no normal-start writes': lambda o: self.edit(o, 'after', {p: None for p in V.NORMAL_START_WRITES}),
        }
        for name, change in inconclusive.items():
            with self.subTest(name):
                r = self.verdict(change(a1_obs()))
                self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])
                self.assertEqual(2, V.overall(CONTROL, [r])[0])
        o = a1_obs(); o['precondition_errors'] = ['the receipt is not in place before the start']
        self.assertEqual(V.INVALID, self.verdict(o)['verdict'])
        o = a1_obs(); del o['manifests']['before']['taken_at']
        self.assertEqual(V.INVALID, self.verdict(o)['verdict'])
        self.assertEqual(V.ERROR, self.verdict({**a1_obs(), 'error': 'Harness: docker stop failed'})['verdict'])

    def test_a1_table(self):
        rows = [{'id': 'A1', 'title': 't', 'release': True, **self.verdict(a1_obs())},
                {'id': 'A1', 'title': 'n', 'release': True, 'verdict': V.NOT_RUN, 'reasons': [], 'facts': {}}]
        text = '\n'.join(V.release_table(rows))
        self.assertIn(f'| A1 t | CONFIRMED | healthy after 2.6 s, done logged | absent / {V.ack_path(SP.ACK_ID)} | logged once | '
                      'kept | data/vscode/User/settings.json, data/.zsh_history |', text)
        self.assertIn('| A1 n | NOT_RUN | | | | | |', text)

    def u3(self, obs):
        return V.upgrade_verdict(U3, obs, CONTROL, SP.SEED_DIRS, SP.UPGRADE_SEED_FILES)

    def test_u3_confirmed(self):
        r = self.u3(u3_obs())
        self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
        o, n = r['facts']['old'], r['facts']['new']
        self.assertEqual(([404], STUCK_RECEIPT, []), (o['options_saves'], o['receipt_content'], o['seed_survivors']))
        self.assertEqual((STUCK_ID, V.ack_path(STUCK_ID)), (n['acknowledgement'], n['release']['kept_path']))
        # Files 0.1.21 left that the start deleted or replaced are reported, not judged.
        o = u3_obs(); self.edit(o, 'after_new', {'data/pi-agent/settings.json': None})
        r = self.u3(o)
        self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
        self.assertEqual(['data/pi-agent/settings.json'], r['facts']['new']['files_021_deleted'])

    def test_u3_refuted_and_inconclusive(self):
        kept = V.ack_path(STUCK_ID)
        samples = {  # name: (edit, verdict, words)
            'receipt not acknowledged': (lambda o: self.edit(o, 'after_new', {kept: None, V.RECEIPT_PATH: o['manifests']['after_old'][
                'entries'][V.RECEIPT_PATH]}), V.REFUTED, '0.1.22: the receipt is still at its name'),
            'stopped instead': (lambda o: o['new'].update(log=stop_log(V.MISMATCH_MESSAGE.format(receipt=V.DEFAULT_RECEIPT, id=STUCK_ID)),
                                                          started=False, detail='exited 1', time_to_healthy_s=None) or o,
                                V.REFUTED, '0.1.22 did not start normally'),
            'driver gave another id': (lambda o: o.update(acknowledgement='2026-12-12T09:09:09Z') or o, V.INCONCLUSIVE,
                                       'not the id 0.1.21 wrote'),
            '0.1.21 left no receipt': (lambda o: self.edit(o, 'after_old', {V.RECEIPT_PATH: None}), V.INCONCLUSIVE,
                                       'left no receipt file'),
            'options save accepted': (lambda o: o['old'].update(requests=['POST /addons/self/options 200']) or o, V.INCONCLUSIVE,
                                      'was not rejected'),
            'after_new reused': (lambda o: o['manifests'].update(after_new=copy.deepcopy(o['manifests']['after_old'])) or o,
                                 V.INCONCLUSIVE, 'not after the container finished'),
        }
        for name, (change, verdict, words) in samples.items():
            with self.subTest(name):
                r = self.u3(change(u3_obs()))
                self.assertEqual(verdict, r['verdict'], r['reasons'])
                self.assertTrue(any(words in x for x in r['reasons']), r['reasons'])

    def test_u3_table(self):
        rows = [{'id': 'U3', 'title': 't', 'upgrade': 'acknowledge', **self.u3(u3_obs())}]
        text = '\n'.join(V.upgrade_table(rows))
        self.assertIn(f"| U3 t | CONFIRMED | healthy after 3.0 s / expected / 404 | file of 21 bytes '{STUCK_ID}' / all deleted or "
                      f"replaced | healthy after 2.6 s, done logged; acknowledged with '{STUCK_ID}' | receipt absent, kept as "
                      f"{V.ack_path(STUCK_ID)}; acknowledgement lines 1; files 0.1.21 left deleted 0, replaced 0 (not judged); "
                      'normal-start writes seen: data/vscode/User/settings.json, data/.zsh_history |', text)


class OldSource(unittest.TestCase):
    """The released 0.1.21 lines and behaviour the upgrade scenarios rely on."""
    OLD = os.environ.get('STOP_PATH_OLD_SOURCE')

    def sample(self):
        init_woow = ('DATA=/data/pi-agent\n'
                     f'bashio::log.info "{V.OLD_CLEARED_LINE}"\n'
                     'bashio::log.error "' + V.OLD_REVERT_FAILED_LINE.replace('/data/pi-agent and', '${DATA} and', 1) + '"\n'
                     f'bashio::log.info "{V.DONE_LINE}"\n')
        helper = ('rm -rf -- "$data" "$legacy_claude"\nif [ "$code" = 200 ]; then\necho revert-failed\n'
                  'date -u +%Y-%m-%dT%H:%M:%SZ > "$receipt"\n"${api}/options"\n')
        return init_woow, helper

    def test_the_checks_name_what_changed(self):
        init_woow, helper = self.sample()
        self.assertEqual([], V.old_source_strings_problems(init_woow, helper))
        self.assertTrue(V.old_source_strings_problems(init_woow.replace('could NOT', 'could not'), helper))
        self.assertTrue(V.old_source_strings_problems(init_woow.replace('DATA=/data/pi-agent', 'DATA=/data/pi'), helper))
        self.assertTrue(V.old_source_strings_problems(init_woow, helper.replace('= 200 ]', '-lt 300 ]')))
        self.assertTrue(V.old_source_strings_problems(init_woow, helper.replace('%SZ', '%S')))

    @unittest.skipUnless(OLD, 'set STOP_PATH_OLD_SOURCE to this repository checked out at the released 0.1.21 commit')
    def test_the_released_source(self):
        old = pathlib.Path(self.OLD)
        self.assertEqual([], V.old_source_strings_problems(
            (old / 'rootfs/etc/s6-overlay/scripts/init-woow').read_text(encoding='utf-8'),
            (old / 'rootfs/usr/local/bin/woow-reset-pi-state').read_text(encoding='utf-8')))


class Driver(unittest.TestCase):
    """finish() (the summary and the annotations) and run() (per-call timeouts) of stop_path.py."""

    def finish(self, control, rows, outcome=None):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ):
            os.environ.pop('GITHUB_STEP_SUMMARY', None)  # never write to a real job summary from a test
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = SP.finish(pathlib.Path(tmp), {'image': None}, control, rows, None if outcome else 186, outcome)
            summary = json.loads((pathlib.Path(tmp) / 'summary.json').read_text(encoding='utf-8'))
        return code, out.getvalue(), summary

    def test_a_failed_image_check_is_not_reported_as_a_broken_environment(self):
        control = {'verdict': V.NOT_RUN, 'reasons': ['the image or the markers cannot be used: revision mismatch']}
        code, out, summary = self.finish(control, [], (2, 'harness problem: no scenario ran'))
        self.assertEqual(2, code)
        self.assertNotIn('environment broken', out)
        self.assertIn('::error title=Reset stop path::harness problem: no scenario ran', out)
        self.assertEqual(2, summary['exit_code'])

    def test_a_broken_control_is_reported_as_such(self):
        control = V.control_verdict(control_obs(started=False, detail='no answer', time_to_healthy_s=None))
        rows = [{'id': 'S1', 'title': 't', 'verdict': V.NOT_RUN, 'reasons': ['S0 failed: environment broken'], 'facts': {}}]
        code, out, _ = self.finish(control, rows)
        self.assertEqual(3, code)
        self.assertIn('::error title=Reset stop path::environment broken: S0 (control) did not pass', out)
        self.assertNotIn('::error title=Reset stop path::S1', out)

    def test_annotations_per_verdict(self):
        rows = [{'id': 'S1', 'title': 't', **V.scenario_verdict(S1, stop_obs(S1, container=Scenarios.RUNNING), CONTROL)},
                {'id': 'S2b', 'title': 't', **V.scenario_verdict(S2B, stop_obs(S2B, services_polled_up=['init-user']), CONTROL)},
                {'id': 'S3', 'title': 't', **V.scenario_verdict(S3, stop_obs(S3), CONTROL)}]
        self.assertEqual([V.PARTIAL, V.CONTRADICTED, V.CONFIRMED], [r['verdict'] for r in rows])
        code, out, summary = self.finish(CONTROL, rows)
        self.assertEqual(1, code)
        self.assertIn('::warning title=Reset stop path::S1 PARTIAL', out)
        self.assertIn('::error title=Reset stop path::S2b CONTRADICTED', out)
        self.assertNotIn('::error title=Reset stop path::S3', out)
        self.assertNotIn('environment broken', out)
        self.assertTrue(summary['label'].startswith('CONTRADICTED:'))
        # The summary itself (which can quote the add-on's log) is printed between stop-commands markers.
        lines = out.splitlines()
        token = lines[0].split('::stop-commands::')[1]
        self.assertIn(f'::{token}::', lines)

    def test_upgrade_rows(self):
        rows = [{'id': 'S1', 'title': 't', **V.scenario_verdict(S1, stop_obs(S1), CONTROL)},
                {'id': 'U1', 'title': 't', 'upgrade': 'prevent', **V.upgrade_verdict(U1, u1_obs(), CONTROL, SP.SEED_DIRS, SP.UPGRADE_SEED_FILES)},
                {'id': 'U2', 'title': 't', 'upgrade': 'stuck', 'verdict': V.NOT_RUN, 'facts': {},
                 'reasons': ['the released 0.1.21 image or its source cannot be used: label io.hass.version is None']}]
        code, out, summary = self.finish(CONTROL, rows)
        self.assertEqual(2, code)  # a scenario that did not run is a harness problem, not a pass
        self.assertIn('**Upgrade from the released 0.1.21**', out)
        self.assertIn('| U1 t | CONFIRMED |', out)
        self.assertNotIn('| U1 t | CONFIRMED | yes', out)  # not in the stop scenarios' table
        # With S0 passed, the released image's problem is the one error to see.
        self.assertIn('::error title=Reset stop path::U2 NOT_RUN; see the summary table', out)
        self.assertEqual(['S1', 'U1', 'U2'], [s['id'] for s in summary['scenarios']])

    def test_a_hung_call_is_cut_off(self):
        cmd = [sys.executable, '-c', 'import time; time.sleep(30)']
        with self.assertRaises(SP.Harness) as caught:
            SP.run(cmd, timeout=0.5)
        self.assertIn('did not end within 0.5 s', str(caught.exception))
        r = SP.run(cmd, check=False, timeout=0.5)
        self.assertEqual(124, r.returncode)
        self.assertEqual('', r.stdout)


class SourceStrings(unittest.TestCase):
    def read(self):
        return ((REPO / 'rootfs/etc/s6-overlay/scripts/init-woow').read_text(encoding='utf-8'),
                (REPO / 'rootfs/usr/local/bin/woow-reset-pi-state').read_text(encoding='utf-8'))

    def test_markers_are_in_this_checkout(self):
        init_woow, helper = self.read()
        upstream_run = "bashio::log.info 'Starting code-server...'\n"
        self.assertEqual([], V.source_strings_problems(init_woow, helper, upstream_run))

    def test_a_reworded_message_is_caught(self):
        init_woow, helper = self.read()
        self.assertTrue(V.source_strings_problems(init_woow.replace('init-woow: done', 'init-woow: finished'), helper))
        self.assertTrue(V.source_strings_problems(init_woow, helper.replace('is present, or', 'exists, or')))
        self.assertTrue(V.source_strings_problems(init_woow, helper.replace('WOOW_RESET_RECEIPT', 'RECEIPT')))
        self.assertTrue(V.source_strings_problems(init_woow, helper, "bashio::log.info 'Launching code-server'"))

    def test_the_stop_messages_must_be_whole_source_lines(self):
        init_woow, helper = self.read()
        escaped = ' ' + V.RECOVERY_POINTER.replace('"', '\\"')
        for name, line, pointer in (('option', V.OPTION_SOURCE, ' ' + V.RECOVERY_POINTER),
                                    ('receipt', V.RECEIPT_SOURCE, escaped),
                                    *((f'since 0.1.23 #{i}', text, escaped) for i, text in enumerate(V.ACK_SOURCES))):
            word = line[len('echo '):-len(' >&2')]
            variants = {'without the pointer': line.replace(pointer, '', 1),
                        'text appended': line.replace(word, word[:-1] + ' More.' + word[-1], 1),
                        'text prepended': line.replace(word, word[0] + 'Note: ' + word[1:], 1),
                        'printed to stdout': line[:-len(' >&2')],
                        'on a longer line': line + ' || true'}
            if name != 'option':
                variants['quotes not escaped'] = line.replace('\\"', '"')
            self.assertIn(line, helper)
            for variant, text in variants.items():
                with self.subTest(f'{name}: {variant}'):
                    changed = helper.replace(line, text, 1)
                    self.assertNotEqual(changed, helper)
                    problems = V.source_strings_problems(init_woow, changed)
                    self.assertTrue(any('no longer has the line' in p for p in problems), problems)

    def test_the_acknowledgement_lines_must_be_whole_source_lines(self):
        init_woow, helper = self.read()
        for line in (V.ACK_INFO_SOURCE, V.ACK_UNUSED_SOURCE):
            self.assertIn(line, init_woow)
            for variant, text in {'reworded': line.replace('the start continues', 'starting'),
                                  'on a longer line': line + ' || true', 'level changed': line.replace('::log.', '::log.notice', 1)}.items():
                with self.subTest(line[:40], variant=variant):
                    problems = V.source_strings_problems(init_woow.replace(line, text, 1), helper)
                    self.assertTrue(any('init-woow no longer has' in p for p in problems), problems)
        twice = init_woow.replace("bashio::config 'acknowledge_reset_receipt' ''", "bashio::config 'acknowledge_reset_receipt' '' "
                                  "&& bashio::config 'acknowledge_reset_receipt'", 1)
        self.assertTrue(any('exactly once' in p for p in V.source_strings_problems(twice, helper)))

    @unittest.skipUnless(shutil.which('sh') and shutil.which('python3'), 'needs sh and python3')
    def test_the_helper_prints_the_pinned_messages(self):
        """This checkout's helper, run on a temporary receipt path: each stop prints exactly the pinned line on stderr.
        (The helper never calls Supervisor; since 0.1.23 its only write is the acknowledged rename, here on the
        temporary receipt. The message after an I/O error during the acknowledgement is pinned by the synthetic tests
        in experiments/reset-safety, which inject the error.)"""
        helper = REPO / 'rootfs/usr/local/bin/woow-reset-pi-state'
        rid, other = '2026-12-12T01:02:03Z', '2026-12-12T01:02:04Z'
        with tempfile.TemporaryDirectory() as tmp:
            receipt = pathlib.Path(tmp, '.woow-reset-pi-state')
            kept = pathlib.Path(tmp, f'.woow-reset-pi-state.acknowledged-{rid}')
            env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'WOOW_RESET_RECEIPT': str(receipt)}

            def helper_run(*args):
                r = subprocess.run(['sh', str(helper), *args], env=env, capture_output=True, text=True, timeout=60)
                return r.returncode, r.stdout, r.stderr

            stop = lambda template, **f: (1, '', template.format(receipt=receipt, **f) + '\n')  # noqa: E731
            self.assertEqual((0, 'idle\n', ''), helper_run('false'))  # baseline: no receipt, no message
            self.assertEqual((0, 'ack-unused\n', ''), helper_run('false', rid))
            receipt.write_text('x\n')
            self.assertEqual(stop(V.BAD_FORMAT_MESSAGE), helper_run('false'))
            self.assertEqual((1, '', V.OPTION_MESSAGE + '\n'), helper_run('true'))
            self.assertEqual('x\n', receipt.read_text())
            receipt.write_text(rid + '\n')
            self.assertEqual(stop(V.RECEIPT_ID_MESSAGE, id=rid), helper_run('false'))
            self.assertEqual(stop(V.MISMATCH_MESSAGE, id=rid), helper_run('false', other))
            kept.write_text('another file\n')
            self.assertEqual(stop(V.EXISTS_MESSAGE, id=rid), helper_run('false', rid))
            kept.unlink()
            self.assertEqual((0, 'acknowledged\n', ''), helper_run('false', rid))
            self.assertEqual((False, rid + '\n'), (os.path.lexists(receipt), kept.read_text()))
            receipt.symlink_to(kept.name)
            self.assertEqual(stop(V.NOT_REGULAR_MESSAGE), helper_run('false', rid))
            receipt.unlink()
            env['WOOW_RESET_RECEIPT'] = str(kept / 'receipt')  # its parent is a regular file: ENOTDIR
            self.assertEqual((1, '', V.RECEIPT_MESSAGE.format(receipt=kept / 'receipt') + '\n'), helper_run('false', rid))

    def test_the_step_4_line_must_sit_between_the_first_two_checks(self):
        init_woow, helper = self.read()
        lines = init_woow.splitlines(keepends=True)
        at = next(i for i, line in enumerate(lines) if line.strip() == V.WORKSPACE_SOURCE)
        calls = [i for i, line in enumerate(lines) if line.strip() == V.RESET_CHECK_CALL]
        self.assertEqual(3, len(calls))  # steps 3, 5 and 9
        self.assertTrue(calls[0] < at < calls[1])
        moved = lines[:at] + lines[at + 1:calls[1] + 1] + [lines[at]] + lines[calls[1] + 1:]  # after the second check
        samples = {'removed': init_woow.replace(V.WORKSPACE_SOURCE, 'mkdir -p "${CONFIG_PATH}"'),
                   'reworded': init_woow.replace('directory ${CONFIG_PATH} ready', 'directory ${CONFIG_PATH} created'),
                   'twice': init_woow.replace(V.WORKSPACE_SOURCE, V.WORKSPACE_SOURCE + '\n' + V.WORKSPACE_SOURCE),
                   'after the second check': ''.join(moved),
                   'before the first check': init_woow.replace(V.WORKSPACE_SOURCE + '\n', '', 1).replace(
                       V.RESET_CHECK_CALL + '\n', V.WORKSPACE_SOURCE + '\n' + V.RESET_CHECK_CALL + '\n', 1)}
        for name, text in samples.items():
            with self.subTest(name):
                self.assertNotEqual(text, init_woow)
                problems = V.source_strings_problems(text, helper)
                self.assertTrue(any('between its first and second check_reset_guard call' in p for p in problems), problems)


TOOLING = os.environ.get('STOP_PATH_TOOLING')


@unittest.skipUnless(TOOLING, 'set STOP_PATH_TOOLING to the Store .addon-sync at the pinned commit')
class StoreSetup(unittest.TestCase):
    """The scenario setup with the Store's own UpgradeTestEnv; docker is never called (start() is captured)."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, TOOLING)
        import upgrade_runtime  # noqa: F401
        import yaml
        import stop_path
        cls.ur, cls.sp = upgrade_runtime, stop_path
        cls.config = yaml.safe_load((REPO / 'config.yaml').read_text(encoding='utf-8'))

    def test_each_scenario(self):
        ur, sp, image = self.ur, self.sp, 'upgrade-comparison/woow_ha_code_server:new'
        real = ur.docker
        ur.docker = lambda *a, **k: self.fail(f'docker called: {a[:2]}')
        try:
            with tempfile.TemporaryDirectory() as tmp:
                for spec in sp.SCENARIOS:
                    with self.subTest(spec['id']):
                        env = ur.UpgradeTestEnv(pathlib.Path(tmp) / spec['id'], REPO / 'upgrade-check')
                        data_dir, argv, name = sp.prepare(spec, ur, env, self.config, image)
                        self.assertEqual([], sp.pre_start_problems(spec, data_dir, env.state))
                        self.assertEqual(['run', '-d', '--name', name, '--network', env.net, '--ip', ur.ADDON_IP], argv[:8])
                        self.assertNotIn('--init', argv)  # config.yaml init: false, as Supervisor runs it
                        self.assertIn(f'SUPERVISOR_TOKEN={env.token}', argv)
                        self.assertIn('supervisor:' + ur.SUPERVISOR_IP, argv)
                        self.assertIn(f'type=bind,source={data_dir},target=/data', argv)
                        self.assertEqual(image, argv[-1])
                        override = [a for a in argv if a.startswith('WOOW_RESET_RECEIPT=')]
                        self.assertEqual([f'WOOW_RESET_RECEIPT={spec["override"]}'] if spec.get('override') else [], override)
                        if override:
                            self.assertEqual(argv.index(override[0]), len(argv) - 2)
                        options = json.loads((data_dir / 'options.json').read_text(encoding='utf-8'))
                        info = json.loads((env.state / 'addon.json').read_text(encoding='utf-8'))
                        want = bool((spec.get('options') or {}).get('reset_pi_state'))
                        self.assertIs(want, options['reset_pi_state'])
                        self.assertIs(want, info['options']['reset_pi_state'])
                        self.assertEqual(options, info['options'])
                        receipt = data_dir / '.woow-reset-pi-state'
                        if spec.get('receipt'):
                            self.assertEqual(sp.receipt_content(spec), receipt.read_text(encoding='utf-8'))
                            self.assertFalse(receipt.is_symlink())
                        elif spec.get('receipt_symlink'):
                            self.assertEqual(sp.SYMLINK_TARGET, os.readlink(receipt))
                        else:
                            self.assertFalse(os.path.lexists(receipt))
                        ack = (spec.get('options') or {}).get(V.ACK_OPTION, '')
                        self.assertEqual((ack, ack), (options[V.ACK_OPTION], info['options'][V.ACK_OPTION]))
                        # S1b, S2b: the seed is in place, and S0-S3 start on data roots without it.
                        self.assertEqual(bool(spec.get('preseed')), (data_dir / 'pi-agent/auth.json').is_file())
                        self.assertEqual(bool(spec.get('preseed')), (data_dir / 'claude/projects/notes.md').is_file())
        finally:
            ur.docker = real

    def test_a_setup_that_differs_is_invalid(self):
        ur, sp = self.ur, self.sp
        with tempfile.TemporaryDirectory() as tmp:
            env = ur.UpgradeTestEnv(pathlib.Path(tmp) / 'x', None)
            real = ur.docker
            ur.docker = lambda *a, **k: ''
            try:
                data_dir, _, _ = sp.prepare(sp.SCENARIOS[2], ur, env, self.config, 'img')  # S2: option on
            finally:
                ur.docker = real
            self.assertEqual([], sp.pre_start_problems(sp.SCENARIOS[2], data_dir, env.state))
            self.assertTrue(sp.pre_start_problems(sp.SCENARIOS[1], data_dir, env.state))  # S1 wants a receipt, option off
            s2b = next(spec for spec in sp.SCENARIOS if spec['id'] == 'S2b')
            problems = sp.pre_start_problems(s2b, data_dir, env.state)  # S2's data root has no pre-seeded data
            self.assertTrue(problems and all('pre-seeded' in p for p in problems), problems)


if __name__ == '__main__':
    unittest.main()
