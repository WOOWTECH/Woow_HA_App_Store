#!/usr/bin/env python3
"""Exercise hook HTTP/cookie/report behavior without a database or dependencies."""
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

ADDON = Path(__file__).resolve().parents[1]


class UpgradeHooks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("data/secrets", "home", "state", "reports"):
            (self.root / name).mkdir(parents=True)
        (self.root / "data/options.json").write_text(json.dumps({"dashboard_username": "synthetic-user"}))
        for name in ("dashboard_password", "api_server_key", "webhook_secret", "basic_auth_secret"):
            (self.root / "data/secrets" / name).write_text("synthetic-private-" + name)
        self.sessions = {}
        self.cookie_valid = True
        self.candidate = False
        self.reject_saved_cookie = False
        self.identity = {"user_id": "synthetic-user", "provider": "basic"}
        self.logins = 0
        owner = self

        class API(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, code, body, cookie=False):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                if cookie:
                    value = "synthetic-cookie-current" if owner.candidate else "synthetic-cookie"
                    self.send_header("Set-Cookie", f"woow_session={value}; Path=/; HttpOnly")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def authenticated(self):
                value = "synthetic-cookie-current" if owner.candidate and owner.reject_saved_cookie else "synthetic-cookie"
                return owner.cookie_valid and self.headers.get("Cookie") == "woow_session=" + value

            def do_GET(self):
                if self.path == "/api/auth/providers":
                    return self.reply(200, {"providers": [{"name": "basic", "supports_password": True}]})
                if not self.authenticated():
                    return self.reply(401, {"detail": "Unauthorized"})
                if self.path == "/api/auth/me":
                    return self.reply(200, owner.identity)
                if self.path == "/api/health":
                    return self.reply(200, {"ok": True, "version": "0.23.6",
                                            "commit": "a6d60eda2aa6d0bf59189a79647ca8e35600a141"})
                sid = self.path.split("/")[3].split("?")[0]
                row = owner.sessions.get(sid)
                self.reply(200 if row else 404, row or {"detail": "Not found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/auth/password-login":
                    owner.logins += 1
                    valid = body.get("provider") == "basic" and body.get("password") == "synthetic-private-dashboard_password"
                    return self.reply(200 if valid else 422, {"ok": valid}, cookie=valid)
                if self.path == "/api/sessions/import" and self.authenticated():
                    if body.get("expected_revision") != 0 or not body.get("request_id"):
                        return self.reply(409, {"detail": "mutation_identity_required"})
                    for row in body["sessions"]:
                        owner.sessions[row["id"]] = row
                    return self.reply(200, {"ok": True})
                self.reply(401, {"detail": "Unauthorized"})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), API)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()
        self.assertFalse(self.thread.is_alive())

    def hook(self, phase):
        self.candidate = phase == "verify"
        env = dict(os.environ, ADDON_URL=f"http://127.0.0.1:{self.server.server_port}",
                   REPORT_DIR=str(self.root / "reports"), HOOK_STATE_DIR=str(self.root / "state"),
                   DATA_DIR_DATA=str(self.root / "data"), DATA_DIR_ADDON_CONFIG=str(self.root / "home"),
                   PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run([sys.executable, str(ADDON / "upgrade-check" / phase)], env=env,
                                text=True, capture_output=True, timeout=10)
        report_path = self.root / "reports" / (phase + ".json")
        report = json.loads(report_path.read_text())
        self.assertEqual(report_path.stat().st_mode & 0o777, 0o644)
        self.assertEqual(result.stdout + result.stderr, "")
        self.assertNotIn("synthetic-private", json.dumps(report))
        self.assertNotIn("synthetic-cookie", json.dumps(report))
        return result.returncode, report

    def test_upgrade_reuses_the_saved_session_and_same_identity(self):
        self.assertEqual(self.hook("seed")[0], 0)
        code, report = self.hook("verify")
        self.assertEqual(code, 0)
        self.assertIn({"name": "existing dashboard session survives", "result": "pass"}, report["checks"])
        self.assertIn({"name": "dashboard account identity survives", "result": "pass"}, report["checks"])
        self.assertEqual(self.logins, 1)
        self.assertTrue(self.sessions)

    def test_rejected_cookie_blocks_without_reauthentication(self):
        self.assertEqual(self.hook("seed")[0], 0)
        self.reject_saved_cookie = True
        code, report = self.hook("verify")
        self.assertEqual(code, 1)
        self.assertEqual(report["checks"][-1]["detail"], "HTTPError")
        self.assertEqual(self.logins, 1)

    def test_changed_account_identity_blocks_verification(self):
        self.assertEqual(self.hook("seed")[0], 0)
        self.identity = {"user_id": "different-user", "provider": "basic"}
        code, report = self.hook("verify")
        self.assertEqual(code, 1)
        self.assertIn({"name": "dashboard account identity survives", "result": "fail"}, report["checks"])

    def test_changed_bootstrap_identity_is_reported(self):
        self.assertEqual(self.hook("seed")[0], 0)
        (self.root / "data/secrets/api_server_key").write_text("changed-synthetic-value")
        code, report = self.hook("verify")
        self.assertEqual(code, 1)
        self.assertIn({"name": "identity api_server_key", "result": "fail"}, report["checks"])

    def test_missing_history_is_reported(self):
        self.assertEqual(self.hook("seed")[0], 0)
        self.sessions.clear()
        self.assertEqual(self.hook("verify")[0], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
