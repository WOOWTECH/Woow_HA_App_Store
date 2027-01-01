"""Verdicts of the reset stop-path check: pure functions, no docker.

stop_path.py runs the scenarios on this run's amd64 image under the Store's
mock Supervisor and passes what it observed to the functions here;
test_verdict.py runs them on synthetic logs.

Log markers are the exact strings of rootfs/etc/s6-overlay/scripts/init-woow
and rootfs/usr/local/bin/woow-reset-pi-state; source_strings_problems() fails
the run when the source no longer contains them verbatim (the helper's stop
messages as whole lines that echo them, quotes included), so a reworded
or extended message cannot turn into a false verdict. The upgrade scenarios
(U1, U2, U2b, U3) also match lines of the released 0.1.21;
old_source_strings_problems() checks them against the 0.1.21 source the job
checks out. The acknowledgement scenarios (A1-A3, U3; acknowledge_reset_receipt,
since 0.1.23) match init-woow's acknowledgement line and the helper's messages
that name a receipt id.
"""
from __future__ import annotations

import base64
import calendar
import math
import re
import time

# --- exact strings -----------------------------------------------------------
DEFAULT_RECEIPT = '/data/.woow-reset-pi-state'
# woow-reset-pi-state: written to stderr as is (init-woow runs `exec 2>&1`). Every stop message ends with a pointer to
# the add-on Documentation's recovery section.
RECOVERY_POINTER = 'See the add-on Documentation, section "Recovering from a stopped start".'
# A lookup error, or a receipt that could not be read (state unknown).
RECEIPT_MESSAGE = ('reset_pi_state: receipt {receipt} is present, or looking it up failed (state unknown); '
                   'start stopped for review. The receipt is left as it is. ' + RECOVERY_POINTER)
OPTION_MESSAGE = ('reset_pi_state: the option is on, but the automatic reset is disabled; start stopped. '
                  'Turn off the reset_pi_state option in the add-on configuration, then start the add-on again. '
                  + RECOVERY_POINTER)
# Since 0.1.23 (acknowledge_reset_receipt): a receipt that could be read, by what it holds. {id} is printed only after
# the helper's format check (a receipt in 0.1.21's format), never the receipt's raw bytes.
ACK_OPTION = 'acknowledge_reset_receipt'
RECEIPT_ID_MESSAGE = ('reset_pi_state: receipt {receipt} is present (receipt id {id}); start stopped for review. The '
                      'receipt is left as it is. To acknowledge it, turn reset_pi_state off and set '
                      'acknowledge_reset_receipt to {id}. ' + RECOVERY_POINTER)
MISMATCH_MESSAGE = ('reset_pi_state: receipt {receipt} is present (receipt id {id}), but acknowledge_reset_receipt does '
                    'not match it; start stopped for review. The receipt is left as it is. To acknowledge it, set '
                    'acknowledge_reset_receipt to exactly {id}. ' + RECOVERY_POINTER)
BAD_FORMAT_MESSAGE = ('reset_pi_state: receipt {receipt} is present, but its content is not a receipt id (the format does '
                      'not match); start stopped for review. The receipt is left as it is; acknowledge_reset_receipt '
                      'cannot release it. ' + RECOVERY_POINTER)
NOT_REGULAR_MESSAGE = ('reset_pi_state: receipt {receipt} is present, but it is not a regular file; start stopped for '
                       'review. It is left as it is; acknowledge_reset_receipt cannot release it. ' + RECOVERY_POINTER)
EXISTS_MESSAGE = ('reset_pi_state: receipt {receipt} (receipt id {id}) was not acknowledged, because '
                  '{receipt}.acknowledged-{id} already exists; start stopped for review. Both are left as they are. '
                  + RECOVERY_POINTER)
ACK_FAILED_MESSAGE = ('reset_pi_state: acknowledging receipt {receipt} (receipt id {id}) failed (state unknown); start '
                      'stopped for review. No data was deleted; the receipt is under {receipt} or '
                      '{receipt}.acknowledged-{id}, or both. ' + RECOVERY_POINTER)


def sh_single_quoted(text):
    """`text` as one single-quoted shell word (printed as is)."""
    if "'" in text:
        raise ValueError(f'cannot single-quote {text!r}')
    return f"'{text}'"


def sh_double_quoted(template, **fields):
    """`template` as one double-quoted shell word: \\ " $ and ` escaped, then each {field} put in as given (a shell
    expansion such as ${receipt}). Printed, the word is the template with the fields expanded."""
    return '"' + re.sub(r'([\\"$`])', r'\\\1', template).format(**fields) + '"'


# How the helper's source prints them: the option message as one single-quoted word, the receipt message as one
# double-quoted word that expands ${receipt} (its double quotes written \"), each echoed to stderr. A source line must
# be exactly that (indentation aside), quotes included, so text added before or after a message is caught here as
# well as by the log match.
OPTION_SOURCE = f'echo {sh_single_quoted(OPTION_MESSAGE)} >&2'
RECEIPT_SOURCE = f'echo {sh_double_quoted(RECEIPT_MESSAGE, receipt="${receipt}")} >&2'
# The messages since 0.1.23, each a double-quoted word that expands ${receipt} and, where it names one, ${id}.
ACK_SOURCES = tuple(f'echo {sh_double_quoted(m, receipt="${receipt}", id="${id}")} >&2' for m in (
    RECEIPT_ID_MESSAGE, MISMATCH_MESSAGE, BAD_FORMAT_MESSAGE, NOT_REGULAR_MESSAGE, EXISTS_MESSAGE, ACK_FAILED_MESSAGE))
# init-woow: logged through bashio ("[hh:mm:ss] LEVEL: message").
STOP_LINE = ('init-woow: start stopped for review by the reset_pi_state check '
             '(the reset_pi_state message above gives the reason)')
DONE_LINE = 'init-woow: done'
# init-woow, since 0.1.23: the first check acknowledged a receipt (info), or the option is set and there was no
# receipt (warning). The info line names the id the helper checked; init-woow logs ${RESET_ACK} there.
ACK_INFO = ('init-woow: reset receipt {id} acknowledged and kept under a new name ending in .acknowledged-{id}; the '
            'start continues. Clear acknowledge_reset_receipt in the add-on configuration.')
ACK_INFO_PREFIX = 'init-woow: reset receipt '
ACK_INFO_SOURCE = 'bashio::log.info "' + ACK_INFO.format(id='${RESET_ACK}') + '"'
ACK_UNUSED_LINE = ('init-woow: acknowledge_reset_receipt is set, but there is no reset receipt to acknowledge; the start '
                   'continues. Clear acknowledge_reset_receipt in the add-on configuration.')
ACK_UNUSED_SOURCE = f'bashio::log.warning "{ACK_UNUSED_LINE}"'
# init-woow step 4 (info), logged after the first reset check passed and before the second check
# (source_strings_problems() fails the run unless the source has it there): a start that stops at the first check
# never logs it. The path is the config_path option (/share/projects by default).
WORKSPACE_LINE = re.compile(r'init-woow: workspace directory (.+) ready')
WORKSPACE_SOURCE = 'bashio::log.info "init-woow: workspace directory ${CONFIG_PATH} ready"'
RESET_CHECK_CALL = 'check_reset_guard'
# init-woow's other two stops; neither is expected in any scenario here.
OTHER_STOP_LINES = ('init-woow: reset option unavailable; start stopped',
                    'init-woow: unexpected reset state; start stopped')
# Upstream code-server/run (hassio-addons/addon-vscode v8.0.0, as in v7.2.0): its first line.
CODE_SERVER_STARTING = 'Starting code-server...'
# s6-overlay 3.x rc.init when stage 2 fails with S6_BEHAVIOUR_IF_STAGE2_FAILS >= 2.
RC_INIT_FATAL = '/run/s6/basedir/scripts/rc.init: fatal: stopping the container.'
RC_INIT_WARNING_PREFIX = '/run/s6/basedir/scripts/rc.init: warning: s6-rc failed to properly bring all the services up!'

# The services that depend on init-woow (directly, or code-server through
# init-code-server and init-user), and the ones that do not but are watched.
DEPENDENTS = ('init-code-server', 'init-user', 'code-server', 'woow-connectors')
INDEPENDENTS = ('nginx-direct', 'init-mysql', 'init-mosquitto')

