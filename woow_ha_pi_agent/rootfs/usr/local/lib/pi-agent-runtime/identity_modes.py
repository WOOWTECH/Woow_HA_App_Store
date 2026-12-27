"""Give the add-on's identity and secret files back their private modes.

A Home Assistant restore writes the add-on's files back as 0644 and its
directories as 0755, although the backup holds 0600 and 0700. Agent Connect
then refuses to start the daemon (DAEMON_IDENTITY_UNSAFE): it accepts its state
and daemon directories only at 0700 and its proof files only without group or
other bits (plugin src/daemon-identity.mjs privateDir/safeJson,
src/pid-transition.mjs). It never repairs a file that "other" can read.

The same restore leaves Pi's own secret-bearing files world-readable: provider
API keys in models.json and auth.json, package and provider settings in
settings.json, MCP server credentials in mcp.json, the Claude Code and Codex
logins in the add-on HOME, the saved AI accounts and the rclone remotes. Pi Web
rewrites settings.json and models.json in place, which keeps whatever mode the
file has, so without this they would stay 0644 for good. They get the same
treatment as the identity files (the fixed SECRET_FILES / SECRET_DIRECTORIES).

Run as root by pi-agent-init right after ownership.py (which already moved the
whole private tree to UID 1000), before any service starts. For each entry of
the fixed list below that exists: a directory gets 0700, a regular file loses
its group and other bits (0644 -> 0600). Nothing is created, renamed, read or
written; an entry that is missing, a symlink, not owned by the service user,
hard-linked or of another type is left alone. Every path component is opened
with O_NOFOLLOW and the change is made on the opened descriptor. Running it
again changes nothing. A failure is logged and never stops the add-on: Agent
Connect still checks every file itself and fails closed.
"""
import os
from pathlib import Path
import stat
import sys

UID = 1000
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, 'O_NOCTTY', 0)

# Agent Connect state directory (PI_PASEO_STATE_DIR = <PI_CODING_AGENT_DIR>/pi-paseo) and the
# Paseo home inside it (PASEO_HOME = pi-paseo/daemon): plugin src/state.mjs locations().
DIRECTORIES = ('pi-paseo', 'pi-paseo/daemon')

# Files in those two directories. The plugin writes all of them 0600 (atomicJson, fchmod) and checks
# the proof files with "no group or other bit"; Paseo's own identity (keypair, server and client ids,
# config) is secret material. Names from the plugin source: daemon-identity.mjs, pid-transition.mjs,
# host-api.mjs, supervisor.mjs, runtime.mjs, connection-targets.mjs, state.mjs; image-seed.json from
# rootfs/usr/local/lib/pi-paseo-ha/lifecycle.mjs.
FILES = (
    # proof files: refused with any group/other bit
    'pi-paseo/runtime.lock',
    'pi-paseo/daemon-instance.private.json',
    'pi-paseo/daemon/.pi-paseo-owner.json',
    'pi-paseo/daemon/.pi-paseo-pid-transition.guard',
    # Paseo daemon identity and configuration
    'pi-paseo/daemon/daemon-keypair.json',
    'pi-paseo/daemon/server-id',
    'pi-paseo/daemon/cli-client-id',
    'pi-paseo/daemon/config.json',
    'pi-paseo/daemon/paseo.pid',
    # Agent Connect host identity, pairing and lifecycle records
    'pi-paseo/host-registration.json',
    'pi-paseo/pairing.private.json',
    'pi-paseo/state.json',
    'pi-paseo/preferences.json',
    'pi-paseo/image-seed.json',
    'pi-paseo/host-lifecycle.lock',
    'pi-paseo/supervisor.json',
    'pi-paseo/supervisor-start.lock',
    'pi-paseo/supervisor-stop.json',
    'pi-paseo/supervisor-error.json',
    'pi-paseo/supervisor.log',
)

