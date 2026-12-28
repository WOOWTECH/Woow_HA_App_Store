#!/usr/bin/env python3
"""0.1.22 start-up health check, on the built image (Docker only, no network, no HA).

1. The image's own Config.Healthcheck is the one test-watchdog-health.py checks in the Dockerfile.
2. Normal boot with the image's own timings: Docker reports "starting" while the Dashboard (9119) is
   not open yet (the Supervisor keeps the add-on in "startup" then, and its TCP watchdog skips it) and
   "healthy" once it is (the add-on becomes "started").
3. A container that never opens 9119 (entrypoint replaced by sleep; the image's probe, shorter timings
   via docker run flags) turns "unhealthy", the state the Supervisor's container watchdog restarts on.
Container output is captured and never printed.

Run: python3 test/test-healthcheck-image.py IMAGE
"""
import json
import pathlib
import subprocess
import sys
import tempfile
import time
import uuid

EXPECTED_TEST = ["CMD", "/bin/bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/9119"]
NS = 1_000_000_000


def docker(*args, check=True, timeout=120):
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        print(f"DOCKER_EXIT {result.returncode} ({args[0]})", flush=True)
        raise RuntimeError("docker operation failed (output withheld)")
    return result


def health(name):
    state = json.loads(docker("inspect", "--format", "{{json .State}}", name).stdout)
    return (state.get("Health") or {}).get("Status"), state.get("Running")


def port_open(name):
    return docker("exec", name, "/bin/bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/9119", check=False,
                  timeout=20).returncode == 0


def main():
    image = sys.argv[1]
    failures = []
    hc = json.loads(docker("image", "inspect", "--format", "{{json .Config.Healthcheck}}", image).stdout)
    print("HEALTHCHECK " + json.dumps(hc, sort_keys=True), flush=True)
    want = {"Test": EXPECTED_TEST, "StartPeriod": 600 * NS, "StartInterval": 5 * NS, "Interval": 30 * NS,
            "Timeout": 10 * NS, "Retries": 6}
    for key, value in want.items():
        if (hc or {}).get(key) != value:
            failures.append(f"image Healthcheck {key} = {(hc or {}).get(key)!r}, expected {value!r}")

    name = "ha-health-" + uuid.uuid4().hex[:12]
    stuck = name + "-stuck"
    with tempfile.TemporaryDirectory(prefix="ha-health-") as temp:
        options = pathlib.Path(temp, "options.json")
        options.write_text(json.dumps({"dashboard_username": "smoke", "env_vars": [],
                                       "public_url": "http://127.0.0.1:9119"}))
        pathlib.Path(temp).chmod(0o755)
        try:
            # 2. Normal boot, the image's timings.
            docker("run", "-d", "--name", name, "--network", "none",
                   "-e", "SUPERVISOR_TOKEN=synthetic-ci-only", "-e", "HASSIO_TOKEN=synthetic-ci-only",
                   "--mount", f"type=bind,src={options},dst=/data/options.json,readonly", image)
            t0 = time.monotonic()
            seen, opened_at, healthy_at, closed_but_healthy = [], None, None, False
            while time.monotonic() - t0 < 300:
                status, running = health(name)
                is_open = port_open(name)
                if not seen or seen[-1] != (status, is_open):
                    seen.append((status, is_open))
                    print(f"T+{time.monotonic() - t0:5.1f}s health={status} running={running} port9119={is_open}", flush=True)
                if is_open and opened_at is None:
                    opened_at = time.monotonic() - t0
                if status == "healthy":
                    healthy_at = time.monotonic() - t0
                    break
                if status == "healthy" and not is_open:
                    closed_but_healthy = True
                if not running or status == "unhealthy":
                    break
                time.sleep(1)
            if not seen or seen[0] != ("starting", False):
                failures.append(f"first state {seen[:1]}, expected starting with 9119 closed")
            if healthy_at is None:
                failures.append(f"never healthy within 300 s (states {seen})")
            elif opened_at is None or healthy_at - opened_at > 15:
                failures.append(f"healthy at {healthy_at:.0f} s, 9119 open at {opened_at}")
            if closed_but_healthy or any(s == "healthy" and not o for s, o in seen):
                failures.append("healthy while 9119 was closed")
            print(f"NORMAL opened_at={opened_at} healthy_at={healthy_at}", flush=True)

            # 3. Never opens 9119: the image's probe, short timings.
            docker("run", "-d", "--name", stuck, "--network", "none", "--entrypoint", "sleep",
                   "--health-start-period=3s", "--health-interval=1s", "--health-retries=3", "--health-timeout=2s",
                   image, "120")
            t1 = time.monotonic()
            status = None
            while time.monotonic() - t1 < 60:
                status, running = health(stuck)
                if status == "unhealthy" or not running:
                    break
                time.sleep(1)
            test = json.loads(docker("inspect", "--format", "{{json .Config.Healthcheck.Test}}", stuck).stdout)
            print(f"STUCK health={status} after {time.monotonic() - t1:.0f} s; probe {test == EXPECTED_TEST}", flush=True)
            if status != "unhealthy":
                failures.append(f"a container that never opens 9119 is {status}, expected unhealthy")
            if test != EXPECTED_TEST:
                failures.append("stuck container did not keep the image's probe")
        finally:
            docker("rm", "-f", "-v", name, stuck, check=False)
    if failures:
        for f in failures:
            print("FAIL " + f, flush=True)
        return 1
    print("PASS health: starting while 9119 is closed, healthy once it opens, unhealthy if it never does")
    return 0


if __name__ == "__main__":
    sys.exit(main())
