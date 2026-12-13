#!/usr/bin/env python3
"""A fake `docker` for the driver-glue tests (test_driver_glue.py): no container runs, nothing is pulled.

It answers the docker commands stop_path.py and the Store's UpgradeTestEnv use, on the directories they mount:
  - the mock Supervisor: its probe, `python -c` (the probe's fetch), the listing scripts (run here, with this Python,
    on the directory mounted at /upgrade-data) and its request log (state/requests.log, written for the add-on);
  - this run's image: stops at the first reset check as 0.1.22 does (option on, or a receipt at the default path
    or at WOOW_RESET_RECEIPT), with the message for what the receipt holds (since 0.1.23), else starts normally. With
    acknowledge_reset_receipt equal to the id inside a regular receipt in 0.1.21's format it keeps the receipt under
    <receipt>.acknowledged-<id> (link, then unlink), logs the acknowledgement and starts normally; with the option set
    and no receipt it logs the leftover-option warning and starts normally;
  - the released image (FAKE_OLD_IMAGE): 0.1.21's reset helper. Option off: removes a receipt. Option on and no
    receipt: deletes /data/pi-agent and /data/claude, writes its receipt (date -u +%Y-%m-%dT%H:%M:%SZ), and its
    options save is answered 404 as the Store's mock answers it. Then it starts normally.
A normal start writes what a real one writes after the first check: the pi state store from its skeleton (an
existing directory gets the skeleton's attributes, as `cp -a` gives them; a settings.json without "tuiMode" is
replaced, as pi-seed's settings migration does), `chmod 700`, init-woow step 7's
settings.json (a new file at every start), init-user's directories and its history (touched at every start), the
workspace task. The add-on writes at `docker run`, so every write falls between the driver's two manifests.

Environment: FAKE_DOCKER_STATE (its state directory), FAKE_DOCKER_MODE (flags, comma separated), FAKE_ROOTFS and
FAKE_OLD_ROOTFS (the files each image holds), FAKE_REVISION and FAKE_OLD_REVISION (their revision labels),
FAKE_OLD_IMAGE (the released image's reference, REF@sha256:...).
Flags: new-deletes, new-changes, new-adds (0.1.22 deletes, rewrites or adds a file in /data/pi-agent while it
stops), new-touches (chmods /data/pi-agent to its own mode: only its ctime changes), new-touches-receipt (sets the
receipt's times), new-starts (0.1.22 ignores the trigger and starts), new-stops-late (0.1.22 passes the first check,
runs step 4 and stops at the second), old-keeps-receipt (0.1.21 leaves the receipt with the option off),
old-keeps-seed (0.1.21's reset deletes nothing), old-save-accepted (the options save is answered 200),
old-no-receipt (0.1.21's reset writes no receipt), old-ignores-stop (docker stop leaves 0.1.21 running).
The acknowledgement (this run's image): new-ack-keeps-receipt (logs the acknowledgement but leaves the receipt at its
name), new-ack-copies (writes a copy under the new name, a new inode, and removes the receipt), new-ack-no-log (keeps
the receipt under its new name without logging it), new-ack-ignores-mismatch (acknowledges a receipt whose id is not
the option's), new-follows-symlink (reads a receipt symlink's target and acknowledges the symlink).
Per version (old- or new-): -other-image (docker inspect shows the container running another image),
-data-elsewhere (docker inspect shows /data mounted from another directory), -no-settings-write (a normal start does
not replace /data/vscode/User/settings.json), -no-history-touch (it does not touch /data/.zsh_history).
The environment: old-image-missing (docker image inspect of the released image fails, as after a failed pull),
receipt-gone-before-old (the receipt the driver wrote for 0.1.21 is gone when the mock first lists the data).
"""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import verdict as V  # noqa: E402  (the exact log lines the verdicts match)

STATE = pathlib.Path(os.environ.get('FAKE_DOCKER_STATE', 'fake-docker-state'))
MODE = set(filter(None, os.environ.get('FAKE_DOCKER_MODE', '').split(',')))
OLD_IMAGE = os.environ.get('FAKE_OLD_IMAGE', '')
NEW_IMAGE_ID, OLD_IMAGE_ID = 'sha256:' + 'a' * 64, 'sha256:' + 'b' * 64
SKELETON_NS = 1_500_000_000_000_000_000
UPSTREAM = {'/etc/s6-overlay/s6-rc.d/code-server/run': "bashio::log.info 'Starting code-server...'\n",
            '/etc/s6-overlay/s6-rc.d/code-server/dependencies.d/init-code-server': '',
            '/etc/s6-overlay/s6-rc.d/code-server/dependencies.d/init-user': ''}
