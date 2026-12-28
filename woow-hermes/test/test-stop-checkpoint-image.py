#!/usr/bin/env python3
"""Stop test for the 0.1.21 state.db hook: start, write, `docker stop -t 60`, look; 20 times.

Docker-only and synthetic: a fresh Docker volume as /opt/data, no network, no HA, no provider.
Each cycle starts the container and waits for the normal boot (image_boot_probe.py), writes one
session through Hermes' own store from a process that ends with os._exit (no close, like the
upstream exit paths), measures the WAL, then runs `docker stop -t 60` (the Supervisor's 60 s stop
timeout) and times it. Every second cycle first SIGKILLs every process holding state.db or its
sidecars, the case that leaves a WAL behind in the field. After each stop a throwaway container
reads the volume: the WAL and -shm left, the rows the PaaS reader sees (immutable=1: main file
only), quick_check, and the hook's copy. Only fixed fields and the hook's own log lines are
printed; other container output is withheld.

Pass: every stop ends before the 60 s KILL; no cycle leaves a WAL with content; the reader sees
every row written so far; quick_check ok; the hook never reports an error; it wrote back at
least once (otherwise this test did not exercise it); logs/woow-state-checkpoint.log has one line
per stop (0.1.22).

Run: python3 test/test-stop-checkpoint-image.py IMAGE [--cycles 20]
"""
import argparse
import datetime
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import uuid

PYTHON = "/opt/hermes/.venv/bin/python"
TAG = "[woow-state-checkpoint]"

WRITER = r'''
import os, sys, uuid, warnings
warnings.simplefilter("ignore")
try:
    from hermes_state import SessionDB
    db = SessionDB()
    sid = "woowstop" + uuid.uuid4().hex[:12]
    db.create_session(sid, source="cli")
    for i in range(int(sys.argv[1])):
        db.append_message(sid, "user", "stop test %d %s" % (i, "x" * 300))
    print("OK " + sid, flush=True)
except BaseException as exc:
    print("ERR " + exc.__class__.__name__, flush=True)
os._exit(0)  # no close: like Hermes' own os._exit paths
'''

KILLER = r'''
import os, signal
family = {os.path.realpath("/opt/data/state.db" + s) for s in ("", "-wal", "-shm")}
ids = set()
for p in family:
    try:
        st = os.stat(p); ids.add((st.st_dev, st.st_ino))
    except FileNotFoundError:
        pass
killed = []
for pid in filter(str.isdigit, os.listdir("/proc")):
    if int(pid) in (1, os.getpid()):
        continue
    try:
        for fd in os.listdir(f"/proc/{pid}/fd"):
            st = os.stat(f"/proc/{pid}/fd/{fd}")
            if (st.st_dev, st.st_ino) in ids:
                os.kill(int(pid), signal.SIGKILL); killed.append(int(pid)); break
    except OSError:
        pass
print(len(killed))
'''

INSPECT = r'''
import json, os, sqlite3
d = "/opt/data"
def size(p):
    try: return os.lstat(p).st_size
    except FileNotFoundError: return None
out = {"wal": size(d + "/state.db-wal"), "shm": size(d + "/state.db-shm"), "db": size(d + "/state.db")}
try:
    c = sqlite3.connect("file:" + d + "/state.db?mode=ro&immutable=1", uri=True)
    out["reader_rows"] = c.execute("SELECT count(*) FROM messages WHERE session_id LIKE 'woowstop%'").fetchone()[0]
    out["quick_check"] = c.execute("PRAGMA quick_check").fetchone()[0]
    c.close()
except Exception as exc:
    out["reader_error"] = exc.__class__.__name__
try:
    m = json.load(open(d + "/.woow-wal-rescue/routine/latest/MANIFEST.json"))
    out["copy_wal"] = m["files"].get("state.db-wal", {}).get("size")
    out["copy_created"] = m["created_utc"]
except Exception:
    out["copy_wal"] = None
out["held"] = os.path.exists(d + "/.woow-wal-rescue/held")
try:  # 0.1.22: one line per stop in logs/
    lines = open(d + "/logs/woow-state-checkpoint.log").read().splitlines()
    out["record_lines"] = len(lines)
    out["record_last"] = lines[-1].split(" ", 2)[-1][:120] if lines else None
except OSError:
    out["record_lines"] = 0
    out["record_last"] = None
print(json.dumps(out))
'''


