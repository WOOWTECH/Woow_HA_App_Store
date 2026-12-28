#!/usr/bin/env python3
"""0.1.23 pinned ddgs dependencies, on the built image (Docker only).

Default (no network, blocking in CI):
1. deps/check-deps.py with the image's own Python as root: ddgs, primp and what they need are the
   pinned versions, once each, and /root/.cache/uv does not exist.
2. The ddgs CLI the install puts next to the packages starts (`ddgs --help`).
3. Hermes' own ddgs search worker (plugins/web/ddgs/_search_worker.py, the child process Hermes runs
   for every web search when `web.search_backend` is ddgs), as the hermes account, imports ddgs and
   primp from the image: without a network it must fail the way only a working ddgs can, with a
   DNS/network error (see offline_verdict). Every other answer fails the check: an import error, a
   program error (AttributeError, TypeError, ...), any exception type name outside the DNS/network
   list (KNOWN_TYPES), "No results found.", results, no envelope.
4. Sizes: the ddgs install layer and the contents of /root/.cache (none) are printed.

--live (network, informational in CI): the same worker runs one real search ("Home Assistant",
3 results). It prints exactly one line starting `LIVE: ok` or `LIVE: fail`, also into the job
summary ($GITHUB_STEP_SUMMARY, replacing the LIVE: fail default the workflow writes there first) and,
on fail, as a warning annotation. DuckDuckGo and the other
engines ddgs asks may refuse runner addresses, so CI does not block on it; read that line before a
release.

Run: python3 test/test-deps-image.py IMAGE [--live]
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import urllib.parse

ADDON = pathlib.Path(__file__).resolve().parent.parent
PY = "/opt/hermes/.venv/bin/python3"
# What the worker answers without a network when ddgs and primp work. The worker reports
# `{type(exc).__name__}: {exc}` and exits 1; ddgs' HttpClient wraps every primp transport error as
# DDGSException("<PrimpError>: <repr>") (TimeoutException for primp timeouts), and when every engine
# failed _search_sync raises the last engine error again with the same type. With --network none the
# 0.1.23 candidate answered:
#   DDGSException: DNSError: DNSError('error sending request for url (https://html.duckduckgo.com/html/)
#   > error resolving DNS > io error: Network is unreachable (os error 101)')
OFFLINE_TYPES = ("DDGSException", "TimeoutException")
NETWORK = re.compile(r"DNSError|error resolving DNS|Network is unreachable|os error 101|name resolution"
                     r"|Name or service not known|ConnectError|Connection refused|ConnectionError|timed out"
                     r"|TimeoutError")
# A program error anywhere in the message fails, even next to a network word: ddgs re-raises an
# engine's own bug as DDGSException(<message without the type>), and Python's own errors name
# themselves.
PROGRAM_ERRORS = re.compile(r"ModuleNotFoundError|ImportError|No module named|cannot import name"
                            r"|AttributeError|has no attribute|TypeError|NameError|is not defined|KeyError"
                            r"|IndexError|ValueError|SyntaxError|AssertionError|RuntimeError"
                            r"|NotImplementedError|UnboundLocalError|RecursionError|Traceback|not subscriptable"
                            r"|not callable|NoneType")
# Every exception type name in the message must be one of these: ddgs' two wrappers and primp's
# transport errors for a missing network (primp 2.0.2 __init__.pyi: DNSError, DNSTimeoutError,
# ConnectError, TimeoutError). Any other `...Error` / `...Exception` name (ZeroDivisionError,
# UnicodeDecodeError, PrimpError, StatusError, OSError, ...) fails, even next to a network word.
KNOWN_TYPES = frozenset(OFFLINE_TYPES + ("DNSError", "DNSTimeoutError", "ConnectError", "TimeoutError"))
TYPE_NAMES = re.compile(r"\b[A-Za-z_]\w*(?:Error|Exception)\b")
QUERY = {"query": "Home Assistant", "safe_limit": 3}
SUMMARY_TITLE = "### Live ddgs search (report only; read before a release)"


def docker(*args, stdin=None, timeout=180):
    return subprocess.run(["docker", *args], input=stdin, capture_output=True, text=True, timeout=timeout)


def worker(image, network):
    # As Hermes runs it: its venv Python, cwd /opt/hermes, `plugins` importable through PYTHONPATH.
    return docker("run", "--rm", "-i", "--network", network, "--user", "10000:10000",
                  "--security-opt", "no-new-privileges", "--memory", "512m", "--pids-limit", "64",
                  "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONPATH=/opt/hermes", "-w", "/opt/hermes",
                  "--entrypoint", PY, image, "plugins/web/ddgs/_search_worker.py",
                  stdin=json.dumps(QUERY), timeout=120)


def envelope(result):
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        return None


def offline_verdict(returncode, env):
    """None when the no-network worker answer is a DNS/network error, else why it is not."""
    if not isinstance(env, dict):
        return "Hermes' ddgs worker printed no JSON envelope"
    if env.get("ok") or env.get("results"):
        return "the worker answered ok (or results) without a network"
    error = env.get("error")
    if not isinstance(error, str) or not error:
        return "the worker's error is empty"
    if PROGRAM_ERRORS.search(error):
        return f"the worker failed with an import or program error, not a network error: {error[:200]!r}"
    kind = error.split(":", 1)[0]
    if kind not in OFFLINE_TYPES:
        return f"the worker's error is a {kind}, not a ddgs network error ({'/'.join(OFFLINE_TYPES)})"
    unknown = sorted(set(TYPE_NAMES.findall(error)) - KNOWN_TYPES)
    if unknown:
        return (f"the worker's error names an exception type outside the DNS/network list "
                f"({', '.join(sorted(KNOWN_TYPES))}): {', '.join(unknown)} in {error[:200]!r}")
    if not NETWORK.search(error):
        return f"the worker's error names no DNS/network failure: {error[:200]!r}"
    if returncode != 1:
        return f"the worker exited {returncode}, not 1 (its search-error exit)"
    return None


def summary(line):
    # Replaces the step's summary: the workflow writes a `LIVE: fail` default there before this runs,
    # so a crash or kill before this point still leaves a LIVE: fail line, and this one replaces it.
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"{SUMMARY_TITLE}\n\n`{line}`\n\n")


def live(image):
    try:
        r = worker(image, "bridge")
        env = envelope(r)
        if not env or not env.get("ok"):
            detail = (env or {}).get("error", r.stdout[-300:] or r.stderr[-300:])
            line, rc = f"LIVE: fail, no results (exit {r.returncode}): {detail!r}", 1
        else:
            hosts = [urllib.parse.urlsplit(hit.get("url", "")).hostname for hit in env.get("results", [])]
            if hosts:
                line, rc = f"LIVE: ok, {len(hosts)} results from {', '.join(map(str, hosts))}", 0
            else:
                line, rc = "LIVE: fail, ok envelope with 0 results", 1
    except Exception as exc:  # a docker timeout or a missing image still ends with one LIVE line
        line, rc = f"LIVE: fail, {type(exc).__name__}: {exc}", 1
    line = line.replace("\n", " ")
    print(line)
    summary(line)
    if rc:
        print(f"::warning title=Live ddgs search::{line}")
    return rc


def main():
    image = sys.argv[1]
    if "--live" in sys.argv[2:]:
        return live(image)

    failures = []
    r = docker("run", "--rm", "--network", "none", "--user", "0:0", "-e", "PYTHONDONTWRITEBYTECODE=1",
               "-v", f"{ADDON / 'deps'}:/deps:ro", "--entrypoint", PY, image,
               "-I", "/deps/check-deps.py", "--forbid", "/root/.cache/uv")
    print("check-deps: " + (r.stdout + r.stderr).strip())
    if r.returncode:
        failures.append("check-deps.py failed in the image")

    r = docker("run", "--rm", "--network", "none", "--user", "10000:10000", "--entrypoint", "/bin/bash", image,
               "-c", f'"$({PY} -c "import site; print(site.getsitepackages()[0])")/bin/ddgs" --help')
    print(f"ddgs --help: exit {r.returncode}, {r.stdout.splitlines()[0] if r.stdout else r.stderr[-200:]!r}")
    if r.returncode or "Usage" not in r.stdout:
        failures.append("the ddgs CLI does not start")

    r = worker(image, "none")
    env = envelope(r)
    print(f"worker (no network): exit {r.returncode}, envelope {json.dumps(env)[:300] if env else None}")
    verdict = offline_verdict(r.returncode, env)
    if verdict:
        failures.append(verdict)

    r = docker("run", "--rm", "--network", "none", "--user", "0:0", "--entrypoint", "/bin/sh", image, "-c",
               "du -sb /root/.cache 2>/dev/null || echo 'no /root/.cache'")
    print("root cache: " + r.stdout.strip())
    r = docker("history", "--no-trunc", "--format", "{{.Size}}\t{{.CreatedBy}}", image)
    for line in r.stdout.splitlines():
        if "woow-deps" in line:
            size, created = line.split("\t", 1)
            print(f"layer {size}: {created[-110:]}")

    for failure in failures:
        print("FAIL:", failure)
    if failures:
        return 1
    print("deps image: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
