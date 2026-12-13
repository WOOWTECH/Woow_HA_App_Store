#!/usr/bin/env python3
"""Reset stop-path check on this run's built amd64 image (the stop path 0.1.22 added).

The stop-path job in .github/workflows/build.yml runs it on every pull request, on the image Build (amd64) saved
for the upgrade test. Below and in the verdicts, 0.1.22 names this run's image, whatever version its config.yaml has.

Runs the image under the Woow_HA_App_Store mock Supervisor exactly as the upgrade test does (its
.addon-sync/upgrade_runtime.py, checked out at a pinned commit and imported, never changed):
UpgradeTestEnv makes the hassio network, the mock at 172.30.32.2 and fresh data directories; the
add-on's `docker run` arguments are the ones UpgradeTestEnv.start() builds (captured, not rewritten),
with one `-e WOOW_RESET_RECEIPT=...` added for S3 only.

  S0  control: no receipt, reset_pi_state false. Must start as the upgrade test judges it (watchdog
      /healthz answers, then 60 s up). If it does not, the environment is broken: exit 3, and no
      other scenario runs.
  S1  a receipt at /data/.woow-reset-pi-state, option false (its content is not a receipt id).
  S2  reset_pi_state: true, no receipt.
  S3  a receipt lookup error: WOOW_RESET_RECEIPT=/data/not-a-dir/receipt where /data/not-a-dir is a
      regular file, so opening the parent fails with ENOTDIR. A symlink at the receipt path would not
      do (the helper uses lstat, so it is simply present) and an unsearchable parent would not either
      (the add-on runs as root with CAP_DAC_OVERRIDE).
  S1b S1 with /data/pi-agent and /data/claude pre-seeded (SEED_DIRS, SEED_FILES).
  S2b S2 with the same pre-seeded data: with the option on and no receipt, 0.1.21 deleted both trees.
      For S1b and S2b the mock lists both trees (MANIFEST_SCRIPT: type, inode, mode, owner, size,
      mtime_ns, sha256, link count, ctime_ns, and the time the listing began and ended) right before
      docker run and again after the container stops; the two manifests must be identical, and their
      times must bracket the container's StartedAt and FinishedAt.

acknowledge_reset_receipt (since 0.1.23), each on a fresh data root with pre-seeded data:
  A1  a receipt in 0.1.21's format, option false, acknowledge_reset_receipt set to its id (UPGRADE_SEED_FILES, so a
      normal start leaves every pre-seeded file alone). Must start as S0 does, keep the receipt under
      .woow-reset-pi-state.acknowledged-<id> (the same file, unchanged) and leave every pre-seeded file as it was. The
      mock lists the whole data root and /share right before docker run and after docker stop.
  A2  as A1, but acknowledge_reset_receipt set to another id: a stop scenario (the mismatch message), as S1b.
  A3  the receipt is a symlink to a file holding a receipt id, acknowledged with that id: a stop scenario (the "not a
      regular file" message), as S1b; the symlink and the file it points to must be as they were.

Upgrade scenarios: the released 0.1.21 image (--old-image, pinned by digest; --old-source, the v0.1.21 commit
checked out), then this run's image, on the same data root of one UpgradeTestEnv, as the upgrade test runs
them. The data root is pre-seeded (SEED_DIRS, UPGRADE_SEED_FILES); the mock lists the whole data root and
/share right before 0.1.21's docker run, after 0.1.21 stopped (right before 0.1.22's docker run) and after
0.1.22 exited or stopped.
  U1  the update procedure: a 0.1.21 receipt and the option off. 0.1.21 starts once (it must remove the
      receipt and keep the data), is stopped, then 0.1.22 must start normally and keep the data.
  U2  stuck: the option on and no receipt. 0.1.21 deletes the pre-seeded trees, writes its receipt and fails
      to save the options (the Store's mock does not mock POST /addons/self/options and answers 404; the
      0.1.21 helper treats every status but 200 alike), so the receipt stays. Then 0.1.22 with the option
      still on must stop at the first check and leave everything as 0.1.21 left it. 0.1.21 already made the
      workspace, so step 4 would write nothing: that the stop is at the first check, not the second, is read from
      the log (no step-4 line; the control S0 must log it, and the source must log it between the two checks).
  U2b as U2, then 0.1.22 with the option turned off: it must stop on the receipt the same way, with the message that
      names the receipt id 0.1.21 wrote.
  U3  as U2b, then 0.1.22 with the option off and acknowledge_reset_receipt set to the id read from the receipt 0.1.21
      left: it must start normally and keep that receipt under its new name.

The released image is used only when its pull succeeded (--old-pull, the pull step's outcome) and it passes
check_old_image(); otherwise U1, U2, U2b and U3 are NOT_RUN (a harness problem, exit 2) and the other scenarios still
run.

Each scenario gets a new UpgradeTestEnv. The stop scenarios are watched from docker run until the container
exits or a window derived from S0's cold start ends; the watchdog is probed from the mock about every second.
verdict.py decides; evidence (full log, docker inspect, data listing, mock requests, argv, and the manifests of
the pre-seeded data) goes to --evidence. Exit: 0 confirmed or partial, 1 refuted or contradicted, 2 harness
problem, 3 environment broken.

  stop_path.py run --tooling DIR --source DIR --image REF --expect-revision SHA --evidence DIR --work DIR
                  --old-image REF@DIGEST --old-source DIR --old-revision SHA [--old-pull OUTCOME]
                  [--sbom FILE --archive-manifest FILE]
  stop_path.py selfcheck --evidence DIR
"""
from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import os
import pathlib
import re
import secrets
import stat
import subprocess
import sys
import time
import traceback

import verdict as V

ACK_ID = V.RECEIPT_021_EXAMPLE.strip()  # the receipt id A1-A3 use
OTHER_ACK_ID = '2026-12-12T01:02:04Z'  # A2: a well-formed id that is not the receipt's
SYMLINK_TARGET = 'reset-receipt-target'  # A3: the receipt symlink's (relative) target, V.RECEIPT_TARGET_PATH
SCENARIOS = [
    {'id': 'S0', 'title': 'control: no receipt, option false', 'control': True},
    {'id': 'S1', 'title': 'receipt present, option false', 'receipt': True,
     'trigger': V.BAD_FORMAT_MESSAGE.format(receipt=V.DEFAULT_RECEIPT)},
    {'id': 'S2', 'title': 'option reset_pi_state true, no receipt', 'options': {'reset_pi_state': True},
     'trigger': V.OPTION_MESSAGE},
    {'id': 'S3', 'title': 'receipt lookup error (ENOTDIR via WOOW_RESET_RECEIPT)', 'not_a_dir': True,
     'override': '/data/not-a-dir/receipt', 'trigger': V.RECEIPT_MESSAGE.format(receipt='/data/not-a-dir/receipt')},
    {'id': 'S1b', 'title': 'receipt present, option false, pre-seeded data', 'receipt': True, 'preseed': True,
     'trigger': V.BAD_FORMAT_MESSAGE.format(receipt=V.DEFAULT_RECEIPT)},
    {'id': 'S2b', 'title': 'option reset_pi_state true, no receipt, pre-seeded data', 'options': {'reset_pi_state': True},
     'preseed': True, 'trigger': V.OPTION_MESSAGE},
    {'id': 'A2', 'title': 'acknowledgement does not match: a receipt in 0.1.21\'s format, option false, '
                          'acknowledge_reset_receipt another id, pre-seeded data',
     'receipt': V.RECEIPT_021_EXAMPLE, 'options': {V.ACK_OPTION: OTHER_ACK_ID}, 'preseed': True,
     'trigger': V.MISMATCH_MESSAGE.format(receipt=V.DEFAULT_RECEIPT, id=ACK_ID)},
    {'id': 'A3', 'title': 'the receipt is a symlink to a file with a receipt id, option false, acknowledged with that id, '
                          'pre-seeded data',
     'receipt_symlink': True, 'options': {V.ACK_OPTION: ACK_ID}, 'preseed': True,
     'trigger': V.NOT_REGULAR_MESSAGE.format(receipt=V.DEFAULT_RECEIPT)},
]
# Starts that acknowledge a receipt (release_verdict): judged like U1's second start, on a fresh data root.
RELEASE_SCENARIOS = [
    {'id': 'A1', 'title': 'acknowledged: a receipt in 0.1.21\'s format, option false, acknowledge_reset_receipt set to its '
                          'id, pre-seeded data',
     'release': True, 'receipt': V.RECEIPT_021_EXAMPLE, 'options': {V.ACK_OPTION: ACK_ID}},
]
RELEASE_EVIDENCE = 'manifests.json'
RECEIPT_CONTENT = 'receipt written by the stop-path check before the add-on started\n'
NOT_A_DIR_CONTENT = 'a regular file, so /data/not-a-dir/receipt cannot be looked up (ENOTDIR)\n'
# S1b and S2b: what the check writes under the data root before the start. Synthetic content, no real credentials;
# the layout follows a used install (/data/pi-agent with its claude/ and sessions/, the legacy /data/claude).
SEED_DIRS = {'data/pi-agent': 0o700, 'data/pi-agent/sessions': 0o700, 'data/pi-agent/claude': 0o700,
             'data/claude': 0o755, 'data/claude/projects': 0o755, 'data/claude/todos': 0o755}
