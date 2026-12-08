"""s6 startup must not wait for the richdocuments (Office) configuration (pipeline unattended-pipeline/224).

s6-overlay's stop waits for a start transition that is still running, so a slow oneshot in the
`user` bundle makes every stop during it end in SIGKILL (exit 137). The richdocuments
configuration waits for coolwsd and runs a dozen occ calls, so it runs as a longrun: s6 startup
finishes as soon as it is spawned. A longrun that exits is restarted by s6-supervise, so its run
script must stay up (exec sleep infinity) on every path, including when the configuration fails.
The docker counterpart is test-s6-stop.sh.
"""
import os
import re
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RC = BASE / 'rootfs/etc/s6-overlay/s6-rc.d'
SVC = 'svc-richdocuments-config'
RUN = RC / SVC / 'run'


class Layout(unittest.TestCase):
    def test_richdocuments_configuration_is_a_longrun_in_the_user_bundle(self):
        self.assertEqual((RC / SVC / 'type').read_text().strip(), 'longrun')
        self.assertTrue((RC / 'user/contents.d' / SVC).exists())
        deps = sorted(p.name for p in (RC / SVC / 'dependencies.d').iterdir())
        self.assertEqual(deps, ['svc-coolwsd', 'svc-nginx'])

    def test_no_oneshot_configures_richdocuments(self):
        self.assertFalse((RC / 'init-richdocuments-config').exists())
        self.assertFalse((RC / 'user/contents.d/init-richdocuments-config').exists())
        for svc in RC.iterdir():
            if (svc / 'type').exists() and (svc / 'type').read_text().strip() == 'oneshot':
                self.assertNotIn('richdocuments', (svc / 'run').read_text(), svc.name)

    def test_nothing_waits_for_the_richdocuments_configuration(self):
        for dep in RC.glob('*/dependencies.d/*'):
            self.assertNotIn('richdocuments', dep.name, str(dep))


def deps(name):
    d = RC / name / 'dependencies.d'
    return {p.name for p in d.iterdir()} if d.is_dir() else set()


def needs(name):
    """Every service that `name` depends on, directly or through other services."""
    seen, todo = set(), [name]
    while todo:
        for dep in deps(todo.pop()):
            if dep not in seen:
                seen.add(dep)
                todo.append(dep)
    return seen


class StopOrder(unittest.TestCase):
    """coolwsd saves and unlocks open documents after nginx and Nextcloud (pipeline unattended-pipeline/259).

    On SIGTERM coolwsd writes the last edits back (WOPI PutFile) and unlocks the file through
    wopi_callback_url, the public URL, which reaches Nextcloud through nginx and php-fpm. s6-rc
    stops a service only after everything that depends on it is down, and stops services that do
    not depend on each other in parallel. So coolwsd must depend on svc-nginx (and through
    init-nextcloud-config on php-fpm, postgres, redis): then it is stopped first and nginx and
    Nextcloud stay up until it has exited. Before 0.2.8 init-nginx-config depended on svc-coolwsd,
    nginx was stopped first, and coolwsd retried the save until Supervisor's SIGKILL (exit 137).
    """

    def test_coolwsd_is_stopped_before_nginx_and_nextcloud(self):
        for svc in ['svc-nginx', 'svc-php-fpm', 'svc-postgres', 'svc-redis']:
            self.assertIn(svc, needs('svc-coolwsd'), svc)

    def test_nothing_nginx_needs_waits_for_coolwsd(self):
        # nginx's configuration only names 127.0.0.1:9980; it does not need coolwsd running.
        self.assertNotIn('svc-coolwsd', needs('svc-nginx'))
        self.assertNotIn('svc-coolwsd', deps('init-nginx-config'))

    def test_coolwsd_dependencies(self):
        self.assertEqual(deps('svc-coolwsd'), {'init-collabora-config', 'svc-nginx'})
        self.assertEqual(deps('init-nginx-config'), {'init-nextcloud-config'})

    def test_no_dependency_cycle(self):
        for svc in RC.iterdir():
            if (svc / 'type').exists():
                self.assertNotIn(svc.name, needs(svc.name), svc.name)

    def test_nginx_proxies_coolwsd_by_address(self):
        # A host name in proxy_pass is resolved when nginx loads its configuration; an address is not.
        conf = (RC / 'init-nginx-config/run').read_text()
        targets = set(re.findall(r'proxy_pass (\S+?);', conf))
        coolwsd = {t for t in targets if ':9980' in t}
        self.assertTrue(coolwsd)
        for t in coolwsd:
            self.assertTrue(t.startswith('http://127.0.0.1:9980'), t)


