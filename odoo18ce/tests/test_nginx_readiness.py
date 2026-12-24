"""Static-tier execution of the shipped nginx run script with fake HTTP/time.

No services or sockets: Bash functions replace curl, sleep and the /proc uptime
read. Only a task-local fake nginx executable may be exec'd. Production shell
control flow, curl arguments, deadline arithmetic and exit status stay real.
"""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "rootfs/etc/services.d/nginx/run"
DOCKERFILE = ROOT / "Dockerfile"
PROCESSES = []

WRAPPER = r'''
export FAKE_NOW=100000 FAKE_START=100000
export CALLS=0 LOGIN_CALLS=0 FILTER_CALLS=0 MIN_TIMEOUT=999 MAX_TIMEOUT=0
report() {
    printf 'CLOCK {"elapsed":%s,"calls":%s,"login":%s,"filter":%s,"min_timeout":%s,"max_timeout":%s}\n' \
        "$((FAKE_NOW-FAKE_START))" "$CALLS" "$LOGIN_CALLS" "$FILTER_CALLS" "$MIN_TIMEOUT" "$MAX_TIMEOUT"
}
trap report EXIT
bashio::log.info() { printf 'INFO %s\n' "$*"; }
bashio::log.error() { printf 'ERROR %s\n' "$*"; }
read() {
    if [[ "$#" == 3 && "$1" == -r && "$3" == _ ]]; then
        printf -v "$2" '%s.00' "$FAKE_NOW"
        return 0
    fi
    builtin read "$@"
}
curl() {
    # Pin -f and both exact loopback URLs. A broken fixture is never readiness.
    [[ "$#" == 4 && "$1" == -fsS && "$2" == --max-time ]] || exit 93
    local budget="$3" ready_after
    [[ "$budget" =~ ^[1-2]$ ]] || exit 94
    case "$4" in
        http://127.0.0.1:8070/web/login)
            ready_after="$LOGIN_READY"; LOGIN_CALLS=$((LOGIN_CALLS+1));;
        http://127.0.0.1:8071/healthz)
            ready_after="$FILTER_READY"; FILTER_CALLS=$((FILTER_CALLS+1));;
        *) exit 95;;
    esac
    CALLS=$((CALLS+1))
    (( budget < MIN_TIMEOUT )) && MIN_TIMEOUT="$budget"
    (( budget > MAX_TIMEOUT )) && MAX_TIMEOUT="$budget"
    local duration="$REQUEST_SECONDS"
    (( duration <= budget )) || duration="$budget"
    FAKE_NOW=$((FAKE_NOW+duration))
    if (( FAKE_NOW-FAKE_START >= ready_after && HTTP_FAILURE == 0 )); then
        return 0
    fi
    return 22
}
sleep() {
    [[ "$#" == 1 && "$1" == 1 ]] || exit 96
    FAKE_NOW=$((FAKE_NOW+1))
    (( FAKE_NOW-FAKE_START < FIRST_DATABASE_SECONDS )) || rm -f "$WOOW_FIRST_DATABASE_FLAG"
}
source "$1"
'''

NGINX = r'''#!/bin/bash
[[ "$#" == 2 && "$1" == -c && "$2" == /etc/nginx/nginx.conf ]] || exit 97
printf 'NGINX_STARTED\n'
printf 'CLOCK {"elapsed":%s,"calls":%s,"login":%s,"filter":%s,"min_timeout":%s,"max_timeout":%s}\n' \
    "$((FAKE_NOW-FAKE_START))" "$CALLS" "$LOGIN_CALLS" "$FILTER_CALLS" "$MIN_TIMEOUT" "$MAX_TIMEOUT"
'''