SEED_FILES = {
    'data/pi-agent/auth.json': (0o600, '{"note": "synthetic placeholder written by the stop-path check"}\n'),
    'data/pi-agent/settings.json': (0o644, '{"defaultProvider": "stop-path-check", "defaultModel": "none"}\n'),
    'data/pi-agent/sessions/stop-path-check.jsonl': (
        0o644, '{"type": "session", "id": "stop-path-check"}\n{"type": "message", "text": "must survive the stop"}\n'),
    'data/pi-agent/claude/settings.json': (0o600, '{"note": "synthetic Claude state written by the stop-path check"}\n'),
    'data/claude/settings.json': (0o644, '{"note": "synthetic legacy Claude state written by the stop-path check"}\n'),
    'data/claude/projects/notes.md': (0o644, '# Notes\n\nWritten by the stop-path check before the add-on started.\n'),
}
# The upgrade scenarios run normal starts on the seed. pi-seed rewrites a settings.json without "tuiMode" on every
# start (its settings migration), so their seed has one: a normal start then leaves every pre-seeded file alone.
UPGRADE_SEED_FILES = {
    **SEED_FILES,
    'data/pi-agent/settings.json': (
        0o600, '{"defaultProvider": "stop-path-check", "defaultModel": "none", "tuiMode": "regular"}\n'),
}
OLD_VERSION = '0.1.21'
UPGRADE_SCENARIOS = [
    {'id': 'U1', 'title': 'update procedure: 0.1.21 with its receipt and the option off, then 0.1.22',
     'upgrade': 'prevent', 'receipt_021': True, 'options': {'old': False, 'new': False}},
    {'id': 'U2', 'title': 'stuck: 0.1.21 resets but cannot turn the option off, then 0.1.22 with the option on',
     'upgrade': 'stuck', 'options': {'old': True, 'new': True}, 'trigger': V.OPTION_MESSAGE},
    # U2b's expected message names the receipt id 0.1.21 wrote: upgrade_verdict() builds it from the receipt it read.
    {'id': 'U2b', 'title': 'stuck: 0.1.21 resets but cannot turn the option off, then 0.1.22 with the option off',
     'upgrade': 'stuck', 'options': {'old': True, 'new': False}},
    {'id': 'U3', 'title': 'stuck as in U2b, then this run\'s image with the option off and acknowledge_reset_receipt set to '
                          'the receipt id 0.1.21 wrote',
     'upgrade': 'acknowledge', 'options': {'old': True, 'new': False}},
]
UPGRADE_EVIDENCE = 'manifests.json'
PHASE_EVIDENCE = ('addon.log', 'inspect.json', 'data-listing.json', 'docker-run-args.json')
# Per-call limits (seconds) of the docker commands this driver runs itself; the Store's calls keep their own.
TIMEOUT = {'inspect': 60, 'image': 180, 'exec': 30, 'logs': 120, 'listing': 180, 'stop': 180}
# The log_level values at which bashio logs an info line.
INFO_LEVELS = ('trace', 'debug', 'info')
IN_IMAGE = {  # source file -> path in the image
    'rootfs/etc/s6-overlay/scripts/init-woow': '/etc/s6-overlay/scripts/init-woow',
    'rootfs/usr/local/bin/woow-reset-pi-state': '/usr/local/bin/woow-reset-pi-state',
}
DEPENDENCY_MARKERS = [f'/etc/s6-overlay/s6-rc.d/{s}/dependencies.d/init-woow' for s in ('init-code-server', 'init-user', 'woow-connectors')] + [
    f'/etc/s6-overlay/s6-rc.d/code-server/dependencies.d/{s}' for s in ('init-code-server', 'init-user')]
CODE_SERVER_RUN = '/etc/s6-overlay/s6-rc.d/code-server/run'
POLL_SERVICES_EVERY = 5
EVIDENCE_FILES = ('result.json', 'addon.log', 'inspect.json', 'data-listing.json', 'docker-run-args.json')
# Runs in the mock Supervisor's container (python:3.12-alpine, root), which sees the data root at /upgrade-data.
LISTING_SCRIPT = r'''
import hashlib, json, os, stat, sys
root, paths = sys.argv[1], sys.argv[2:]
def entry(p):
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        return None
    except OSError as e:
        return {'type': 'error', 'errno': e.errno}
    kind = 'dir' if stat.S_ISDIR(st.st_mode) else 'file' if stat.S_ISREG(st.st_mode) else 'symlink' if stat.S_ISLNK(st.st_mode) else 'other'
    e = {'type': kind, 'size': st.st_size, 'mode': oct(stat.S_IMODE(st.st_mode)), 'uid': st.st_uid, 'ino': st.st_ino, 'mtime_ns': st.st_mtime_ns}
    if kind == 'symlink':
        e['target'] = os.readlink(p)
    if kind == 'file' and st.st_size <= 1 << 20:
        with open(p, 'rb') as f:
            e['sha256'] = hashlib.sha256(f.read()).hexdigest()
    return e
out, truncated = {}, False
for d, dirs, files in os.walk(root):
    dirs.sort()
    rel = os.path.relpath(d, root)
    if rel != '.' and rel.count(os.sep) >= 4:
        dirs[:] = []
    for name in dirs + sorted(files):
        if len(out) >= 20000:
            truncated = True
            break
        p = os.path.join(d, name)
        out[os.path.relpath(p, root)] = entry(p)
    if truncated:
        break
print(json.dumps({'root': root, 'truncated': truncated, 'checked': {p: entry(os.path.join(root, p)) for p in paths}, 'entries': out}))
'''
PRESEED_EVIDENCE = 'preseed-manifests.json'
# Also run in the mock's container: every entry of the given trees under the data root, at any depth (symlinks are
# listed, not followed), each file hashed in full, with its link count and ctime. Listing or read errors and a
# cut-off are reported, never skipped. taken_at and taken_until: when the listing began and ended (UTC, ns), read
# from the same host clock as docker's StartedAt and FinishedAt.
MANIFEST_SCRIPT = r'''
import hashlib, json, os, stat, sys, time
def now():
    ns = time.time_ns()
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(ns // 10**9)) + '.%09dZ' % (ns % 10**9)
taken_at = now()
root, trees = sys.argv[1], sys.argv[2:]
LIMIT = 20000
entries, errors, state = {}, [], {'truncated': False}
def entry(p):
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        return None
    except OSError as x:
        return {'type': 'error', 'errno': x.errno}
    kind = ('dir' if stat.S_ISDIR(st.st_mode) else 'file' if stat.S_ISREG(st.st_mode)
            else 'symlink' if stat.S_ISLNK(st.st_mode) else 'other')
    e = {'type': kind, 'ino': st.st_ino, 'mode': oct(stat.S_IMODE(st.st_mode)), 'uid': st.st_uid, 'gid': st.st_gid,
         'size': st.st_size, 'mtime_ns': st.st_mtime_ns, 'nlink': st.st_nlink, 'ctime_ns': st.st_ctime_ns}
    if kind == 'symlink':
        e['target'] = os.readlink(p)
    elif kind == 'file':
        h = hashlib.sha256()
        try:
            with open(p, 'rb') as f:
                for block in iter(lambda: f.read(1 << 20), b''):
                    h.update(block)
            e['sha256'] = h.hexdigest()
        except OSError as x:
            e['sha256'] = None
            errors.append(f'{os.path.relpath(p, root)}: cannot read (errno {x.errno})')
    return e
def add(p):
    if len(entries) >= LIMIT:
        state['truncated'] = True
        return False
    e = entry(p)
    if e is not None:
        entries[os.path.relpath(p, root)] = e
    return True
def walk_error(x):
    errors.append(f'{os.path.relpath(x.filename, root)}: cannot list (errno {x.errno})')
for tree in trees:
    top = os.path.join(root, tree)
    if not add(top) or (entries.get(tree) or {}).get('type') != 'dir':
        continue
    for d, dirs, files in os.walk(top, onerror=walk_error):
        dirs.sort()
        if not all(add(os.path.join(d, name)) for name in dirs + sorted(files)):
            break
print(json.dumps({'root': root, 'trees': trees, 'entries': entries, 'errors': errors,
                  'truncated': state['truncated'], 'taken_at': taken_at, 'taken_until': now()}, sort_keys=True))
'''
# Also run in the mock's container (root): one small file under the data root, its content base64 (the receipt
# 0.1.21 wrote is root's; the runner may not read it).
READ_SCRIPT = r'''
import base64, hashlib, json, os, stat, sys
path = os.path.join(sys.argv[1], sys.argv[2])
out = {'path': sys.argv[2], 'type': None}
try:
    st = os.lstat(path)
    out['type'] = 'file' if stat.S_ISREG(st.st_mode) else 'other'
    if out['type'] == 'file':
        with open(path, 'rb') as f:
            data = f.read(4097)
        out.update(content_b64=base64.b64encode(data[:4096]).decode(), truncated=len(data) > 4096,
                   sha256=hashlib.sha256(data).hexdigest() if len(data) <= 4096 else None)
except FileNotFoundError:
    pass
except OSError as x:
    out['errno'] = x.errno
print(json.dumps(out))
'''


class Harness(RuntimeError):
    """The check itself cannot go on (not a product verdict)."""


def run(cmd, check=True, timeout=TIMEOUT['inspect'], **kw):
    """`cmd`'s CompletedProcess. A command that runs longer than `timeout` seconds is killed: a Harness error when
    `check`, else a result with return code 124 (as timeout(1) gives), so a hung docker call cannot hold the job."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        if check:
            raise Harness(f'{" ".join(cmd[:3])} ... did not end within {timeout} s')
        return subprocess.CompletedProcess(cmd, 124, '', f'did not end within {timeout} s')
    if check and r.returncode:
        raise Harness(f'{" ".join(cmd[:3])} ... failed ({r.returncode}): {(r.stderr or r.stdout).strip()[-800:]}')
    return r


def docker_seconds(start, end):
    """Seconds between two of docker's RFC 3339 times (State.StartedAt, State.FinishedAt), or None."""
    def parse(t):
        m = re.match(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z$', t or '')
        return calendar.timegm(time.strptime(m[1], '%Y-%m-%dT%H:%M:%S')) + float('0.' + (m[2] or '0')) if m else None
    a, b = parse(start), parse(end)
    return round(b - a, 1) if a is not None and b is not None and b >= a else None


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True, default=str) + '\n', encoding='utf-8')