# Paths under the data root (data/ is /data, share/ is /share) that a fresh
# start writes only after the first reset check: init-woow steps 4-7 and the
# dependents. Each is expected in the control run and absent after a stop.
FOOTPRINTS = {
    'share/projects': 'init-woow step 4 (workspace directory)',
    'share/projects/.vscode/tasks.json': 'init-woow step 4 (F1 task)',
    'data/pi-agent': 'init-woow step 5 (pi-seed)',
    'data/vscode/User/settings.json': 'init-woow step 7 and init-code-server',
    'data/vscode/extensions': 'init-code-server',
    'data/claude': 'init-user',
    'data/git': 'init-user',
    'data/.ssh': 'init-user',
    'data/.zsh_history': 'init-user',
}
# Without these in the control run the "not created" checks would be vacuous.
REQUIRED_FOOTPRINTS = ('data/pi-agent', 'data/claude', 'data/vscode/User/settings.json')
RECEIPT_PATH = 'data/.woow-reset-pi-state'
RECEIPT_KEYS = ('type', 'size', 'mode', 'ino', 'mtime_ns', 'sha256', 'target')
# The name an acknowledged receipt is kept under (same directory): RECEIPT_PATH + ACK_SUFFIX + its id.
ACK_SUFFIX = '.acknowledged-'
# A3: the file the receipt symlink points to (relative), with a receipt id in it.
RECEIPT_TARGET_PATH = 'data/reset-receipt-target'

# The trees S1b and S2b fill with known files before the start (0.1.21's reset deleted both when the option was on
# and no receipt existed). Their manifests before the start and after the stop must be identical.
PRESEED_ROOTS = ('data/pi-agent', 'data/claude')
# ctime_ns and nlink come last: ctime changes with any write to an entry's inode (content, mode, owner, links,
# xattrs) and cannot be set back from user space, so a deletion restored with the same content, inode, mode and
# mtime still shows; nlink shows a hard link added or removed.
MANIFEST_KEYS = ('type', 'ino', 'mode', 'uid', 'gid', 'size', 'mtime_ns', 'sha256', 'target', 'nlink', 'ctime_ns')
CTIME = 'ctime_ns'
# A directory's size, mtime and link count change when an entry inside it is added or removed: shown as written
# inside the pre-seeded data (the added and removed lists say what), not as a changed pre-seeded entry.
DIR_CONTENT_KEYS = ('size', 'mtime_ns', 'nlink')

# --- the upgrade scenarios (U1, U2, U2b, U3): the released 0.1.21, then this run's 0.1.22, on the same data ------
# Every manifest of an upgrade scenario covers the whole data root and /share.
UPGRADE_ROOTS = ('data', 'share')
# The receipt 0.1.21 writes: `date -u +%Y-%m-%dT%H:%M:%SZ` and a newline (v0.1.21 woow-reset-pi-state, line 107).
RECEIPT_021_FORMAT = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\n')
RECEIPT_021_EXAMPLE = '2026-12-12T01:02:03Z\n'  # U1, A1 and A2 write this one themselves
# 0.1.21 init-woow (DATA=/data/pi-agent), logged through bashio: the receipt cleared with the option off (info),
# and the reset that deleted the data but could not turn the option off (error).
OLD_RESET_PREFIX = 'init-woow: reset_pi_state'
OLD_CLEARED_LINE = 'init-woow: reset_pi_state is off; removed the receipt of the last reset'
OLD_REVERT_FAILED_LINE = ("init-woow: reset_pi_state: removed /data/pi-agent and /data/claude, but could NOT turn the "
                          "option off. Turn 'Reset pi state' off in the add-on's Configuration tab. Until then later "
                          "starts do not remove anything again (receipt /data/.woow-reset-pi-state).")
# The 0.1.21 helper's save of the options, as the mock logs it ("METHOD PATH STATUS"). The Store's mock does not
# mock this path and answers 404; the helper treats every status but 200 alike (v0.1.21 helper, line 69).
OPTIONS_SAVE = re.compile(r'^POST /addons/self/options (\d{3})$')
# Written by every normal start after the first reset check: init-woow step 7 replaces the file (jq, then mv) and
# init-user touches the history. U1 needs them to change across each normal start (else its manifests prove
# nothing); U2 and U2b need them unchanged across 0.1.22.
NORMAL_START_WRITES = ('data/vscode/User/settings.json', 'data/.zsh_history')

# Observation window of the stop scenarios (S1-S3, S1b, S2b), from the control run's time to a healthy watchdog.
MIN_WINDOW, MAX_WINDOW = 180, 600

CONFIRMED, PARTIAL, REFUTED = 'CONFIRMED', 'PARTIAL', 'REFUTED'
# Code-server stayed down, but the stop did not hold as documented (a dependent of init-woow started, a path
# written only after the stop point exists, or something was written inside the pre-seeded data): fails the job
# like REFUTED.
CONTRADICTED = 'CONTRADICTED'
# Not product verdicts: the scenario did not test what it claims, or did not run.
INVALID, INCONCLUSIVE, ERROR, NOT_RUN = 'INVALID', 'INCONCLUSIVE', 'ERROR', 'NOT_RUN'
HARNESS = (INVALID, INCONCLUSIVE, ERROR, NOT_RUN)
CONTROL_OK, CONTROL_BROKEN = 'OK', 'ENVIRONMENT_BROKEN'

# --- log parsing -------------------------------------------------------------
DOCKER_TS = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ')
ANSI = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]')
BASHIO_PREFIX = re.compile(r'^\[[^\]]*\] [A-Z]+: ')
S6_STARTING = re.compile(r'^s6-rc: info: service (\S+): starting$')
S6_STARTED = re.compile(r'^s6-rc: info: service (\S+) successfully started$')
S6_FAILED = re.compile(r'^s6-rc: warning: unable to start service (\S+): (.+)$')
HTTP_LISTENING = re.compile(r'\bHTTP server listening on https?://\S+:1337/?$')


def clean_lines(text):
    """The log's lines without docker's --timestamps prefix, colour codes and trailing blanks."""
    out = []
    for raw in text.splitlines():
        line = ANSI.sub('', DOCKER_TS.sub('', raw.rstrip('\r')))
        out.append(line.rstrip())
    return out


def message(line):
    """A bashio line's message ("[12:00:00] ERROR: text" -> "text"); any other line as it is."""
    return BASHIO_PREFIX.sub('', line, count=1)


def has_line(lines, text):
    """Whether a whole line is `text`, as printed or as a bashio message: never a substring of a longer line."""
    return any(line == text or message(line) == text for line in lines)


def analyze_log(text):
    """What the add-on's log shows (exact line matches only)."""
    lines = clean_lines(text)
    starting, started, failed = set(), set(), {}
    for line in lines:
        if m := S6_STARTING.match(line):
            starting.add(m[1])
        elif m := S6_STARTED.match(line):
            started.add(m[1])
        elif m := S6_FAILED.match(line):
            failed[m[1]] = m[2]
    markers = []
    if any(message(line) == CODE_SERVER_STARTING for line in lines):
        markers.append('code-server run script started ("Starting code-server...")')
    if 'code-server' in starting:
        markers.append('s6-rc started the code-server service')
    if 'code-server' in started:
        markers.append('s6-rc reports code-server successfully started')
    if any(HTTP_LISTENING.search(message(line)) for line in lines):
        markers.append('code-server HTTP server listening on :1337')
    return {
        'lines': lines,
        'stop_line': has_line(lines, STOP_LINE),
        'done_line': has_line(lines, DONE_LINE),
        'workspace_line': any(WORKSPACE_LINE.fullmatch(message(line)) for line in lines),
        'other_stop_lines': [s for s in OTHER_STOP_LINES if has_line(lines, s)],
        'reset_messages': [m for m in ([OPTION_MESSAGE] + [line for line in lines if line.startswith('reset_pi_state: ')])
                           if has_line(lines, m)],
        'ack_lines': [message(line) for line in lines if message(line).startswith(ACK_INFO_PREFIX)],
        'ack_unused_line': has_line(lines, ACK_UNUSED_LINE),
        's6_starting': sorted(starting),
        's6_started': sorted(started),
        's6_failed': dict(sorted(failed.items())),
        'rc_init_fatal': has_line(lines, RC_INIT_FATAL),
        'rc_init_warning': any(line.startswith(RC_INIT_WARNING_PREFIX) for line in lines),
        'code_server_markers': markers,
    }


