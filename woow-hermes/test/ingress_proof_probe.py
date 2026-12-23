"""In-image check of the Ingress proof (run as root inside a normally booted add-on).

Prints only booleans, never the proof. Checks the files 00-woow-options wrote, that
the running nginx loaded the proof, and, with a copy of the shipped nginx.conf that
differs only in addresses, that every proxied location (REST, WebSocket upgrade to
the relay, openapi.json, wsclose, pages) sends exactly the real proof upstream and
drops a client-sent value.
"""
import http.server
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import tempfile
import threading
import time
import urllib.request

PROOF_DIR = Path('/run/woow-ingress-proof')
PROOF = PROOF_DIR / 'proof'
NGINX_PROOF = PROOF_DIR / 'nginx/proof.conf'
ENVFILE = Path('/run/s6/container_environment/HERMES_PASEO_INGRESS_PROOF_FILE')
FORGED = 'f' * 64


def mode(path):
    st = path.lstat()
    return stat.S_IMODE(st.st_mode), st.st_uid, stat.S_ISREG(st.st_mode)


def listening(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=2):
            return True
    except OSError:
        return False


def proxied_locations(proof):
    seen = {}

    class Echo(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.setdefault(self.path.split('?')[0], []).append(self.headers.get_all('X-Forwarded-Woow-Ingress-Proof') or [])
            body = b'{"openapi":"3"}' if self.path == '/openapi.json' else b'ok'
            self.send_response(200)
            self.send_header('Content-Type', 'application/json' if self.path == '/openapi.json' else 'text/plain')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    upstream = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Echo)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    port = upstream.server_address[1]
    with tempfile.TemporaryDirectory() as temp:
        conf = Path('/etc/nginx/nginx.conf').read_text()
        replaced = conf
        for old, new in (('listen 9120 default_server;', 'listen 127.0.0.1:19120;'),
                         ('allow 172.30.32.2;', 'allow 127.0.0.1;'),
                         ('pid /run/nginx.pid;', f'pid {temp}/nginx.pid;'),
                         ('127.0.0.1:9119', f'127.0.0.1:{port}'),
                         ('127.0.0.1:9121', f'127.0.0.1:{port}')):
            if old not in replaced:
                return False
            replaced = replaced.replace(old, new)
        replaced = replaced.replace('access_log /dev/stdout woow;', 'access_log off;')
        test_conf = Path(temp) / 'nginx.conf'
        test_conf.write_text(replaced)
        server = subprocess.Popen(['nginx', '-c', str(test_conf), '-e', f'{temp}/error.log'],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                if listening(19120):
                    break
                time.sleep(0.1)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            requests = (('/api/status', {}),
                        ('/api/ws', {'Upgrade': 'websocket', 'Connection': 'Upgrade'}),
                        ('/openapi.json', {}),
                        ('/__woow/wsclose', {}),
                        ('/chat', {}))
            for path, extra in requests:
                headers = {'X-Forwarded-Woow-Ingress-Proof': FORGED, **extra}
                with opener.open(urllib.request.Request('http://127.0.0.1:19120' + path, headers=headers), timeout=5) as r:
                    r.read()
        except OSError:
            return False
        finally:
            server.terminate()
            server.wait(timeout=10)
            upstream.shutdown()
    return (set(seen) == {path for path, _ in requests}
            and all(values == [[proof]] for values in seen.values()))


def main():
    out = {}
    proof = PROOF.read_text() if PROOF.is_file() else ''
    out['proof_format'] = re.fullmatch(r'[0-9a-f]{64}', proof) is not None
    out['proof_private_to_hermes'] = PROOF.is_file() and mode(PROOF) == (0o600, 10000, True)
    out['nginx_proof_private_to_root'] = NGINX_PROOF.is_file() and mode(NGINX_PROOF) == (0o600, 0, True)
    out['nginx_proof_matches'] = NGINX_PROOF.is_file() and NGINX_PROOF.read_text() == f'set $woow_ingress_proof "{proof}";\n'
    out['proof_dir_modes'] = (mode(PROOF_DIR) == (0o711, 0, False) and mode(PROOF_DIR / 'nginx') == (0o700, 0, False))
    out['env_names_file'] = ENVFILE.is_file() and ENVFILE.read_text() == str(PROOF)
    dumped = subprocess.run(['nginx', '-T', '-c', '/etc/nginx/nginx.conf'], capture_output=True, text=True, timeout=20)
    out['nginx_config_includes_proof'] = dumped.returncode == 0 and f'set $woow_ingress_proof "{proof}";' in dumped.stdout
    out['ingress_listening'] = listening(9120)
    out['every_location_sends_real_proof'] = out['proof_format'] and proxied_locations(proof)
    print(json.dumps(out, sort_keys=True))
    raise SystemExit(0 if all(out.values()) else 1)


if __name__ == '__main__':
    main()
