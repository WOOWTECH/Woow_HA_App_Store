#!/usr/bin/env python3
"""Run inside the real HA image as UID 10000; no network, model or daemon.

The immutable published 0.1.17 image is the --expect-legacy negative control.
The installed shell launchers and Python/runtime code are never substituted.
Only finite checks are printed; CLI output and import traces stay private.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

LEGACY = "4ce75929789b63d098b8f19b489d9b6bb508b29d3f896aa2d1fc73622ca96bc8"
CURRENT = "5f21791f51db6a44233e4817cf7cfe733b7851e08dcc6c99dddcfc59918e8bf1"
HOST = {
    "dashboard_control.py": "542cb4cd394b6c1b068723dd68cb16cdb98a77f4e7147aab3632ae8f6968d01e",
    "profile_lifecycle.py": "3768bc96572512eb8040231641fe16d39611dd9e8b16153c79d31584c0ab1b55",
    "resource_limits.py": "2195c5b2c5a88f6ddc81c24fe606b6a1911b1d7a2be6f48cc7eb86350f37512d",
}
# 0.1.19 ships published rc.5's dashboard_control.py, which carries the HA Ingress
# proof check (vendor/paseo/PROVENANCE.json, no local patch); the published 0.1.17 has rc.4's.
CANDIDATE_HOST = {**HOST, "dashboard_control.py": "10a3e345b62e8ebf046aeef337f1d24f636de8ac33886bd6cd1b21b1a65f6221"}
PATHS = ("/opt/hermes/.venv/bin/hermes", "/opt/hermes/bin/hermes", "/usr/local/bin/hermes", "hermes")
PHASE = "initial"


def invoke(path, args, trace=False, payload=None):
    env = dict(os.environ)
    if trace:
        env["PYTHONPROFILEIMPORTTIME"] = "1"
    return subprocess.run([path, *args], input=payload, capture_output=True, text=True, env=env, timeout=45)


def main():
    global PHASE
    parser = argparse.ArgumentParser()
    parser.add_argument("--expect-legacy", action="store_true")
    parser.add_argument("--expected-version", required=True)
    args = parser.parse_args()
    assert os.getuid() == os.getgid() == 10000
    assert os.environ["WOOW_IMAGE_VERSION"] == args.expected_version
    assert not any(k in os.environ for k in ("SUPERVISOR_TOKEN", "HASSIO_TOKEN"))
    Path(os.environ["HERMES_HOME"]).mkdir(parents=True, exist_ok=True)
    PHASE = "installed-hashes"
    expected = LEGACY if args.expect_legacy else CURRENT
    assert hashlib.sha256(Path(PATHS[0]).read_bytes()).hexdigest() == expected
    for name, digest in (HOST if args.expect_legacy else CANDIDATE_HOST).items():
        assert hashlib.sha256((Path("/opt/hermes-paseo-dashboard-control") / name).read_bytes()).hexdigest() == digest
    checks = {"installed_canonical_hashes": True, "uid10000": True, "tokens_absent": True}
    # Use the interpreter the canonical adapter actually execs. The bundled
    # launcher is a separate entrypoint with a different module contract.
    PHASE = "interpreter-module-control"
    native = invoke("/opt/hermes/.venv/bin/python", ["-P", "-m", "json.tool", "--sort-keys", "--compact"], payload='{"b":2,"a":1}\n')
    print(json.dumps({"probe": PHASE, "exit_code": native.returncode,
                      "expected_output": native.stdout.strip() == '{"a":1,"b":2}',
                      "traceback": "Traceback (most recent call last)" in native.stderr}, sort_keys=True), flush=True)
    assert native.returncode == 0 and native.stdout.strip() == '{"a":1,"b":2}'
    checks["interpreter_module_control"] = True
    rows = []
    for path in PATHS:
        PHASE = path + ":run-module"
        module = invoke(path, ["--run-module", "json.tool", "--sort-keys", "--compact"], payload='{"b":2,"a":1}\n')
        forwarded = module.returncode == 0 and module.stdout.strip() == '{"a":1,"b":2}'
        print(json.dumps({"probe": "launcher-module", "entrypoint": path, "exit_code": module.returncode,
                          "module_forwarded": forwarded, "option_reported": "--run-module" in module.stdout + module.stderr,
                          "traceback": "Traceback (most recent call last)" in module.stderr}, sort_keys=True), flush=True)
        if args.expect_legacy:
            assert not forwarded
        else:
            assert forwarded
            PHASE = path + ":module-validation"
            for bad in ([], ["bad-module"], ["x;print(1)"]):
                invalid = invoke(path, ["--run-module", *bad])
                assert invalid.returncode == 2 and "--run-module needs a module" in invalid.stderr
        PHASE = path + ":dashboard-help"
        dashboard = invoke(path, ["dashboard", "--help"], trace=True)
        assert dashboard.returncode == 0
        PHASE = path + ":bootstrap-order"
        imports = re.findall(r"^import time:.*\|\s*(hermes_bootstrap|fastapi|hermes_cli\.web_server)\s*$", dashboard.stderr, re.MULTILINE)
        assert "fastapi" in imports and "hermes_cli.web_server" in imports
        early = "hermes_bootstrap" in imports and imports.index("hermes_bootstrap") < imports.index("fastapi")
        if not args.expect_legacy:
            assert early
        rows.append({"entrypoint": path, "module_forwarded": forwarded, "dashboard_help": True,
                     "module_exit_code": module.returncode, "pm_before_dashboard_dependencies": early})
    print(json.dumps({"mode": "published-0.1.17-negative-control" if args.expect_legacy else "rc4-positive-control",
                      "result": "pass", "checks": checks, "paths": rows}, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"result": "fail", "phase": PHASE, "errorType": type(error).__name__}))
        raise SystemExit(1)