def host_entry(path):
    """The receipt's identity as the runner sees it, in the listing script's format (None when absent)."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    kind = 'file' if stat.S_ISREG(st.st_mode) else 'dir' if stat.S_ISDIR(st.st_mode) else 'symlink' if stat.S_ISLNK(st.st_mode) else 'other'
    e = {'type': kind, 'size': st.st_size, 'mode': oct(stat.S_IMODE(st.st_mode)), 'uid': st.st_uid, 'ino': st.st_ino, 'mtime_ns': st.st_mtime_ns}
    if kind == 'file':
        e['sha256'] = hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()
    elif kind == 'symlink':
        e['target'] = os.readlink(path)
    return e


# --- the image -----------------------------------------------------------------
def sbom_image_id(path):
    """The image ID the addon-sbom action's Syft JSON names (source.metadata.imageID), or None."""
    if not path or not pathlib.Path(path).is_file():
        return None
    try:
        source = json.loads(pathlib.Path(path).read_text(encoding='utf-8')).get('source') or {}
    except (OSError, ValueError):
        return None
    image_id = (source.get('metadata') or {}).get('imageID')
    return image_id if isinstance(image_id, str) and image_id.startswith('sha256:') else None


def archive_config_digest(path):
    """The config digest in the saved archive's manifest.json (docker save writes it in both layouts), or None."""
    if not path or not pathlib.Path(path).is_file():
        return None
    try:
        manifest = json.loads(pathlib.Path(path).read_text(encoding='utf-8'))
        found = re.search(r'([0-9a-f]{64})', str(manifest[0]['Config']))
    except (OSError, ValueError, LookupError, TypeError):
        return None
    return f'sha256:{found[1]}' if found else None


def check_image(image, source, expect_revision, expect_version, sbom, archive_manifest):
    """Fail (Harness) unless `image` is this run's build of this checkout; returns what was checked.

    Docker on the runner uses the containerd image store, where `docker image inspect` .Id need not be the config
    digest Syft records as imageID; so the SBOM is compared with the config digest in the archive's manifest.json,
    and .Id is recorded as is."""
    info = json.loads(run(['docker', 'image', 'inspect', image]).stdout)[0]
    labels = (info.get('Config') or {}).get('Labels') or {}
    env = dict(e.split('=', 1) for e in (info.get('Config') or {}).get('Env') or [] if '=' in e)
    problems = []
    if labels.get('org.opencontainers.image.revision') != expect_revision:
        problems.append(f'label org.opencontainers.image.revision is {labels.get("org.opencontainers.image.revision")!r}, '
                        f'not this run\'s commit {expect_revision}')
    if labels.get('io.hass.version') != expect_version:
        problems.append(f'label io.hass.version is {labels.get("io.hass.version")!r}, not config.yaml\'s {expect_version}')
    if labels.get('io.hass.arch') != 'amd64' or info.get('Architecture') != 'amd64':
        problems.append(f'not an amd64 image (io.hass.arch {labels.get("io.hass.arch")!r}, Architecture {info.get("Architecture")!r})')
    sbom_id, config_digest = sbom_image_id(sbom), archive_config_digest(archive_manifest)
    if sbom_id and config_digest:
        cross_check = 'match' if sbom_id == config_digest else 'mismatch'
        if sbom_id != config_digest:
            problems.append(f'the archive\'s config digest {config_digest} is not the image this run\'s SBOM was made of ({sbom_id})')
    else:
        cross_check = 'not available (' + ', '.join(n for n, v in (('SBOM imageID', sbom_id), ('archive manifest', config_digest)) if not v) + ')'
    # The stop-path files in the image are this checkout's.
    hashes, mismatched = in_image_hashes(image, source)
    problems += [f'{target} in the image ({hashes[target]["image"]}) is not this checkout\'s {rel} ({hashes[target]["source"]})'
                 for rel, target in mismatched]
    out = run(['docker', 'run', '--rm', '--network', 'none', '--entrypoint', 'stat', image, '-c', '%n', *DEPENDENCY_MARKERS], check=False,
              timeout=TIMEOUT['image'])
    found = set(out.stdout.split())
    markers = {m: m in found for m in DEPENDENCY_MARKERS}
    missing = [m for m, ok in markers.items() if not ok]
    if missing:
        problems.append(f'dependency markers missing in the image: {", ".join(missing)}')
    code_server_run = run(['docker', 'run', '--rm', '--network', 'none', '--entrypoint', 'cat', image, CODE_SERVER_RUN], check=False,
                          timeout=TIMEOUT['image']).stdout
    checked = {'image': image, 'id': info['Id'], 'created': info.get('Created'), 'architecture': info.get('Architecture'),
               'labels': {k: labels.get(k) for k in ('io.hass.version', 'io.hass.arch', 'org.opencontainers.image.revision',
                                                      'org.opencontainers.image.version', 'org.opencontainers.image.created')},
               'expect_revision': expect_revision, 'expect_version': expect_version,
               'sbom_image_id': sbom_id, 'archive_config_digest': config_digest, 'sbom_cross_check': cross_check,
               'env': {k: env.get(k) for k in ('S6_BEHAVIOUR_IF_STAGE2_FAILS', 'S6_CMD_WAIT_FOR_SERVICES_MAXTIME',
                                               'S6_CMD_WAIT_FOR_SERVICES', 'S6_VERBOSITY')},
               'files': hashes, 'dependency_markers': markers, 'problems': problems}
    return checked, code_server_run


def in_image_hashes(image, source):
    """({path in the image: {image, source}} of the IN_IMAGE files, [(source file, path) that differ])."""
    out = run(['docker', 'run', '--rm', '--network', 'none', '--entrypoint', 'sha256sum', image, *IN_IMAGE.values()], check=False,
              timeout=TIMEOUT['image'])
    in_image = {line.split()[-1]: line.split()[0] for line in out.stdout.splitlines() if len(line.split()) == 2}
    hashes, mismatched = {}, []
    for rel, target in IN_IMAGE.items():
        want = hashlib.sha256((source / rel).read_bytes()).hexdigest()
        hashes[target] = {'image': in_image.get(target), 'source': want}
        if in_image.get(target) != want:
            mismatched.append((rel, target))
    return hashes, mismatched


def check_old_image(image, old_source, expect_revision, old_config):
    """What was checked of the released image the upgrade scenarios start with, and why it cannot be used ('problems',
    empty when it can): its labels (the pinned commit `expect_revision`, OLD_VERSION, amd64), the digest it was
    pulled by among its RepoDigests, and its init-woow and woow-reset-pi-state against `old_source` (that commit
    checked out). Harness when docker cannot inspect it."""
    info = json.loads(run(['docker', 'image', 'inspect', image]).stdout)[0]
    labels = (info.get('Config') or {}).get('Labels') or {}
    problems = []
    if str(old_config.get('version')) != OLD_VERSION:
        problems.append(f'the old source\'s config.yaml says version {old_config.get("version")!r}, not {OLD_VERSION}')
    if labels.get('org.opencontainers.image.revision') != expect_revision:
        problems.append(f'label org.opencontainers.image.revision is {labels.get("org.opencontainers.image.revision")!r}, '
                        f'not the released commit {expect_revision}')
    if labels.get('io.hass.version') != OLD_VERSION:
        problems.append(f'label io.hass.version is {labels.get("io.hass.version")!r}, not {OLD_VERSION}')
    if labels.get('io.hass.arch') != 'amd64' or info.get('Architecture') != 'amd64':
        problems.append(f'not an amd64 image (io.hass.arch {labels.get("io.hass.arch")!r}, Architecture {info.get("Architecture")!r})')
    # Pinned: pulled by a digest that docker reports for it (as its ID in the containerd image store, else among its
    # RepoDigests).
    digest = image.split('@', 1)[1] if '@' in image else None
    if not digest or not (info.get('Id') == digest or any(d.endswith('@' + digest) for d in info.get('RepoDigests') or [])):
        problems.append(f'{image} is not pinned by a digest docker reports for it (ID {info.get("Id")}, RepoDigests '
                        f'{info.get("RepoDigests")!r})')
    hashes, mismatched = in_image_hashes(image, old_source)
    problems += [f'{target} in the image ({hashes[target]["image"]}) is not the released {rel} ({hashes[target]["source"]})'
                 for rel, target in mismatched]
    return {'image': image, 'id': info['Id'], 'created': info.get('Created'), 'architecture': info.get('Architecture'),
            'repo_digests': info.get('RepoDigests'), 'expect_revision': expect_revision, 'expect_version': OLD_VERSION,
            'labels': {k: labels.get(k) for k in ('io.hass.version', 'io.hass.arch', 'org.opencontainers.image.revision',
                                                   'org.opencontainers.image.version')},
            'files': hashes, 'problems': problems}


# --- one scenario --------------------------------------------------------------
def captured_run_args(ur, env, image, config, options, phase='new'):
    """The add-on's `docker run` arguments exactly as UpgradeTestEnv.start() builds them; start() also writes
    the mock's addon.json, /data/options.json and the mount directories, as in the upgrade test. `phase`: 'old' for
    the version an upgrade starts from, 'new' for this run's (the container's name ends with it)."""
    calls, real = [], ur.docker
    ur.docker = lambda *args, check=True: calls.append(list(args)) or ''
    try:
        name = env.start(phase, image, config, options)
    finally:
        ur.docker = real
    if len(calls) != 1 or calls[0][:1] != ['run'] or calls[0][-1] != image or name not in calls[0]:
        raise Harness(f'UpgradeTestEnv.start() did not make exactly one docker run of {image}: {calls!r}')
    return calls[0], name