def docker(*args, check=True, timeout=120):
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        print(f"DOCKER_EXIT {result.returncode} ({args[0]})", flush=True)
        raise RuntimeError("docker operation failed (output withheld)")
    return result


def wait_boot(name, probe):
    deadline = time.monotonic() + 240
    while True:
        if docker("exec", name, PYTHON, "-c", probe, check=False, timeout=20).returncode == 0:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError("normal boot did not complete within 240 s (logs withheld)")
        time.sleep(3)


def hook_lines(name, since):
    result = docker("logs", "--since", since, name, check=False)
    lines = (result.stdout + "\n" + result.stderr).splitlines()
    return [l.strip()[:300] for l in lines if TAG in l or "cont-finish.d/99-woow-state-checkpoint" in l]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--cycles", type=int, default=20)
    ap.add_argument("--messages", type=int, default=40)
    args = ap.parse_args()
    probe = pathlib.Path(__file__).with_name("image_boot_probe.py").read_text()
    name = "ha-stop-" + uuid.uuid4().hex[:12]
    volume = name + "-data"
    results, written, failures = [], 0, []
    with tempfile.TemporaryDirectory(prefix="ha-stop-") as temp:
        options = pathlib.Path(temp, "options.json")
        options.write_text(json.dumps({"dashboard_username": "smoke", "env_vars": [],
                                       "public_url": "http://127.0.0.1:9119"}))
        pathlib.Path(temp).chmod(0o755)
        try:
            docker("volume", "create", volume)
            docker("create", "--name", name, "--network", "none",
                   "-e", "SUPERVISOR_TOKEN=synthetic-ci-only", "-e", "HASSIO_TOKEN=synthetic-ci-only",
                   "--mount", f"type=volume,src={volume},dst=/opt/data",
                   "--mount", f"type=bind,src={options},dst=/data/options.json,readonly",
                   args.image)
            for cycle in range(1, args.cycles + 1):
                forced = cycle % 2 == 0
                row = {"cycle": cycle, "mode": "kill-holders-then-stop" if forced else "stop"}
                t_boot = time.monotonic()
                docker("start", name)
                wait_boot(name, probe)
                row["boot_s"] = round(time.monotonic() - t_boot, 1)
                w = docker("exec", "--user", "10000:10000", "-e", "HERMES_HOME=/opt/data", "-e", "HOME=/opt/data",
                           "-w", "/opt/data", name, PYTHON, "-c", WRITER, str(args.messages), check=False, timeout=120)
                status = (w.stdout.strip().splitlines() or ["ERR no-output"])[-1]
                row["writer"] = "ok" if status.startswith("OK ") else status[:60]
                if status.startswith("OK "):
                    written += args.messages
                pre = json.loads(docker("exec", "--user", "10000:10000", name, PYTHON, "-c",
                                        "import os,json\ntry: print(json.dumps(os.path.getsize('/opt/data/state.db-wal')))\n"
                                        "except FileNotFoundError: print('null')").stdout)
                row["wal_before_stop"] = pre
                if forced:
                    row["killed_holders"] = int(docker("exec", "--privileged", "--user", "0:0", name, PYTHON,
                                                       "-c", KILLER).stdout.strip() or 0)
                since = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                t_stop = time.monotonic()
                docker("stop", "-t", "60", name, timeout=120)
                row["stop_s"] = round(time.monotonic() - t_stop, 2)
                state = json.loads(docker("inspect", "--format", "{{json .State}}", name).stdout)
                row["exit_code"] = state.get("ExitCode")
                row["hook"] = hook_lines(name, since)
                after = json.loads(docker("run", "--rm", "--network", "none", "--user", "10000:10000",
                                          "--mount", f"type=volume,src={volume},dst=/opt/data,readonly",
                                          "--entrypoint", PYTHON, args.image, "-c", INSPECT).stdout)
                row.update({"wal_after": after.get("wal"), "shm_after": after.get("shm"),
                            "reader_rows": after.get("reader_rows"), "rows_written": written,
                            "quick_check": after.get("quick_check"), "copy_wal": after.get("copy_wal"),
                            "held": after.get("held"), "reader_error": after.get("reader_error"),
                            "copy_created": after.get("copy_created"),
                            "record_lines": after.get("record_lines"), "record_last": after.get("record_last")})
                print("CYCLE " + json.dumps(row, sort_keys=True), flush=True)
                results.append(row)
                problems = []
                if row["stop_s"] >= 59.5 or row["exit_code"] == 137:
                    problems.append("stop hit the 60 s KILL")
                if row["wal_after"]:
                    problems.append(f"WAL left: {row['wal_after']} bytes")
                if row["reader_rows"] != written:
                    problems.append(f"reader sees {row['reader_rows']} of {written} rows")
                if row["quick_check"] != "ok":
                    problems.append(f"quick_check {row['quick_check']}")
                if any("error:" in line for line in row["hook"]):
                    problems.append("hook error")
                if row["writer"] != "ok":
                    problems.append(f"writer {row['writer']}")
                if row["record_lines"] != cycle or not str(row["record_last"]).startswith("exit "):
                    problems.append(f"logs/woow-state-checkpoint.log has {row['record_lines']} lines after {cycle} stops")
                if problems:
                    failures.append(f"cycle {cycle}: " + "; ".join(problems))
        finally:
            docker("rm", "-f", name, check=False)
            docker("volume", "rm", "-f", volume, check=False)
    done = sum(any("done: WAL" in line for line in r["hook"]) for r in results)
    # A new routine copy also shows that the hook ran that far (in case its lines miss the log).
    copies = len({r["copy_created"] for r in results if r.get("copy_created")})
    stops = [r["stop_s"] for r in results]
    summary = {"cycles": len(results), "hook_wrote_back": done, "routine_copies_seen": copies,
               "hook_skipped": sum(any("skipped" in l or "not written back" in l for l in r["hook"]) for r in results),
               "wal_left_cycles": sum(bool(r["wal_after"]) for r in results),
               "stop_s_max": max(stops) if stops else None,
               "stop_s_mean": round(sum(stops) / len(stops), 2) if stops else None}
    if len(results) < args.cycles:
        failures.append(f"only {len(results)} of {args.cycles} cycles ran")
    if done == 0:
        failures.append("the hook never wrote back: this run did not exercise it")
    print("SUMMARY " + json.dumps(summary, sort_keys=True), flush=True)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a") as out:
            out.write("### state.db stop test\n\n| cycle | mode | WAL before | stop s | exit | WAL after | reader rows | hook |\n"
                      "|---|---|---|---|---|---|---|---|\n")
            for r in results:
                hook = "; ".join(l.split(TAG, 1)[-1].strip()[:80] for l in r["hook"] if TAG in l) or "-"
                out.write(f"| {r['cycle']} | {r['mode']} | {r['wal_before_stop']} | {r['stop_s']} | {r['exit_code']} | "
                          f"{r['wal_after']} | {r['reader_rows']}/{r['rows_written']} | {hook} |\n")
            out.write(f"\n`{json.dumps(summary, sort_keys=True)}`\n")
    if failures:
        for f in failures:
            print("FAIL " + f, flush=True)
        return 1
    print(f"PASS {len(results)} stops: no WAL left, reader saw every row, hook wrote back {done} times")
    return 0


if __name__ == "__main__":
    sys.exit(main())