class NginxReadinessTests(unittest.TestCase):
    def run_script(self, *, login=0, filter_ready=0, request_seconds=0, http_failure=0, first_database=0):
        with tempfile.TemporaryDirectory(prefix="nginx-readiness-unit-") as directory:
            binary = Path(directory) / "nginx"
            binary.write_text(NGINX)
            binary.chmod(0o700)
            env = {
                "PATH": directory + ":/usr/bin:/bin", "LC_ALL": "C",
                "LOGIN_READY": str(login), "FILTER_READY": str(filter_ready),
                "REQUEST_SECONDS": str(request_seconds), "HTTP_FAILURE": str(http_failure),
                "FIRST_DATABASE_SECONDS": str(first_database), "WOOW_FIRST_DATABASE_FLAG": directory + "/flag",
            }
            if first_database:
                (Path(directory) / "flag").touch()
            with subprocess.Popen(
                ["/bin/bash", "-c", WRAPPER, "nginx-readiness-unit", str(RUN)],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, start_new_session=True,
            ) as child:
                record = {"pid": child.pid, "reaped": False}
                PROCESSES.append(record)
                try:
                    stdout, stderr = child.communicate(timeout=5)
                except BaseException:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.communicate(timeout=2)
                    raise
                finally:
                    record["reaped"] = child.poll() is not None
            self.assertEqual(stderr, "")
            self.assertIn(child.returncode, (0, 1), stdout)
            rows = [json.loads(line[6:]) for line in stdout.splitlines() if line.startswith("CLOCK ")]
            self.assertEqual(len(rows), 1, stdout)
            return child.returncode, "NGINX_STARTED" in stdout.splitlines(), rows[0], stdout

    def startup_period(self):
        return int(re.search(r"^readonly STARTUP_TIMEOUT=(\d+)$", RUN.read_text(), re.M)[1])

    def test_health_check_grace_covers_the_first_database_on_a_small_host(self):
        match = re.search(r"^HEALTHCHECK .*--start-period=(\d+)s", DOCKERFILE.read_text(), re.M)
        self.assertGreaterEqual(int(match[1]), 3600)
        self.assertGreater(int(match[1]), self.startup_period())

    def test_creating_the_first_database_does_not_use_up_the_grace_period(self):
        code, started, row, _ = self.run_script(login=2400, first_database=2000)
        self.assertEqual((code, started, row["elapsed"]), (0, True, 2400))

    def test_the_grace_period_is_bounded_again_after_the_first_database(self):
        code, started, row, _ = self.run_script(login=1000000, first_database=2000)
        self.assertEqual((code, started), (1, False))
        self.assertLessEqual(abs(row["elapsed"] - 2000 - self.startup_period()), 3)

    def test_ready_services_start_nginx_immediately(self):
        code, started, row, _ = self.run_script()
        self.assertEqual(code, 0)
        self.assertTrue(started)
        self.assertEqual((row["elapsed"], row["login"], row["filter"]), (0, 1, 1))

    def test_fresh_database_initialization_longer_than_150_seconds_can_finish(self):
        code, started, row, _ = self.run_script(login=240)
        self.assertEqual(code, 0)
        self.assertTrue(started)
        self.assertEqual(row["elapsed"], 240)
        self.assertGreater(row["login"], 120)
        self.assertEqual(row["filter"], 1)

    def test_unreachable_odoo_waits_for_grace_period_then_exits_bounded(self):
        code, started, row, output = self.run_script(login=1000000)
        self.assertEqual(code, 1)
        self.assertFalse(started)
        self.assertEqual(row["elapsed"], self.startup_period())
        self.assertEqual(row["filter"], 0)
        self.assertEqual((row["min_timeout"], row["max_timeout"]), (1, 2))
        self.assertIn("ERROR ", output)

    def test_slow_failed_http_probes_cannot_extend_the_deadline(self):
        code, started, row, _ = self.run_script(login=1000000, request_seconds=2)
        self.assertEqual(code, 1)
        self.assertFalse(started)
        self.assertEqual(row["elapsed"], self.startup_period())

    def test_filter_must_also_be_ready(self):
        code, started, row, _ = self.run_script(filter_ready=1000000, request_seconds=2)
        self.assertEqual(code, 1)
        self.assertFalse(started)
        self.assertEqual(row["elapsed"], self.startup_period())
        self.assertGreater(row["login"], 0)
        self.assertGreater(row["filter"], 0)

    def test_http_error_status_is_never_accepted_as_readiness(self):
        code, started, row, _ = self.run_script(http_failure=1)
        self.assertEqual(code, 1)
        self.assertFalse(started)
        self.assertEqual(row["elapsed"], self.startup_period())

    def test_response_reaching_the_deadline_does_not_start_nginx(self):
        code, started, row, _ = self.run_script(login=self.startup_period(), request_seconds=1)
        self.assertEqual(code, 1)
        self.assertFalse(started)
        self.assertLessEqual(row["elapsed"], self.startup_period())


if __name__ == "__main__":
    unittest.main()