for _s in ('init-code-server', 'init-user', 'woow-connectors'):
    UPSTREAM[f'/etc/s6-overlay/s6-rc.d/{_s}/dependencies.d/init-woow'] = ''
BASE = ['s6-rc: info: service s6rc-oneshot-runner: starting', 's6-rc: info: service s6rc-oneshot-runner successfully started',
        's6-rc: info: service init-mysql: starting', 's6-rc: info: service init-mysql successfully started',
        's6-rc: info: service init-mosquitto: starting', 's6-rc: info: service init-mosquitto successfully started',
        's6-rc: info: service nginx-direct: starting', 's6-rc: info: service nginx-direct successfully started',
        's6-rc: info: service init-woow: starting']
DEPENDENTS = ('init-user', 'init-code-server', 'woow-connectors')
INDEPENDENTS = ('init-mysql', 'init-mosquitto', 'nginx-direct')


def bashio(level, text):
    return f'\x1b[{31 if level == "ERROR" else 32}m[13:50:01] {level}: {text}\x1b[0m'


WORKSPACE = bashio('INFO', 'init-woow: workspace directory /share/projects ready')  # init-woow step 4
UP = [WORKSPACE, bashio('INFO', V.DONE_LINE), 's6-rc: info: service init-woow successfully started'] + [
    x for s in DEPENDENTS for x in (f's6-rc: info: service {s}: starting', f's6-rc: info: service {s} successfully started')] + [
    's6-rc: info: service code-server: starting', bashio('INFO', V.CODE_SERVER_STARTING),
    's6-rc: info: service code-server successfully started', '[2026-12-11T13:50:03.000Z] info  HTTP server listening on http://0.0.0.0:1337/']
STOPPED = [bashio('ERROR', V.STOP_LINE), 's6-rc: warning: unable to start service init-woow: command exited 1',
           V.RC_INIT_WARNING_PREFIX + ' Check your logs.', V.RC_INIT_FATAL]


def rfc(ns):
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(ns // 10**9)) + '.%09dZ' % (ns % 10**9)


def load():
    p = STATE / 'state.json'
    return json.loads(p.read_text()) if p.exists() else {'containers': {}}


def save(s):
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / 'state.json').write_text(json.dumps(s))


def opt(args, name):
    return [args[i + 1] for i, a in enumerate(args[:-1]) if a == name]


def mock_of(s):
    return next((c for c in reversed(list(s['containers'].values())) if c.get('mock') and not c.get('removed')), None)


def addon(s):
    return next((c for c in reversed(list(s['containers'].values())) if c.get('addon') and not c.get('removed')), None)


def log_requests(s, lines):
    mock = mock_of(s)
    if mock:
        with open(pathlib.Path(mock['mounts']['/state']) / 'requests.log', 'a', encoding='utf-8') as f:
            f.write(''.join(line + '\n' for line in lines))


def step4(root):
    """init-woow step 4: the workspace and its task, unless they exist."""
    tasks = root / 'share/projects/.vscode/tasks.json'
    if not tasks.exists():
        tasks.parent.mkdir(parents=True, exist_ok=True)
        tasks.write_text('{"version": "2.0.0"}\n')


def normal_start(root, version):
    """What a normal start of `version` ('old' or 'new') writes after the first reset check (module docstring)."""
    step4(root)
    data, pa = root / 'data', root / 'data/pi-agent'
    for d in ('home/.pi/agent', 'sessions', 'skills', 'npm-global/bin', 'claude', 'codex'):
        (pa / d).mkdir(parents=True, exist_ok=True)
    os.chmod(pa / 'sessions', 0o755)  # cp -a gives an existing directory the skeleton's mode and times
    os.utime(pa / 'sessions', ns=(SKELETON_NS, SKELETON_NS))
    settings = pa / 'settings.json'
    if settings.exists():  # pi-seed's settings migration: a file without "tuiMode" is replaced with one that has it
        current = json.loads(settings.read_text())
        if isinstance(current, dict) and 'tuiMode' not in current:
            (pa / 'settings.json.pi-seed').write_text(json.dumps({**current, 'tuiMode': 'regular'}, indent=2) + '\n')
            os.chmod(pa / 'settings.json.pi-seed', settings.stat().st_mode & 0o777)
            os.replace(pa / 'settings.json.pi-seed', settings)
    for rel, text in (('.woow-pi-store', ''), ('settings.json', '{"tuiMode":"regular"}\n'), ('mcp.json', '{"mcpServers":{}}\n'),
                      ('claude/.claude.json', '{"mcpServers":{}}\n')):
        if not (pa / rel).exists():
            (pa / rel).write_text(text)
    os.chmod(pa, 0o700)
    os.chmod(pa / 'claude', 0o700)
    user = data / 'vscode/User'
    user.mkdir(parents=True, exist_ok=True)
    if f'{version}-no-settings-write' not in MODE:
        (user / 'settings.json.tmp').write_text('{"merged": %d}\n' % time.time_ns())
        os.replace(user / 'settings.json.tmp', user / 'settings.json')  # jq, then mv: a new file each start
    (data / 'vscode/extensions').mkdir(parents=True, exist_ok=True)
    for d in ('claude', 'git', '.ssh'):
        (data / d).mkdir(exist_ok=True)
    (data / 'git/.gitconfig').touch()
    if f'{version}-no-history-touch' not in MODE:
        (data / '.zsh_history').touch()  # init-user: `touch` at every start


