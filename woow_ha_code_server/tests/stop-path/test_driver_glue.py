"""Tests of the driver's glue: run_scenario and run_upgrade_scenario of stop_path.py, with the Store's UpgradeTestEnv
at the pinned commit and a fake docker (fake_docker.py) first on PATH. No container runs and the real docker is never
called (an unknown command makes the fake fail).

The verdict tests in test_verdict.py take the manifests as given. These pin where the driver takes them: the last
step before docker run and after the stop, so that a driver which lists too late, or reuses the first listing as
the second ("the after listing equals a copy of the before listing"), fails here. They also pin that each of the
upgrade driver's precondition checks is called (another image, /data mounted elsewhere, a wrong option, the seed or
the receipt not in place, 0.1.21 still running), and that a failed pull of the released image leaves the upgrade
scenarios NOT_RUN while the stop scenarios still run.

  STOP_PATH_TOOLING=<Store checkout>/.addon-sync python3 -m unittest discover -s tests/stop-path -p 'test_*.py'
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import os
import pathlib
import re
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))

import fake_docker as FD  # noqa: E402
import stop_path as SP  # noqa: E402
import verdict as V  # noqa: E402

TOOLING = os.environ.get('STOP_PATH_TOOLING')
NEW_REF, REV = 'upgrade-comparison/woow_ha_code_server:new', '0123456789abcdef0123456789abcdef01234567'
OLD_REF = 'ghcr.io/woowtech/woow-ha-code-server-amd64@sha256:' + '5' * 64
OLD_REV = '1' * 40
# The version label the fake gives this run's image: config.yaml's, as the build gives it.
VERSION = re.search(r'^version: "?([^"\n]+)"?$', (REPO / 'config.yaml').read_text(encoding='utf-8'), re.M)[1]
# Short limits for the fake (the job uses the add-on's own: 300 s to answer, 60 s up).
SETTINGS = {'startup_timeout': 30, 'stable_seconds': 1}
WINDOW = 10
STEP4_REASON = ('init-woow logged its step-4 line ("init-woow: workspace directory ... ready"): the start passed the '
                'first reset check and did not stop there')


@contextlib.contextmanager
def fake_docker(mode=''):
    """A temporary directory with the fake docker first on PATH (and its state, the work and evidence dirs)."""
    tmp = pathlib.Path(tempfile.mkdtemp())
    try:
        (tmp / 'bin').mkdir()
        docker = tmp / 'bin/docker'
        docker.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I -S {shlex.quote(str(HERE / "fake_docker.py"))} "$@"\n')
        docker.chmod(0o755)
        env = {'PATH': f'{tmp / "bin"}{os.pathsep}{os.environ.get("PATH", "")}', 'FAKE_DOCKER_STATE': str(tmp / 'docker-state'),
               'FAKE_DOCKER_MODE': mode, 'FAKE_ROOTFS': str(REPO / 'rootfs'), 'FAKE_OLD_ROOTFS': str(REPO / 'rootfs'),
               'FAKE_REVISION': REV, 'FAKE_OLD_REVISION': OLD_REV, 'FAKE_OLD_IMAGE': OLD_REF, 'FAKE_VERSION': VERSION}
        with mock.patch.dict(os.environ, env):
            yield tmp
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@contextlib.contextmanager
def listing_reused(from_call):
    """The mutation a driver review found surviving: from the `from_call`-th manifest on, the driver gets a copy of
    the previous listing instead of a new one."""
    real, seen = SP.manifest, []

    def manifest(env, roots=V.PRESEED_ROOTS):
        seen.append(copy.deepcopy(seen[-1]) if len(seen) + 1 >= from_call else real(env, roots))
        return seen[-1]
    with mock.patch.object(SP, 'manifest', manifest):
        yield


def spec_of(scenario_id):
    return next(s for s in SP.SCENARIOS + SP.UPGRADE_SCENARIOS if s['id'] == scenario_id)


@unittest.skipUnless(TOOLING, 'set STOP_PATH_TOOLING to the Store .addon-sync at the pinned commit')
class Glue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, TOOLING)
        import upgrade_check
        import upgrade_runtime
        import yaml
        cls.ur, cls.uc = upgrade_runtime, upgrade_check
        cls.config = yaml.safe_load((REPO / 'config.yaml').read_text(encoding='utf-8'))
        cls.old_config = {**cls.config, 'version': SP.OLD_VERSION}
        with fake_docker() as tmp:
            cls.control_obs = SP.run_scenario(SP.SCENARIOS[0], cls.ur, cls.uc, cls.config, SETTINGS, None, FD.NEW_IMAGE_ID,
                                              NEW_REF, tmp / 'work', tmp / 'evidence/S0')
        cls.control = V.control_verdict(cls.control_obs)

    def run_s(self, scenario_id, mode=''):
        spec = spec_of(scenario_id)
        with fake_docker(mode) as tmp:
            obs = SP.run_scenario(spec, self.ur, self.uc, self.config, SETTINGS, None, FD.NEW_IMAGE_ID, NEW_REF, tmp / 'work',
                                  tmp / 'evidence' / scenario_id, WINDOW)
        return obs, V.scenario_verdict(spec, obs, self.control)

    def run_a1(self, mode='', evidence=None):
        spec = SP.RELEASE_SCENARIOS[0]
        with fake_docker(mode) as tmp:
            obs = SP.run_release_scenario(spec, self.ur, self.uc, self.config, SETTINGS, None, FD.NEW_IMAGE_ID, NEW_REF,
                                          tmp / 'work', (evidence or tmp / 'evidence') / spec['id'])
        return obs, V.release_verdict(spec, obs, self.control, SP.SEED_DIRS, SP.UPGRADE_SEED_FILES)

    def run_u(self, scenario_id, mode='', evidence=None):
        spec = spec_of(scenario_id)
        old = {'image': OLD_REF, 'image_id': FD.OLD_IMAGE_ID, 'config': self.old_config}
        new = {'image': NEW_REF, 'image_id': FD.NEW_IMAGE_ID, 'config': self.config}
        with fake_docker(mode) as tmp:
            obs = SP.run_upgrade_scenario(spec, self.ur, self.uc, old, new, SETTINGS, None, tmp / 'work',
                                          (evidence or tmp / 'evidence') / scenario_id, WINDOW)
        return obs, V.upgrade_verdict(spec, obs, self.control, SP.SEED_DIRS, SP.UPGRADE_SEED_FILES)

    def assertBracketed(self, before, after, container):
        """before was finished before the container started, after was begun after it finished."""
        t = lambda x: V.rfc3339_ns(x)
        self.assertLess(t(before['taken_until']), t(container['started_at']))
        self.assertLess(t(container['started_at']), t(container['finished_at']))
        self.assertLess(t(container['finished_at']), t(after['taken_at']))

    def test_the_released_image_check(self):
        with fake_docker() as tmp:
            checked = SP.check_old_image(OLD_REF, REPO, OLD_REV, self.old_config)
            self.assertEqual([], checked['problems'])
            self.assertEqual(FD.OLD_IMAGE_ID, checked['id'])
            self.assertEqual([], SP.check_old_image(OLD_REF, REPO, OLD_REV, self.old_config)['problems'])
            wrong = SP.check_old_image(OLD_REF, REPO, '2' * 40, {**self.config})['problems']
            self.assertTrue(any('not the released commit' in p for p in wrong), wrong)
            self.assertTrue(any('config.yaml says version' in p for p in wrong), wrong)
            # By tag, not by digest: the image could change under the same name.
            with mock.patch.dict(os.environ, {'FAKE_OLD_IMAGE': OLD_REF.split('@')[0] + ':0.1.21'}):
                tagged = SP.check_old_image(OLD_REF.split('@')[0] + ':0.1.21', REPO, OLD_REV, self.old_config)['problems']
            self.assertTrue(any('is not pinned by a digest' in p for p in tagged), tagged)
            # Its reset files are not the released ones.
            other = tmp / 'other'
            shutil.copytree(REPO / 'rootfs/usr/local/bin', other / 'rootfs/usr/local/bin')
            shutil.copytree(REPO / 'rootfs/etc/s6-overlay/scripts', other / 'rootfs/etc/s6-overlay/scripts')
            (other / 'rootfs/usr/local/bin/woow-reset-pi-state').write_text('#!/bin/sh\nexit 0\n')
            changed = SP.check_old_image(OLD_REF, other, OLD_REV, self.old_config)['problems']
            self.assertTrue(any('woow-reset-pi-state in the image' in p for p in changed), changed)

    # --- the stop scenarios ---------------------------------------------------
    def test_the_control_runs_through_the_glue(self):
        self.assertEqual(V.CONTROL_OK, self.control['verdict'], self.control['reasons'])
        self.assertIsNotNone(self.control['time_to_healthy_s'])
        self.assertTrue(self.control['workspace_line'])

    def test_preseeded_stops_are_confirmed_and_the_manifests_bracket_the_run(self):
        for scenario_id in ('S1b', 'S2b'):
            with self.subTest(scenario_id):
                obs, r = self.run_s(scenario_id)
                self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
                self.assertEqual(len(SP.SEED_DIRS) + len(SP.SEED_FILES), r['facts']['preseed']['entries_after'])
                self.assertBracketed(obs['preseed']['before'], obs['preseed']['after'], obs['container'])
                for e in obs['preseed']['after']['entries'].values():
                    self.assertTrue({'nlink', 'ctime_ns', 'gid'} <= set(e), e)

    def test_a_deletion_during_the_stop_is_refuted(self):
        obs, r = self.run_s('S2b', 'new-deletes')
        self.assertEqual(V.REFUTED, r['verdict'], r['reasons'])
        self.assertIn('pre-seeded data deleted: data/pi-agent/auth.json', r['reasons'])

    def test_a_metadata_only_write_is_contradicted(self):
        # chmod to the mode it already has: only the ctime shows it (the reviewers' `chmod 700 /data/pi-agent` case).
        obs, r = self.run_s('S1b', 'new-touches')
        self.assertEqual(V.CONTRADICTED, r['verdict'], r['reasons'])
        self.assertEqual(['data/pi-agent'], r['facts']['preseed']['touched'])

    def test_a_reused_listing_is_never_a_comparison(self):
        # The mutation that survived before: the after listing is a copy of the before listing. The deletion would
        # be hidden (CONFIRMED); the manifests' own times now show the copy was taken before the start.
        with listing_reused(from_call=2):
            obs, r = self.run_s('S2b', 'new-deletes')
        self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])
        self.assertFalse(r['facts']['preseed']['compared'])
        self.assertTrue(any('not after the container finished' in x for x in r['reasons']), r['reasons'])

    # --- the upgrade scenarios ------------------------------------------------
    def test_u1_the_update_procedure(self):
        obs, r = self.run_u('U1')
        self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
        o, n = r['facts']['old'], r['facts']['new']
        self.assertEqual([V.OLD_CLEARED_LINE], o['reset_lines'])
        self.assertIsNone(o['receipt'])
        self.assertEqual([], o['options_saves'])
        self.assertEqual([], o['seed_problems'])
        # A normal start gives a kept directory the skeleton's attributes: reported, not judged.
        self.assertIn('mode', o['seed_dir_changes']['data/pi-agent/sessions'])
        self.assertEqual(list(V.NORMAL_START_WRITES), o['normal_start_writes'])
        self.assertEqual(list(V.NORMAL_START_WRITES), n['normal_start_writes'])
        self.assertTrue(n['started'])
        m = obs['manifests']
        self.assertBracketed(m['before_old'], m['after_old'], obs['old']['container'])
        self.assertBracketed(m['after_old'], m['after_new'], obs['new']['container'])

    def test_u1_seed_needs_tuimode(self):
        # pi-seed's settings migration replaces a settings.json without "tuiMode" at every start: with the S1b/S2b seed
        # a normal start would change a pre-seeded file, which is not what U1 is about.
        with mock.patch.dict(SP.UPGRADE_SEED_FILES, {'data/pi-agent/settings.json': SP.SEED_FILES['data/pi-agent/settings.json']}):
            obs, r = self.run_u('U1')
        self.assertEqual(V.REFUTED, r['verdict'], r['reasons'])
        self.assertTrue(any(x.startswith('0.1.21: pre-seeded data/pi-agent/settings.json changed') for x in r['reasons']), r['reasons'])

    def test_u1_when_0121_keeps_its_receipt(self):
        obs, r = self.run_u('U1', 'old-keeps-receipt')
        self.assertEqual(V.REFUTED, r['verdict'], r['reasons'])
        self.assertIn('0.1.21 did not remove the receipt with the option off', r['reasons'])
        self.assertTrue(any(x.startswith('0.1.22 did not start normally') for x in r['reasons']), r['reasons'])

    def test_u2_and_u2b_stuck(self):
        for scenario_id, trigger in (('U2', V.OPTION_MESSAGE), ('U2b', V.RECEIPT_ID_MESSAGE)):
            with self.subTest(scenario_id):
                obs, r = self.run_u(scenario_id)
                self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
                o, n = r['facts']['old'], r['facts']['new']
                self.assertEqual([404], o['options_saves'])
                self.assertEqual([V.OLD_REVERT_FAILED_LINE], o['reset_lines'])
                self.assertRegex(o['receipt_content'], V.RECEIPT_021_FORMAT)
                self.assertEqual([], o['seed_survivors'])
                self.assertTrue(n['trigger_line'] and n['stop_line'] and n['exited'] and not n['done_line'])
                self.assertFalse(n['workspace_line'])  # stopped at the first check
                self.assertEqual('', n['receipt_change'])
                self.assertTrue(n['preseed']['compared'])
                # U2b's message names the receipt id 0.1.21 wrote; U2's is the option message.
                self.assertEqual(spec_of(scenario_id).get('trigger') or V.RECEIPT_ID_MESSAGE, trigger)
                want = trigger.format(receipt=V.DEFAULT_RECEIPT, id=o['receipt_content'].strip())
                self.assertIn(want, V.analyze_log(obs['new']['log'])['lines'])
                m = obs['manifests']
                self.assertBracketed(m['after_old'], m['after_new'], obs['new']['container'])
                self.assertEqual(m['after_old']['entries'], m['after_new']['entries'])
                # Each version's request log is its own run's: the rejected save is 0.1.21's.
                self.assertIn('POST /addons/self/options 404', obs['old']['requests'])
                self.assertNotIn('POST /addons/self/options 404', obs['new']['requests'])
                self.assertTrue(obs['new']['requests'])

    def test_u2_writes_during_the_stop(self):
        for mode, verdict, reason in (('new-deletes', V.REFUTED, 'data 0.1.21 left deleted: data/pi-agent/settings.json'),
                                      ('new-adds', V.CONTRADICTED, 'written inside the data 0.1.21 left: '
                                                                    'data/pi-agent/written-by-the-stop.txt'),
                                      ('new-touches-receipt', V.REFUTED, 'the receipt changed (mtime_ns)')):
            with self.subTest(mode):
                obs, r = self.run_u('U2', mode)
                self.assertEqual(verdict, r['verdict'], r['reasons'])
                self.assertIn(reason, r['reasons'])

    def test_u2_harness_doubts(self):
        for mode, words in (('old-keeps-seed', 'the positive control failed'),
                            ('old-save-accepted', 'options save was not rejected')):
            with self.subTest(mode):
                obs, r = self.run_u('U2b', mode)
                self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])
                self.assertTrue(any(words in x for x in r['reasons']), r['reasons'])

    def test_a_stop_at_the_second_check(self):
        # 0.1.22 passes the first check, runs step 4 and stops at the second. In U2 and U2b 0.1.21 already made the
        # workspace, so the manifests are identical: only the log shows it (the reviewers' probe found CONFIRMED).
        for scenario_id in ('U2', 'U2b'):
            with self.subTest(scenario_id):
                obs, r = self.run_u(scenario_id, 'new-stops-late')
                self.assertEqual(V.CONTRADICTED, r['verdict'], r['reasons'])
                self.assertEqual([STEP4_REASON], r['reasons'])
                self.assertEqual(obs['manifests']['after_old']['entries'], obs['manifests']['after_new']['entries'])
        # On fresh data step 4 also writes the workspace, a later path.
        obs, r = self.run_s('S2b', 'new-stops-late')
        self.assertEqual(V.CONTRADICTED, r['verdict'], r['reasons'])
        self.assertIn(STEP4_REASON, r['reasons'])
        self.assertIn('written after the stop point: share/projects, share/projects/.vscode/tasks.json', r['reasons'])

    # --- the upgrade driver's preconditions: each gives INVALID or INCONCLUSIVE, never a product verdict ------------
    def test_upgrade_preconditions_seen_by_docker(self):
        # One phase's check is the same code in every scenario; the scenarios alternate between the two flows (U1's
        # normal start, U2's and U2b's stop), each one that would otherwise be CONFIRMED.
        samples = {  # fake docker mode: (scenarios, verdict, words in a reason)
            'old-other-image': (('U2',), V.INVALID, f'old: the container runs image sha256:{"c" * 64}, not the checked '
                                                    f'{FD.OLD_IMAGE_ID}'),
            'new-other-image': (('U2b',), V.INVALID, f'new: the container runs image sha256:{"c" * 64}, not the checked '
                                                     f'{FD.NEW_IMAGE_ID}'),
            'old-data-elsewhere': (('U1',), V.INVALID, 'old: /data is not this scenario\'s fresh data directory'),
            'new-data-elsewhere': (('U2',), V.INVALID, 'new: /data is not this scenario\'s fresh data directory'),
            # U1's 0.1.21 receipt is not there when the mock lists the data before 0.1.21 starts.
            'receipt-gone-before-old': (('U1',), V.INVALID, f'the 0.1.21 receipt {V.RECEIPT_021_EXAMPLE.strip()!r} is not in '
                                                            'place before 0.1.21 starts'),
            # U2, U2b: 0.1.21 left no receipt before 0.1.22 starts (in U2b 0.1.22 then starts normally).
            'old-no-receipt': (('U2', 'U2b'), V.INCONCLUSIVE, '0.1.21 left no receipt file, so the stuck state was not produced'),
            # docker stop did not end 0.1.21: the manifests' times alone would allow it.
            'old-ignores-stop': (('U1', 'U2'), V.INCONCLUSIVE, '0.1.21 had not exited after docker stop'),
        }
        for mode, (scenarios, verdict, words) in samples.items():
            for scenario_id in scenarios:
                with self.subTest(mode, scenario=scenario_id):
                    obs, r = self.run_u(scenario_id, mode)
                    self.assertEqual(verdict, r['verdict'], r['reasons'])
                    self.assertTrue(any(words in x for x in r['reasons']), r['reasons'])

    def test_u1_needs_each_normal_start_write_of_each_version(self):
        for version, label in (('old', '0.1.21'), ('new', '0.1.22')):
            for flag, path in (('no-settings-write', 'data/vscode/User/settings.json'), ('no-history-touch', 'data/.zsh_history')):
                with self.subTest(version, flag=flag):
                    obs, r = self.run_u('U1', f'{version}-{flag}')
                    self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])
                    self.assertEqual([f'the manifests do not show {label}\'s normal start writing {path}'], r['reasons'])

    def test_upgrade_preconditions_of_the_setup(self):
        real_options, real_seed = SP.upgrade_options, SP.seed

        def options_with(version, key, value):
            def build(ur, old_config, new_config, reset):
                out = real_options(ur, old_config, new_config, reset)
                out[version] = {**out[version], key: value}
                return out
            return build

        def seed_without(rel):
            return lambda root, files=SP.SEED_FILES: real_seed(root, {k: v for k, v in files.items() if k != rel})
        notes = 'data/claude/projects/notes.md'
        samples = {  # name: (scenario, patch, reasons)
            "0.1.21's option": ('U2', mock.patch.object(SP, 'upgrade_options', options_with('old', 'reset_pi_state', False)),
                                ['old: /data/options.json does not have reset_pi_state: true',
                                 'old: the mock\'s /addons/self/options/config does not have reset_pi_state: true']),
            "0.1.22's option": ('U2b', mock.patch.object(SP, 'upgrade_options', options_with('new', 'reset_pi_state', True)),
                                ['new: /data/options.json does not have reset_pi_state: false']),
            "0.1.22's log level": ('U2', mock.patch.object(SP, 'upgrade_options', options_with('new', 'log_level', 'warning')),
                                   ['new: /data/options.json has log_level \'warning\': init-woow\'s info lines (done, step 4) '
                                    'would not be logged']),
            # Seen on the runner and in the mock's listing: both checks are called.
            'a pre-seeded file missing': ('U1', mock.patch.object(SP, 'seed', seed_without(notes)),
                                          [f'pre-seeded file {notes} is not in place before the start',
                                           f'{notes} is missing from the manifest before the start']),
        }
        for name, (scenario_id, patch, reasons) in samples.items():
            with self.subTest(name), patch:
                obs, r = self.run_u(scenario_id)
                self.assertEqual(V.INVALID, r['verdict'], r['reasons'])
                for reason in reasons:
                    self.assertIn(reason, r['reasons'])

    def test_one_options_build_for_both_versions(self):
        calls, real = [], self.ur.build_test_options

        def build(configs, given):
            calls.append((len(configs), given))
            return real(configs, given)
        with mock.patch.object(self.ur, 'build_test_options', build):
            options = SP.upgrade_options(self.ur, self.old_config, self.config, {'old': True, 'new': False})
        self.assertEqual([(2, {'reset_pi_state': True})], calls)
        self.assertEqual((True, False), (options['old']['reset_pi_state'], options['new']['reset_pi_state']))
        self.assertEqual({k: v for k, v in options['old'].items() if k != 'reset_pi_state'},
                         {k: v for k, v in options['new'].items() if k != 'reset_pi_state'})

    # --- the released image: a failed pull ------------------------------------
    def check_old(self, pulled, mode=''):
        a = argparse.Namespace(old_image=OLD_REF, old_source=str(REPO), old_revision=OLD_REV, old_pull=pulled)
        import yaml
        with fake_docker(mode):
            return SP.check_old(a, yaml)

    def test_a_failed_pull_is_never_used(self):
        for pulled in ('failure', 'cancelled', 'skipped', ''):
            with self.subTest(pulled):
                old, checked = self.check_old(pulled)  # the fake has the image: it is still not used
                self.assertIsNone(old['image_id'])
                self.assertEqual([f'the pull of the released image did not succeed (pull step outcome: {pulled or "none"})'],
                                 checked['problems'])
        # Without the step's outcome, or after a pull that succeeded, the image itself is checked.
        for pulled in (None, 'success'):
            old, checked = self.check_old(pulled, 'old-image-missing')
            self.assertIsNone(old['image_id'])
            self.assertTrue(any(p.startswith('cannot check the released image or its source') for p in checked['problems']),
                            checked['problems'])
            old, checked = self.check_old(pulled)
            self.assertEqual(FD.OLD_IMAGE_ID, old['image_id'])
            self.assertFalse(any('pull' in p for p in checked['problems']), checked['problems'])

    def test_a_failed_pull_still_runs_the_stop_scenarios(self):
        real = SP.run_scenario
        fast = lambda spec, ur, uc, config, settings, *rest: real(spec, ur, uc, config, SETTINGS, *rest)  # noqa: E731
        with fake_docker() as tmp, mock.patch.object(SP, 'run_scenario', fast), mock.patch.dict(os.environ), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            os.environ.pop('GITHUB_STEP_SUMMARY', None)
            code = SP.main(['run', '--tooling', TOOLING, '--source', str(REPO), '--image', NEW_REF, '--expect-revision', REV,
                            '--evidence', str(tmp / 'evidence'), '--work', str(tmp / 'work'), '--old-image', OLD_REF,
                            '--old-source', str(REPO), '--old-revision', OLD_REV, '--old-pull', 'failure'])
            summary = json.loads((tmp / 'evidence/summary.json').read_text(encoding='utf-8'))
            released = json.loads((tmp / 'evidence/image-0.1.21.json').read_text(encoding='utf-8'))
        self.assertEqual(2, code, out.getvalue())  # a harness problem: the job fails
        self.assertEqual(V.CONTROL_OK, summary['control']['verdict'], summary['control']['reasons'])
        verdicts = {row['id']: row['verdict'] for row in summary['scenarios']}
        self.assertEqual({'S1': V.CONFIRMED, 'S2': V.CONFIRMED, 'S3': V.CONFIRMED, 'S1b': V.CONFIRMED, 'S2b': V.CONFIRMED,
                          'A2': V.CONFIRMED, 'A3': V.CONFIRMED, 'A1': V.CONFIRMED,
                          'U1': V.NOT_RUN, 'U2': V.NOT_RUN, 'U2b': V.NOT_RUN, 'U3': V.NOT_RUN}, verdicts)
        pulled = 'the pull of the released image did not succeed (pull step outcome: failure)'
        self.assertEqual([pulled], released['problems'])
        self.assertIn('**Acknowledged receipt**', out.getvalue())
        for row in [r for r in summary['scenarios'] if r['id'].startswith('U')]:
            self.assertEqual([f'the released 0.1.21 image or its source cannot be used: {pulled}'], row['reasons'])
        self.assertIn('::error title=Reset stop path::U1 NOT_RUN; see the summary table', out.getvalue())

    def test_u2_a_reused_listing_is_never_a_comparison(self):
        # after_new (the third listing) a copy of after_old: the deletion during the stop would be hidden.
        with listing_reused(from_call=3):
            obs, r = self.run_u('U2', 'new-deletes')
        self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])
        self.assertTrue(any('not after the container finished' in x for x in r['reasons']), r['reasons'])

    def test_u1_a_reused_listing_is_never_a_comparison(self):
        with listing_reused(from_call=3):
            obs, r = self.run_u('U1')
        self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])

    def test_the_self_check_reads_the_upgrade_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            evidence = pathlib.Path(tmp) / 'evidence'
            (evidence / 'S0').mkdir(parents=True)
            SP.write_json(evidence / 'image.json', {'image': NEW_REF, 'problems': []})
            for name in SP.EVIDENCE_FILES[1:]:  # S0's own evidence files, as cmd_run leaves them
                (evidence / 'S0' / name).write_text('{}' if name.endswith('.json') else self.control_obs['log'], encoding='utf-8')
            SP.write_json(evidence / 'S0/result.json', SP.result_record(SP.SCENARIOS[0], self.control_obs, self.control))
            obs, r = self.run_u('U2', evidence=evidence)
            SP.write_json(evidence / 'U2/result.json', SP.result_record(spec_of('U2'), obs, r))
            row = {'id': 'U2', 'title': 't', 'upgrade': 'stuck', **r}
            with mock.patch.object(SP, 'SCENARIOS', SP.SCENARIOS[:1]), mock.patch.object(SP, 'RELEASE_SCENARIOS', []), \
                    mock.patch.object(SP, 'UPGRADE_SCENARIOS', [spec_of('U2')]), \
                    mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()) as out:
                os.environ.pop('GITHUB_STEP_SUMMARY', None)
                self.assertEqual(0, SP.finish(evidence, {'image': None}, self.control, [row], WINDOW))
                self.assertIn('**Upgrade from the released 0.1.21**', (evidence / 'summary.md').read_text(encoding='utf-8'))
                self.assertEqual(0, SP.cmd_selfcheck(mock.Mock(evidence=str(evidence))), out.getvalue())
                # Hide a deletion by making the last manifest a copy of the one before, in both files.
                record = json.loads((evidence / 'U2/result.json').read_text(encoding='utf-8'))
                record['observation']['manifests']['after_new'] = record['observation']['manifests']['after_old']
                SP.write_json(evidence / 'U2/result.json', record)
                SP.write_json(evidence / 'U2' / SP.UPGRADE_EVIDENCE, record['observation']['manifests'])
                self.assertEqual(1, SP.cmd_selfcheck(mock.Mock(evidence=str(evidence))))
                self.assertIn('U2: verdicts disagree (result.json CONFIRMED, summary CONFIRMED, recomputed INCONCLUSIVE)',
                              out.getvalue())


    # --- acknowledge_reset_receipt (0.1.23) -------------------------------------
    def test_a1_the_acknowledged_start(self):
        obs, r = self.run_a1()
        self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
        rel = r['facts']['release']
        self.assertEqual((None, V.ack_path(SP.ACK_ID), []), (rel['receipt_after'], rel['kept_path'], rel['other_names']))
        before = obs['manifests']['before']['entries'][V.RECEIPT_PATH]
        self.assertEqual((before['ino'], before['sha256']), (rel['kept']['ino'], rel['kept']['sha256']))
        self.assertEqual([V.ACK_INFO.format(id=SP.ACK_ID)], rel['ack_lines'])
        self.assertEqual(list(V.NORMAL_START_WRITES), r['facts']['normal_start_writes'])
        self.assertEqual([], r['facts']['seed_problems'])
        self.assertBracketed(obs['manifests']['before'], obs['manifests']['after'], obs['container'])

    def test_a1_what_the_acknowledgement_must_not_do(self):
        for mode, words in (('new-ack-keeps-receipt', 'the receipt is still at its name'),
                            ('new-ack-copies', 'is not the receipt that was there, unchanged (ino'),
                            ('new-ack-no-log', 'not exactly once')):
            with self.subTest(mode):
                obs, r = self.run_a1(mode)
                self.assertEqual(V.REFUTED, r['verdict'], r['reasons'])
                self.assertTrue(any(words in x for x in r['reasons']), r['reasons'])

    def test_a1_needs_each_normal_start_write(self):
        # On a fresh data root the start creates settings.json (S0 requires it); the history touch can go missing.
        obs, r = self.run_a1('new-no-history-touch')
        self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])
        self.assertEqual(['the manifests do not show the normal start writing data/.zsh_history'], r['reasons'])

    def test_a1_a_reused_listing_is_never_a_comparison(self):
        with listing_reused(from_call=2):
            obs, r = self.run_a1('new-ack-keeps-receipt')
        self.assertEqual(V.INCONCLUSIVE, r['verdict'], r['reasons'])

    def test_a2_and_a3_stop(self):
        for scenario_id, mode, words in (('A2', 'new-ack-ignores-mismatch', 'the receipt was removed'),
                                         ('A3', 'new-follows-symlink', 'the receipt was removed')):
            with self.subTest(scenario_id):
                obs, r = self.run_s(scenario_id)
                self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
                self.assertTrue(r['facts']['trigger_line'] and r['facts']['stop_line'] and not r['facts']['workspace_line'])
                self.assertEqual(([], '', ''), (r['facts']['receipt_names'], r['facts']['receipt_change'],
                                                r['facts']['receipt_target_change']))
                self.assertTrue(r['facts']['preseed']['compared'])
            with self.subTest(scenario_id, mode=mode):
                obs, r = self.run_s(scenario_id, mode)
                self.assertEqual(V.REFUTED, r['verdict'], r['reasons'])
                self.assertIn(words, r['reasons'])
                self.assertIn(f'the receipt was given another name: {V.ack_path(SP.ACK_ID)}', r['reasons'])

    def test_u3_acknowledged_after_0121(self):
        obs, r = self.run_u('U3')
        self.assertEqual(V.CONFIRMED, r['verdict'], r['reasons'])
        o, n = r['facts']['old'], r['facts']['new']
        self.assertEqual([404], o['options_saves'])
        self.assertEqual(o['receipt_content'].strip(), obs['acknowledgement'])
        self.assertEqual(V.ack_path(obs['acknowledgement']), n['release']['kept_path'])
        self.assertEqual(o['receipt']['ino'], n['release']['kept']['ino'])
        m = obs['manifests']
        self.assertBracketed(m['after_old'], m['after_new'], obs['new']['container'])
        for mode, verdict, words in (('new-ack-keeps-receipt', V.REFUTED, '0.1.22: the receipt is still at its name'),
                                     ('old-no-receipt', V.INCONCLUSIVE, '0.1.21 left no receipt file')):
            with self.subTest(mode):
                obs, r = self.run_u('U3', mode)
                self.assertEqual(verdict, r['verdict'], r['reasons'])
                self.assertTrue(any(words in x for x in r['reasons']), r['reasons'])

    def test_u3_gives_the_new_image_the_id_0121_wrote(self):
        seen, real = [], SP.captured_run_args

        def capture(ur, env, image, config, options, phase='new'):
            seen.append((phase, options.get(V.ACK_OPTION)))
            return real(ur, env, image, config, options, phase)
        with mock.patch.object(SP, 'captured_run_args', capture):
            obs, r = self.run_u('U3')
        # 0.1.21 has no such option (the glue tests give it this run's config.yaml with another version: empty).
        self.assertEqual(['old', 'new'], [phase for phase, _ in seen])
        self.assertIn(seen[0][1], (None, ''))
        self.assertEqual(r['facts']['old']['receipt_content'].strip(), seen[1][1])
        self.assertRegex(seen[1][1], r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$')

    def test_the_self_check_reads_the_release_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            evidence = pathlib.Path(tmp) / 'evidence'
            (evidence / 'S0').mkdir(parents=True)
            SP.write_json(evidence / 'image.json', {'image': NEW_REF, 'problems': []})
            for name in SP.EVIDENCE_FILES[1:]:
                (evidence / 'S0' / name).write_text('{}' if name.endswith('.json') else self.control_obs['log'], encoding='utf-8')
            SP.write_json(evidence / 'S0/result.json', SP.result_record(SP.SCENARIOS[0], self.control_obs, self.control))
            obs, r = self.run_a1(evidence=evidence)
            spec = SP.RELEASE_SCENARIOS[0]
            SP.write_json(evidence / 'A1/result.json', SP.result_record(spec, obs, r))
            row = {'id': 'A1', 'title': 't', 'release': True, **r}
            with mock.patch.object(SP, 'SCENARIOS', SP.SCENARIOS[:1]), mock.patch.object(SP, 'UPGRADE_SCENARIOS', []), \
                    mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()) as out:
                os.environ.pop('GITHUB_STEP_SUMMARY', None)
                self.assertEqual(0, SP.finish(evidence, {'image': None}, self.control, [row], WINDOW))
                self.assertIn('**Acknowledged receipt**', (evidence / 'summary.md').read_text(encoding='utf-8'))
                self.assertEqual(0, SP.cmd_selfcheck(mock.Mock(evidence=str(evidence))), out.getvalue())
                # Hide the receipt left at its name by dropping it from the after manifest, in both files.
                record = json.loads((evidence / 'A1/result.json').read_text(encoding='utf-8'))
                record['observation']['manifests']['after']['entries'].pop(V.ack_path(SP.ACK_ID))
                SP.write_json(evidence / 'A1/result.json', record)
                SP.write_json(evidence / 'A1' / SP.RELEASE_EVIDENCE, record['observation']['manifests'])
                self.assertEqual(1, SP.cmd_selfcheck(mock.Mock(evidence=str(evidence))))
                self.assertIn('A1: verdicts disagree (result.json CONFIRMED, summary CONFIRMED, recomputed REFUTED)', out.getvalue())


if __name__ == '__main__':
    unittest.main()