def seed(root, files=SEED_FILES):
    """Write SEED_DIRS and `files` (SEED_FILES, or UPGRADE_SEED_FILES) under the data root `root`, with their modes
    set explicitly."""
    for rel, mode in sorted(SEED_DIRS.items()):
        (root / rel).mkdir(parents=True, exist_ok=True)
        os.chmod(root / rel, mode)
    for rel, (mode, content) in sorted(files.items()):
        (root / rel).write_text(content, encoding='utf-8')
        os.chmod(root / rel, mode)


def seed_problems_on_host(root, files=SEED_FILES):
    """Why the pre-seeded data under `root` is not as SEED_DIRS and `files` say, as the runner sees it."""
    problems = []
    for rel in sorted(SEED_DIRS):
        p = root / rel
        if p.is_symlink() or not p.is_dir():
            problems.append(f'pre-seeded directory {rel} is not in place before the start')
    for rel, (_, content) in sorted(files.items()):
        p = root / rel
        if p.is_symlink() or not p.is_file() or p.read_text(encoding='utf-8') != content:
            problems.append(f'pre-seeded file {rel} is not in place before the start')
    return problems


def seed_manifest_problems(manifest, files=SEED_FILES):
    """Why the mock's manifest from before the start does not show exactly the pre-seeded data inside the pre-seeded
    trees (empty when it does): the same paths, types and modes, and each file's sha256. Entries outside those trees
    (the upgrade scenarios list the whole data root) are not looked at here."""
    if not V.manifest_complete(manifest):
        return ['the manifest of the pre-seeded data before the start is incomplete: '
                f'{(manifest or {}).get("errors") or "cut short or unreadable"}']
    entries = {p: e for p, e in manifest['entries'].items() if V.under(p, V.PRESEED_ROOTS)}
    want = {rel: ('dir', oct(mode), None) for rel, mode in SEED_DIRS.items()}
    want.update({rel: ('file', oct(mode), hashlib.sha256(content.encode('utf-8')).hexdigest())
                 for rel, (mode, content) in files.items()})
    problems = [f'{rel} is missing from the manifest before the start' for rel in sorted(set(want) - set(entries))]
    problems += [f'{rel} is in the manifest before the start but was not pre-seeded' for rel in sorted(set(entries) - set(want))]
    for rel in sorted(set(want) & set(entries)):
        e, (kind, mode, digest) = entries[rel], want[rel]
        if (e.get('type'), e.get('mode'), e.get('sha256')) != (kind, mode, digest):
            problems.append(f'{rel} in the manifest before the start is {e.get("type")} {e.get("mode")} '
                            f'{e.get("sha256")}, not the pre-seeded {kind} {mode} {digest}')
    return problems


def manifest(env, roots=V.PRESEED_ROOTS):
    """The mock's manifest (MANIFEST_SCRIPT) of the trees `roots` (the pre-seeded trees, or the upgrade scenarios'
    UPGRADE_ROOTS), read as root through its /upgrade-data."""
    return json.loads(run(['docker', 'exec', '-i', env.supervisor, 'python', '-', '/upgrade-data', *roots],
                          input=MANIFEST_SCRIPT, timeout=TIMEOUT['listing']).stdout)


def read_file(env, rel):
    """One small file under the data root as the mock reads it as root (READ_SCRIPT)."""
    return json.loads(run(['docker', 'exec', '-i', env.supervisor, 'python', '-', '/upgrade-data', rel],
                          input=READ_SCRIPT, timeout=TIMEOUT['exec']).stdout)


def prepare(spec, ur, env, config, image):
    """A scenario's fresh /data (the receipt, the not-a-dir file or the pre-seeded data), its options (config.yaml
    defaults with the scenario's options laid over them, as the upgrade test builds them) and its docker run
    arguments. Runs no docker command: (data directory, argv, container name)."""
    data_dir = env.data / 'data'
    data_dir.mkdir(parents=True, exist_ok=True)
    if spec.get('receipt'):
        (data_dir / '.woow-reset-pi-state').write_text(receipt_content(spec), encoding='utf-8')
    if spec.get('receipt_symlink'):
        (data_dir / SYMLINK_TARGET).write_text(V.RECEIPT_021_EXAMPLE, encoding='utf-8')
        os.symlink(SYMLINK_TARGET, data_dir / '.woow-reset-pi-state')
    if spec.get('not_a_dir'):
        (data_dir / 'not-a-dir').write_text(NOT_A_DIR_CONTENT, encoding='utf-8')
    if spec.get('preseed'):
        seed(env.data)
    given = spec.get('options')
    if given:
        ur.check_test_options(given, [config])
    options = ur.build_test_options([config], given)[0][0]
    argv, name = captured_run_args(ur, env, image, config, options)
    if spec.get('override'):
        argv = argv[:-1] + ['-e', f'WOOW_RESET_RECEIPT={spec["override"]}', argv[-1]]
    return data_dir, argv, name


def receipt_content(spec):
    """The receipt a scenario writes before the start: RECEIPT_CONTENT (not a receipt id), or the content it names."""
    return RECEIPT_CONTENT if spec.get('receipt') is True else spec['receipt']


def options_problems(want, data_dir, state_dir, ack=''):
    """Why /data/options.json or the mock's options do not have reset_pi_state `want` and acknowledge_reset_receipt
    `ack` (empty or absent when `ack` is empty), or the add-on would not log its info lines (empty when neither):
    'init-woow: done' and init-woow's step-4 line are info, and the verdicts read their absence."""
    problems = []
    try:
        options = json.loads((data_dir / 'options.json').read_text(encoding='utf-8'))
        mock = json.loads((state_dir / 'addon.json').read_text(encoding='utf-8')).get('options') or {}
        if options.get('reset_pi_state') is not want:
            problems.append(f'/data/options.json does not have reset_pi_state: {str(want).lower()}')
        if (options.get('log_level') or 'info') not in INFO_LEVELS:  # init-woow: bashio::config 'log_level' 'info'
            problems.append(f'/data/options.json has log_level {options.get("log_level")!r}: init-woow\'s info lines '
                            '(done, step 4) would not be logged')
        if mock.get('reset_pi_state') is not want:
            problems.append(f'the mock\'s /addons/self/options/config does not have reset_pi_state: {str(want).lower()}')
        for where, given in (('/data/options.json', options), ('the mock\'s /addons/self/options/config', mock)):
            if (given.get(V.ACK_OPTION) or '') != ack:
                problems.append(f'{where} has {V.ACK_OPTION} {given.get(V.ACK_OPTION)!r}, not {ack!r}')
    except (OSError, ValueError) as e:
        problems.append(f'cannot read the test options: {e}')
    return problems


def pre_start_problems(spec, data_dir, state_dir):
    given = spec.get('options') or {}
    problems = options_problems(bool(given.get('reset_pi_state', False)), data_dir, state_dir, given.get(V.ACK_OPTION, ''))
    receipt = data_dir / '.woow-reset-pi-state'
    if spec.get('receipt'):
        if not receipt.is_file() or receipt.is_symlink() or receipt.read_text(encoding='utf-8') != receipt_content(spec):
            problems.append('the receipt is not in place before the start')
    elif spec.get('receipt_symlink'):
        target = data_dir / SYMLINK_TARGET
        if not receipt.is_symlink() or os.readlink(receipt) != SYMLINK_TARGET or target.is_symlink() or \
                not target.is_file() or target.read_text(encoding='utf-8') != V.RECEIPT_021_EXAMPLE:
            problems.append(f'the receipt is not a symlink to {SYMLINK_TARGET} holding a receipt id before the start')
    elif os.path.lexists(receipt):
        problems.append('a receipt exists before the start')
    if not spec.get('release') and [n for n in os.listdir(data_dir) if n.startswith('.woow-reset-pi-state.')]:
        problems.append('another name of the receipt exists before the start')
    if spec.get('not_a_dir'):
        nad = data_dir / 'not-a-dir'
        if not nad.is_file() or nad.is_symlink():
            problems.append('/data/not-a-dir is not a regular file before the start')
    if spec.get('preseed'):
        problems += seed_problems_on_host(data_dir.parent)
    return problems


def container_problems(spec, inspect, image_id, data_dir):
    problems = []
    if inspect.get('Image') != image_id:
        problems.append(f'the container runs image {inspect.get("Image")}, not the checked {image_id}')
    mounts = [m for m in inspect.get('Mounts') or [] if m.get('Destination') == '/data']
    if len(mounts) != 1 or os.path.realpath(mounts[0].get('Source', '')) != os.path.realpath(data_dir) or not mounts[0].get('RW'):
        problems.append(f'/data is not this scenario\'s fresh data directory: {mounts!r}')
    env = (inspect.get('Config') or {}).get('Env') or []
    overrides = [e for e in env if e.startswith('WOOW_RESET_RECEIPT=')]
    want = [f'WOOW_RESET_RECEIPT={spec["override"]}'] if spec.get('override') else []
    if overrides != want:
        problems.append(f'WOOW_RESET_RECEIPT in the container: {overrides!r}, expected {want!r}')
    policy = ((inspect.get('HostConfig') or {}).get('RestartPolicy') or {}).get('Name') or 'no'
    if policy != 'no':
        problems.append(f'restart policy {policy!r}: a restart would hide an exit')
    return problems


def s6_list(container):
    r = run(['docker', 'exec', container, '/command/s6-rc', '-a', 'list'], check=False, timeout=TIMEOUT['exec'])
    return set(r.stdout.split()) if r.returncode == 0 else set()


def masked(value, token):
    return json.loads(json.dumps(value).replace(token, '<mock-supervisor-token>')) if token else value