def stop_writes(data):
    """What the flags make 0.1.22 do to /data while it stops."""
    receipt = data / '.woow-reset-pi-state'
    if 'new-deletes' in MODE:
        next(p for p in (data / 'pi-agent/auth.json', data / 'pi-agent/settings.json') if p.exists()).unlink()
    if 'new-changes' in MODE:
        next(p for p in (data / 'claude/settings.json', data / 'pi-agent/settings.json') if p.exists()).write_text('{"x": 1}\n')
    if 'new-adds' in MODE:
        (data / 'pi-agent/written-by-the-stop.txt').write_text('x')
    if 'new-touches' in MODE:
        os.chmod(data / 'pi-agent', os.stat(data / 'pi-agent').st_mode & 0o7777)
    if 'new-touches-receipt' in MODE and receipt.exists():
        os.utime(receipt, None)


def first_check(receipt, name, ack):
    """(the stop message or None, the id to acknowledge or None) of the first reset check with the option off, as the
    helper decides it since 0.1.23; `receipt` is the path on this side, `name` the one the add-on sees."""
    if not receipt.parent.is_dir():
        return V.RECEIPT_MESSAGE.format(receipt=name), None
    if not os.path.lexists(receipt):
        return None, None
    if receipt.is_symlink() and 'new-follows-symlink' not in MODE or not receipt.is_file():
        return V.NOT_REGULAR_MESSAGE.format(receipt=name), None
    content = receipt.read_text()
    if not V.RECEIPT_021_FORMAT.fullmatch(content if content.endswith('\n') else content + '\n'):
        return V.BAD_FORMAT_MESSAGE.format(receipt=name), None
    rid = content.strip()
    if not ack:
        return V.RECEIPT_ID_MESSAGE.format(receipt=name, id=rid), None
    if ack != rid and 'new-ack-ignores-mismatch' not in MODE:
        return V.MISMATCH_MESSAGE.format(receipt=name, id=rid), None
    if os.path.lexists(receipt.parent / f'{receipt.name}.acknowledged-{rid}'):
        return V.EXISTS_MESSAGE.format(receipt=name, id=rid), None
    return None, rid


def acknowledge(receipt, rid):
    """What the helper's acknowledgement does (unless a flag changes it): the receipt keeps its inode under the new name."""
    kept = receipt.parent / f'{receipt.name}.acknowledged-{rid}'
    if 'new-ack-keeps-receipt' in MODE:
        return
    if 'new-ack-copies' in MODE:
        kept.write_bytes(receipt.read_bytes())
    else:
        os.link(receipt, kept, follow_symlinks=False)
    receipt.unlink()


def start_new(s, c):
    """This run's image (0.1.22 and later)."""
    data, root = pathlib.Path(c['data']), pathlib.Path(c['root'])
    options = json.loads((data / 'options.json').read_text())
    override = next((e.split('=', 1)[1] for e in c['env'] if e.startswith('WOOW_RESET_RECEIPT=')), None)
    log_requests(s, ['GET /addons/self/options/config 200', 'GET /addons/self/info 200'])
    receipt = data / (override or V.DEFAULT_RECEIPT)[len('/data/'):]
    ack, rid, first = options.get(V.ACK_OPTION) or '', None, []
    if options.get('reset_pi_state') is True:
        trigger = V.OPTION_MESSAGE
    else:
        trigger, rid = first_check(receipt, override or V.DEFAULT_RECEIPT, ack)
        if rid:
            acknowledge(receipt, rid)
            first = [] if 'new-ack-no-log' in MODE else [bashio('INFO', V.ACK_INFO.format(id=rid))]
        elif not trigger and ack:
            first = [bashio('WARNING', V.ACK_UNUSED_LINE)]
    if trigger and 'new-starts' not in MODE:
        late = []
        if 'new-stops-late' in MODE:  # the first check passes, step 4 runs, the second check stops
            step4(root)
            late = [WORKSPACE]
        stop_writes(data)
        c.update(kind='exit', exit_code=1, finished_ns=c['started_ns'] + 500_000_000, lines=BASE + late + [trigger] + STOPPED)
    else:
        normal_start(root, 'new')
        c.update(kind='up', lines=BASE + first + UP)