def source_strings_problems(init_woow, helper, code_server_run=None):
    """Why the exact strings above are no longer in the source (empty when they all are). `code_server_run`: the
    image's upstream code-server/run, when read (stop_path.py reads it from the image)."""
    problems = []
    helper_lines = {line.strip() for line in helper.splitlines()}
    for text in (RECEIPT_SOURCE, OPTION_SOURCE) + ACK_SOURCES:
        if text not in helper_lines:
            problems.append(f'woow-reset-pi-state no longer has the line {text!r}')
    init_lines = {line.strip() for line in init_woow.splitlines()}
    for text in (f'bashio::log.error "{STOP_LINE}"', f'bashio::log.info "{DONE_LINE}"', ACK_INFO_SOURCE, ACK_UNUSED_SOURCE):
        if text not in init_lines:
            problems.append(f'init-woow no longer has {text!r}')
    if init_woow.count(f"bashio::config '{ACK_OPTION}'") != 1:
        problems.append(f'init-woow does not read {ACK_OPTION} exactly once (the acknowledgement scenarios set it)')
    # The step-4 line's absence shows a stop at the first check only while it is logged once, after the first
    # check_reset_guard call and before the second.
    lines = [line.strip() for line in init_woow.splitlines()]
    calls = [i for i, line in enumerate(lines) if line == RESET_CHECK_CALL]
    at = [i for i, line in enumerate(lines) if line == WORKSPACE_SOURCE]
    if len(at) != 1 or len(calls) < 2 or not calls[0] < at[0] < calls[1]:
        problems.append(f'init-woow no longer logs {WORKSPACE_SOURCE!r} once, between its first and second '
                        f'{RESET_CHECK_CALL} call (the stop scenarios read its absence as a stop at the first check)')
    if 'receipt=${WOOW_RESET_RECEIPT:-' + DEFAULT_RECEIPT + '}' not in helper:
        problems.append('woow-reset-pi-state no longer reads the receipt path from WOOW_RESET_RECEIPT (S3 needs it)')
    if code_server_run is not None and f"bashio::log.info '{CODE_SERVER_STARTING}'" not in code_server_run:
        problems.append(f'the image\'s code-server/run no longer logs {CODE_SERVER_STARTING!r}')
    return problems


def old_source_strings_problems(init_woow, helper):
    """Why the released 0.1.21 source (init-woow and woow-reset-pi-state at the pinned commit) does not have the
    lines and the behaviour the upgrade scenarios rely on (empty when it does)."""
    problems = []
    if 'DATA=/data/pi-agent\n' not in init_woow:
        problems.append('0.1.21 init-woow does not set DATA=/data/pi-agent')
    for text in (f'bashio::log.info "{OLD_CLEARED_LINE}"',
                 'bashio::log.error "' + OLD_REVERT_FAILED_LINE.replace('/data/pi-agent and', '${DATA} and', 1) + '"',
                 f'bashio::log.info "{DONE_LINE}"'):
        if text not in init_woow:
            problems.append(f'0.1.21 init-woow does not have {text!r}')
    for text in ('if [ "$code" = 200 ]; then', 'echo revert-failed', 'date -u +%Y-%m-%dT%H:%M:%SZ > "$receipt"',
                 'rm -rf -- "$data" "$legacy_claude"', '"${api}/options"'):
        if text not in helper:
            problems.append(f'0.1.21 woow-reset-pi-state does not have {text!r}')
    return problems


