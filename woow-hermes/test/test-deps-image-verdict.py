#!/usr/bin/env python3
"""0.1.23: the candidate image's offline ddgs worker check accepts only a DNS/network error.

test/test-deps-image.py runs Hermes' ddgs search worker in the image with `--network none`. A working
ddgs and primp can only fail there with a network error; anything else (an import error, a program
error inside Hermes' provider or a ddgs engine, "No results found.", results, no envelope, another
exit code) means the install is broken and must fail the candidate job. This test feeds
offline_verdict and main() with made-up worker answers, without Docker:
  * the answer the 0.1.23 candidate really gave in CI (DDGSException: DNSError ... os error 101)
    passes, and so do the other transport errors ddgs wraps the same way;
  * every other answer fails, including program errors that sit next to a network word and any
    exception type name outside the DNS/network list (ZeroDivisionError, UnicodeDecodeError, ...);
  * main() turns a bad worker answer into exit 1 with a FAIL line;
  * --live prints exactly one `LIVE: ok` / `LIVE: fail` line and writes it to $GITHUB_STEP_SUMMARY,
    also when docker itself raises, replacing the default line the workflow wrote first;
  * the workflow runs this test and keeps the live step report-only;
  * the live step's own shell script, run with bash and a fake python3, leaves a LIVE: fail line in
    the summary when the check exits without writing one or is killed before it does."""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import sys
import signal
import tempfile
import textwrap
import time