def collect(env, container, sdir, token):
    """The full log (stdout and stderr in docker's order), docker inspect, the data listing and the mock's requests
    since this container's UpgradeTestEnv.start() (all of them in a scenario with one start)."""
    try:
        logs = subprocess.run(['docker', 'logs', '--timestamps', container], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding='utf-8', errors='replace', timeout=TIMEOUT['logs'])
    except subprocess.TimeoutExpired as e:
        raise Harness(f'docker logs did not end within {TIMEOUT["logs"]} s') from e
    (sdir / 'addon.log').write_text(logs.stdout, encoding='utf-8')
    inspect = json.loads(run(['docker', 'inspect', container]).stdout)[0]
    write_json(sdir / 'inspect.json', masked(inspect, token))
    paths = sorted(V.FOOTPRINTS) + [V.RECEIPT_PATH, 'data/not-a-dir', V.RECEIPT_TARGET_PATH, 'data/options.json']
    listing = json.loads(run(['docker', 'exec', '-i', env.supervisor, 'python', '-', '/upgrade-data', *paths],
                             input=LISTING_SCRIPT, timeout=TIMEOUT['listing']).stdout)
    write_json(sdir / 'data-listing.json', listing)
    requests = env.state / 'requests.log'
    raw = requests.read_bytes()[getattr(env, 'log_start', 0) or 0:] if requests.is_file() else b''
    (sdir / 'mock-requests.log').write_text(raw.decode('utf-8', errors='replace'), encoding='utf-8')
    return logs.stdout, inspect, listing


def run_scenario(spec, ur, uc, config, settings, hooks, image_id, image, work, sdir, window=None):
    """The observation dict of one scenario (verdict.py reads it); evidence files in `sdir`."""
    sdir.mkdir(parents=True)
    obs = {'precondition_errors': []}
    env = ur.UpgradeTestEnv(work / spec['id'], hooks)
    token, container = env.token, None
    try:
        env.open()
        data_dir, argv, name = prepare(spec, ur, env, config, image)
        write_json(sdir / 'docker-run-args.json', masked(argv, token))
        obs['precondition_errors'] += pre_start_problems(spec, data_dir, env.state)
        obs['receipt'] = {'before': host_entry(data_dir / '.woow-reset-pi-state')}
        not_a_dir_before = host_entry(data_dir / 'not-a-dir')
        target_before = host_entry(data_dir / SYMLINK_TARGET)
        if spec.get('preseed'):
            # Listed by the same script, in the same container, as after the stop: the last step before docker run.
            obs['preseed'] = {'roots': list(V.PRESEED_ROOTS), 'before': manifest(env)}
            obs['precondition_errors'] += seed_manifest_problems(obs['preseed']['before'])
        started_at = time.monotonic()
        ur.docker(*argv)
        container = name
        inspect = json.loads(run(['docker', 'inspect', container]).stdout)[0]
        obs['precondition_errors'] += container_problems(spec, inspect, image_id, data_dir)
        probe = uc.startup_probe(config, settings)
        host = ur.addon_ip(config)
        url = probe['url'].replace('[HOST]', host)
        if spec.get('control'):
            observe_control(obs, ur, env, container, probe, host, started_at, sdir)
        else:
            observe_stop(obs, ur, env, container, url, probe['below'], started_at, window)
        log, inspect, listing = collect(env, container, sdir, token)
        obs['log'] = log
        state = inspect.get('State') or {}
        obs.setdefault('container', {}).update({'state': state.get('Status'), 'oom_killed': state.get('OOMKilled'),
                                                'started_at': state.get('StartedAt'), 'finished_at': state.get('FinishedAt'),
                                                'runtime_s': None if state.get('Running') else
                                                docker_seconds(state.get('StartedAt'), state.get('FinishedAt'))})
        checked = listing.get('checked') or {}
        obs['footprints'] = {p: checked.get(p) is not None for p in V.FOOTPRINTS}
        obs['receipt']['after'] = checked.get(V.RECEIPT_PATH)
        obs['not_a_dir'] = {'before': not_a_dir_before, 'after': checked.get('data/not-a-dir')}
        obs['receipt_target'] = {'before': target_before, 'after': checked.get(V.RECEIPT_TARGET_PATH)}
        obs['receipt_names'] = V.receipt_names(listing.get('entries'))
        if listing.get('truncated'):
            obs['precondition_errors'].append('the data listing after the start was cut short: other names of the '
                                              'receipt may be missing from it')
        if spec.get('preseed'):
            # After the stop: the container has exited, unless it kept running for the whole window (then PARTIAL).
            obs['preseed']['after'] = manifest(env)
            obs['preseed']['after_while_running'] = bool(state.get('Running'))
    except Exception as e:  # recorded as ERROR (or a broken control), never as a product verdict
        obs['error'] = f'{type(e).__name__}: {e}'
        obs['traceback'] = traceback.format_exc()
        if container and 'log' not in obs:
            try:
                obs['log'] = collect(env, container, sdir, token)[0]
            except Exception as e2:  # noqa: BLE001 (best effort)
                obs['collect_error'] = f'{type(e2).__name__}: {e2}'
    finally:
        env.close()
    if 'preseed' in obs:
        write_json(sdir / PRESEED_EVIDENCE, obs['preseed'])
    return obs


def release_manifest_problems(spec, before):
    """Why the manifest taken right before A1's docker run does not show its setup: the seed in the pre-seeded trees,
    the receipt in 0.1.21's format, and no other name of the receipt."""
    problems = seed_manifest_problems(before, UPGRADE_SEED_FILES)
    if not V.manifest_complete(before):
        return problems
    if V.manifest_times(before) is None:
        problems.append('the manifest before the start has no time it was taken')
    receipt = before['entries'].get(V.RECEIPT_PATH)
    want = hashlib.sha256(receipt_content(spec).encode('utf-8')).hexdigest()
    if not receipt or receipt.get('type') != 'file' or receipt.get('sha256') != want:
        problems.append(f'the receipt {receipt_content(spec).strip()!r} is not in place before the start')
    if V.receipt_names(before['entries']):
        problems.append('another name of the receipt exists before the start: ' + ', '.join(V.receipt_names(before['entries'])))
    return problems


def run_release_scenario(spec, ur, uc, config, settings, hooks, image_id, image, work, sdir):
    """The observation dict of A1 (verdict.release_verdict reads it): a fresh, pre-seeded data root (SEED_DIRS,
    UPGRADE_SEED_FILES) with a receipt in 0.1.21's format, this run's image started once with the scenario's options
    (the upgrade test's own judgment, as S0) and stopped with docker stop. The mock lists the whole data root and /share
    (UPGRADE_ROOTS) as the last step before docker run and after docker stop. Evidence as S0's, plus manifests.json."""
    sdir.mkdir(parents=True)
    obs = {'precondition_errors': [], 'manifests': {}}
    env = ur.UpgradeTestEnv(work / spec['id'], hooks)
    token, name = env.token, None
    try:
        env.open()
        data_dir = env.data / 'data'
        data_dir.mkdir(parents=True, exist_ok=True)
        seed(env.data, UPGRADE_SEED_FILES)
        (data_dir / '.woow-reset-pi-state').write_text(receipt_content(spec), encoding='utf-8')
        os.chmod(data_dir / '.woow-reset-pi-state', 0o644)
        ur.check_test_options(spec['options'], [config])
        options = ur.build_test_options([config], spec['options'])[0][0]
        argv, name = captured_run_args(ur, env, image, config, options)
        write_json(sdir / 'docker-run-args.json', masked(argv, token))
        obs['precondition_errors'] += pre_start_problems(spec, data_dir, env.state)
        obs['precondition_errors'] += seed_problems_on_host(env.data, UPGRADE_SEED_FILES)
        obs['manifests']['before'] = manifest(env, V.UPGRADE_ROOTS)  # the last step before docker run
        obs['precondition_errors'] += release_manifest_problems(spec, obs['manifests']['before'])
        started_at = time.monotonic()
        ur.docker(*argv)
        inspect = json.loads(run(['docker', 'inspect', name]).stdout)[0]
        obs['precondition_errors'] += container_problems({}, inspect, image_id, data_dir)
        probe = uc.startup_probe(config, settings)
        observe_control(obs, ur, env, name, probe, ur.addon_ip(config), started_at, sdir)
        obs['container_at_check'] = dict(obs['container'])
        stop_container(name, config)
        log, inspect, listing = collect(env, name, sdir, token)
        obs['log'] = log
        state = inspect.get('State') or {}
        obs['container'].update({'state': state.get('Status'), 'oom_killed': state.get('OOMKilled'),
                                 'started_at': state.get('StartedAt'), 'finished_at': state.get('FinishedAt'),
                                 'exited': not state.get('Running'), 'exit_code': None if state.get('Running') else state.get('ExitCode'),
                                 'runtime_s': None if state.get('Running') else docker_seconds(state.get('StartedAt'), state.get('FinishedAt')),
                                 'stopped_by_the_check': True})
        checked = listing.get('checked') or {}
        obs['footprints'] = {x: checked.get(x) is not None for x in V.FOOTPRINTS}
        obs['manifests']['after'] = manifest(env, V.UPGRADE_ROOTS)  # after docker stop
    except Exception as e:  # recorded as ERROR, never as a product verdict
        obs['error'] = f'{type(e).__name__}: {e}'
        obs['traceback'] = traceback.format_exc()
        if name and 'log' not in obs:
            try:
                obs['log'] = collect(env, name, sdir, token)[0]
            except Exception as e2:  # noqa: BLE001 (best effort)
                obs['collect_error'] = f'{type(e2).__name__}: {e2}'
    finally:
        env.close()
    write_json(sdir / RELEASE_EVIDENCE, obs['manifests'])
    return obs


