"""CI image entrypoint: only synthetic data on the owned disposable /data volume."""
import json
import os
import socket
import subprocess
import time
from pathlib import Path

assert os.getuid() == 0
# The unmodified HA base needs the Supervisor config endpoint before our own
# init dependency can run. Keep /init as PID 1 and supply its real dependency.
os.environ['SUPERVISOR_TOKEN'] = 'offline-supervisor-fixture'
os.environ['TZ'] = 'Etc/UTC'
subprocess.Popen(['/usr/bin/python3', '-I', '-B', '/ha-nonroot/supervisor.py'])
for _ in range(100):
    try:
        with socket.create_connection(('127.0.0.1', 80), timeout=0.1):
            break
    except OSError:
        time.sleep(0.05)
else:
    raise RuntimeError('loopback Supervisor fixture did not bind')
# A docker stop/start keeps Bashio's config cache on this container filesystem.
# Invalidate only this fixture dependency via the installed public Bashio API,
# so every boot must actually use the freshly started authenticated Supervisor.
subprocess.run(['/usr/bin/bashio', '/ha-nonroot/reset-supervisor-cache.sh'], check=True)
if Path('/data/options.json').exists():
    assert Path('/data/.ha-nonroot-manifest.json').is_file(), 'refuse non-fixture data'
    os.execv('/init', ['/init'])
timezone = Path('/ha-nonroot/timezone').read_text().strip()
Path('/data/options.json').write_text(json.dumps(dict(
    log_level='info', timezone=timezone, reset_video_tools=False, env_vars=[],
)))
data = Path('/data/pi-agent')
# Private, as found on a real install (woowtech-ha 12-08). The settings pages must load through nginx
# (worker: nobody) whatever this mode is: seam `bridges` checks both pages with it at 0700.
data.mkdir(mode=0o700)
data.chmod(0o700)
files = {
    'auth.json': '{}\n',
    'models.json': '{"providers":{}}\n',
    'mcp.json': '{"userSentinel":"synthetic-only","mcpServers":{"custom_fixture":{"command":"/bin/false","args":["synthetic-only"]}}}\n',
    'settings.json': json.dumps({'packages': [
        {'source': '/opt/woow/pi-paseo-plugin', 'extensions': []},
        {'source': '/opt/woow/pi-omnigent-plugin', 'extensions': []},
        {'source': '/opt/woow/pi-agent-shared-runtime', 'extensions': []}]}),
    'pi-paseo/image-seed.json': '{"seeded":false}\n',
    'omnigent-plugin/image-seed.json': '{"seeded":false}\n',
    'pi-paseo/state.json': '{"installationId":"synthetic-only","enabled":false}\n',
    'omnigent-plugin/state.json': '{"enabled":false}\n',
    'shared-runtime/distribution-seed.json': '{"schema":1,"status":"disabled","source":"/opt/woow/pi-agent-shared-runtime"}\n',
    'pi-paseo/daemon/paseo.pid': '{"pid":99999999,"uid":0,"heartbeat":true,"piPaseoProtocol":"linux-flock-v1"}\n',
    'pi-paseo/daemon/server-id': 'synthetic-only\n',
    'pi-paseo/daemon/daemon-keypair.json': '{"fixture":"not-a-key"}\n',
    'home/.claude/.credentials.json': '{"fixture":"not-authenticated"}\n',
    'home/.codex/auth.json': '{"fixture":"not-authenticated"}\n',
    'home/.omnigent/codex-native/fixture/sessions/history.jsonl': '{"fixture":"native-history"}\n',
    'sessions/retained.jsonl': '{"fixture":"pi-history"}\n',
    '.video-tools-installed': 'synthetic cache sentinel\n',
}
manifest = {}
for name, payload in files.items():
    p = data / name
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    p.write_text(payload)
    p.chmod(0o600)
    os.utime(p, ns=(1234567890000000000, 1234567890000000000))
    manifest[name] = dict(payload=payload, mode=0o600, ino=p.stat().st_ino, mtime=p.stat().st_mtime_ns)
# As a Home Assistant restore leaves them (0.15.45): the Paseo identity files 0644 and their directories
# 0755. pi-agent-init must give back 0600/0700 in place (same inode, bytes and mtime), so that Agent
# Connect does not refuse them with DAEMON_IDENTITY_UNSAFE. `mode` stays the expected final mode.
for name in ('pi-paseo/daemon/server-id', 'pi-paseo/daemon/daemon-keypair.json', 'pi-paseo/image-seed.json'):
    (data / name).chmod(0o644)
    manifest[name]['restoredMode'] = 0o644
for name in ('pi-paseo', 'pi-paseo/daemon'):
    (data / name).chmod(0o755)
# The same restore leaves Pi's secret files 0644 and the CLI login directories 0755; Pi Web rewrites
# settings.json / models.json in place and would keep 0644 for good. pi-agent-init gives back 0600/0700
# in place too. (auth.json is hard-linked below, and a hard-linked file is never changed: left 0600.)
for name in ('settings.json', 'models.json', 'mcp.json', 'home/.claude/.credentials.json', 'home/.codex/auth.json'):
    (data / name).chmod(0o644)
    manifest[name]['restoredMode'] = 0o644
for name in ('home/.claude', 'home/.codex'):
    (data / name).chmod(0o755)
# Legitimate package-manager hard links, closed within the private tree.
for name in ('omnigent-plugin/internal-link-a', 'omnigent-plugin/internal-link-b'):
    p = data / name
    source = data / 'auth.json'
    os.link(source, p)
    manifest[name] = dict(payload=source.read_text(), mode=0o600, ino=source.stat().st_ino, mtime=source.stat().st_mtime_ns)
# The two settings sockets as 0.15.32 leaves them in the data root (UID 1000, nothing listening).
# The bridges listen in /run/pi-agent-settings and remove these; seam `bridges` checks they are gone.
for name in ('omnigent-ha.sock', 'paseo-ha.sock'):
    legacy = socket.socket(socket.AF_UNIX)
    legacy.bind(str(data / name))
    legacy.close()  # Python leaves the socket file
    os.chown(data / name, 1000, 1000, follow_symlinks=False)
# Avoid downloads; a venv python symlink is an existing cache, not authentication.
venv = data / 'venv/bin'
venv.mkdir(parents=True)
(venv / 'python3').symlink_to('/usr/bin/python3')
Path('/data/.ha-nonroot-manifest.json').write_text(json.dumps(manifest))
# CI has loopback only; the installed ingress policy is otherwise unchanged.
nginx = Path('/etc/nginx/nginx.conf')
nginx.write_text(nginx.read_text().replace('listen 172.30.32.1:30142', 'listen 127.0.0.1:30142').replace('allow 172.30.32.2;', 'allow 127.0.0.1;'))
os.execv('/init', ['/init'])