ADDON = pathlib.Path(__file__).resolve().parent.parent
WORKFLOW = (ADDON.parent / ".github/workflows/publish-hermes-addon-images.yml").read_text()
spec = importlib.util.spec_from_file_location("deps_image", ADDON / "test" / "test-deps-image.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

CI_DNS = ("DDGSException: DNSError: DNSError('error sending request for url (https://html.duckduckgo.com/html/) "
          "> error resolving DNS > io error: Network is unreachable (os error 101)')")


def err(text):
    return {"ok": False, "error": text}


# 1. Accepted: DNS/network errors in the shape ddgs gives them, exit 1.
ACCEPT = [
    (1, err(CI_DNS)),
    (1, err("DDGSException: ConnectError: ConnectError('error sending request for url (https://www.bing.com/) "
            "> client error (Connect) > tcp connect error > Network is unreachable (os error 101)')")),
    (1, err("DDGSException: DNSError: DNSError('dns error: failed to lookup address information: "
            "Temporary failure in name resolution')")),
    (1, err("TimeoutException: TimeoutError('operation timed out')")),
    # primp's DNS timeout, and a primp timeout as TimeoutException(ex) gives it (str, no type name).
    (1, err("DDGSException: DNSTimeoutError: DNSTimeoutError('dns lookup timed out')")),
    (1, err("TimeoutException: operation timed out")),
    # The two answers CI really got on 2026-12-27 (runs 52180606781 and 52184242298).
    (1, err("DDGSException: DNSError: DNSError('error sending request for url "
            "(https://www.mojeek.com/search?q=Home+Assistant) > error resolving DNS > io error: "
            "Network is unreachable (os error 101)')")),
    (1, err("DDGSException: DNSError: DNSError('error sending request for url (https://www.google.com/wml/"
            "search?q=Home+Assistant&sca_esv=1&filter=1&start=0&hl=en-US&lr=lang_en&cr=countryUS) > error "
            "resolving DNS > io error: Network is unreachable (os error 101)')")),
]
for rc, env in ACCEPT:
    verdict = mod.offline_verdict(rc, env)
    assert verdict is None, (env, verdict)

# 2. Refused: everything else, each for its own reason.
REFUSE = [
    (1, None, "no JSON envelope"),
    (1, "not a dict", "no JSON envelope"),
    (0, {"ok": True, "results": [{"url": "https://example.org"}]}, "without a network"),
    (0, {"ok": True, "results": []}, "without a network"),
    (1, {"ok": False}, "empty"),
    (1, err(""), "empty"),
    (1, err("ModuleNotFoundError: No module named 'ddgs'"), "import or program error"),
    (1, err("ModuleNotFoundError: No module named 'primp'"), "import or program error"),
    (1, err("ImportError: cannot import name 'DDGS' from 'ddgs' (unknown location)"), "import or program error"),
    (1, err("ImportError: libssl.so.3: cannot open shared object file"), "import or program error"),
    (1, err("AttributeError: module 'primp' has no attribute 'Client'"), "import or program error"),
    (1, err("TypeError: _run_ddgs_search() takes 1 positional argument but 2 were given"),
     "import or program error"),
    (1, err("NameError: name 'DDGS' is not defined"), "import or program error"),
    (1, err("KeyError: 'href'"), "import or program error"),
    (1, err("ValueError: invalid literal for int() with base 10: 'x'"), "import or program error"),
    # ddgs re-raises an engine's own bug without its type name.
    (1, err("DDGSException: 'NoneType' object has no attribute 'xpath'"), "import or program error"),
    (1, err("DDGSException: 'NoneType' object is not subscriptable"), "import or program error"),
    # A program error next to a network word still fails.
    (1, err("DDGSException: AttributeError: 'Client' object has no attribute 'request' (DNSError)"),
     "import or program error"),
    (1, err("RuntimeError: Network is unreachable"), "import or program error"),
    (1, err("DDGSException: No results found."), "names no DNS/network failure"),
    (1, err("DDGSException: query is mandatory."), "names no DNS/network failure"),
    (1, err("RatelimitException: 202 Ratelimit"), "not a ddgs network error"),
    (1, err("OSError: [Errno 101] Network is unreachable"), "not a ddgs network error"),
    (1, err("PermissionError: [Errno 13] Permission denied: '/opt/hermes/plugins'"), "not a ddgs network error"),
    (2, err("invalid request: Expecting value: line 1 column 1 (char 0)"), "not a ddgs network error"),
    (3, err("test_hook refused (hooks not enabled)"), "not a ddgs network error"),
    # Any exception type name outside the DNS/network list fails, even next to a network word.
    (1, err("DDGSException: ZeroDivisionError('division by zero'); last: DNSError('error resolving DNS')"),
     "outside the DNS/network list"),
    (1, err("DDGSException: UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff; read timed out"),
     "outside the DNS/network list"),
    (1, err("DDGSException: PrimpError: PrimpError('error resolving DNS')"), "outside the DNS/network list"),
    (1, err("DDGSException: StatusError: StatusError('503 Service Unavailable') Connection refused"),
     "outside the DNS/network list"),
    (1, err("DDGSException: JSONDecodeError: Expecting value; DNSError"), "outside the DNS/network list"),
    (1, err("DDGSException: ConnectionResetError: Connection refused"), "outside the DNS/network list"),
    (1, err("DDGSException: RatelimitException: 202 Ratelimit; DNSError"), "outside the DNS/network list"),
    (1, err("TimeoutException: OSError(101, 'Network is unreachable') timed out"), "outside the DNS/network list"),
    (1, err("DDGSException: BingEngineException: timed out"), "outside the DNS/network list"),
    (1, err("DDGSException: MemoryError: DNSError"), "outside the DNS/network list"),
    (2, err(CI_DNS), "exited 2"),
    (0, err(CI_DNS), "exited 0"),
]
for rc, env, why in REFUSE:
    verdict = mod.offline_verdict(rc, env)
    assert verdict and why in verdict, (env, rc, verdict, why)


# 3. main() offline with a fake docker: the worker answer decides the exit code.
def fake_docker(worker_rc, worker_out):
    def docker(*args, stdin=None, timeout=180):
        joined = " ".join(args)
        if "_search_worker.py" in joined:
            return subprocess.CompletedProcess(args, worker_rc, worker_out, "")
        if "check-deps.py" in joined:
            return subprocess.CompletedProcess(args, 0, "ok: click 8.5.0, ddgs 9.16.0, lxml 6.1.3, primp 2.0.2\n", "")
        if "/bin/bash" in args:
            return subprocess.CompletedProcess(args, 0, "Usage: ddgs [OPTIONS] COMMAND [ARGS]...\n", "")
        if "du -sb" in joined:
            return subprocess.CompletedProcess(args, 0, "no /root/.cache\n", "")
        return subprocess.CompletedProcess(args, 0, "", "")
    return docker


def run_main(argv, docker):
    mod.docker = docker
    out = io.StringIO()
    old = sys.argv
    sys.argv = ["test-deps-image.py", *argv]
    try:
        with contextlib.redirect_stdout(out):
            rc = mod.main()
    finally:
        sys.argv = old
    return rc, out.getvalue()


rc, out = run_main(["img"], fake_docker(1, json.dumps(err(CI_DNS)) + "\n"))
assert rc == 0 and "deps image: ok" in out, out
for env in (err("ModuleNotFoundError: No module named 'ddgs'"),
            err("AttributeError: module 'primp' has no attribute 'Client'"),
            err("DDGSException: No results found.")):
    rc, out = run_main(["img"], fake_docker(1, json.dumps(env) + "\n"))
    assert rc == 1 and "FAIL:" in out and "deps image: ok" not in out, (env, out)
rc, out = run_main(["img"], fake_docker(1, "Traceback (most recent call last):\n"))
assert rc == 1 and "FAIL: Hermes' ddgs worker printed no JSON envelope" in out, out

# 4. --live: one LIVE line, in stdout and the job summary, on success, on failure and on a crash.
with tempfile.TemporaryDirectory() as tmp:
    path = pathlib.Path(tmp) / "summary.md"
    os.environ["GITHUB_STEP_SUMMARY"] = str(path)
    hits = {"ok": True, "results": [{"url": "https://en.wikipedia.org/wiki/Home_Assistant"},
                                    {"url": "https://www.home-assistant.io/"}]}
    cases = [
        (fake_docker(0, json.dumps(hits) + "\n"), 0, "LIVE: ok, 2 results from en.wikipedia.org, www.home-assistant.io"),
        (fake_docker(1, json.dumps(err("DDGSException: 202 Ratelimit")) + "\n"), 1, "LIVE: fail, no results"),
        (fake_docker(0, json.dumps({"ok": True, "results": []}) + "\n"), 1, "LIVE: fail, ok envelope with 0 results"),
        (fake_docker(1, ""), 1, "LIVE: fail, no results"),
    ]

    def boom(*args, **kwargs):
        raise subprocess.TimeoutExpired(["docker"], 120)
    cases.append((boom, 1, "LIVE: fail, TimeoutExpired"))
    default_md = "### Live ddgs search (report only; read before a release)\n\n`LIVE: fail, default`\n\n"
    for docker, want_rc, want in cases:
        path.write_text(default_md)
        rc, out = run_main(["img", "--live"], docker)
        lines = [line for line in out.splitlines() if line.startswith("LIVE: ")]
        assert rc == want_rc and len(lines) == 1 and lines[0].startswith(want), (want, out)
        written = path.read_text()
        assert f"`{lines[0]}`" in written and "read before a release" in written, written
        assert "LIVE: fail, default" not in written and written.count("`LIVE: ") == 1, written
        assert ("::warning" in out) == bool(want_rc), out
    del os.environ["GITHUB_STEP_SUMMARY"]
    rc, out = run_main(["img", "--live"], fake_docker(0, json.dumps(hits) + "\n"))
    assert rc == 0 and out.startswith("LIVE: ok"), out

# 5. The workflow runs this test, the blocking offline check, and the live step only reports.
assert "python3 test/test-deps-image-verdict.py" in WORKFLOW
assert "run: python3 hermes/test/test-deps-image.py ha-hermes-candidate:smoke\n" in WORKFLOW
before, after = WORKFLOW.split("      - name: Live ddgs search", 1)
live_step = after.split("- name:", 1)[0]
live_comment = before.rsplit("ha-hermes-candidate:smoke\n", 1)[1]
assert "continue-on-error: true" in live_step and "--live" in live_step, live_step
assert "LIVE: ok" in live_comment and "LIVE: fail" in live_comment, "the step comment must say which line to read"

# 6. The live step's shell script itself, as GitHub runs it (bash -eo pipefail), with a fake python3:
#    exit without writing, exit 0 without writing, killed while running, and a normal LIVE: ok.
script = textwrap.dedent(live_step.split("run: |\n", 1)[1])
assert "\n" in script and "python3 hermes/test/test-deps-image.py" in script, script
FAKES = {
    "silent-fail": "exit 1",
    "silent-ok": "exit 0",
    "hang": "sleep 30",
    "ok": 'printf "%s\\n\\n\\`%s\\`\\n\\n" "### Live ddgs search (report only; read before a release)" '
          '"LIVE: ok, 1 results from a.example" > "$GITHUB_STEP_SUMMARY"; echo "LIVE: ok, 1 results from a.example"',
}
with tempfile.TemporaryDirectory() as tmp:
    tmp = pathlib.Path(tmp)
    (tmp / "step.sh").write_text(script)
    (tmp / "bin").mkdir()
    for name, body in FAKES.items():
        (tmp / "bin" / "python3").write_text(f"#!/bin/bash\n{body}\n")
        (tmp / "bin" / "python3").chmod(0o755)
        summary_path = tmp / f"summary-{name}.md"
        summary_path.write_text("")
        env = dict(os.environ, PATH=f"{tmp / 'bin'}:{os.environ['PATH']}", GITHUB_STEP_SUMMARY=str(summary_path))
        proc = subprocess.Popen(["bash", "--noprofile", "--norc", "-eo", "pipefail", str(tmp / "step.sh")],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                start_new_session=True)
        if name == "hang":
            for _ in range(100):  # the default line is written before python3 starts
                if "LIVE: fail" in summary_path.read_text():
                    break
                time.sleep(0.05)
            time.sleep(0.2)
            os.killpg(proc.pid, signal.SIGKILL)  # what a step timeout ends with
        out, _ = proc.communicate(timeout=20)
        written = summary_path.read_text()
        live_lines = [line for line in written.splitlines() if "LIVE: " in line]
        assert len(live_lines) == 1, (name, written)
        assert "read before a release" in written, (name, written)
        if name == "ok":
            assert proc.returncode == 0 and "`LIVE: ok, 1 results from a.example`" in written, (name, out, written)
            assert "::warning" not in out and "LIVE: ok" in out, (name, out)
        else:
            assert proc.returncode != 0 and live_lines[0].startswith("`LIVE: fail, "), (name, out, written)
            if name != "hang":
                assert "::warning title=Live ddgs search::LIVE: fail" in out, (name, out)
                assert any(line.startswith("LIVE: fail, ") for line in out.splitlines()), (name, out)
                assert "--- job summary written by this step:" in out, (name, out)

print(f"deps image verdict: ok ({len(ACCEPT)} accepted, {len(REFUSE)} refused, main, --live and the live step script checked)")
