#!/usr/bin/env python3
"""0.1.22: the Docker HEALTHCHECK gives a slow start grace from the Supervisor watchdog, and only that.

What the Supervisor does (home-assistant/supervisor, read at 2fe5dc97 of 2026-12-24 and the same in
2024.06.0 / 2025.06.0):
  * misc/tasks.py `_watchdog_app_application`, every RUN_WATCHDOG_APP_APPLICATION = 120 s: skips an
    app whose state is not STARTED; otherwise checks `watchdog` (here a TCP connect to 9119); the
    first miss only warns, the second miss in a row restarts the app.
  * apps/app.py: container RUNNING -> STARTUP if the image has a health check, else STARTED at once;
    HEALTHY or UNHEALTHY -> STARTED. `watchdog_container` restarts on UNHEALTHY (and FAILED/STOPPED)
    when the watchdog is on.
So without a health check, a start that opens 9119 only after 120-240 s can be restarted in the
middle (JZN 2026-12-27, about 140 s, restarted once), and after 240 s always is.

This test reads the HEALTHCHECK from the Dockerfile, checks that the probe is the watchdog's own check,
and replays both rules on a timeline for every phase of the 120 s timer: slow starts are left alone,
a start that never opens 9119 and a Dashboard that dies later are still restarted, and an add-on that
is up is never restarted sooner than the TCP watchdog alone would."""
import pathlib
import re

ADDON = pathlib.Path(__file__).resolve().parent.parent
DOCKERFILE = (ADDON / "Dockerfile").read_text()
CONFIG = (ADDON / "config.yaml").read_text()
APP_WATCHDOG_PERIOD = 120  # RUN_WATCHDOG_APP_APPLICATION
SUPERVISOR_STARTUP_TIMEOUT = 120  # apps/app.py STARTUP_TIMEOUT: only a log line and the boot stage wait


def seconds(value):
    m = re.fullmatch(r"(\d+)(s|m)", value)
    assert m, value
    return int(m.group(1)) * (60 if m.group(2) == "m" else 1)


# 1. One HEALTHCHECK, exec form, a TCP connect to the port the watchdog checks.
checks = re.findall(r"^HEALTHCHECK\s+(.*?)\s+CMD\s+(\[.*?\])\s*$", DOCKERFILE.replace("\\\n", " "), re.M)
assert len(checks) == 1, checks
flags_text, cmd = checks[0]
flags = dict(re.findall(r"--([a-z-]+)=(\S+)", flags_text))
assert set(flags) == {"start-period", "start-interval", "interval", "timeout", "retries"}, flags
watchdog = re.search(r'^watchdog: "tcp://\[HOST\]:\[PORT:(\d+)\]"$', CONFIG, re.M)
assert watchdog, "config.yaml watchdog must stay a TCP check"
port = watchdog.group(1)
assert cmd == f'["/bin/bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/{port}"]', cmd
assert re.search(r"^\s+HERMES_DASHBOARD_HOST=0\.0\.0\.0 \\$", DOCKERFILE, re.M)  # 127.0.0.1 reaches it
assert re.search(rf"^\s+HERMES_DASHBOARD_PORT={port} \\$", DOCKERFILE, re.M)
options = (ADDON / "rootfs/etc/cont-init.d/00-woow-options").read_text()
assert "HERMES_DASHBOARD_HOST|HERMES_DASHBOARD_PORT" in options  # members cannot move it (env_vars reserved)

START_PERIOD = seconds(flags["start-period"])
START_INTERVAL = seconds(flags["start-interval"])
INTERVAL = seconds(flags["interval"])
TIMEOUT = seconds(flags["timeout"])
RETRIES = int(flags["retries"])

