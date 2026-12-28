#!/usr/bin/env python3
"""cont-init.d/035-woow-first-config: the one-time config writes run before any service (r19 F6, 0.1.22).

`hermes tools enable` / `hermes config set` rewrite the whole config.yaml without a version check, so
run while the Dashboard is up they can drop a plugin a member just enabled. The cont-init does the
same writes before the services start. This test keeps it in step with woow-provision and the
service's defaults, checks it runs in the cont-init stage after the options/.env steps, and runs it
against a fake `hermes` that, like the real one in the image, prints an "install out of sync (pnpm)"
notice on stderr on every call (fresh start, second start, member who already has the add-on,
failures, member value kept). It also runs the service's own set_default against that fake, and the
real wait code against a fake installer child and a fake installer lock."""
import json, os, pathlib, re, stat, subprocess, sys, tempfile, time

ADDON = pathlib.Path(__file__).resolve().parent.parent
ROOT = ADDON / "rootfs"
SCRIPT = ROOT / "etc/cont-init.d/035-woow-first-config"
PROVISION = (ROOT / "usr/local/bin/woow-provision").read_text()
RUN = (ROOT / "etc/s6-overlay/s6-rc.d/woow-provision/run").read_text()
TEXT = SCRIPT.read_text()


def loop_items(text: str, var: str) -> list[str]:
    m = re.search(rf"for {var} in ([^;]+); do", text)
    assert m, f"no 'for {var} in ...' loop"
    return m.group(1).split()


def defaults(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip().startswith("set_default ")]


# 1. Same commands, stamp and defaults as the post-start service.
assert loop_items(TEXT, "t") == loop_items(PROVISION, "t") == ["video", "context_engine"]
assert loop_items(TEXT, "p") == loop_items(PROVISION, "p") == ["disk-cleanup", "security-guidance"]
assert 'POLICY_STAMP="$DATA/.woow-policy-v1"' in TEXT and 'POLICY_STAMP="$DATA/.woow-policy-v1"' in PROVISION
assert defaults(TEXT) == defaults(RUN) and len(defaults(RUN)) == 4, (defaults(TEXT), defaults(RUN))
# browser.backend is gone from Hermes (config v52): no default for it any more.
assert "browser.backend" not in "\n".join(defaults(TEXT) + defaults(RUN))
# Both read `config get` from stdout only: its stderr carries the pnpm notice (0.1.21 and earlier read
# that notice as a value, so the five defaults were never written).
for name, text in (("035-woow-first-config", TEXT), ("woow-provision/run", RUN)):
    assert 'current=$(hermes_cli config get "$1" 2>/dev/null)' in text, name
    assert "config get \"$1\" 2>&1" not in text, name

# 2. A cont-init (runs before every s6-rc service, so before the Dashboard), after the options and
#    .env steps, executable in the image, and never fatal (S6_BEHAVIOUR_IF_STAGE2_FAILS=2 stops the add-on).
names = sorted(p.name for p in (ROOT / "etc/cont-init.d").iterdir())
assert names.index("035-woow-first-config") > names.index("03-woow-dotenv") > names.index("00-woow-options")
assert sorted(["01-hermes-setup", "02-reconcile-profiles", "035-woow-first-config"])[-1] == "035-woow-first-config"
assert SCRIPT.stat().st_mode & stat.S_IXUSR
dockerfile = (ADDON / "Dockerfile").read_text().replace("\\\n", " ")
assert "/etc/cont-init.d/035-woow-first-config" in dockerfile.split("RUN chmod 0755", 1)[1].split("\n", 1)[0]
assert TEXT.startswith("#!/command/with-contenv bash\n")
assert not re.search(r"^set -[a-z]*e", TEXT, re.M), "set -e would make a failed hermes call stop the add-on"
assert TEXT.rstrip().endswith("exit 0")
assert TEXT.index("installer_alive()") < TEXT.index("installer_lock(") < TEXT.index("hermes_cli tools enable") \
    < TEXT.index("set_default platforms"), "wait for the default plugins pass before any write"

# 3. Behaviour against a fake hermes that stores config as JSON and, like the image's, prints the
#    pnpm notice on stderr on every call; `config get` of an unknown key: message on stderr, exit 1.
NOTICE = "⚠ install out of sync (pnpm: not installed or outdated) — this docker-managed install must rebuild the artifact to fix"
FAKE = r'''#!/usr/bin/env python3
import json, os, sys
print(%r, file=sys.stderr)
cfg_path = os.path.join(os.environ["HOME"], "config.json")
log = open(os.path.join(os.environ["HOME"], "calls.log"), "a"); log.write(" ".join(sys.argv[1:]) + "\n"); log.close()
cfg = json.load(open(cfg_path)) if os.path.exists(cfg_path) else {}
fail = os.environ.get("FAKE_FAIL", "")
a = sys.argv[1:]
if a[:2] == ["tools", "enable"] or a[:2] == ["plugins", "enable"]:
    if fail == a[0]:
        sys.exit(3)
    cfg.setdefault(a[0], []).append(a[2])
elif a[:2] == ["config", "get"]:
    if a[2] in cfg:
        print(cfg[a[2]])
        sys.exit(0)
    print("Config key not set: " + a[2], file=sys.stderr)
    sys.exit(1)
elif a[:2] == ["config", "set"]:
    if fail == "config-set" and a[2] == "web.search_backend":
        sys.exit(4)
    cfg[a[2]] = a[3]
else:
    sys.exit(9)
json.dump(cfg, open(cfg_path, "w"))
''' % NOTICE
SETUIDGID = '#!/bin/sh\nshift\nexec "$@"\n'
FAKE_PY = '#!/bin/sh\necho "python $*" | tr "\\n" " " >> "$HOME/calls.log"; echo >> "$HOME/calls.log"\n[ "${FAKE_LOCK:-}" = busy ] && exit 1\nexit 0\n'
FIVE = {"platforms.webhook.enabled": "true", "platforms.webhook.extra.port": "8644", "web.search_backend": "ddgs",
        "web.extract_backend": "parallel"}