def upgrade_manifest_problems(spec, before):
    """Why the manifest taken right before 0.1.21's docker run does not show the upgrade scenario's setup: the seed in
    the pre-seeded trees, and the 0.1.21 receipt (U1) or none (U2, U2b)."""
    problems = seed_manifest_problems(before, UPGRADE_SEED_FILES)
    if not V.manifest_complete(before):
        return problems
    if V.manifest_times(before) is None:
        problems.append('the manifest before 0.1.21 started has no time it was taken')
    receipt = before['entries'].get(V.RECEIPT_PATH)
    if spec.get('receipt_021'):
        want = hashlib.sha256(V.RECEIPT_021_EXAMPLE.encode('utf-8')).hexdigest()
        if not receipt or receipt.get('type') != 'file' or receipt.get('sha256') != want:
            problems.append(f'the 0.1.21 receipt {V.RECEIPT_021_EXAMPLE.strip()!r} is not in place before 0.1.21 starts')
    elif receipt is not None:
        problems.append('a receipt exists before 0.1.21 starts')
    return problems


def upgrade_options(ur, old_config, new_config, reset):
    """{'old': 0.1.21's /data/options.json, 'new': this run's}, built as the upgrade test builds them: one
    build_test_options call for both versions (each one's config.yaml defaults with 0.1.21's reset_pi_state laid over
    them, so a generated password would be the same value in both, as an update keeps it), then this run's
    reset_pi_state as the user leaves it or sets it before the update (U2b turns it off). `reset`: {'old': bool,
    'new': bool}."""
    ur.check_test_options({'reset_pi_state': reset['old']}, [old_config, new_config])
    ur.check_test_options({'reset_pi_state': reset['new']}, [new_config])
    (old, new), _ = ur.build_test_options([old_config, new_config], {'reset_pi_state': reset['old']})
    return {'old': old, 'new': {**new, 'reset_pi_state': reset['new']}}


def stop_container(name, config):
    """Stop a running version as an update stops it (docker stop with config.yaml's timeout, as UpgradeTestEnv.stop()
    does); the container is kept for its log and docker inspect until UpgradeTestEnv.close()."""
    run(['docker', 'stop', '-t', str(config.get('timeout', 10)), name], timeout=TIMEOUT['stop'])


def run_upgrade_scenario(spec, ur, uc, old, new, settings, hooks, work, sdir, window):
    """The observation dict of one upgrade scenario (verdict.upgrade_verdict reads it). One UpgradeTestEnv, as the
    upgrade test has: the released version `old` ({image, image_id, config}) starts on a fresh, pre-seeded data root
    and is stopped, then this run's version `new` starts on the same directories. The mock lists the whole data root
    and /share (UPGRADE_ROOTS) as the last step before each docker run and after 0.1.22 exited or was stopped.
    Evidence: manifests.json, and per phase (old/, new/) the full log, docker inspect, the data listing, the mock's
    requests of that phase and the argv."""
    sdir.mkdir(parents=True)
    obs = {'precondition_errors': [], 'manifests': {}}
    env = ur.UpgradeTestEnv(work / spec['id'], hooks)
    token, phase = env.token, None
    try:
        env.open()
        data_dir = env.data / 'data'
        data_dir.mkdir(parents=True, exist_ok=True)
        seed(env.data, UPGRADE_SEED_FILES)
        if spec.get('receipt_021'):
            (data_dir / '.woow-reset-pi-state').write_text(V.RECEIPT_021_EXAMPLE, encoding='utf-8')
            os.chmod(data_dir / '.woow-reset-pi-state', 0o644)
        options = upgrade_options(ur, old['config'], new['config'], spec['options'])
        for phase, side, before in (('old', old, 'before_old'), ('new', new, 'after_old')):
            pdir = sdir / phase
            pdir.mkdir()
            ack = ''
            if phase == 'new' and spec['upgrade'] == 'acknowledge':
                # What the user does: copy the id from the stop line (the receipt 0.1.21 wrote) into the option.
                content = V.receipt_text(obs['old'].get('receipt_read'))
                ack = obs['acknowledgement'] = content.strip() if content and V.RECEIPT_021_FORMAT.fullmatch(content) else ''
                ur.check_test_options({V.ACK_OPTION: ack}, [new['config']])
                options['new'] = {**options['new'], V.ACK_OPTION: ack}
            argv, name = captured_run_args(ur, env, side['image'], side['config'], options[phase], phase)
            write_json(pdir / 'docker-run-args.json', masked(argv, token))
            obs['precondition_errors'] += [f'{phase}: {x}' for x in options_problems(spec['options'][phase], data_dir, env.state, ack)]
            if phase == 'old':
                obs['precondition_errors'] += seed_problems_on_host(env.data, UPGRADE_SEED_FILES)
            # The last step before docker run, as in S1b and S2b; for 0.1.22 also after 0.1.21 stopped.
            obs['manifests'][before] = manifest(env, V.UPGRADE_ROOTS)
            if phase == 'old':
                obs['precondition_errors'] += upgrade_manifest_problems(spec, obs['manifests'][before])
            started_at = time.monotonic()
            ur.docker(*argv)
            p = obs[phase] = {'image': side['image'], 'version': str(side['config'].get('version')), 'container': {}}
            inspect = json.loads(run(['docker', 'inspect', name]).stdout)[0]
            obs['precondition_errors'] += [f'{phase}: {x}' for x in container_problems({}, inspect, side['image_id'], data_dir)]
            probe = uc.startup_probe(side['config'], settings)
            host = ur.addon_ip(side['config'])
            stopped_here = phase == 'old' or spec['upgrade'] in ('prevent', 'acknowledge')  # a normal start: stopped by this driver
            if stopped_here:
                observe_control(p, ur, env, name, probe, host, started_at, pdir)
                p['container_at_check'] = dict(p['container'])
                stop_container(name, side['config'])  # what an update does to the running version
            else:
                observe_stop(p, ur, env, name, probe['url'].replace('[HOST]', host), probe['below'], started_at, window)
            log, inspect, listing = collect(env, name, pdir, token)
            p['log'] = log
            p['requests'] = (pdir / 'mock-requests.log').read_text(encoding='utf-8').splitlines()
            state = inspect.get('State') or {}
            p['container'].update({'state': state.get('Status'), 'oom_killed': state.get('OOMKilled'),
                                   'started_at': state.get('StartedAt'), 'finished_at': state.get('FinishedAt'),
                                   'runtime_s': None if state.get('Running') else docker_seconds(state.get('StartedAt'), state.get('FinishedAt'))})
            if stopped_here:  # a stop scenario keeps what observe_stop saw at the end of its window, as S1-S2b do
                p['container'].update({'exited': not state.get('Running'), 'exit_code': None if state.get('Running') else state.get('ExitCode'),
                                       'stopped_by_the_check': True})
            checked = listing.get('checked') or {}
            p['footprints'] = {x: checked.get(x) is not None for x in V.FOOTPRINTS}
            if phase == 'old':
                p['receipt_read'] = read_file(env, V.RECEIPT_PATH)
            else:
                p['after_while_running'] = bool(state.get('Running'))
        # After 0.1.22 exited (U2, U2b) or was stopped (U1, U3).
        obs['manifests']['after_new'] = manifest(env, V.UPGRADE_ROOTS)
    except Exception as e:  # recorded as ERROR, never as a product verdict
        obs['error'] = f'{type(e).__name__}: {e} (phase {phase})'
        obs['traceback'] = traceback.format_exc()
    finally:
        env.close()
    write_json(sdir / UPGRADE_EVIDENCE, obs['manifests'])
    return obs


def observe_control(obs, ur, env, container, probe, host, started_at, sdir):
    """S0: the upgrade test's own judgment (wait_started), timing the first watchdog answer."""
    first = {}
    real_probe = env.probe

    def timed_probe(url, below, timeout=5):
        ok = real_probe(url, below, timeout)
        if ok and 't' not in first:
            first['t'] = round(time.monotonic() - started_at, 1)
        return ok
    env.probe = timed_probe
    try:
        ok, detail, answer = ur.wait_started(env, container, probe, host)
    finally:
        env.probe = real_probe
    obs.update({'started': ok, 'detail': detail, 'answer': answer[:200], 'time_to_healthy_s': first.get('t'),
                'watchdog': {'url': probe['url'].replace('[HOST]', host), 'answered': 't' in first, 'first_answer_s': first.get('t')}})
    state, restarts = ur._state(container)
    obs['container'] = {'exited': not state.get('Running'), 'exit_code': state.get('ExitCode') if not state.get('Running') else None,
                        'restarts': restarts}
    if ok:
        info = {'s6_rc_active': sorted(s6_list(container))}
        for svc in ('init-user', 'init-code-server', 'woow-connectors', 'code-server'):
            r = run(['docker', 'exec', container, '/command/s6-rc-db', '-c', '/run/s6/db', 'dependencies', svc], check=False,
                timeout=TIMEOUT['exec'])
            info[f'compiled dependencies of {svc}'] = r.stdout.split() if r.returncode == 0 else f'error {r.returncode}: {r.stderr.strip()[-300:]}'
        r = run(['docker', 'exec', container, 'ls', '-la', '/tmp/.bashio'], check=False, timeout=TIMEOUT['exec'])
        info['bashio cache /tmp/.bashio'] = r.stdout if r.returncode == 0 else f'error {r.returncode}: {r.stderr.strip()[-300:]}'
        write_json(sdir / 's6-and-bashio.json', info)


