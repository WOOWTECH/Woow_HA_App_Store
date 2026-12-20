"""Store upgrade hooks: synthetic history, persistent files and login continuity.

Runs in the mock Supervisor with Python's standard library. Never logs response
bodies, passwords, cookies, pairing data or file digests. No model calls.
"""
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request
import uuid


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(phase):
    os.umask(0o077)
    report_dir = Path(os.environ["REPORT_DIR"])
    state_dir = Path(os.environ["HOOK_STATE_DIR"])
    home = Path(os.environ["DATA_DIR_ADDON_CONFIG"])
    data = Path(os.environ["DATA_DIR_DATA"])
    report_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    results = []

    def check(name, condition):
        results.append({"name": name, "result": "pass" if condition else "fail"})
        if not condition:
            raise RuntimeError(name)

    try:
        jar = http.cookiejar.MozillaCookieJar(str(state_dir / "cookies.txt"))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar))
        url = os.environ["ADDON_URL"].rstrip("/")

        def api(path, payload=None):
            headers = {"Origin": url, "Sec-Fetch-Site": "same-origin"}
            if payload is not None:
                headers["Content-Type"] = "application/json"
            request = urllib.request.Request(url + path, headers=headers,
                                            data=json.dumps(payload).encode() if payload is not None else None)
            with opener.open(request, timeout=30) as response:
                return json.load(response)

        def login(options):
            providers = [p for p in api("/api/auth/providers")["providers"] if p.get("supports_password")]
            check("password login provider", len(providers) == 1)
            api("/auth/password-login", {"provider": providers[0]["name"],
                                         "username": options.get("dashboard_username", "admin"),
                                         "password": (data / "secrets/dashboard_password").read_text()})
            me = api("/api/auth/me")
            identity = {k: me.get(k) for k in ("user_id", "provider")}
            check("dashboard login", all(isinstance(v, str) and v for v in identity.values()))
            return identity

        if phase == "seed":
            options = json.loads((data / "options.json").read_text())
            identity = login(options)
            marker = "woow-upgrade-" + uuid.uuid4().hex
            sid = marker
            now = time.time()
            api("/api/sessions/import", {"request_id": uuid.uuid4().hex, "expected_revision": 0, "profile": "default", "sessions": [{
                "id": sid, "source": "cli", "title": marker, "started_at": now, "ended_at": now,
                "messages": [{"role": "user", "content": marker, "timestamp": now}],
            }]})
            # Check the old version can actually read the seeded record before cutover.
            check("seeded history readable", marker in json.dumps(api("/api/sessions/" + sid + "/messages?profile=default")))
            jar.save(ignore_discard=True, ignore_expires=True)
            files = {}
            for relative in ("skills/woow-upgrade-check/SKILL.md", "memories/woow-upgrade-check.md",
                             "plugin-data/woow-upgrade-check/identity.json"):
                path = home / relative
                if path.exists() or path.is_symlink():
                    raise RuntimeError("fixture path already exists")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(marker + "\n")
                files[relative] = digest(path)
            secrets = {name: digest(data / "secrets" / name) for name in (
                "dashboard_password", "api_server_key", "webhook_secret", "basic_auth_secret")}
            state = {"sid": sid, "marker": marker, "files": files, "secrets": secrets,
                     "options": options, "identity": identity}
            (state_dir / "state.json").write_text(json.dumps(state))
            check("persistent fixtures and identity baseline saved", True)
        else:
            state = json.loads((state_dir / "state.json").read_text())
            jar.load(ignore_discard=True, ignore_expires=True)
            # Upstream intentionally invalidates pre-0.23.6 Basic sessions:
            # credential-bound signing and revocable session IDs replace the
            # old stateless format. Check this boundary, then the SAME account
            # with unchanged persisted credentials; never relax token checks.
            rejected = False
            try:
                api("/api/auth/me")
            except urllib.error.HTTPError as error:
                if error.code != 401:
                    raise
                rejected = True
            check("legacy dashboard session invalidated", rejected)
            jar.clear()
            check("dashboard account identity survives", login(state["options"]) == state["identity"])
            detail = api("/api/sessions/" + state["sid"] + "?profile=default")
            check("session metadata survives", state["marker"] in json.dumps(detail))
            messages = api("/api/sessions/" + state["sid"] + "/messages?profile=default")
            check("conversation content survives", state["marker"] in json.dumps(messages))
            for relative, expected in state["files"].items():
                check("persistent " + relative, digest(home / relative) == expected)
            for name, expected in state["secrets"].items():
                check("identity " + name, digest(data / "secrets" / name) == expected)
            check("Supervisor options survive", json.loads((data / "options.json").read_text()) == state["options"])
            health = api("/api/health")
            check("dashboard JSON health", isinstance(health, dict) and health.get("ok") is True and health.get("version") == "0.23.6" and health.get("commit") == "a6d60eda2aa6d0bf59189a79647ca8e35600a141")
    except Exception as error:
        # The exception type is enough to distinguish infrastructure/API errors;
        # raw errors can include sensitive URLs or response content.
        results.append({"name": "hook completed", "result": "fail", "detail": type(error).__name__})
    report = report_dir / (phase + ".json")
    report.write_text(json.dumps({"checks": results}) + "\n")
    # Reports contain only check names/results and must be readable by the host
    # runner; cookies and private hook state keep the restrictive umask above.
    report.chmod(0o644)
    raise SystemExit(1 if any(check["result"] == "fail" for check in results) else 0)