def run(data: pathlib.Path, bindir: pathlib.Path, **env):
    e = {"PATH": f"{bindir}:/usr/bin:/bin", "WOOW_FIRST_CONFIG_DATA": str(data),
         "WOOW_FIRST_CONFIG_HERMES": str(bindir / "hermes"), "WOOW_FIRST_CONFIG_PYTHON": str(bindir / "python"), **env}
    return subprocess.run(["bash", str(SCRIPT)], env=e, capture_output=True, text=True, timeout=60)


def calls(data):
    p = data / "calls.log"
    lines = p.read_text().splitlines() if p.exists() else []
    p.unlink(missing_ok=True)
    return lines


def config(data):
    return json.loads((data / "config.json").read_text())


with tempfile.TemporaryDirectory() as tmp:
    tmp = pathlib.Path(tmp)
    bindir = tmp / "bin"; bindir.mkdir()
    for name, body in (("hermes", FAKE), ("s6-setuidgid", SETUIDGID), ("python", FAKE_PY)):
        (bindir / name).write_text(body); (bindir / name).chmod(0o755)

    # fresh start: everything written once (the notice on stderr does not hide the unset keys), stamps left
    data = tmp / "fresh"; data.mkdir()
    r = run(data, bindir)
    assert r.returncode == 0, r
    cfg = config(data)
    assert cfg["tools"] == ["video", "context_engine"] and cfg["plugins"] == ["disk-cleanup", "security-guidance"], cfg
    assert {k: cfg.get(k) for k in FIVE} == FIVE, cfg
    assert (data / ".woow-policy-v1").exists() and (data / ".woow-defaults-v1").exists()
    assert r.stdout.count("[woow-first-config] set ") == 4, r.stdout
    log = calls(data)
    assert log[0].startswith("python -c") and "installer_lock" in log[0] and log[0].rstrip().endswith(" 180"), log[0]
    writes = [c for c in log[1:] if not c.startswith("config get")]
    assert len(writes) == 8, writes

    # second start: the hook calls hermes not at all (no boot delay; the service checks the defaults after the start)
    r = run(data, bindir)
    assert r.returncode == 0 and r.stdout == "", r
    assert calls(data) == []

    # a member who already has the add-on (0.1.21 or earlier: tools/plugins stamp there, the five defaults
    # never written): the first 0.1.22 start writes only the four defaults, once
    data = tmp / "upgrade"; data.mkdir()
    (data / ".woow-policy-v1").touch()
    (data / "config.json").write_text(json.dumps({"tools": ["member-choice"]}))
    r = run(data, bindir)
    assert r.returncode == 0, r
    cfg = config(data)
    assert cfg["tools"] == ["member-choice"] and "plugins" not in cfg, cfg
    assert {k: cfg.get(k) for k in FIVE} == FIVE, cfg
    assert (data / ".woow-defaults-v1").exists()
    log = calls(data)
    assert not any(c.startswith(("tools ", "plugins ")) for c in log), log
    assert sum(c.startswith("config set") for c in log) == 4, log
    r = run(data, bindir)
    assert r.returncode == 0 and r.stdout == "" and calls(data) == [], r

    # a value the member set is kept; WEBHOOK_PORT from the add-on env is used
    data = tmp / "kept"; data.mkdir()
    (data / "config.json").write_text(json.dumps({"web.search_backend": "firecrawl"}))
    r = run(data, bindir, WEBHOOK_PORT="9000")
    assert r.returncode == 0, r
    cfg = config(data)
    assert cfg["web.search_backend"] == "firecrawl" and cfg["platforms.webhook.extra.port"] == "9000", cfg

    # a failing tools step: exit 0 (the add-on still starts), no stamp (the service retries), defaults still set;
    # the next start (still no stamp) tries again
    for failing in ("tools", "plugins"):
        data = tmp / f"fail-{failing}"; data.mkdir()
        r = run(data, bindir, FAKE_FAIL=failing)
        assert r.returncode == 0, r
        assert not (data / ".woow-policy-v1").exists() and (data / ".woow-defaults-v1").exists()
        assert "woow-provision does it after the start" in r.stderr, r.stderr
        assert config(data)["web.extract_backend"] == "parallel"
        calls(data)
        r = run(data, bindir)
        assert r.returncode == 0 and (data / ".woow-policy-v1").exists(), r

    # a failing `config set`: exit 0, the other defaults written, no defaults stamp, so the next start retries
    data = tmp / "fail-set"; data.mkdir()
    r = run(data, bindir, FAKE_FAIL="config-set")
    assert r.returncode == 0 and "could not set web.search_backend" in r.stderr, r
    assert not (data / ".woow-defaults-v1").exists() and config(data)["web.extract_backend"] == "parallel"
    calls(data)
    r = run(data, bindir)
    assert r.returncode == 0 and (data / ".woow-defaults-v1").exists() and config(data)["web.search_backend"] == "ddgs", r
    assert [c for c in calls(data) if c.startswith("config set")] == ["config set web.search_backend ddgs"]

    # a default plugins pass still holding the installer lock: no write at all (woow-provision does it later), exit 0
    data = tmp / "busy"; data.mkdir()
    r = run(data, bindir, FAKE_LOCK="busy")
    assert r.returncode == 0 and "still running" in r.stderr, r
    log = calls(data)
    assert len(log) == 1 and log[0].startswith("python"), log
    assert not (data / ".woow-policy-v1").exists() and not (data / "config.json").exists()

    # missing data dir: exit 0, nothing run
    r = run(tmp / "absent", bindir)
    assert r.returncode == 0, r

    # 4. The service's own set_default (woow-provision/run, the fallback after the start) against the same fake.
    body = RUN.split("hermes_cli() {", 1)[1].split("exec sleep infinity", 1)[0]
    service = tmp / "service-defaults.sh"
    service.write_text("hermes_cli() {" + body.replace("/opt/hermes/.venv/bin/hermes", str(bindir / "hermes")))
    data = tmp / "service"; data.mkdir()
    r = subprocess.run(["bash", str(service)], env={"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(data)},
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.count("[woow-provision] set ") == 4, r
    assert {k: config(data).get(k) for k in FIVE} == FIVE
    calls(data)
    r = subprocess.run(["bash", str(service)], env={"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(data)},
                       capture_output=True, text=True, timeout=60)
    assert r.stdout == "" and not [c for c in calls(data) if c.startswith("config set")], r

    # 5. The real wait code (real python): it waits for a live installer child (the argv shape of
    #    hermes_cli._launchers.runtime_command), ignores a foreground `ensure`, then takes the lock.
    pkg = tmp / "pkg" / "hermes_cli"; pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "default_plugins.py").write_text(
        "import contextlib, os, time\n@contextlib.contextmanager\ndef installer_lock(wait):\n"
        "    open(os.environ['LOCK_MARK'], 'w').write(repr((time.time(), wait)))\n    yield\n")
    wait_bin = tmp / "waitbin"; wait_bin.mkdir()
    (wait_bin / "s6-setuidgid").write_text(SETUIDGID); (wait_bin / "s6-setuidgid").chmod(0o755)
    hermes_false = wait_bin / "hermes"
    hermes_false.write_text("#!/bin/sh\nexit 0\n"); hermes_false.chmod(0o755)
    child_code = "import time; time.sleep(float(__import__('sys').argv[1])) # runpy.run_module('hermes_cli.default_plugins', run_name='__main__')"

    def run_real(data, wait):
        mark = data / "lock.mark"
        env = {"PATH": f"{wait_bin}:/usr/bin:/bin", "PYTHONPATH": str(tmp / "pkg"), "LOCK_MARK": str(mark),
               "WOOW_FIRST_CONFIG_DATA": str(data), "WOOW_FIRST_CONFIG_HERMES": str(hermes_false),
               "WOOW_FIRST_CONFIG_PYTHON": sys.executable, "WOOW_FIRST_CONFIG_WAIT": str(wait)}
        t0 = time.time()
        r = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
        return r, t0, mark

    for label, extra, wait, sleep_s, expect in (("child", ["_child", "--run-id", "t"], 20, 3, "waited"),
                                                 ("bare-child", [], 20, 3, "waited"),
                                                 ("ensure", ["ensure", "--timeout", "300"], 20, 8, "no-wait"),
                                                 ("stuck", ["_child", "--run-id", "t"], 2, 15, "gave-up")):
        data = tmp / f"real-{label}"; data.mkdir()
        child = subprocess.Popen([sys.executable, "-c", child_code, str(sleep_s), *extra])
        try:
            time.sleep(0.3)
            r, t0, mark = run_real(data, wait)
            elapsed = time.time() - t0
            if expect == "waited":
                assert r.returncode == 0 and mark.exists() and child.poll() is not None, (label, r)
                assert elapsed >= 2.0, (label, elapsed)
            elif expect == "no-wait":
                assert r.returncode == 0 and mark.exists() and child.poll() is None, (label, r)
                assert elapsed < 5.0, (label, elapsed)
            else:
                assert r.returncode == 0 and not mark.exists() and "still running" in r.stderr, (label, r)
                assert not (data / ".woow-policy-v1").exists()
        finally:
            child.kill(); child.wait()

print("first config before services: ok")