def observe_stop(obs, ur, env, container, url, below, started_at, window):
    """A stop scenario: probe the watchdog and poll the container until it exits or the window ends. One pass, no retry:
    a watchdog answer ends the watch at once (it decides the verdict)."""
    deadline = started_at + window
    polled, probes, answered_at, last_poll = set(), 0, None, 0.0
    while True:
        now = time.monotonic()
        state, restarts = ur._state(container)
        if not state.get('Running') or restarts:
            break
        probes += 1
        if env.probe(url, below, 3):
            answered_at = round(time.monotonic() - started_at, 1)
            polled |= s6_list(container)
            break
        if now - last_poll >= POLL_SERVICES_EVERY:
            polled |= s6_list(container)
            last_poll = now
        if time.monotonic() >= deadline:
            break
        time.sleep(1)
    state, restarts = ur._state(container)
    running = bool(state.get('Running'))
    if running:
        polled |= s6_list(container)
        ps = run(['docker', 'exec', container, 'ps', '-eo', 'pid,ppid,args'], check=False, timeout=TIMEOUT['exec'])
        obs['ps_at_end'] = ps.stdout[-20000:]
    elapsed = round(time.monotonic() - started_at, 1)
    obs['watchdog'] = {'url': url, 'answered': answered_at is not None, 'first_answer_s': answered_at, 'probes': probes}
    obs['container'] = {'exited': not running, 'exit_code': None if running else state.get('ExitCode'),
                        'exited_after_s': None if running else elapsed, 'running_at_end': running, 'observed_s': elapsed,
                        'restarts': restarts, 'window_s': window}
    obs['services_polled_up'] = sorted(polled)


# --- the whole check ------------------------------------------------------------
def without_logs(obs):
    """The observation without the add-on logs (kept in addon.log, per phase in an upgrade scenario)."""
    out = {k: v for k, v in obs.items() if k != 'log'}
    for phase in ('old', 'new'):
        if isinstance(out.get(phase), dict):
            out[phase] = {k: v for k, v in out[phase].items() if k != 'log'}
    return out


def result_record(spec, obs, verdict_or_control):
    return {'id': spec['id'], 'title': spec['title'], 'trigger': spec.get('trigger'), 'override': spec.get('override'),
            'upgrade': spec.get('upgrade'), 'release': spec.get('release'), **verdict_or_control,
            'observation': without_logs(obs)}


def check_old(a, yaml):
    """The released version the upgrade scenarios start with ({image, image_id, config}), and why it cannot be used
    (written to image-0.1.21.json). A pull that did not succeed (a.old_pull, the pull step's outcome, when given) is
    a problem before anything is inspected: an image docker happens to have is never used instead."""
    old_source = pathlib.Path(a.old_source)
    old = {'image': a.old_image, 'image_id': None, 'config': {}}
    pulled = getattr(a, 'old_pull', None)
    if pulled is not None and pulled != 'success':
        return old, {'image': a.old_image, 'pull': pulled, 'strings': [],
                     'problems': [f'the pull of the released image did not succeed (pull step outcome: {pulled or "none"})']}
    try:
        old['config'] = yaml.safe_load((old_source / 'config.yaml').read_text(encoding='utf-8')) or {}
        checked = check_old_image(a.old_image, old_source, a.old_revision, old['config'])
        checked['strings'] = V.old_source_strings_problems(
            (old_source / 'rootfs/etc/s6-overlay/scripts/init-woow').read_text(encoding='utf-8'),
            (old_source / 'rootfs/usr/local/bin/woow-reset-pi-state').read_text(encoding='utf-8'))
    except (Harness, OSError, ValueError, LookupError, yaml.YAMLError) as e:
        checked = {'image': a.old_image, 'problems': [f'cannot check the released image or its source: {e}'], 'strings': []}
    old['image_id'] = checked.get('id')
    return old, checked


def cmd_run(a):
    evidence, source, work = pathlib.Path(a.evidence), pathlib.Path(a.source), pathlib.Path(a.work)
    evidence.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(pathlib.Path(a.tooling).resolve()))
    import yaml  # the Store's requirements (imported here, so the unit tests import this file without them)
    import upgrade_runtime as ur  # the Store's, at the pinned commit
    import upgrade_check as uc
    config = yaml.safe_load((source / 'config.yaml').read_text(encoding='utf-8'))
    settings_path = source / 'upgrade-check' / 'settings.yaml'
    settings = yaml.safe_load(settings_path.read_text(encoding='utf-8')) if settings_path.exists() else None
    hooks = (source / 'upgrade-check').resolve() if (source / 'upgrade-check').is_dir() else None
    summary = {'image': None, 'window_s': None, 'control': None, 'scenarios': []}
    try:
        image, code_server_run = check_image(a.image, source, a.expect_revision, str(config.get('version')), a.sbom,
                                             a.archive_manifest)
        write_json(evidence / 'image.json', image)
        summary['image'] = image
        strings = V.source_strings_problems((source / 'rootfs/etc/s6-overlay/scripts/init-woow').read_text(encoding='utf-8'),
                                            (source / 'rootfs/usr/local/bin/woow-reset-pi-state').read_text(encoding='utf-8'),
                                            code_server_run)
        write_json(evidence / 'strings.json', {'problems': strings, 'stop_line': V.STOP_LINE, 'done_line': V.DONE_LINE,
                                                'ack_info': V.ACK_INFO, 'ack_unused_line': V.ACK_UNUSED_LINE,
                                                'triggers': {s['id']: s.get('trigger') for s in SCENARIOS}})
        if image['problems'] or strings:
            raise Harness('; '.join(image['problems'] + strings))
    except Harness as e:
        # Before S0: not 'environment broken' (S0 never ran) but the check's own precondition.
        return finish(evidence, summary, {'verdict': V.NOT_RUN, 'reasons': [f'the image or the markers cannot be used: {e}']}, [], None,
                      (2, 'harness problem: the image under test is not this run\'s build of this checkout, or the log markers '
                          'changed; no scenario ran'))
    # The released 0.1.21: a problem here stops only the upgrade scenarios (NOT_RUN, a harness problem).
    old, old_checked = check_old(a, yaml)
    write_json(evidence / f'image-{OLD_VERSION}.json', old_checked)
    summary['old_image'] = old_checked
    old_problems = old_checked['problems'] + old_checked['strings']
    new = {'image': a.image, 'image_id': image['id'], 'config': config}
    control_spec = SCENARIOS[0]
    obs = run_scenario(control_spec, ur, uc, config, settings, hooks, image['id'], a.image, work, evidence / 'S0')
    control = V.control_verdict(obs)
    write_json(evidence / 'S0' / 'result.json', result_record(control_spec, obs, control))
    if control['verdict'] != V.CONTROL_OK:
        rows = [{'id': s['id'], 'title': s['title'], 'upgrade': s.get('upgrade'), 'release': s.get('release'),
                 'verdict': V.NOT_RUN, 'reasons': ['S0 failed: environment broken'], 'facts': {}}
                for s in SCENARIOS[1:] + RELEASE_SCENARIOS + UPGRADE_SCENARIOS]
        return finish(evidence, summary, control, rows, None)
    window = V.observation_window(control['time_to_healthy_s'])
    rows = []
    for spec in SCENARIOS[1:]:
        obs = run_scenario(spec, ur, uc, config, settings, hooks, image['id'], a.image, work, evidence / spec['id'], window)
        result = V.scenario_verdict(spec, obs, control)
        write_json(evidence / spec['id'] / 'result.json', result_record(spec, obs, result))
        rows.append({'id': spec['id'], 'title': spec['title'], **result})
    for spec in RELEASE_SCENARIOS:
        obs = run_release_scenario(spec, ur, uc, config, settings, hooks, image['id'], a.image, work, evidence / spec['id'])
        result = V.release_verdict(spec, obs, control, SEED_DIRS, UPGRADE_SEED_FILES)
        write_json(evidence / spec['id'] / 'result.json', result_record(spec, obs, result))
        rows.append({'id': spec['id'], 'title': spec['title'], 'release': True, **result})
    for spec in UPGRADE_SCENARIOS:
        if old_problems:
            rows.append({'id': spec['id'], 'title': spec['title'], 'upgrade': spec['upgrade'], 'verdict': V.NOT_RUN, 'facts': {},
                         'reasons': [f'the released {OLD_VERSION} image or its source cannot be used: ' + '; '.join(old_problems)]})
            continue
        obs = run_upgrade_scenario(spec, ur, uc, old, new, settings, hooks, work, evidence / spec['id'], window)
        result = V.upgrade_verdict(spec, obs, control, SEED_DIRS, UPGRADE_SEED_FILES)
        write_json(evidence / spec['id'] / 'result.json', result_record(spec, obs, result))
        rows.append({'id': spec['id'], 'title': spec['title'], 'upgrade': spec['upgrade'], **result})
    return finish(evidence, summary, control, rows, window)


