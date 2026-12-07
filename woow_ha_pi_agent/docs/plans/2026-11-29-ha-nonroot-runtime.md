# HA Nonroot Runtime Implementation Plan

> **For Claude:** Execute this plan in the assigned isolated checkout; implementation and CI are already authorized.

**Goal:** Run the HA Pi Web/Paseo/provider tree as a real stable nonroot user without changing the paired packages or official server.

**Architecture:** A root s6 oneshot performs Supervisor/timezone/video-reset administration and a bounded ownership migration of the add-on's private `/data/pi-agent` tree. Pi Web, shared-state initialization and video initialization then run as UID/GID 1000 with the same persistent HOME and agent directory. nginx retains its existing ingress boundary.

**Tech Stack:** Debian, s6-overlay v3, bashio, Python 3 isolated mode, Node 22, GitHub Actions.

### Task 1: Runtime boundary and migration

- Add `rootfs/usr/local/lib/pi-agent-runtime/ownership.py`: validate the entire private tree before mutations; reject symlink root, nested mounts, foreign owners, special files, and unaccounted hard links; allow fully inventoried internal inode groups. Change only root-owned objects to UID/GID 1000 through no-follow descriptors; preserve modes and bytes. Leave symlink targets untouched.
- Extract root administration from `rootfs/etc/s6-overlay/s6-rc.d/pi-web/run` into `rootfs/etc/s6-overlay/scripts/pi-agent-init` and wire a oneshot dependency for Pi Web and video.
- Add `rootfs/usr/local/bin/pi-agent-as-user` as the common `setpriv` boundary, with cleared groups, no new privileges, and no capabilities. Place shared-state seed and skills migration after this boundary. Set persistent npm/uv caches under HOME.
- Create the fixed passwd/group account in `Dockerfile`, preserve every source/archive pin, bump only addon version to 0.15.30 and document migration/rollback.

### Task 2: Regression at the execution seam

- Add `tests/ha-nonroot-runtime.test.py`: synthetic private upgrade data (identity, auth, history, MCP, explicit disabled/removed state), ownership/mode/byte preservation, repeated migration, symlink/hardlink/foreign-owner rejection, actual service-user launcher, zero supplementary groups/capabilities, writable HOME/npm/uv and unchanged external mount stand-ins.
- Add final-image runtime acceptance, including actual s6 pi-web startup with fixtures and authenticated-state files that remain synthetic, inherited UID in browser terminal/Omnigent/provider paths, official CLI no-auth status (must remain unauthenticated), and network disabled. Model/provider requests: zero.
- Run tests before implementation for red evidence, after implementation for green, plus existing relevant Node/Python and version/contract checks. Local image builds are prohibited; root/image proofs run in GitHub CI.

### Task 3: Draft and CI

- Commit as the requested Claude identity with coauthor/footer, push a normal branch, open a draft PR only.
- Follow every check on the final head, fix failures with normal commits, retain URLs and evidence under the assigned evidence directory.
- Record migration constraints, rollback, unperformed live acceptance, and explicit owner publication gate in `result.txt`. Do not merge, mark ready, tag, release, publish, log in, or operate hosts.