def start_old(s, c):
    """The released image (0.1.21's reset helper and init-woow lines)."""
    data, root = pathlib.Path(c['data']), pathlib.Path(c['root'])
    options = json.loads((data / 'options.json').read_text())
    receipt = data / '.woow-reset-pi-state'
    log_requests(s, ['GET /addons/self/options/config 200', 'GET /addons/self/info 200'])
    line = None
    if options.get('reset_pi_state') is not True:
        if os.path.lexists(receipt):
            if 'old-keeps-receipt' not in MODE:
                receipt.unlink()
            line = bashio('INFO', V.OLD_CLEARED_LINE)
    elif not os.path.lexists(receipt):
        if 'old-keeps-seed' not in MODE:
            shutil.rmtree(data / 'pi-agent', ignore_errors=True)
            shutil.rmtree(data / 'claude', ignore_errors=True)
        if 'old-no-receipt' not in MODE:
            receipt.write_text(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()) + '\n')
        log_requests(s, ['GET /addons/self/info 200', f'POST /addons/self/options {200 if "old-save-accepted" in MODE else 404}'])
        line = bashio('ERROR', V.OLD_REVERT_FAILED_LINE)
    normal_start(root, 'old')
    c.update(kind='up', lines=BASE + ([line] if line else []) + UP)


def running(c):
    if c.get('stopped_ns'):
        return False
    return time.time_ns() < c['finished_ns'] if c['kind'] == 'exit' else True


def state_of(c):
    run_now = running(c)
    finished = c.get('stopped_ns') or c.get('finished_ns')
    return {'Status': 'running' if run_now else 'exited', 'Running': run_now, 'Paused': False, 'Restarting': False,
            'OOMKilled': False, 'ExitCode': 0 if run_now else (0 if c.get('stopped_ns') and c['kind'] == 'up' else c.get('exit_code', 0)),
            'StartedAt': rfc(c['started_ns']), 'FinishedAt': '0001-01-01T00:00:00Z' if run_now else rfc(finished)}


def image_info(ref):
    old = ref == OLD_IMAGE
    labels = {'io.hass.version': '0.1.21' if old else os.environ.get('FAKE_VERSION', '0.1.22'), 'io.hass.arch': 'amd64',
              'org.opencontainers.image.revision': os.environ['FAKE_OLD_REVISION' if old else 'FAKE_REVISION']}
    return {'Id': OLD_IMAGE_ID if old else NEW_IMAGE_ID, 'Created': '2026-12-11T00:00:00Z', 'Architecture': 'amd64',
            'RepoDigests': [ref] if old and '@' in ref else [],
            'Config': {'Labels': labels, 'Env': ['S6_BEHAVIOUR_IF_STAGE2_FAILS=2', 'S6_CMD_WAIT_FOR_SERVICES_MAXTIME=0']}}


def run_rm(args):
    """docker run --rm: UpgradeTestEnv.close()'s clean-up, or a file of the image (sha256sum, stat, cat)."""
    ep = opt(args, '--entrypoint')
    if ep == ['sh']:
        work = pathlib.Path(opt(args, '--mount')[0].split('source=')[1].split(',')[0])
        for child in work.iterdir():
            shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
        return 0
    image = args[args.index(ep[0]) + 1]
    rootfs = pathlib.Path(os.environ['FAKE_OLD_ROOTFS' if image == OLD_IMAGE else 'FAKE_ROOTFS'])
    rc = 0
    for path in args[args.index(ep[0]) + 2:]:
        if ep[0] == 'stat' and path in ('-c', '%n'):
            continue
        src = rootfs / path.lstrip('/')
        content = src.read_bytes() if src.exists() else UPSTREAM.get(path, '').encode() if path in UPSTREAM else None
        if content is None:
            rc = 1
        elif ep[0] == 'sha256sum':
            print(f'{hashlib.sha256(content).hexdigest()}  {path}')
        elif ep[0] == 'stat':
            print(path)
        elif ep[0] == 'cat':
            sys.stdout.write(content.decode())
    return rc