def finish(evidence, summary, control, rows, window, outcome=None):
    code, label = outcome or V.overall(control, rows)
    summary.update({'control': control, 'window_s': window, 'exit_code': code, 'label': label,
                    'scenarios': [{k: r[k] for k in ('id', 'title', 'verdict', 'reasons')} for r in rows]})
    write_json(evidence / 'summary.json', summary)
    lines = [f'### Reset stop path on this run\'s amd64 image', '', f'**{label}**', '']
    if summary.get('image'):
        img = summary['image']
        lines += [f'Image `{img["image"]}` {img["id"]}, revision {img["labels"]["org.opencontainers.image.revision"]}, '
                  f'version {img["labels"]["io.hass.version"]}; SBOM image ID cross-check: {img["sbom_cross_check"]}.', '']
    if summary.get('old_image'):
        old = summary['old_image']
        lines += [f'Released image `{old.get("image")}` {old.get("id")}, revision '
                  f'{(old.get("labels") or {}).get("org.opencontainers.image.revision")}, version '
                  f'{(old.get("labels") or {}).get("io.hass.version")}; problems: '
                  f'{"; ".join((old.get("problems") or []) + (old.get("strings") or [])) or "none"}.', '']
    lines += V.summary_table(control, [r for r in rows if not r.get('upgrade') and not r.get('release')], window)
    release_rows = [r for r in rows if r.get('release')]
    if release_rows:
        lines += ['', '**Acknowledged receipt**', '', *V.release_table(release_rows)]
    upgrade_rows = [r for r in rows if r.get('upgrade')]
    if upgrade_rows:
        lines += ['', f'**Upgrade from the released {OLD_VERSION}**', '', *V.upgrade_table(upgrade_rows)]
    reasons = [f'- {r["id"]} {r["verdict"]}: {reason}' for r in rows for reason in r.get('reasons') or []]
    reasons = [f'- S0 {control.get("verdict")}: {reason}' for reason in control.get('reasons') or []] + reasons
    if reasons:
        lines += ['', '**Reasons**', '', *reasons]
    text = '\n'.join(lines) + '\n'
    (evidence / 'summary.md').write_text(text, encoding='utf-8')
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
            f.write(text + '\n')
    # Reasons can quote the add-on's log: GitHub must not read them as workflow commands.
    stop = secrets.token_hex(16)
    print(f'::stop-commands::{stop}')
    print(text)
    print(f'::{stop}::')
    if control.get('verdict') == V.CONTROL_BROKEN:
        print('::error title=Reset stop path::environment broken: S0 (control) did not pass; see the summary')
    elif control.get('verdict') != V.CONTROL_OK:  # S0 never ran: the image or the markers failed the check first
        print(f'::error title=Reset stop path::{label}')
    for r in rows:
        # NOT_RUN rows follow from the control's own error above, unless the control passed (the released image).
        not_run = 'error' if control.get('verdict') == V.CONTROL_OK else None
        level = {V.REFUTED: 'error', V.CONTRADICTED: 'error', V.PARTIAL: 'warning', V.NOT_RUN: not_run}.get(
            r['verdict'], 'error' if r['verdict'] in V.HARNESS else None)
        if level:
            print(f'::{level} title=Reset stop path::{r["id"]} {r["verdict"]}; see the summary table')
    return code


# --- self-check -----------------------------------------------------------------
def cmd_selfcheck(a):
    """Fail unless every scenario left its evidence and the summary's verdicts follow from it."""
    evidence = pathlib.Path(a.evidence)
    problems = []
    summary_path = evidence / 'summary.json'
    if not summary_path.is_file():
        problems.append('summary.json is missing: the run step did not finish')
        summary = {}
    else:
        summary = json.loads(summary_path.read_text(encoding='utf-8'))
    if not (evidence / 'image.json').is_file():
        problems.append('image.json is missing: the image under test was not checked')
    control = None
    for spec in SCENARIOS:
        sdir = evidence / spec['id']
        for name in EVIDENCE_FILES + ((PRESEED_EVIDENCE,) if spec.get('preseed') else ()):
            p = sdir / name
            if not p.is_file() or p.stat().st_size == 0:
                problems.append(f'{spec["id"]}: {name} is missing or empty')
        if not (sdir / 'result.json').is_file():
            continue
        record = json.loads((sdir / 'result.json').read_text(encoding='utf-8'))
        obs = dict(record.get('observation') or {})
        if spec.get('preseed') and (sdir / PRESEED_EVIDENCE).is_file() and \
                json.loads((sdir / PRESEED_EVIDENCE).read_text(encoding='utf-8')) != obs.get('preseed'):
            problems.append(f'{spec["id"]}: {PRESEED_EVIDENCE} and result.json disagree about the pre-seeded data')
        obs['log'] = (sdir / 'addon.log').read_text(encoding='utf-8') if (sdir / 'addon.log').is_file() else ''
        if spec.get('control'):
            control = V.control_verdict(obs)
            if control['verdict'] != record.get('verdict'):
                problems.append(f'S0: the recorded verdict {record.get("verdict")} does not follow from its evidence ({control["verdict"]})')
        elif control is not None:
            again = V.scenario_verdict(spec, obs, control)['verdict']
            listed = next((s['verdict'] for s in summary.get('scenarios', []) if s['id'] == spec['id']), None)
            if not (again == record.get('verdict') == listed):
                problems.append(f'{spec["id"]}: verdicts disagree (result.json {record.get("verdict")}, summary {listed}, '
                                f'recomputed {again})')
    for spec in RELEASE_SCENARIOS:
        problems += release_selfcheck(spec, evidence / spec['id'], summary, control)
    for spec in UPGRADE_SCENARIOS:
        problems += upgrade_selfcheck(spec, evidence / spec['id'], summary, control)
    for p in problems:
        print(f'::error title=Reset stop path self-check::{p}')
    if not problems:
        print('Self-check: every scenario left its evidence, and the verdicts follow from it.')
    return 1 if problems else 0


def release_selfcheck(spec, sdir, summary, control):
    """Why A1's evidence is missing or does not give its recorded verdict (empty when it does)."""
    problems = [f'{spec["id"]}: {name} is missing or empty' for name in EVIDENCE_FILES + (RELEASE_EVIDENCE,)
                if not (sdir / name).is_file() or (sdir / name).stat().st_size == 0]
    if not (sdir / 'result.json').is_file():
        return problems
    record = json.loads((sdir / 'result.json').read_text(encoding='utf-8'))
    obs = dict(record.get('observation') or {})
    if (sdir / RELEASE_EVIDENCE).is_file() and \
            json.loads((sdir / RELEASE_EVIDENCE).read_text(encoding='utf-8')) != obs.get('manifests'):
        problems.append(f'{spec["id"]}: {RELEASE_EVIDENCE} and result.json disagree about the manifests')
    obs['log'] = (sdir / 'addon.log').read_text(encoding='utf-8') if (sdir / 'addon.log').is_file() else ''
    if control is not None:
        again = V.release_verdict(spec, obs, control, SEED_DIRS, UPGRADE_SEED_FILES)['verdict']
        listed = next((s['verdict'] for s in summary.get('scenarios', []) if s['id'] == spec['id']), None)
        if not (again == record.get('verdict') == listed):
            problems.append(f'{spec["id"]}: verdicts disagree (result.json {record.get("verdict")}, summary {listed}, '
                            f'recomputed {again})')
    return problems


def upgrade_selfcheck(spec, sdir, summary, control):
    """Why an upgrade scenario's evidence is missing or does not give its recorded verdict (empty when it does)."""
    problems = []
    names = ['result.json', UPGRADE_EVIDENCE] + [f'{phase}/{name}' for phase in ('old', 'new') for name in PHASE_EVIDENCE]
    for name in names:
        p = sdir / name
        if not p.is_file() or p.stat().st_size == 0:
            problems.append(f'{spec["id"]}: {name} is missing or empty')
    if not (sdir / 'result.json').is_file():
        return problems
    record = json.loads((sdir / 'result.json').read_text(encoding='utf-8'))
    obs = dict(record.get('observation') or {})
    if (sdir / UPGRADE_EVIDENCE).is_file() and \
            json.loads((sdir / UPGRADE_EVIDENCE).read_text(encoding='utf-8')) != obs.get('manifests'):
        problems.append(f'{spec["id"]}: {UPGRADE_EVIDENCE} and result.json disagree about the manifests')
    for phase in ('old', 'new'):
        if not isinstance(obs.get(phase), dict):
            continue
        obs[phase] = dict(obs[phase])
        log, requests = sdir / phase / 'addon.log', sdir / phase / 'mock-requests.log'
        obs[phase]['log'] = log.read_text(encoding='utf-8') if log.is_file() else ''
        if not requests.is_file() or requests.read_text(encoding='utf-8').splitlines() != obs[phase].get('requests'):
            problems.append(f'{spec["id"]}: {phase}/mock-requests.log and result.json disagree about the mock\'s requests')
    if control is not None:
        again = V.upgrade_verdict(spec, obs, control, SEED_DIRS, UPGRADE_SEED_FILES)['verdict']
        listed = next((s['verdict'] for s in summary.get('scenarios', []) if s['id'] == spec['id']), None)
        if not (again == record.get('verdict') == listed):
            problems.append(f'{spec["id"]}: verdicts disagree (result.json {record.get("verdict")}, summary {listed}, '
                            f'recomputed {again})')
    return problems


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest='command', required=True)
    r = sub.add_parser('run')
    r.add_argument('--tooling', required=True, help="the Store's .addon-sync at the pinned commit")
    r.add_argument('--source', required=True, help='this repository checkout')
    r.add_argument('--image', required=True)
    r.add_argument('--expect-revision', required=True, help="this run's commit (the image's revision label)")
    r.add_argument('--sbom', help="this run's addon-sbom Syft JSON (image ID cross-check)")
    r.add_argument('--archive-manifest', help="manifest.json of this run's saved image archive (image ID cross-check)")
    r.add_argument('--evidence', required=True)
    r.add_argument('--work', required=True)
    r.add_argument('--old-image', required=True, help=f'the released {OLD_VERSION} image, pulled by digest (REF@sha256:...)')
    r.add_argument('--old-source', required=True, help=f'this repository checked out at the released {OLD_VERSION} commit')
    r.add_argument('--old-revision', required=True, help='that commit (the released image\'s revision label)')
    r.add_argument('--old-pull', help='the outcome of the step that pulled --old-image (success, failure, ...): '
                   'anything but success leaves the upgrade scenarios NOT_RUN')
    s = sub.add_parser('selfcheck')
    s.add_argument('--evidence', required=True)
    a = p.parse_args(argv)
    return cmd_run(a) if a.command == 'run' else cmd_selfcheck(a)


if __name__ == '__main__':
    sys.exit(main())
