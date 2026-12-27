"""Installed s6 diagnostics: hard safety gate, independent mandatory seams."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request

LAUNCHER = ['/usr/local/bin/pi-agent-as-user']
CLI = '/opt/pi-clis/claude/node_modules/.bin/claude'
SETTINGS_SOCKETS = Path('/run/pi-agent-settings')  # rootfs/usr/local/lib/pi-launch/settings-socket.mjs


def preview_id_statuses(build_time_id, live_id, port=30141, wait=30):
    """HTTP status of the running pi-web for a request without a preview id, with the published
    build-time id, and with the id of this launch. The Host header is untrusted on purpose: the
    proxy answers 403 for it unless Next skips the proxy, and Next does that only for the id it
    holds in server/preview-props.json. Statuses only: no id reaches a log or an artifact."""
    def status(preview_id):
        headers = {'Host': 'untrusted.invalid'}
        if preview_id is not None:
            headers['x-prerender-revalidate'] = preview_id
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
        try:
            connection.request('GET', '/api/home', headers=headers)
            return connection.getresponse().status
        finally:
            connection.close()
    # The service may still be binding its port right after a (re)start: wait for the first answer.
    deadline = time.monotonic() + wait
    while True:
        try:
            plain = status(None)
            break
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)
    return dict(plain=plain, buildTime=status(build_time_id), live=status(live_id))


class HardPrerequisiteError(RuntimeError):
    """No further runtime probes are safe after an identity/guard failure."""


def diagnose(prerequisites, seams):
    report = dict(success=False, hardPrerequisitesPassed=False, seams={}, modelCalls=0)
    try:
        context = prerequisites()
        report['hardPrerequisitesPassed'] = True
        if isinstance(context, dict) and 'proof' in context:
            report['prerequisites'] = context['proof']
    except Exception as error:
        report['hardFailure'] = f'{type(error).__name__}: {error}'
        report['blockedSeams'] = list(seams)
        return report
    names = list(seams)
    for index, (name, check) in enumerate(seams.items()):
        try:
            result = check(context)
            if isinstance(result, dict) and result.get('success') is False:
                report['seams'][name] = dict(status='failed', **result)
            else:
                report['seams'][name] = dict(status='passed', result=result)
        except HardPrerequisiteError as error:
            report['seams'][name] = dict(status='failed', error=str(error), hardFailure=True)
            report['hardPrerequisitesPassed'] = False
            report['blockedSeams'] = names[index + 1:]
            break
        except Exception as error:
            report['seams'][name] = dict(status='failed', error=f'{type(error).__name__}: {error}')
    report['success'] = report['hardPrerequisitesPassed'] and all(s['status'] == 'passed' for s in report['seams'].values())
    return report


def child_seam(name, env):
    result = subprocess.run(LAUNCHER + ['node', '/ha-nonroot/child.mjs', name], env=env,
                            capture_output=True, text=True, timeout=75)
    if result.returncode == 78:
        raise HardPrerequisiteError(f'{name}: {result.stderr}')
    assert result.returncode == 0, f'{name}: {result.stderr}'
    receipt = json.loads(result.stdout.splitlines()[-1])
    assert receipt['success'] is True and receipt['seam'] == name and receipt['modelCalls'] == 0
    return receipt


def prerequisites():
    assert os.getuid() == 0
    for _ in range(90):
        try:
            with urllib.request.urlopen('http://127.0.0.1:30141/api/home', timeout=1) as reply:
                assert reply.status == 200
            break
        except (OSError, AssertionError):
            time.sleep(1)
    else:
        raise HardPrerequisiteError('installed s6 Pi Web did not become healthy')
    # prepare finishes seeding before exec /init; never read before real health.
    marker = Path('/data/.ha-nonroot-manifest.json')
    assert marker.is_file() and not marker.is_symlink() and marker.stat().st_uid == 0
    manifest = json.loads(marker.read_text())
    assert {'auth.json', 'mcp.json', 'settings.json', 'pi-paseo/daemon/server-id'} <= manifest.keys()
    audit = json.loads(Path('/tmp/ha-supervisor-requests.json').read_text())
    assert any(r == dict(method='GET', path='/addons/self/options/config', status=200) for r in audit)
    # pi-agent-init reads the panel state first and POSTs only because the fixture says off (#389).
    assert any(r == dict(method='GET', path='/addons/self/info', status=200) for r in audit)
    assert any(r == dict(method='POST', path='/addons/self/options', status=200) for r in audit)
    assert all(r['status'] == 200 for r in audit), audit
    services = {}
    for entry in Path('/proc').iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            command = (entry / 'cmdline').read_bytes().replace(b'\0', b' ').decode()
            for name in ('/usr/local/lib/pi-paseo-ha/launch.mjs', '/usr/local/lib/pi-omnigent-ha/launch.mjs', 'next-server'):
                if name in command and not command.startswith('python'):
                    status = (entry / 'status').read_text()
                    for field in ('Uid:', 'Gid:'):
                        assert next(line for line in status.splitlines() if line.startswith(field)).split()[1:] == ['1000'] * 4, (name, field)
                    for required in ('Umask:\t0077', 'CapEff:\t0000000000000000', 'NoNewPrivs:\t1'):
                        assert required in status, (name, required)
                    services[name] = int(entry.name)
        except (FileNotFoundError, ProcessLookupError):
            pass
    assert len(services) == 3, services
    # The Supervisor fixture uses Etc/UTC. Check Pi Web applied its own option
    # after startup and after docker stop/start on the same /data volume.
    zone = json.loads(Path('/data/options.json').read_text())['timezone']
    assert zone == 'Asia/Taipei'
    assert Path('/etc/timezone').read_text().strip() == zone
    assert Path('/etc/localtime').samefile(Path('/usr/share/zoneinfo') / zone)
    print(f'Pi Web timezone verified: {zone}', file=sys.stderr)
    # Check the manifest that the running Next server loaded at startup, without
    # putting preview credentials in logs or artifacts.
    link = Path('/opt/piweb-source/package/.next/prerender-manifest.json')
    target = Path('/var/cache/pi-agent-preview/prerender-manifest.json')
    assert link.is_symlink() and link.resolve() == target
    directory = target.parent.stat()
    info = target.stat()
    assert (directory.st_uid, directory.st_gid, directory.st_mode & 0o777) == (1000, 1000, 0o700)
    assert (info.st_uid, info.st_gid, info.st_mode & 0o777) == (1000, 1000, 0o600)
    actual = json.loads(target.read_text())['preview']
    original = json.loads(Path('/opt/piweb-source/prerender-manifest.template.json').read_text())['preview']
    preview_hashes = {}
    for key, length in (('previewModeId', 32), ('previewModeSigningKey', 64), ('previewModeEncryptionKey', 64)):
        value = actual[key]
        assert len(value) == length and all(c in '0123456789abcdef' for c in value)
        assert value != original[key], f'{key} was not rotated at startup'
        preview_hashes[key] = hashlib.sha256(value.encode()).hexdigest()
    # Next 16.4 decides with server/preview-props.json, not with the manifest: it must be linked into
    # the same private directory, carry the very same rotated secrets, and the running server must
    # honour only the rotated id, never the build-time id that every published image contains.
    props_link = Path('/opt/piweb-source/package/.next/server/preview-props.json')
    props_target = Path('/var/cache/pi-agent-preview/preview-props.json')
    assert props_link.is_symlink() and props_link.resolve() == props_target
    props_info = props_target.stat()
    assert (props_info.st_uid, props_info.st_gid, props_info.st_mode & 0o777) == (1000, 1000, 0o600)
    props = json.loads(props_target.read_text())
    props_original = json.loads(Path('/opt/piweb-source/preview-props.template.json').read_text())
    for key in preview_hashes:
        assert props[key] == actual[key], f'{key} differs between the manifest and server/preview-props.json'
        assert props[key] != props_original[key], f'{key} in server/preview-props.json was not rotated at startup'
    preview_http = preview_id_statuses(props_original['previewModeId'], props['previewModeId'])
    assert preview_http['plain'] == 403, f'untrusted-Host control must be refused by the proxy: {preview_http}'
    assert preview_http['buildTime'] == 403, f'the published preview id still skips the proxy: {preview_http}'
    assert preview_http['live'] == 200, f'the rotated preview id must be the one Next honours: {preview_http}'
    pid = services['/usr/local/lib/pi-paseo-ha/launch.mjs']
    reader = subprocess.run(LAUNCHER + ['/usr/bin/python3', '-I', '-c',
        "import json,pathlib,sys; print(json.dumps(dict(s.split('=',1) for s in pathlib.Path('/proc/'+sys.argv[1]+'/environ').read_bytes().decode().split('\\0') if '=' in s)))", str(pid)],
        text=True, capture_output=True, timeout=10)
    assert reader.returncode == 0, reader.stderr
    env = json.loads(reader.stdout)
    assert env['HOME'] == '/data/pi-agent/home' and env['PI_CODING_AGENT_DIR'] == '/data/pi-agent'
    assert env['npm_config_cache'].startswith(env['HOME'] + '/') and env['UV_CACHE_DIR'].startswith(env['HOME'] + '/')
    identity = child_seam('identity', env)  # real launcher, IDs/groups/caps/no-new-privileges
    noauth = Path(tempfile.mkdtemp(prefix='ha-noauth-', dir='/tmp'))
    os.chown(noauth, 1000, 1000)
    clean = dict(PATH='/usr/local/bin:/usr/bin:/bin', HOME=str(noauth), CLAUDE_CONFIG_DIR=str(noauth / '.claude'),
                 DISABLE_TELEMETRY='1', DISABLE_AUTOUPDATER='1', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1')
    auth = subprocess.run(LAUNCHER + [CLI, 'auth', 'status', '--json'], env=clean, text=True, capture_output=True, timeout=30)
    assert auth.returncode != 0, 'no-auth fixture cannot pass login'
    assert json.loads(auth.stdout)['loggedIn'] is False, 'must report missing authentication'
    args = [CLI, '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
            '--permission-mode', 'default', '--allow-dangerously-skip-permissions']
    root_env = dict(clean, HOME='/tmp/ha-root-guard', CLAUDE_CONFIG_DIR='/tmp/ha-root-guard/.claude')
    root = subprocess.run(args, env=root_env, input='', text=True, capture_output=True, timeout=30)
    assert root.returncode != 0 and 'root' in root.stderr.lower() and 'permissions' in root.stderr.lower(), 'official root guard must remain intact'
    return dict(manifest=manifest, env=env, clean=clean, args=args,
                proof=dict(serviceUids={name: 1000 for name in services}, launcher=identity, previewHashes=preview_hashes,
                           previewProps=dict(linkedPrivate=True, sameSecretsAsManifest=True, httpStatuses=preview_http),
                           rootGuardRetained=True, supervisorFixture=True, loggedIn=False))


def preservation(context, data=Path('/data/pi-agent')):
    errors = []

    def check(name, condition, contract, expected=None, actual=None):
        if not condition:
            errors.append(dict(file=name, contract=contract, expected=expected, actual=actual))

    for name, record in context['manifest'].items():
        try:
            file = data / name
            if name == 'pi-paseo/daemon/paseo.pid':
                check(name, not file.exists(), 'stale root PID path absent')
                file, = file.parent.glob('.paseo.pid.root-migration-*')
            info = file.stat()
            if name in ('pi-paseo/state.json', 'omnigent-plugin/state.json'):
                saved = json.loads(file.read_text())
                original = json.loads(record['payload'])
                check(name, saved['enabled'] is False, 'explicit disabled choice')
                for key, value in original.items():
                    check(name, saved.get(key) == value, 'retained lifecycle field ' + key)
                if name.startswith('pi-paseo/'):
                    check(name, saved['installationId'] == 'synthetic-only', 'installation identity')
                    derived = dict(version=1, desiredEnabled=False, phase='disabled', daemonPid=None, daemonStartedAt=None)
                else:
                    derived = dict(nativeActive=False, loginConfirmed=False, phase='disabled', issue=None)
                unexpected = sorted(saved.keys() - original.keys() - derived.keys() - {'updatedAt'})
                check(name, not unexpected, 'unknown lifecycle fields', [], unexpected)
                for key, value in derived.items():
                    if key in saved:
                        check(name, saved[key] == value, 'expected derived lifecycle field ' + key, value, saved[key])
                if 'updatedAt' in saved:
                    check(name, isinstance(saved['updatedAt'], str) and saved['updatedAt'].endswith('Z'), 'lifecycle timestamp')
                check(name, (info.st_uid, info.st_gid, info.st_mode & 0o777) == (1000, 1000, 0o600), 'private owner/mode')
                continue  # only the frozen disable paths' exact derived fields
            actual = file.read_text()
            check(name, actual == record['payload'], 'exact bytes',
                  hashlib.sha256(record['payload'].encode()).hexdigest(), hashlib.sha256(actual.encode()).hexdigest())
            check(name, (info.st_uid, info.st_gid, info.st_mode & 0o777) == (1000, 1000, record['mode']), 'owner/mode',
                  [1000, 1000, record['mode']], [info.st_uid, info.st_gid, info.st_mode & 0o777])
            check(name, info.st_ino == record['ino'], 'same inode', record['ino'], info.st_ino)
            check(name, info.st_mtime_ns == record['mtime'], 'same mtime', record['mtime'], info.st_mtime_ns)
        except Exception as error:
            errors.append(dict(file=name, contract=f'{type(error).__name__}: {error}'))
    for name in ('pi-paseo/daemon/paseo.pid', 'omnigent-plugin/boot.json'):
        check(name, not (data / name).exists(), 'disabled runtime must not start')
    # prepare.py left these 0755 as a Home Assistant restore does; Agent Connect accepts only 0700 (0.15.45),
    # and the Claude Code / Codex login directories hold credentials.
    for name in ('pi-paseo', 'pi-paseo/daemon', 'home/.claude', 'home/.codex'):
        try:
            info = (data / name).lstat()
        except OSError as error:
            errors.append(dict(file=name, contract=f'{type(error).__name__}: {error}'))
            continue
        check(name, stat.S_ISDIR(info.st_mode) and (info.st_uid, info.st_gid, info.st_mode & 0o777) == (1000, 1000, 0o700),
              'private directory after a restore', [1000, 1000, 0o700], [info.st_uid, info.st_gid, info.st_mode & 0o777])
    restored = sorted(name for name, record in context['manifest'].items() if 'restoredMode' in record)
    return dict(success=not errors, preservedFiles=len(context['manifest']), restoredPrivate=restored, errors=errors,
                sharedRuntimeChoice='disabled')


def speech_archive(context):
    """Paseo unpacks downloaded speech models (*.tar.bz2) with `tar xf archive -C dir` as the service user
    (model-downloader.js). GNU tar needs bzip2 for that; the image had none up to 0.15.44 (0.15.45)."""
    import tarfile
    bzip2 = shutil.which('bzip2', path=context['env'].get('PATH'))
    assert bzip2, 'bzip2 is not on the service PATH'
    work = Path(tempfile.mkdtemp(prefix='ha-speech-', dir='/tmp'))
    try:
        payload = work / 'payload'
        (payload / 'sherpa-onnx-fixture').mkdir(parents=True)
        (payload / 'sherpa-onnx-fixture/tokens.txt').write_text('a 0\nb 1\n')
        (payload / 'sherpa-onnx-fixture/encoder.int8.onnx').write_bytes(os.urandom(65536))
        archive = work / 'sherpa-onnx-fixture.tar.bz2'
        with tarfile.open(archive, 'w:bz2') as tar:
            tar.add(payload / 'sherpa-onnx-fixture', arcname='sherpa-onnx-fixture')
        dest = work / 'extract'
        dest.mkdir()
        for path in (work, archive, dest):
            os.chown(path, 1000, 1000)
        result = subprocess.run(LAUNCHER + ['tar', 'xf', str(archive), '-C', str(dest)], env=context['env'],
                                capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, f'tar exited with code {result.returncode}: {result.stderr[-400:]}'
        for name in ('tokens.txt', 'encoder.int8.onnx'):
            got = (dest / 'sherpa-onnx-fixture' / name).read_bytes()
            assert got == (payload / 'sherpa-onnx-fixture' / name).read_bytes(), name
        return dict(bzip2=bzip2, tarExit=0, extractedFiles=2)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def nginx_worker_ids():
    """UID/GID of the running nginx worker: the account that has to reach the settings sockets."""
    for entry in Path('/proc').iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            if (entry / 'cmdline').read_bytes().startswith(b'nginx: worker process'):
                status = (entry / 'status').read_text().splitlines()
                return tuple(int(next(line for line in status if line.startswith(field)).split()[1]) for field in ('Uid:', 'Gid:'))
        except (FileNotFoundError, ProcessLookupError):
            pass
    raise AssertionError('no nginx worker process')


def reaches(uid, gid, directory_mode):
    """Can `uid` connect to a 0666 socket in a root-owned directory with this mode? (connected, refused)"""
    import socket
    with tempfile.TemporaryDirectory(dir='/run') as directory:
        os.chmod(directory, directory_mode)
        path = os.path.join(directory, 'probe.sock')
        server = socket.socket(socket.AF_UNIX)
        try:
            server.bind(path)
            os.chmod(path, 0o666)
            server.listen(1)
            probe = subprocess.run(['/usr/bin/setpriv', f'--reuid={uid}', f'--regid={gid}', '--clear-groups', '--',
                                    '/usr/bin/python3', '-I', '-c',
                                    'import socket, sys; socket.socket(socket.AF_UNIX).connect(sys.argv[1])', path],
                                   capture_output=True, text=True, timeout=15)
        finally:
            server.close()
    return probe.returncode == 0, 'PermissionError' in probe.stderr


def bridges(_, data=Path('/data/pi-agent')):
    """The settings pages through the installed nginx, with the fixture's private (0700) data root.

    Up to 0.15.32 their sockets were in the data root, and nginx's worker (nobody) needs search
    permission on every directory of a socket path: at 0700 every request was a 502. The control
    shows that this container enforces that too, so a socket moved back under a private directory
    fails this seam instead of passing by accident."""
    results, errors = {}, []
    for route in ('/omnigent/', '/paseo/', '/ai-accounts/'):
        try:
            with urllib.request.urlopen('http://127.0.0.1:30142' + route, timeout=5) as reply:
                assert reply.status == 200
            results[route] = 'passed'
        except Exception as error:
            results[route] = str(error)
    info = data.stat()
    if (info.st_uid, info.st_gid, info.st_mode & 0o7777) != (1000, 1000, 0o700):
        errors.append(f'data root is {info.st_uid}:{info.st_gid} {info.st_mode & 0o7777:o}, expected the fixture\'s 1000:1000 700')
    directory = SETTINGS_SOCKETS.lstat()
    if not stat.S_ISDIR(directory.st_mode) or (directory.st_uid, directory.st_gid, directory.st_mode & 0o7777) != (1000, 1000, 0o711):
        errors.append(f'{SETTINGS_SOCKETS} is {directory.st_uid}:{directory.st_gid} {directory.st_mode:o}, expected a 1000:1000 directory 711')
    for name in ('omnigent-ha.sock', 'paseo-ha.sock', 'ai-accounts-ha.sock'):
        try:
            socket_info = (SETTINGS_SOCKETS / name).lstat()
            if not stat.S_ISSOCK(socket_info.st_mode) or (socket_info.st_uid, socket_info.st_mode & 0o777) != (1000, 0o666):
                errors.append(f'{name} is {socket_info.st_uid} {socket_info.st_mode:o}, expected a UID 1000 socket 666')
        except FileNotFoundError:
            errors.append(f'{name} is missing from {SETTINGS_SOCKETS}')
        if os.path.lexists(data / name):
            errors.append(f'{name} of 0.15.32 is still in the data root')
    uid, gid = nginx_worker_ids()
    private, searchable = reaches(uid, gid, 0o700), reaches(uid, gid, 0o711)
    control = dict(worker=[uid, gid], privateDirectory='refused' if private == (False, True) else str(private),
                   searchableDirectory='connected' if searchable[0] else str(searchable))
    if uid == 0 or control['privateDirectory'] != 'refused' or control['searchableDirectory'] != 'connected':
        errors.append(f'control did not behave as on a real install: {control}')
    return dict(success=not errors and all(v == 'passed' for v in results.values()),
                routes=results, control=control, errors=errors)


def paseo_start_pair(request, target='paseo', wait=120, interval=3, sleep=time.sleep, clock=time.monotonic, timeline=None):
    """Start Agent Connect and make its pairing link through the add-on's own HTTP bridge, as the settings page does:
    page (token) -> status -> start -> poll until running and reachable -> pair. `request(method, path, body, headers)`
    returns (status, text). Asserts only the shape of the link and never returns, prints or stores it. 0.15.31 passed
    every other check while this one failed: the runtime directory belonged to root, the plugin's chmod of it failed
    (EPERM) at every start, the service never became ready and the page never offered a link."""
    rows = timeline if timeline is not None else []
    def step(name, method, path, body=None, extra=None):
        began = clock()
        status, text = request(method, path, body, extra or {})
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        error = data.get('error') if isinstance(data, dict) else None
        rows.append(dict(step=name, status=status, code=error.get('code') if isinstance(error, dict) else None,
                         phase=data.get('phase') if isinstance(data, dict) else None, ms=int((clock() - began) * 1000)))
        return status, text, data
    status, page, _ = step('page', 'GET', '/paseo/')
    found = re.search(r'<meta name="paseo-token" content="([0-9a-f]{64})"', page)
    assert status == 200 and found, f'settings page gave no token (status {status})'
    auth = {'X-Paseo-Token': found.group(1), 'Sec-Fetch-Site': 'same-origin'}
    status, _, state = step('status', 'GET', '/api/paseo', None, auth)
    assert status == 200 and state.get('enabled') is True, f'Agent Connect is not enabled (status {status}, phase {state and state.get("phase")})'
    status, _, state = step('start', 'POST', '/api/paseo', dict(action='start', target=target), auth)
    assert status == 200, f'start refused (status {status}, code {rows[-1]["code"]})'
    deadline = clock() + wait
    while True:
        sleep(interval)
        status, _, state = step('poll', 'GET', '/api/paseo', None, auth)
        assert status == 200, f'status failed (status {status}, code {rows[-1]["code"]})'
        if state.get('running') and state.get('reachable') and not state.get('configurationPending') and state.get('phase') in ('running', 'ready'):
            break
        assert state.get('phase') != 'error', 'service never became ready: phase=error, the page button stays disabled'
        assert clock() < deadline, f'service not ready in {wait}s: phase={state.get("phase")}'
    status, _, data = step('pair', 'POST', '/api/paseo', dict(action='pair', target=target), auth)
    assert status == 200 and isinstance(data, dict), f'pair failed (status {status}, code {rows[-1]["code"]})'
    origin = dict(paseo='https://app.paseo.sh', woowtech='https://smart.woowtech.io', apporo='https://smart.apporo.ai')[target]
    url = data.get('url')
    assert isinstance(url, str) and data.get('target') == target and url.startswith(origin + '/#offer='), 'pairing link is not <origin>/#offer=...'
    offer = url[len(origin) + len('/#offer='):]
    assert re.fullmatch(r'[A-Za-z0-9_-]{16,}', offer), 'pairing offer is not base64url'
    return dict(target=target, origin=origin, offerPrefix=True, offerLength=len(offer), base64url=True, steps=len(rows))


def unix_request(socket_path):
    import socket

    def request(method, path, body=None, headers=None):
        class Connection(http.client.HTTPConnection):
            def connect(self):
                self.sock = socket.socket(socket.AF_UNIX)
                self.sock.settimeout(60)
                self.sock.connect(socket_path)
        connection = Connection('localhost')
        sent = dict(headers or {})
        payload = None
        if body is not None:
            payload = json.dumps(body)
            sent['Content-Type'] = 'application/json'
        try:
            connection.request(method, path, payload, sent)
            reply = connection.getresponse()
            return reply.status, reply.read().decode()
        finally:
            connection.close()
    return request


def agent_connect_pair(context):
    """The runtime user starts Agent Connect in a throwaway data directory (the installed Paseo runtime, no provider
    login, no model call) and gets a pairing link. Separate from the service's own data volume, so the strict
    comparisons of the other seams stay as they are. Never prints the link."""
    root = Path(tempfile.mkdtemp(prefix='ha-paseo-pair-', dir='/tmp'))
    os.chown(root, 1000, 1000)
    os.chmod(root, 0o700)
    home = root / 'home'
    env = {k: v for k, v in context['env'].items() if k not in ('PI_PASEO_RUNTIME_DIR', 'PI_PASEO_AUTO_SETUP')}
    env.update(HOME=str(home), PI_CODING_AGENT_DIR=str(root), PI_AGENT_DATA_DIR=str(root),
               npm_config_cache=str(home / '.cache/npm'), UV_CACHE_DIR=str(home / '.cache/uv'), XDG_CACHE_HOME=str(home / '.cache'))
    prepare = subprocess.run(LAUNCHER + ['/bin/mkdir', '-p', str(home)], env=env, capture_output=True, text=True, timeout=20)
    assert prepare.returncode == 0, prepare.stderr
    socket_path = str(root / 'bridge.sock')
    bridge = subprocess.Popen(LAUNCHER + ['node', '/ha-nonroot/paseo-bridge.mjs', socket_path], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(60):
            if os.path.exists(socket_path):
                break
            assert bridge.poll() is None, 'Agent Connect bridge exited: ' + bridge.stderr.read()[-400:]
            time.sleep(0.5)
        rows = []
        try:
            shape = paseo_start_pair(unix_request(socket_path), timeline=rows)
        except AssertionError as error:
            state = root / 'pi-paseo/state.json'
            code = (json.loads(state.read_text()).get('lastError') or {}).get('code') if state.is_file() else None
            return dict(success=False, error=str(error), lastErrorCode=code, timeline=rows)
        return dict(shape, ranAs=1000, timeline=rows)
    finally:
        try:  # ask the plugin to stop its daemon first
            request = unix_request(socket_path)
            _, page = request('GET', '/paseo/')
            token = re.search(r'name="paseo-token" content="([0-9a-f]{64})"', page).group(1)
            request('POST', '/api/paseo', dict(action='stop'), {'X-Paseo-Token': token, 'Sec-Fetch-Site': 'same-origin'})
        except Exception:
            pass
        bridge.terminate()
        try:
            bridge.wait(timeout=15)
        except subprocess.TimeoutExpired:
            bridge.kill()
        # Whatever this seam started (the daemon renames itself) is found by its environment and ended: no leftover.
        for entry in Path('/proc').iterdir():
            if entry.name.isdecimal():
                try:
                    if f'PI_CODING_AGENT_DIR={root}'.encode() in (entry / 'environ').read_bytes().split(b'\0'):
                        os.kill(int(entry.name), 15)
                except (OSError, ProcessLookupError):
                    pass
        time.sleep(2)
        shutil.rmtree(root, ignore_errors=True)


def cli_initialize(context):
    # Drain bytes directly: text readline can hide buffered control responses
    # behind a selector that is watching only the underlying file descriptor.
    proc = subprocess.Popen(LAUNCHER + context['args'], env=context['clean'],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    selector = selectors.DefaultSelector()
    try:
        request = dict(type='control_request', request_id='offline-init', request=dict(subtype='initialize', hooks={}))
        proc.stdin.write((json.dumps(request) + '\n').encode())
        proc.stdin.flush()
        selector.register(proc.stdout, selectors.EVENT_READ)
        pending = b''
        until = time.monotonic() + 30
        while time.monotonic() < until:
            if not selector.select(1):
                if proc.poll() is not None:
                    break
                continue
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                break
            pending += chunk
            while b'\n' in pending:
                line, pending = pending.split(b'\n', 1)
                if not line.strip():
                    continue
                response = json.loads(line)
                if response.get('type') == 'control_response' and response.get('response', {}).get('request_id') == 'offline-init':
                    assert response['response']['subtype'] == 'success', response
                    return dict(officialCliInitialized=True, loggedIn=False, modelCalls=0)
        raise AssertionError('official CLI must initialize as nonroot with no user message')
    finally:
        selector.close()
        proc.terminate()
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()


def main():
    seams = dict(preservation=preservation, bridges=bridges)
    seams['speech-archive'] = speech_archive
    seams['agent-connect-pair'] = agent_connect_pair
    for name in ('caches', 'next-cache', 'pty', 'native-runtime', 'omnigent-python', 'shared-enabled'):
        seams[name] = lambda context, name=name: child_seam(name, context['env'])
    seams['official-cli'] = cli_initialize
    seams['official-provider'] = lambda context: child_seam('official-provider', context['env'])
    report = diagnose(prerequisites, seams)
    print(json.dumps(report))
    return 0 if report['success'] else 1 if report['hardPrerequisitesPassed'] else 78


if __name__ == '__main__':
    sys.exit(main())