# Pi's own secret-bearing state in the data root (PI_CODING_AGENT_DIR=/data/pi-agent) and the add-on HOME
# (/data/pi-agent/home), as rootfs/etc/s6-overlay/s6-rc.d/pi-web/run sets them. Pi and its CLIs create these
# 0600 (umask 077); a restore turns them 0644 and Pi Web's in-place rewrites keep that mode.
SECRET_DIRECTORIES = (
    'ai-accounts',   # saved Claude Code / Codex logins (pi-ai-accounts-ha/store.mjs: <data>/ai-accounts/...)
    'home/.claude',  # Claude Code config dir (.credentials.json)
    'home/.codex',   # Codex home (auth.json)
    'rclone',        # RCLONE_CONFIG=/data/pi-agent/rclone/rclone.conf
)
SECRET_FILES = (
    'settings.json',                   # Pi settings: packages, default provider/model
    'models.json',                     # custom providers: apiKey and headers
    'auth.json',                       # provider logins and API keys
    'mcp.json',                        # MCP servers: env / headers tokens
    'home/.claude/.credentials.json',  # Claude Code OAuth tokens
    'home/.claude.json',               # Claude Code account and MCP configuration
    'home/.codex/auth.json',           # Codex login / OPENAI_API_KEY
    'home/.codex/config.toml',         # Codex MCP servers: headers / env tokens
    'rclone/rclone.conf',              # rclone remotes with their credentials
)


def _open_parent(root_fd, relative):
    """Descriptor of the directory holding `relative`, every component opened without following links."""
    fd = os.dup(root_fd)
    try:
        for part in Path(relative).parts[:-1]:
            child = os.open(part, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _narrow(root_fd, relative, directory, uid):
    """'changed', 'kept' or a reason it was left alone. Never raises for a missing or unusual entry."""
    try:
        parent = _open_parent(root_fd, relative)
    except FileNotFoundError:
        return 'missing'
    except OSError:
        return 'unsafe_parent'  # a symlinked or non-directory component (ENOTDIR/ELOOP), or unreadable
    name = Path(relative).name
    try:
        try:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return 'missing'
        if stat.S_ISLNK(info.st_mode):
            return 'symlink'
        if directory != stat.S_ISDIR(info.st_mode) or not (directory or stat.S_ISREG(info.st_mode)):
            return 'other_type'
        fd = os.open(name, DIR_FLAGS if directory else FILE_FLAGS, dir_fd=parent)
        try:
            opened = os.fstat(fd)
            if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                return 'changed_underneath'
            if opened.st_uid != uid:
                return 'other_owner'
            if not directory and opened.st_nlink != 1:
                return 'hardlinked'
            mode = stat.S_IMODE(opened.st_mode)
            wanted = 0o700 if directory else mode & 0o700
            if mode == wanted:
                return 'kept'
            os.fchmod(fd, wanted)
            return 'changed'
        finally:
            os.close(fd)
    finally:
        os.close(parent)


def repair(data=Path('/data/pi-agent'), *, uid=UID):
    """Narrow the modes of the identity and secret entries under `data`. Returns {relative path: outcome}."""
    try:
        root = os.open(str(data), DIR_FLAGS)
    except FileNotFoundError:
        return {}
    try:
        results = {}
        for relative in DIRECTORIES + SECRET_DIRECTORIES:
            results[relative] = _narrow(root, relative, True, uid)
        for relative in FILES + SECRET_FILES:
            results[relative] = _narrow(root, relative, False, uid)
        return results
    finally:
        os.close(root)


if __name__ == '__main__':
    try:
        if os.getuid() != 0:
            raise PermissionError('requires root')
        outcome = repair()
        changed = sorted(name for name, result in outcome.items() if result == 'changed')
        skipped = sorted(name for name, result in outcome.items() if result not in ('changed', 'kept', 'missing'))
        line = f'pi-agent identity modes: {len(changed)} narrowed'
        if changed:
            line += ' (' + ', '.join(changed) + ')'
        if skipped:
            line += '; left alone: ' + ', '.join(f'{name}={outcome[name]}' for name in skipped)
        print(line)
    except OSError as error:
        # Never block the start: Agent Connect checks these files itself and fails closed.
        print(f'pi-agent identity modes: not checked ({type(error).__name__}); Agent Connect may report DAEMON_IDENTITY_UNSAFE',
              file=sys.stderr)