class RunScript(unittest.TestCase):
    """Run the real run script with stubbed commands in a temp directory."""

    def run_service(self, enable_collabora, config_exit=0):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bindir = root / 'bin'
            bindir.mkdir()
            log = root / 'calls'
            stubs = {
                'woow-richdocuments-config': f'echo config >> "$CALL_LOG"; exit {config_exit}',
                'sleep': 'echo "sleep $*" >> "$CALL_LOG"; exit 0',
            }
            for name, body in stubs.items():
                p = bindir / name
                p.write_text(f'#!/bin/sh\n{body}\n')
                p.chmod(0o700)
            (root / 'env').write_text(f"ENABLE_COLLABORA='{enable_collabora}'\n")
            script = root / 'run'
            script.write_text(RUN.read_text().replace('/run/woow-office/env', str(root / 'env')))
            env = dict(os.environ, PATH=f'{bindir}:/usr/bin:/bin', CALL_LOG=str(log))
            result = subprocess.run(['/bin/bash', str(script)], env=env, capture_output=True, text=True, timeout=10)
            return result, log.read_text().splitlines() if log.exists() else []

    def test_configures_then_stays_up(self):
        result, calls = self.run_service('true')
        self.assertEqual(calls, ['config', 'sleep infinity'], result.stderr)

    def test_stays_up_when_the_configuration_fails(self):
        result, calls = self.run_service('true', config_exit=3)
        self.assertEqual(calls, ['config', 'sleep infinity'], result.stderr)
        self.assertNotIn('ERROR', result.stderr)

    def test_collabora_disabled_skips_configuration_and_stays_up(self):
        result, calls = self.run_service('false')
        self.assertEqual(calls, ['sleep infinity'], result.stderr)



def alive(pid):
    """True while pid exists and is not a zombie."""
    try:
        state = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return False
    return state != 'Z'


class StopDuringConfiguration(unittest.TestCase):
    """A stop ends the richdocuments configuration and everything it started (unattended-pipeline/312).

    The configuration runs occ calls (on a first install `occ app:install richdocuments`, which
    downloads the app). An occ call holds a PostgreSQL connection. When s6 stopped the service, bash
    died and the configuration and its occ call kept running; PostgreSQL's shutdown then waited for
    that connection and the stop took 7.5-11.2 s on the reference boxes, often SIGKILL (exit 137).
    The run script now ends the configuration's whole process group on SIGTERM and exits 0.
    """

    def test_term_ends_the_configuration_and_its_children(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        bindir = root / 'bin'
        bindir.mkdir()
        # Stand-in for the configuration: starts a child (an occ call) and waits for it.
        (bindir / 'woow-richdocuments-config').write_text(
            '#!/bin/bash\n/bin/sleep 300 &\necho $! > "$DIR/occ"\necho $$ > "$DIR/config"\nwait\n')
        (bindir / 'woow-richdocuments-config').chmod(0o700)
        (root / 'env').write_text("ENABLE_COLLABORA='true'\n")
        script = root / 'run'
        script.write_text(RUN.read_text().replace('/run/woow-office/env', str(root / 'env')))
        env = dict(os.environ, PATH=f'{bindir}:/usr/bin:/bin', DIR=str(root))
        proc = subprocess.Popen(['/bin/bash', str(script)], env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        deadline = time.monotonic() + 10
        while not (root / 'occ').exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue((root / 'occ').exists(), 'stub configuration did not start')
        time.sleep(0.2)  # let the run script reach its wait
        pids = [int((root / f).read_text()) for f in ('config', 'occ')]
        self.addCleanup(lambda: [os.kill(p, signal.SIGKILL) for p in pids if alive(p)])
        t0 = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=10)
        self.assertLess(time.monotonic() - t0, 3, out)
        self.assertEqual(proc.returncode, 0, out)
        deadline = time.monotonic() + 3
        while any(alive(p) for p in pids) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(alive(pids[0]), 'the configuration is still running')
        self.assertFalse(alive(pids[1]), 'its occ call is still running')
        self.assertNotIn('ERROR', out)


class PostgresStop(unittest.TestCase):
    """PostgreSQL stops with a fast shutdown (unattended-pipeline/312).

    s6 sends SIGTERM by default, which is PostgreSQL's smart shutdown: it waits for every client to
    disconnect, with no time limit, so any client left over (an occ call, a `docker exec occ`) held
    the add-on's stop until Supervisor's SIGKILL. SIGINT is the fast shutdown: clients are
    disconnected, open transactions rolled back, and the server still writes its shutdown
    checkpoint and exits cleanly ("database system is shut down").
    """

    def test_down_signal_is_sigint(self):
        self.assertEqual((RC / 'svc-postgres/down-signal').read_text().strip(), 'SIGINT')


if __name__ == '__main__':
    unittest.main()