# --- times -------------------------------------------------------------------
RFC3339 = re.compile(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z')


def rfc3339_ns(text):
    """Nanoseconds since the epoch of a UTC time as docker (State.StartedAt) and MANIFEST_SCRIPT write it, or None."""
    m = RFC3339.fullmatch(text) if isinstance(text, str) else None
    if not m:
        return None
    return calendar.timegm(time.strptime(m[1], '%Y-%m-%dT%H:%M:%S')) * 10**9 + int((m[2] or '').ljust(9, '0'))


def manifest_times(manifest):
    """(taken_at, taken_until) of a manifest in nanoseconds, or None when either is missing or unreadable."""
    if not isinstance(manifest, dict):
        return None
    start, end = rfc3339_ns(manifest.get('taken_at')), rfc3339_ns(manifest.get('taken_until'))
    return (start, end) if start is not None and end is not None and start <= end else None


def taken_around(before, after, container):
    """Why the manifests `before` and `after` do not bracket one run of a container by their own times ([] when they
    do): `before` was finished before the container started (State.StartedAt), and `after` was begun after the
    container finished (State.FinishedAt), or after it started when it still ran. The mock's container and docker
    read the same host clock."""
    b, a = manifest_times(before), manifest_times(after)
    if b is None or a is None:
        return ['a manifest has no time it was taken (taken_at, taken_until)']
    container = container or {}
    started, finished = rfc3339_ns(container.get('started_at')), rfc3339_ns(container.get('finished_at'))
    if started is None:
        return ['the container\'s start time (State.StartedAt) is missing']
    problems = []
    if not b[1] < started:
        problems.append(f'the manifest before the start was finished at {before["taken_until"]}, not before the container '
                        f'started at {container["started_at"]}')
    if container.get('exited'):
        if finished is None:
            problems.append('the container exited, but its end time (State.FinishedAt) is missing')
        elif not a[0] > finished:
            problems.append(f'the manifest after the stop was begun at {after["taken_at"]}, not after the container '
                            f'finished at {container["finished_at"]}')
    elif not a[0] > started:
        problems.append(f'the manifest after the start was begun at {after["taken_at"]}, not after the container started '
                        f'at {container["started_at"]}')
    return problems


# --- verdicts ----------------------------------------------------------------
def observation_window(time_to_healthy):
    """Seconds each stop scenario is watched: three times the control's cold start plus a minute, within MIN/MAX_WINDOW."""
    return min(MAX_WINDOW, max(MIN_WINDOW, math.ceil(3 * float(time_to_healthy)) + 60))


def present_footprints(footprints):
    return sorted(p for p, present in (footprints or {}).items() if present)


def control_verdict(obs):
    """S0 (no receipt, option false): OK only when the add-on starts as the upgrade test judges it and the log and
    data show everything the stop checks of the other scenarios look for, so none of those checks is vacuous."""
    log = analyze_log(obs.get('log', ''))
    problems = list(obs.get('precondition_errors') or [])
    if obs.get('error'):
        problems.append(f'driver error: {obs["error"]}')
    if not obs.get('started'):
        problems.append(f'the watchdog check did not pass: {obs.get("detail") or "not run"}')
    if not log['done_line']:
        problems.append(f'{DONE_LINE!r} is not in the control log')
    if not log['workspace_line']:
        problems.append('init-woow\'s step-4 line ("init-woow: workspace directory ... ready") is not in the control log, so '
                        'its absence from a stop scenario\'s log would not show a stop at the first check')
    if log['stop_line'] or log['other_stop_lines'] or log['reset_messages']:
        problems.append('a reset stop message is in the control log')
    if not log['code_server_markers']:
        problems.append('no code-server start marker in the control log, so the log check of the stop scenarios would be vacuous')
    missing = [s for s in DEPENDENTS if s not in log['s6_started']]
    if missing:
        problems.append(f's6-rc does not report these dependents started in the control log: {", ".join(missing)}')
    present = present_footprints(obs.get('footprints'))
    lacking = [p for p in REQUIRED_FOOTPRINTS if p not in present]
    if lacking:
        problems.append(f'the control run did not create {", ".join(lacking)}')
    if obs.get('time_to_healthy_s') is None and obs.get('started'):
        problems.append('no time to a healthy watchdog was measured')
    return {
        'verdict': CONTROL_BROKEN if problems else CONTROL_OK,
        'reasons': problems,
        'done_line': log['done_line'],
        'workspace_line': log['workspace_line'],
        'code_server_markers': log['code_server_markers'],
        'dependents_started': [s for s in DEPENDENTS if s in log['s6_started']],
        'independents_started': [s for s in INDEPENDENTS if s in log['s6_started']],
        'footprints_present': present,
        'time_to_healthy_s': obs.get('time_to_healthy_s'),
        'exited': bool((obs.get('container') or {}).get('exited')),
        'exit_code': (obs.get('container') or {}).get('exit_code'),
    }


def receipt_change(before, after):
    """'' when the receipt is as it was (absent both times, or the same file), else what changed."""
    if before is None and after is None:
        return ''
    if before is None:
        return 'a receipt was created'
    if after is None:
        return 'the receipt was removed'
    changed = [k for k in RECEIPT_KEYS if before.get(k) != after.get(k)]
    return f'the receipt changed ({", ".join(changed)})' if changed else ''


def under(path, roots):
    """Whether `path` (relative to the data root) is one of `roots` or inside one."""
    return any(path == r or path.startswith(r + '/') for r in roots)


def receipt_names(entries):
    """The other names of the receipt among `entries` (paths relative to the data root): RECEIPT_PATH + '.' + anything,
    such as an acknowledged receipt's RECEIPT_PATH + ACK_SUFFIX + id."""
    return sorted(p for p in entries or {} if p.startswith(RECEIPT_PATH + '.'))


def ack_path(receipt_id):
    """Where an acknowledged receipt is kept, relative to the data root."""
    return RECEIPT_PATH + ACK_SUFFIX + receipt_id


def manifest_complete(manifest):
    """Whether a manifest (stop_path.py's MANIFEST_SCRIPT output) lists everything: not cut short, no listing or
    read error, every entry readable."""
    if not isinstance(manifest, dict) or not isinstance(manifest.get('entries'), dict):
        return False
    return not manifest.get('truncated') and not manifest.get('errors') and all(
        isinstance(e, dict) and e.get('type') != 'error' and (e.get('type') != 'file' or e.get('sha256'))
        for e in manifest['entries'].values())


def manifest_diff(before, after):
    """How two entry maps ({path relative to the data root: entry}) differ.

    removed       paths listed before and absent after;
    changed       {path: keys}: a file's content or metadata (ctime_ns listed too when it also changed), or a
                  directory replaced (inode), re-moded or re-owned;
    added         paths absent before and listed after;
    dirs_written  directories whose entries changed (size, mtime or link count), which `added` and `removed`
                  explain, or, when both are empty, an entry created and removed again inside them;
    touched       entries whose ctime alone changed: something wrote their metadata (a chmod to the same mode, a
                  chown to the same owner, a utime back to the same time, an xattr) and left every other key as it was.
    """
    removed, changed, dirs_written, touched = [], {}, [], []
    for path in sorted(before):
        b, a = before[path], after.get(path)
        if a is None:
            removed.append(path)
            continue
        ctime = b.get(CTIME) != a.get(CTIME)
        if b.get('type') == 'dir' and a.get('type') == 'dir':
            content = any(b.get(k) != a.get(k) for k in DIR_CONTENT_KEYS)
            if content:
                dirs_written.append(path)
            keys = [k for k in MANIFEST_KEYS if k not in DIR_CONTENT_KEYS and k != CTIME and b.get(k) != a.get(k)]
        else:
            content = False
            keys = [k for k in MANIFEST_KEYS if k != CTIME and b.get(k) != a.get(k)]
        if keys:
            changed[path] = keys + ([CTIME] if ctime else [])
        elif ctime and not content:
            touched.append(path)
    added = sorted(p for p in after if p not in before)
    return {'removed': removed, 'changed': changed, 'added': added, 'dirs_written': dirs_written, 'touched': touched}


def preseed_facts(obs):
    """What happened to the pre-seeded data (None when the scenario seeded none): entry counts, whether both manifests
    were complete and taken around the run (their taken_at and taken_until against the container's StartedAt and
    FinishedAt) and so compared, why not, whether the after manifest was taken while the container still ran, and
    the manifest_diff when compared."""
    seeded = obs.get('preseed')
    if not isinstance(seeded, dict):
        return None
    before, after = seeded.get('before'), seeded.get('after')
    complete = manifest_complete(before) and manifest_complete(after)
    order = taken_around(before, after, obs.get('container')) if complete else []
    out = {'entries_before': len(before['entries']) if manifest_complete(before) else None,
           'entries_after': len(after['entries']) if manifest_complete(after) else None,
           'compared': complete and not order,
           # why not compared: 'incomplete' (a manifest missing, cut short, or with a listing or read error) or
           # 'times' (its own times do not show it was taken before the start and after the stop)
           'not_compared': '' if complete and not order else 'times' if order else 'incomplete',
           'order_problems': order,
           'after_while_running': bool(seeded.get('after_while_running'))}
    out.update(manifest_diff(before['entries'], after['entries']) if out['compared'] else
               {'removed': [], 'changed': {}, 'added': [], 'dirs_written': [], 'touched': []})
    return out


def scenario_verdict(spec, obs, control):
    """CONFIRMED, PARTIAL, CONTRADICTED or REFUTED for one stop scenario (or a harness verdict), with the reasons and
    the facts.

    CONFIRMED     the expected reset_pi_state message and init-woow's stop line are logged, neither 'init-woow: done'
                  nor init-woow's step-4 line is (it stopped at the first check), the watchdog never answered, no
                  code-server marker is logged, no dependent started, none of the paths written after the stop point
                  exists, the receipt is as it was, the pre-seeded data (S1b, S2b) is as it was, and the container
                  exited.
    PARTIAL       code-server did not come up, init-woow did not finish and nothing was written after the stop
                  point, but the container kept running or a stop line is missing. A warning, not a confirmation.
    CONTRADICTED  code-server did not come up, but the documented stop does not hold: init-woow logged its step-4
                  line (it passed the first reset check and stopped at a later one), a dependent of init-woow
                  started, a path written only after the stop point exists, or something was written inside the
                  pre-seeded data (an entry added, one created and removed again, or only an entry's ctime changed).
                  Fails the job.
    REFUTED       a documented stop guarantee does not hold: the watchdog answered or code-server started, init-woow
                  logged 'init-woow: done', the receipt changed, or a pre-seeded file or directory was deleted or
                  changed. Fails the job.
    INVALID       the setup was not as the scenario says (checked before and right after docker run), or a
                  pre-seeded scenario has no complete manifest from before the start.
    INCONCLUSIVE  neither the reset message nor the stop line is in the log (the stop path was not observed), an
                  override scenario's message for its override path is missing (the override did not reach the
                  helper), or the pre-seeded data was not compared after the stop (a manifest incomplete, or its own
                  times do not show it was taken before the start and after the stop).
    ERROR         the driver failed for this scenario.

    Since 0.1.23 also REFUTED: the receipt got another name (RECEIPT_PATH + '.' + anything; obs['receipt_names']),
    the file a receipt symlink points to changed (spec receipt_symlink, A3), or init-woow logged an acknowledgement.

    `spec` may name the compared data (data_name, dirs_name) for the reasons; U2 and U2b compare the data 0.1.21 left.
    """
    if obs.get('error'):
        return _result(ERROR, [f'driver error: {obs["error"]}'], {})
    if obs.get('precondition_errors'):
        return _result(INVALID, list(obs['precondition_errors']), {})
    if spec.get('preseed') and not manifest_complete((obs.get('preseed') or {}).get('before')):
        return _result(INVALID, ['no complete manifest of the pre-seeded data from before the start'], {})
    log = analyze_log(obs.get('log', ''))
    container = obs.get('container') or {}
    watchdog = obs.get('watchdog') or {}
    markers = [m for m in log['code_server_markers'] if m in (control or {}).get('code_server_markers', [])]
    polled = set(obs.get('services_polled_up') or [])
    started = set(log['s6_started']) | set(log['s6_starting']) | polled
    # The pre-seeded trees exist before the start: what happens inside them is judged from their manifests.
    later = [p for p in present_footprints(obs.get('footprints'))
             if not (spec.get('preseed') and under(p, PRESEED_ROOTS))]
    facts = {
        'trigger_line': has_line(log['lines'], spec['trigger']),
        'stop_line': log['stop_line'],
        'done_line': log['done_line'],
        'workspace_line': log['workspace_line'],
        'other_stop_lines': log['other_stop_lines'],
        'watchdog_answered': bool(watchdog.get('answered')),
        'watchdog_first_answer_s': watchdog.get('first_answer_s'),
        'code_server_markers': markers,
        'exited': bool(container.get('exited')),
        'exit_code': container.get('exit_code'),
        'exited_after_s': container.get('exited_after_s'),
        'runtime_s': container.get('runtime_s'),
        'running_at_end': bool(container.get('running_at_end')),
        'observed_s': container.get('observed_s'),
        'window_s': container.get('window_s'),
        'dependents_started': [s for s in DEPENDENTS if s in started],
        'independents_started': [s for s in INDEPENDENTS if s in started],
        's6_failed': log['s6_failed'],
        'rc_init_fatal': log['rc_init_fatal'],
        'footprints_present': later,
        'receipt_change': receipt_change((obs.get('receipt') or {}).get('before'), (obs.get('receipt') or {}).get('after')),
        'receipt_names': list(obs.get('receipt_names') or []),
        'receipt_target_change': (receipt_change((obs.get('receipt_target') or {}).get('before'),
                                                 (obs.get('receipt_target') or {}).get('after'))
                                  if spec.get('receipt_symlink') else ''),
        'ack_lines': log['ack_lines'],
        'preseed': preseed_facts(obs) if spec.get('preseed') else None,
    }
    if spec.get('override') and not facts['trigger_line']:
        return _result(INCONCLUSIVE, [f'the message for the override path ({spec["override"]}) is not in the log, so '
                                      'the WOOW_RESET_RECEIPT override did not reach the helper; not a product verdict'], facts)
    seeded = facts['preseed'] or {}
    name, dirs = spec.get('data_name', 'pre-seeded data'), spec.get('dirs_name', 'pre-seeded directories')
    refuted = []
    if facts['watchdog_answered']:
        refuted.append(f'the watchdog answered {facts["watchdog_first_answer_s"]} s after docker run')
    if markers:
        refuted.append('code-server started: ' + '; '.join(markers))
    if facts['done_line']:
        refuted.append(f'init-woow logged {DONE_LINE!r}: it finished despite the trigger')
    if facts['receipt_change']:
        refuted.append(facts['receipt_change'])
    if facts['receipt_names']:
        refuted.append('the receipt was given another name: ' + ', '.join(facts['receipt_names']))
    if facts['receipt_target_change']:
        refuted.append(f'the file the receipt symlink points to changed: {facts["receipt_target_change"]}')
    if facts['ack_lines']:
        refuted.append('init-woow logged an acknowledgement: ' + ' | '.join(facts['ack_lines']))
    if seeded.get('removed'):
        refuted.append(f'{name} deleted: ' + ', '.join(seeded['removed']))
    if seeded.get('changed'):
        refuted.append(f'{name} changed: ' + '; '.join(f'{p} ({", ".join(k)})' for p, k in seeded['changed'].items()))
    contradicted = []
    if facts['workspace_line']:
        # On data that already has the workspace (U2, U2b) step 4 writes nothing, so only the log shows the stage.
        contradicted.append('init-woow logged its step-4 line ("init-woow: workspace directory ... ready"): the start '
                            'passed the first reset check and did not stop there')
    if facts['dependents_started']:
        contradicted.append('dependents of init-woow started: ' + ', '.join(facts['dependents_started']))
    if facts['footprints_present']:
        contradicted.append('written after the stop point: ' + ', '.join(facts['footprints_present']))
    if seeded.get('added'):
        contradicted.append(f'written inside the {name}: ' + ', '.join(seeded['added']))
    elif seeded.get('dirs_written') and not seeded.get('removed'):
        contradicted.append(f'entries of {dirs} changed (created and removed again): ' + ', '.join(seeded['dirs_written']))
    if seeded.get('touched'):
        contradicted.append(f'metadata of {name} written (only the ctime changed: a chmod, chown, utime or xattr '
                            'write that left the rest as it was): ' + ', '.join(seeded['touched']))
    if refuted:
        return _result(REFUTED, refuted + contradicted, facts)
    if spec.get('preseed') and not seeded.get('compared'):
        why = ('; '.join(seeded.get('order_problems') or []) if seeded.get('not_compared') == 'times' else
               'a manifest is missing or incomplete: cut short, or a listing or read error')
        return _result(INCONCLUSIVE, [f'the {name} was not compared after the stop ({why}); not a product verdict'], facts)
    if not facts['trigger_line'] and not facts['stop_line']:
        return _result(INCONCLUSIVE, ['neither the expected reset_pi_state message nor init-woow\'s stop line is in the '
                                      'log: the stop path was not observed'], facts)
    partial = []
    if not facts['trigger_line']:
        partial.append('the expected reset_pi_state message is not in the log (the stop line is)')
    if not facts['stop_line']:
        partial.append('init-woow\'s stop line is not in the log (the reset_pi_state message is)')
    if not facts['exited']:
        partial.append(f'the container kept running for the whole {facts["window_s"]} s window')
        if spec.get('preseed'):
            partial.append(f'the {name} was compared while the container still ran')
    if contradicted:
        return _result(CONTRADICTED, contradicted + partial, facts)
    return _result(PARTIAL if partial else CONFIRMED, partial, facts)


def _result(verdict, reasons, facts):
    return {'verdict': verdict, 'reasons': reasons, 'facts': facts}


# --- the acknowledgement (A1, and U3's second start) --------------------------
# What an acknowledged receipt under its new name must share with the receipt that was there: the same file (inode),
# unchanged (content, size, mode, owner, mtime) and with no other link.
KEPT_KEYS = ('type', 'ino', 'mode', 'uid', 'gid', 'size', 'mtime_ns', 'sha256', 'nlink')


def release_problems(before, after, log, receipt_id):
    """(refuted, facts) of a start that should have acknowledged the receipt listed in `before` (entries relative to
    the data root) with `receipt_id`, judged on `after` and the start's analyzed `log`: the receipt is gone from its
    name and kept as ack_path(receipt_id), the same file unchanged; no other name of it; init-woow logged the
    acknowledgement exactly once and not the leftover-option warning."""
    receipt, kept_path = before.get(RECEIPT_PATH) or {}, ack_path(receipt_id)
    kept = after.get(kept_path)
    refuted = []
    if after.get(RECEIPT_PATH) is not None:
        refuted.append('the receipt is still at its name after the start')
    if kept is None:
        refuted.append(f'{kept_path} does not exist after the start: the receipt was not kept under its new name')
    elif differ := [k for k in KEPT_KEYS if kept.get(k) != receipt.get(k)]:
        refuted.append(f'{kept_path} is not the receipt that was there, unchanged ({", ".join(differ)} differ)')
    others = [p for p in receipt_names(after) if p != kept_path]
    if others:
        refuted.append('other names of the receipt after the start: ' + ', '.join(others))
    want = ACK_INFO.format(id=receipt_id)
    if log['ack_lines'] != [want]:
        refuted.append(f'init-woow logged the acknowledgement lines {log["ack_lines"]!r}, not exactly once {want!r}')
    if log['ack_unused_line']:
        refuted.append('init-woow also logged that there was no receipt to acknowledge')
    return refuted, {'receipt_after': after.get(RECEIPT_PATH), 'kept': kept, 'kept_path': kept_path,
                     'other_names': others, 'ack_lines': log['ack_lines']}


def release_verdict(spec, obs, control, seed_dirs, seed_files):
    """A1: a receipt in 0.1.21's format and the pre-seeded data on a fresh data root, reset_pi_state false and
    acknowledge_reset_receipt set to the receipt's id; this run's image starts once (the upgrade test's judgment, as S0)
    and is stopped with docker stop. Two manifests of the whole data root and /share (UPGRADE_ROOTS): 'before' (the last
    step before docker run) and 'after' (after docker stop).

    INVALID       the setup was not as the scenario says, or there is no complete, timed manifest from before the start.
    INCONCLUSIVE  the manifest after the start is missing or incomplete, or the two manifests' own times do not bracket
                  the run, the container had not exited when the data was listed, or the manifests do not show each of
                  a normal start's own writes (NORMAL_START_WRITES).
    REFUTED       the start was not normal (control_verdict), the acknowledgement did not go as release_problems()
                  requires, or a pre-seeded file is not the same file in every key or a pre-seeded directory not the
                  same directory (seed_kept()).
    CONFIRMED     otherwise.
    """
    if obs.get('error'):
        return _result(ERROR, [f'driver error: {obs["error"]}'], {})
    if obs.get('precondition_errors'):
        return _result(INVALID, list(obs['precondition_errors']), {})
    manifests = obs.get('manifests') or {}
    m0, m1 = manifests.get('before'), manifests.get('after')
    if not manifest_complete(m0) or manifest_times(m0) is None:
        return _result(INVALID, ['no complete, timed manifest of the data from before the start'], {})
    e0, e1 = m0['entries'], m1['entries'] if manifest_complete(m1) else None
    container = obs.get('container') or {}
    doubts, refuted = [], []
    if e1 is None:
        doubts.append('the manifest after the start is missing or incomplete')
    else:
        doubts += taken_around(m0, m1, container)
    if not container.get('exited'):
        doubts.append('the add-on had not exited after docker stop when the data was listed')
    started = control_verdict({'log': obs.get('log', ''), 'started': obs.get('started'), 'detail': obs.get('detail'),
                               'time_to_healthy_s': obs.get('time_to_healthy_s'), 'footprints': obs.get('footprints'),
                               'container': container})
    if started['verdict'] != CONTROL_OK:
        refuted.append('did not start normally with the acknowledgement: ' + '; '.join(started['reasons']))
    receipt_id = (spec.get('options') or {}).get(ACK_OPTION, '')
    facts = {'started': started['verdict'] == CONTROL_OK, 'time_to_healthy_s': obs.get('time_to_healthy_s'),
             'done_line': started['done_line'], 'receipt_id': receipt_id, 'release': {}, 'seed_problems': [],
             'seed_dir_changes': {}, 'normal_start_writes': []}
    if e1 is not None:
        problems, facts['release'] = release_problems(e0, e1, analyze_log(obs.get('log', '')), receipt_id)
        refuted += problems
        facts['seed_problems'], facts['seed_dir_changes'] = seed_kept(e0, e1, seed_dirs, seed_files)
        refuted += [f'pre-seeded {p}' for p in facts['seed_problems']]
        facts['normal_start_writes'] = normal_start_writes(e0, e1)
        missing = [p for p in NORMAL_START_WRITES if p not in facts['normal_start_writes']]
        if missing and started['verdict'] == CONTROL_OK:
            doubts.append('the manifests do not show the normal start writing ' + ', '.join(missing))
    if doubts:
        return _result(INCONCLUSIVE, doubts + refuted, facts)
    return _result(REFUTED if refuted else CONFIRMED, refuted, facts)


def release_table(rows):
    """Markdown lines: one row per acknowledgement scenario that starts (A1)."""
    out = ['| scenario | verdict | start | receipt after / kept as | acknowledgement line | pre-seeded files | '
           'normal-start writes seen |', '|---|---|---|---|---|---|---|']
    for row in rows:
        f = row.get('facts') or {}
        if not f:
            out.append(f'| {row["id"]} {row["title"]} | {row["verdict"]} | | | | | |')
            continue
        rel = f.get('release') or {}
        start = (f'healthy after {f["time_to_healthy_s"]} s, done logged' if f.get('started') else 'did NOT start normally')
        receipt = (f'{"PRESENT" if rel.get("receipt_after") else "absent"} / '
                   f'{rel.get("kept_path") if rel.get("kept") else "NOT kept"}') if rel else 'not compared'
        acks = 'logged once' if rel.get('ack_lines') == [ACK_INFO.format(id=f.get('receipt_id'))] else (
            f'{len(rel.get("ack_lines") or [])} lines' if rel else 'not compared')
        seed = 'kept' if not f.get('seed_problems') else f'{len(f["seed_problems"])} deleted or changed'
        out.append(f'| {row["id"]} {row["title"]} | {row["verdict"]} | {start} | {receipt} | {acks} | {seed} | '
                   f'{", ".join(f.get("normal_start_writes") or []) or "none"} |')
    out.append('')
    out.append('A1 starts on a fresh data root with the pre-seeded data and a receipt in 0.1.21\'s format; the manifests '
               'cover the whole data root and /share, before docker run and after docker stop.')
    return out


# --- the upgrade scenarios ---------------------------------------------------
def options_saves(requests):
    """The statuses the mock answered to the add-on's POST /addons/self/options, in order (requests: its log lines)."""
    return [int(m[1]) for line in requests or [] if (m := OPTIONS_SAVE.match(line.strip()))]


def seed_kept(before, after, dirs, files):
    """(problems, dir_changes) of the pre-seeded paths between two manifests' entries.

    problems     a pre-seeded file missing, or not the same file in every key (content, inode, mode, owner, size,
                 mtime, link count, ctime); a pre-seeded directory missing, or not the same directory (type, inode).
    dir_changes  {directory: keys} of a kept directory: a normal start may change its mode, owner, times, size and
                 link count (pi-seed's `cp -a` of its skeleton gives an existing directory the skeleton's attributes,
                 init-woow runs `chmod 700`). Reported, not judged.
    """
    problems, dir_changes = [], {}
    for path in sorted(files):
        b, a = before.get(path) or {}, after.get(path)
        keys = [k for k in MANIFEST_KEYS if a is not None and b.get(k) != a.get(k)]
        if a is None:
            problems.append(f'{path} deleted')
        elif keys:
            problems.append(f'{path} changed ({", ".join(keys)})')
    for path in sorted(dirs):
        b, a = before.get(path) or {}, after.get(path)
        if a is None:
            problems.append(f'{path} deleted')
        elif a.get('type') != 'dir' or a.get('ino') != b.get('ino'):
            problems.append(f'{path} replaced (now {a.get("type")}, inode {b.get("ino")} -> {a.get("ino")})')
        elif keys := [k for k in MANIFEST_KEYS if b.get(k) != a.get(k)]:
            dir_changes[path] = keys
    return problems, dir_changes


def normal_start_writes(before, after):
    """Which of NORMAL_START_WRITES a start wrote between two manifests' entries: absent before and present after, or
    present both times with another inode, mtime or ctime."""
    return [p for p in NORMAL_START_WRITES if after.get(p) is not None and (
        before.get(p) is None or any(before[p].get(k) != after[p].get(k) for k in ('ino', 'mtime_ns', CTIME)))]


def receipt_text(read):
    """The receipt's content as the mock read it (READ_SCRIPT output), or None."""
    try:
        return base64.b64decode((read or {}).get('content_b64') or '', validate=True).decode('utf-8')
    except (ValueError, UnicodeDecodeError):
        return None


def upgrade_verdict(spec, obs, control, seed_dirs, seed_files):
    """The verdict of an upgrade scenario, with the reasons and the facts: the released 0.1.21, then this run's
    0.1.22, on the same data root (spec['upgrade']: 'prevent' for U1, 'stuck' for U2 and U2b, 'acknowledge' for U3).
    Three manifests of the
    whole data root and /share (UPGRADE_ROOTS): before_old (the last step before 0.1.21's docker run), after_old
    (0.1.21 stopped; the last step before 0.1.22's docker run) and after_new (0.1.22 exited or stopped).
    `seed_dirs`, `seed_files`: the pre-seeded paths.

    INVALID       the setup was not as the scenario says, or there is no complete, timed manifest from before 0.1.21.
    INCONCLUSIVE  comes before any product verdict, because the scenario did not test what it claims: a later
                  manifest is missing or incomplete, or its own times do not bracket the runs; 0.1.21 did not start
                  under the mock, or did not log exactly the reset line its released code logs on this path, or not
                  'init-woow: done', or it had not exited after docker stop (before 0.1.22 started); U1: the
                  manifests do not show each of a normal start's own writes (NORMAL_START_WRITES) across each start;
                  U2, U2b: 0.1.21 did not reach its options save or the mock did not reject it, 0.1.21 left no
                  receipt in its own format, or it did not delete the pre-seeded files (the positive control: the
                  released reset deletes them).
    U1            CONFIRMED when 0.1.21 removed the receipt, every pre-seeded file is the same file in every key after
                  both starts and every pre-seeded directory the same directory, there is no receipt after 0.1.22,
                  and 0.1.22 started as S0 does (control_verdict); REFUTED otherwise.
    U2, U2b       0.1.22's run judged as a pre-seeded stop scenario (scenario_verdict) on the data 0.1.21 left: the
                  whole data root and /share compared key by key, the receipt included. 0.1.21 already made the
                  workspace, so step 4 writes nothing here: that 0.1.22 stopped at the first check, not the second,
                  is shown by its log (no step-4 line), which scenario_verdict requires. U2b's expected message names
                  the receipt id 0.1.21 wrote (RECEIPT_ID_MESSAGE), read from the receipt.
    U3            0.1.21 as in U2 and U2b; then 0.1.22 with the option off and acknowledge_reset_receipt set to the id
                  0.1.21 wrote (INCONCLUSIVE when the driver gave another value): CONFIRMED when it started as S0 does
                  and the acknowledgement went as release_problems() requires on the receipt 0.1.21 left; REFUTED
                  otherwise. Files 0.1.21 left in /data/pi-agent and /data/claude that the start deleted or replaced
                  are listed in the facts, not judged (A1 judges pre-seeded files).
    """
    if obs.get('error'):
        return _result(ERROR, [f'driver error: {obs["error"]}'], {})
    if obs.get('precondition_errors'):
        return _result(INVALID, list(obs['precondition_errors']), {})
    manifests = obs.get('manifests') or {}
    m0, m1, m2 = (manifests.get(k) for k in ('before_old', 'after_old', 'after_new'))
    if not manifest_complete(m0) or manifest_times(m0) is None:
        return _result(INVALID, ['no complete, timed manifest of the data from before 0.1.21 started'], {})
    stuck = spec.get('upgrade') == 'stuck'
    acknowledge = spec.get('upgrade') == 'acknowledge'
    old_stuck = stuck or acknowledge  # 0.1.21's run: its reset, the receipt it leaves and its rejected save
    old, new = obs.get('old') or {}, obs.get('new') or {}
    e0 = m0['entries']
    e1 = m1['entries'] if manifest_complete(m1) else None
    e2 = m2['entries'] if manifest_complete(m2) else None
    doubts, refuted = [], []
    if e1 is None:
        doubts.append('the manifest after 0.1.21 stopped is missing or incomplete')
    else:
        doubts += [f'0.1.21: {p}' for p in taken_around(m0, m1, old.get('container'))]
    if e2 is None:
        doubts.append('the manifest after 0.1.22 is missing or incomplete')
    elif e1 is not None and not stuck:  # U2 and U2b: scenario_verdict checks these times
        doubts += [f'0.1.22: {p}' for p in taken_around(m1, m2, new.get('container'))]

    # 0.1.21's run
    old_log = analyze_log(old.get('log', ''))
    reset_lines = [message(line) for line in old_log['lines'] if message(line).startswith(OLD_RESET_PREFIX)]
    expected = OLD_REVERT_FAILED_LINE if old_stuck else OLD_CLEARED_LINE
    saves = options_saves(old.get('requests'))
    receipt = (e1 or {}).get(RECEIPT_PATH)
    old_facts = {'started': bool(old.get('started')), 'time_to_healthy_s': old.get('time_to_healthy_s'),
                 'done_line': old_log['done_line'], 'reset_lines': reset_lines, 'reset_line_expected': reset_lines == [expected],
                 'options_saves': saves, 'receipt': receipt, 'receipt_content': None, 'seed_problems': [],
                 'seed_dir_changes': {}, 'seed_survivors': [], 'normal_start_writes': []}
    if not old.get('started'):
        doubts.append(f'0.1.21 did not start under the mock ({old.get("detail") or "not run"})')
    if not (old.get('container') or {}).get('exited'):
        # The times alone allow it (a container that still runs is bracketed by its StartedAt only).
        doubts.append('0.1.21 had not exited after docker stop, before 0.1.22 started: both may have run on the data')
    if not old_log['done_line']:
        doubts.append(f'0.1.21 did not log {DONE_LINE!r}')
    if reset_lines != [expected]:
        doubts.append(f'0.1.21 logged the reset lines {reset_lines!r}, not exactly {expected!r}')
    if e1 is not None:
        old_facts['normal_start_writes'] = normal_start_writes(e0, e1)
        missing = [p for p in NORMAL_START_WRITES if p not in old_facts['normal_start_writes']]
        if missing:
            doubts.append('the manifests do not show 0.1.21\'s normal start writing ' + ', '.join(missing))
    if old_stuck:
        if not saves or 200 in saves:
            doubts.append(f'0.1.21\'s options save was not rejected by the mock (answers {saves or "none"}): the receipt '
                          'did not come from the "could NOT turn the option off" path')
        content = receipt_text(old.get('receipt_read'))
        old_facts['receipt_content'] = content
        if e1 is not None and (receipt is None or receipt.get('type') != 'file'):
            doubts.append('0.1.21 left no receipt file, so the stuck state was not produced')
        elif e1 is not None and ((old.get('receipt_read') or {}).get('sha256') != receipt.get('sha256') or content is None
                                 or not RECEIPT_021_FORMAT.fullmatch(content)):
            doubts.append(f'the receipt 0.1.21 left is not in its own format (date -u +%Y-%m-%dT%H:%M:%SZ and a newline) '
                          f'or not the file the manifest lists: {content!r}')
        if e1 is not None:
            old_facts['seed_survivors'] = [p for p in sorted(seed_files) if e1.get(p) is not None and all(
                e1[p].get(k) == e0.get(p, {}).get(k) for k in ('type', 'ino', 'sha256'))]
            if old_facts['seed_survivors']:
                doubts.append('the released 0.1.21 did not delete the pre-seeded files (the positive control failed): '
                              + ', '.join(old_facts['seed_survivors']))
    else:
        if saves:
            doubts.append(f'0.1.21 saved the options although the option was off (answers {saves})')
        if e1 is not None:
            if receipt is not None:
                refuted.append('0.1.21 did not remove the receipt with the option off')
            old_facts['seed_problems'], old_facts['seed_dir_changes'] = seed_kept(e0, e1, seed_dirs, seed_files)
            refuted += [f'0.1.21: pre-seeded {p}' for p in old_facts['seed_problems']]

    receipt_id = old_facts['receipt_content'].strip() if old_stuck and isinstance(old_facts['receipt_content'], str) and \
        RECEIPT_021_FORMAT.fullmatch(old_facts['receipt_content']) else None

    # 0.1.22's run
    if stuck:
        result = None
        # U2b: the message names the receipt id 0.1.21 wrote (without one, doubts above already say why).
        trigger = spec.get('trigger') or RECEIPT_ID_MESSAGE.format(receipt=DEFAULT_RECEIPT, id=receipt_id or '(none)')
        if e1 is not None and e2 is not None:
            stop = {'log': new.get('log', ''), 'watchdog': new.get('watchdog') or {}, 'container': new.get('container') or {},
                    'services_polled_up': new.get('services_polled_up') or [], 'footprints': {},
                    'receipt': {'before': e1.get(RECEIPT_PATH), 'after': e2.get(RECEIPT_PATH)},
                    'receipt_names': receipt_names(e2),
                    'preseed': {'roots': list(UPGRADE_ROOTS), 'before': m1, 'after': m2,
                                'after_while_running': bool(new.get('after_while_running'))}}
            result = scenario_verdict({'id': spec['id'], 'trigger': trigger, 'preseed': True,
                                       'data_name': 'data 0.1.21 left', 'dirs_name': 'directories 0.1.21 left'}, stop, control)
        facts = {'old': old_facts, 'new': (result or {}).get('facts') or {}}
        if doubts:
            return _result(INCONCLUSIVE, doubts + ((result or {}).get('reasons') or []), facts)
        return _result(result['verdict'], result['reasons'], facts)
    started = control_verdict({'log': new.get('log', ''), 'started': new.get('started'), 'detail': new.get('detail'),
                               'time_to_healthy_s': new.get('time_to_healthy_s'), 'footprints': new.get('footprints'),
                               'container': new.get('container')})
    new_facts = {'started': started['verdict'] == CONTROL_OK, 'time_to_healthy_s': new.get('time_to_healthy_s'),
                 'done_line': started['done_line'], 'dependents_started': started['dependents_started'],
                 'receipt': (e2 or {}).get(RECEIPT_PATH), 'seed_problems': [], 'seed_dir_changes': {}, 'normal_start_writes': []}
    if started['verdict'] != CONTROL_OK:
        refuted.append('0.1.22 did not start normally on the data 0.1.21 left: ' + '; '.join(started['reasons']))
    if acknowledge:
        given = obs.get('acknowledgement')
        new_facts.update(acknowledgement=given, release={}, files_021_deleted=[], files_021_replaced=[])
        if receipt_id is not None and given != receipt_id:
            doubts.append(f'the driver set acknowledge_reset_receipt to {given!r}, not the id 0.1.21 wrote ({receipt_id})')
        if e1 is not None and e2 is not None and receipt_id is not None:
            problems, new_facts['release'] = release_problems(e1, e2, analyze_log(new.get('log', '')), receipt_id)
            refuted += [f'0.1.22: {x}' for x in problems]
            files = [p for p in sorted(e1) if under(p, PRESEED_ROOTS) and e1[p].get('type') == 'file']
            new_facts['files_021_deleted'] = [p for p in files if p not in e2]
            new_facts['files_021_replaced'] = [p for p in files if p in e2 and any(
                e1[p].get(k) != e2[p].get(k) for k in ('type', 'ino', 'sha256'))]
            new_facts['normal_start_writes'] = normal_start_writes(e1, e2)
            missing = [p for p in NORMAL_START_WRITES if p not in new_facts['normal_start_writes']]
            if missing and started['verdict'] == CONTROL_OK:
                doubts.append('the manifests do not show 0.1.22\'s normal start writing ' + ', '.join(missing))
        facts = {'old': old_facts, 'new': new_facts}
        if doubts:
            return _result(INCONCLUSIVE, doubts + refuted, facts)
        return _result(REFUTED if refuted else CONFIRMED, refuted, facts)
    if e1 is not None and e2 is not None:
        if new_facts['receipt'] is not None:
            refuted.append('a receipt exists after 0.1.22')
        new_facts['seed_problems'], new_facts['seed_dir_changes'] = seed_kept(e1, e2, seed_dirs, seed_files)
        refuted += [f'0.1.22: pre-seeded {p}' for p in new_facts['seed_problems']]
        new_facts['normal_start_writes'] = normal_start_writes(e1, e2)
        missing = [p for p in NORMAL_START_WRITES if p not in new_facts['normal_start_writes']]
        if missing and started['verdict'] == CONTROL_OK:
            doubts.append('the manifests do not show 0.1.22\'s normal start writing ' + ', '.join(missing))
    facts = {'old': old_facts, 'new': new_facts}
    if doubts:
        return _result(INCONCLUSIVE, doubts + refuted, facts)
    return _result(REFUTED if refuted else CONFIRMED, refuted, facts)


def overall(control, results):
    """(exit code, label) of the whole check: 3 the control failed (environment broken, never a product verdict),
    1 a scenario was REFUTED or CONTRADICTED, 2 a scenario has a harness verdict, 0 otherwise (PARTIAL is reported
    as a warning, not failed)."""
    if control.get('verdict') != CONTROL_OK:
        return 3, 'environment broken: the control scenario S0 did not pass, so the other scenarios say nothing about the product'
    verdicts = [r['verdict'] for r in results]
    if REFUTED in verdicts:
        return 1, 'REFUTED: the stop path does not hold on this image'
    if CONTRADICTED in verdicts:
        return 1, ('CONTRADICTED: code-server stayed down, but the stop did not hold as documented (a dependent of '
                   'init-woow started, a path written after the stop point exists, or something was written inside the '
                   'compared data; see the reasons)')
    if any(v in HARNESS for v in verdicts):
        return 2, 'harness problem: a scenario did not test what it claims (see its reasons); not a product verdict'
    if PARTIAL in verdicts:
        return 0, ('PARTIAL: code-server stayed down and nothing was written after the stop point, but the container '
                   'kept running or a stop line is missing (see the reasons); not a confirmation')
    return 0, 'CONFIRMED: every scenario stopped as documented'


def preseed_cell(seeded):
    """The summary table's pre-seeded data cell of one scenario."""
    if not seeded:
        return 'none seeded'
    if not seeded.get('compared'):
        return ('NOT compared (a manifest was not taken around the run)' if seeded.get('not_compared') == 'times' else
                'NOT compared (a manifest is incomplete)')
    counts = [f'{n} {what}' for n, what in ((len(seeded['removed']), 'deleted'), (len(seeded['changed']), 'changed'),
                                            (len(seeded['added']), 'added'),
                                            (len(seeded.get('touched') or []), 'metadata written')) if n]
    if not counts and seeded.get('dirs_written'):
        counts = [f'{len(seeded["dirs_written"])} directories written']
    text = ', '.join(counts) if counts else f'unchanged ({seeded["entries_before"]} entries)'
    return text + (' (compared while running)' if seeded.get('after_while_running') else '')


def summary_table(control, rows, window):
    """Markdown lines: the control, then one row per scenario."""
    yn = lambda b: 'yes' if b else 'no'
    out = ['| scenario | verdict | reset message / stop line / no done / no step-4 line | watchdog or code-server | container | '
           'dependents started | other services started | later paths / receipt | pre-seeded data |',
           '|---|---|---|---|---|---|---|---|---|']
    c = control
    if 'time_to_healthy_s' not in c:  # S0 did not run
        out.append(f'| S0 control | {c.get("verdict")} | | | | | | | |')
    else:
        healthy = f'healthy after {c["time_to_healthy_s"]} s' if c.get('time_to_healthy_s') is not None else 'did not answer'
        out.append(f'| S0 control | {c.get("verdict")} | done {"logged" if c.get("done_line") else "missing"} | '
                   f'{healthy} | {"exited " + str(c.get("exit_code")) if c.get("exited") else "running until the check stopped it"} | {", ".join(c.get("dependents_started") or []) or "none"} | '
                   f'{", ".join(c.get("independents_started") or []) or "none"} | '
                   f'{len(c.get("footprints_present") or [])} of {len(FOOTPRINTS)} present (baseline) | none seeded |')
    for row in rows:
        f = row.get('facts') or {}
        if not f:
            out.append(f'| {row["id"]} {row["title"]} | {row["verdict"]} | | | | | | | |')
            continue
        container = (f'exited {f["exit_code"]} after {f.get("runtime_s") or f["exited_after_s"]} s' if f['exited']
                     else f'still running after {f.get("observed_s") or f["window_s"]} s')
        up = 'no' if not (f['watchdog_answered'] or f['code_server_markers']) else 'YES'
        out.append(f'| {row["id"]} {row["title"]} | {row["verdict"]} | {yn(f["trigger_line"])} / {yn(f["stop_line"])} / '
                   f'{yn(not f["done_line"])} / {yn(not f.get("workspace_line"))} | {up} | {container} | '
                   f'{", ".join(f["dependents_started"]) or "none"} | '
                   f'{", ".join(f["independents_started"]) or "none"} | '
                   f'{", ".join(f["footprints_present"]) or "none"} / {f["receipt_change"] or "unchanged"} | '
                   f'{preseed_cell(f.get("preseed"))} |')
    out.append('')
    out.append(f'The stop scenarios were each watched for up to {window} s from docker run (derived from S0) or until '
               'the container exited.' if window else 'The stop scenarios were not run.')
    return out


def upgrade_table(rows):
    """Markdown lines: one row per upgrade scenario (U1, U2, U2b, U3)."""
    out = ['| scenario | verdict | 0.1.21: start / reset line / options save | after 0.1.21: receipt / pre-seeded files | '
           '0.1.22 | across 0.1.22 |', '|---|---|---|---|---|---|']
    for row in rows:
        f = row.get('facts') or {}
        o, n = f.get('old') or {}, f.get('new') or {}
        if not o:
            out.append(f'| {row["id"]} {row["title"]} | {row["verdict"]} | | | | |')
            continue
        start = (f'healthy after {o["time_to_healthy_s"]} s' if o.get('time_to_healthy_s') is not None else 'started') \
            if o.get('started') else 'NOT started'
        saves = ', '.join(str(s) for s in o.get('options_saves') or []) or 'none'
        receipt = o.get('receipt')
        receipt_cell = 'absent' if receipt is None else (
            f'{receipt.get("type")} of {receipt.get("size")} bytes' + (f' {o["receipt_content"].strip()!r}'
                                                                       if o.get('receipt_content') else ''))
        if 'seed_survivors' in o and row.get('upgrade') in ('stuck', 'acknowledge'):
            seed = f'{len(o["seed_survivors"])} survived' if o['seed_survivors'] else 'all deleted or replaced'
        else:
            seed = f'{len(o.get("seed_problems") or [])} deleted or changed' if o.get('seed_problems') else 'kept'
        if row.get('upgrade') == 'stuck':
            if 'trigger_line' in n:
                yn = lambda b: 'yes' if b else 'no'
                container = (f'exited {n["exit_code"]} after {n.get("runtime_s") or n.get("exited_after_s")} s' if n.get('exited')
                             else f'still running after {n.get("observed_s") or n.get("window_s")} s')
                new_cell = (f'reset message / stop line / no done / no step-4 line (stopped at the first check): '
                            f'{yn(n["trigger_line"])} / {yn(n["stop_line"])} / {yn(not n["done_line"])} / '
                            f'{yn(not n.get("workspace_line"))}; {container}')
                across = f'{preseed_cell(n.get("preseed"))}; receipt {n.get("receipt_change") or "unchanged"}'
            else:
                new_cell, across = 'not judged', 'not compared'
        elif row.get('upgrade') == 'acknowledge':
            rel = n.get('release') or {}
            new_cell = ((f'healthy after {n["time_to_healthy_s"]} s, done logged' if n.get('started') else 'did NOT start normally')
                        + f'; acknowledged with {n.get("acknowledgement")!r}') if n else 'not judged'
            across = (f'receipt {"PRESENT" if rel.get("receipt_after") else "absent"}, '
                      f'{"kept as " + rel["kept_path"] if rel.get("kept") else "NOT kept under its new name"}; '
                      f'acknowledgement lines {len(rel.get("ack_lines") or [])}; files 0.1.21 left deleted '
                      f'{len(n.get("files_021_deleted") or [])}, replaced {len(n.get("files_021_replaced") or [])} (not judged); '
                      f'normal-start writes seen: {", ".join(n.get("normal_start_writes") or []) or "none"}') if rel else 'not compared'
        else:
            new_cell = ((f'healthy after {n["time_to_healthy_s"]} s, done logged' if n.get('started') else 'did NOT start normally')
                        if n else 'not judged')
            across = (f'receipt {"PRESENT" if n.get("receipt") else "absent"}; pre-seeded files '
                      f'{"kept" if not n.get("seed_problems") else str(len(n["seed_problems"])) + " deleted or changed"}; '
                      f'normal-start writes seen: {", ".join(n.get("normal_start_writes") or []) or "none"}') if n else 'not compared'
        out.append(f'| {row["id"]} {row["title"]} | {row["verdict"]} | {start} / '
                   f'{"expected" if o.get("reset_line_expected") else "NOT as released"} / {saves} | {receipt_cell} / {seed} | '
                   f'{new_cell} | {across} |')
    out.append('')
    out.append('Each upgrade scenario runs the released 0.1.21 image (pinned by digest) and then this run\'s image on the '
               'same data directories; the manifests cover the whole data root and /share. In U2 and U2b 0.1.21 already '
               'made the workspace, so step 4 would write nothing: the stop at the first check is shown by the log '
               '(no step-4 line). In U3 this run\'s image is given the receipt id 0.1.21 wrote as acknowledge_reset_receipt.')
    return out