# 2. The numbers.
# Longest legitimate start we know of: the upstream default-plugins ensure (300 s timeout) plus
# 035-woow-first-config waiting up to 180 s for the background pass, before the Dashboard starts.
first_config = (ADDON / "rootfs/etc/cont-init.d/035-woow-first-config").read_text()
wait_default = int(re.search(r"WAIT_S=\$\{WOOW_FIRST_CONFIG_WAIT:-(\d+)\}", first_config).group(1))
assert START_PERIOD >= 300 + wait_default, (START_PERIOD, wait_default)
# A start that never opens the port is still restarted, within 15 minutes.
assert START_PERIOD + INTERVAL * RETRIES <= 15 * 60
# Once up, the health check is not stricter than the TCP watchdog (restart after 120-240 s down).
assert INTERVAL * RETRIES >= APP_WATCHDOG_PERIOD
assert TIMEOUT < INTERVAL and START_INTERVAL <= INTERVAL


def simulate(up_at, down_at=None, back_at=None, healthcheck=True, phase=0.0, start_interval=True, horizon=3600.0):
    """First restart time (None if none) of a container started at 0 whose port answers from up_at on,
    except from down_at until back_at (never back if None), under the two Supervisor rules above and
    Docker's health rules (failures in the start period do not count; the first success ends it;
    RETRIES failures in a row after that mean unhealthy)."""
    def answers(t):
        if up_at is None or t < up_at:
            return False
        return down_at is None or t < down_at or (back_at is not None and t >= back_at)

    events = []
    if healthcheck:
        t, step = 0.0, (START_INTERVAL if start_interval else INTERVAL)
        while t <= horizon:
            t += step
            events.append((t, "probe"))
            if t >= START_PERIOD:
                step = INTERVAL
    t = phase
    while t <= horizon:
        events.append((t, "watchdog"))
        t += APP_WATCHDOG_PERIOD
    events.sort()
    health, started, fails, misses = "starting", not healthcheck, 0, 0
    for t, kind in events:
        if kind == "probe":
            if answers(t):
                health, fails = "healthy", 0
                started = True
            elif health == "healthy" or t >= START_PERIOD:
                fails += 1
                if fails >= RETRIES:
                    return t  # UNHEALTHY -> watchdog_container restarts
        elif started:
            if answers(t):
                misses = 0
            else:
                misses += 1
                if misses == 2:
                    return t
    return None


phases = [p * 2.5 for p in range(48)]
# 3. Today (no health check): a 140 s start is restarted for some timer phases, a 250 s start always.
assert any(simulate(140, healthcheck=False, phase=p) for p in phases)
assert all(simulate(250, healthcheck=False, phase=p) for p in phases)
# 4. With the health check: no restart for slow starts up to the start period, with or without
#    --start-interval support in the Docker engine (older engines probe at --interval meanwhile).
for up in (30, 80, 140, 240, 400, 590):
    for p in phases:
        for si in (True, False):
            assert simulate(up, phase=p, start_interval=si) is None, (up, p, si)
# 5. A start that never opens 9119 is still restarted, after the start period and within 15 minutes.
for p in phases:
    t = simulate(None, phase=p)
    assert t is not None and START_PERIOD <= t <= 15 * 60, (p, t)
# 6. Up at 140 s, the Dashboard dies at 1000 s for good: restarted within 4.5 minutes (TCP watchdog
#    alone: 2-4 minutes, and it still applies).
for p in phases:
    t = simulate(140, down_at=1000, phase=p)
    assert t is not None and t <= 1000 + 2 * APP_WATCHDOG_PERIOD + INTERVAL, (p, t)
# 7. An outage shorter than the TCP watchdog's own minimum (two misses 120 s apart) restarts nothing:
#    the health check is not stricter than the watchdog once the add-on is up.
for p in phases:
    for gap in (20, 60, APP_WATCHDOG_PERIOD - 5):
        assert simulate(140, down_at=1000, back_at=1000 + gap, phase=p) is None, (p, gap)

print(f"watchdog health: ok (start period {START_PERIOD} s, probe every {INTERVAL} s x {RETRIES}; "
      f"stuck start restarted at <= {START_PERIOD + INTERVAL * RETRIES} s)")
