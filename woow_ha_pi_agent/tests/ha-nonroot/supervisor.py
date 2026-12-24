"""Exact, authenticated loopback Supervisor fixture for the real HA base boot.

No remote account/API/model forwarding. Unknown routes fail closed. Only local
addon options and fixed public base metadata are served; request audit has no
headers or payloads. This process is confined to the disposable CI container.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Lock

TOKEN = 'offline-supervisor-fixture'
OPTIONS = Path('/data/options.json')
AUDIT = Path('/tmp/ha-supervisor-requests.json')
requests = []
audit_lock = Lock()


class Supervisor(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, code, data=None):
        with audit_lock:
            requests.append({'method': self.command, 'path': self.path, 'status': code})
            temporary = AUDIT.with_suffix('.tmp')
            temporary.write_text(json.dumps(requests))
            temporary.replace(AUDIT)
        raw = json.dumps({'result': 'ok' if code == 200 else 'error', 'data': data}).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def authorized(self):
        if self.headers.get('Authorization') == 'Bearer ' + TOKEN:
            return True
        self.reply(401)
        return False

    def do_GET(self):
        if not self.authorized():
            return
        if self.path == '/supervisor/ping':
            return self.reply(200, {})
        if self.path == '/addons/self/options/config':
            return self.reply(200, json.loads(OPTIONS.read_text()))
        if self.path == '/addons/self/info':
            return self.reply(200, {'name': 'Offline HA fixture', 'description': 'No remote services',
                'version': '0.15.31', 'version_latest': '0.15.31', 'update_available': False,
                'slug': 'offline-fixture', 'ingress_panel': False,
                'options': json.loads(OPTIONS.read_text())})
        if self.path == '/info':
            return self.reply(200, {'operating_system': 'Offline CI', 'arch': 'fixture',
                'machine': 'fixture', 'homeassistant': '2026.1.0', 'supervisor': '2026.1.0',
                'timezone': 'Etc/UTC'})
        self.reply(404)

    def do_POST(self):
        if not self.authorized():
            return
        if self.path != '/addons/self/options':
            return self.reply(404)
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= 8192:
            return self.reply(400)
        body = json.loads(self.rfile.read(size))
        if set(body) == {'ingress_panel'} and body['ingress_panel'] is True:
            return self.reply(200, {})
        if set(body) == {'options'} and body['options'] == {'reset_video_tools': False}:
            options = json.loads(OPTIONS.read_text())
            options.update(body['options'])
            OPTIONS.write_text(json.dumps(options))
            return self.reply(200, {})
        self.reply(400)


if __name__ == '__main__':
    AUDIT.write_text('[]')
    ThreadingHTTPServer(('127.0.0.1', 80), Supervisor).serve_forever()