def exec_(s, args):
    i = 1
    while args[i].startswith('-'):
        i += 2 if args[i] in ('-w', '-e') else 1
    name, cmd = args[i], args[i + 1:]
    c = s['containers'][name]
    if c.get('mock'):
        if cmd[:3] == ['python', '/tooling/mock_supervisor.py', 'probe']:
            url, a = opt(cmd, '--url')[0], addon(s)
            if '127.0.0.1' in url:
                return 0
            return 0 if a and a['kind'] == 'up' and running(a) else 1
        if cmd[:2] == ['python', '-c']:
            print('ok')
            return 0
        if cmd[:2] == ['python', '-']:
            host = c['mounts']['/upgrade-data']
            if 'receipt-gone-before-old' in MODE and not any(x.get('addon') for x in s['containers'].values()):
                pathlib.Path(host, 'data/.woow-reset-pi-state').unlink(missing_ok=True)
            r = subprocess.run([sys.executable, '-I', '-', host, *cmd[3:]], input=sys.stdin.read(), capture_output=True, text=True)
            sys.stdout.write(r.stdout.replace(json.dumps(host)[1:-1], '/upgrade-data'))
            sys.stderr.write(r.stderr)
            return r.returncode
        print(f'fake docker: unsupported exec in the mock: {cmd[:3]}', file=sys.stderr)
        return 2
    if not running(c):
        print(f'Error response from daemon: container {name} is not running', file=sys.stderr)
        return 1
    if cmd[:1] == ['/command/s6-rc']:
        print('\n'.join(list(INDEPENDENTS) + (['init-woow', *DEPENDENTS, 'code-server'] if c['kind'] == 'up' else [])))
    elif cmd[:1] == ['/command/s6-rc-db']:
        print('base\ninit-woow')
    else:
        print('fake output')
    return 0


def main(args):
    s = load()
    if args[:2] == ['image', 'inspect']:
        if args[2] == OLD_IMAGE and 'old-image-missing' in MODE:
            print(f'Error response from daemon: No such image: {args[2]}', file=sys.stderr)
            return 1
        print(json.dumps([image_info(args[2])]))
        return 0
    if args[:1] == ['network']:
        return 0
    if args[:1] == ['run'] and '--rm' in args:
        return run_rm(args)
    if args[:1] == ['run']:
        name = opt(args, '--name')[0]
        mounts = {m.split('target=')[1].split(',')[0]: m.split('source=')[1].split(',')[0] for m in opt(args, '--mount')}
        c = {'name': name, 'started_ns': time.time_ns(), 'env': opt(args, '-e'), 'mounts': mounts}
        if '/tooling/mock_supervisor.py' in args:
            c['mock'] = True
        else:
            image = args[-1]
            c.update(addon=True, image=image, old=image == OLD_IMAGE, data=mounts['/data'], root=str(pathlib.Path(mounts['/data']).parent))
            s['containers'][name] = c
            (start_old if c['old'] else start_new)(s, c)
        s['containers'][name] = c
        save(s)
        print('0' * 64)
        return 0
    if args[:1] == ['exec']:
        return exec_(s, args)
    if args[:1] == ['inspect']:
        if args[1] == '-f':
            print(json.dumps(state_of(s['containers'][args[3]])) + ' 0')
            return 0
        c = s['containers'][args[1]]
        version = 'old' if c.get('old') else 'new'
        image_id = OLD_IMAGE_ID if c.get('old') else NEW_IMAGE_ID
        if c.get('addon') and f'{version}-other-image' in MODE:
            image_id = 'sha256:' + 'c' * 64
        mounts = {dst: src + '-elsewhere' if c.get('addon') and dst == '/data' and f'{version}-data-elsewhere' in MODE else src
                  for dst, src in c['mounts'].items()}
        print(json.dumps([{'Name': '/' + c['name'], 'Image': image_id, 'State': state_of(c),
                           'Config': {'Env': c['env']}, 'HostConfig': {'RestartPolicy': {'Name': 'no'}},
                           'Mounts': [{'Source': src, 'Destination': dst, 'RW': True} for dst, src in mounts.items()]}]))
        return 0
    if args[:1] == ['logs']:
        c = s['containers'][args[-1]]
        print('\n'.join(f'{rfc(c["started_ns"] + i * 1000)} {line}' for i, line in enumerate(c.get('lines') or [])))
        return 0
    if args[:1] == ['stop']:
        c = s['containers'][args[-1]]
        if running(c) and not (c.get('old') and 'old-ignores-stop' in MODE):
            c['stopped_ns'] = time.time_ns()
        save(s)
        print(args[-1])
        return 0
    if args[:1] == ['rm']:
        for name in args[1:]:
            if name in s['containers']:
                s['containers'][name]['removed'] = True
        save(s)
        return 0
    print(f'fake docker: unsupported {args[:3]}', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
