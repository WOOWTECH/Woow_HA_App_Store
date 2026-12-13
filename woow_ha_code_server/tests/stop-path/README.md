# Reset stop path on the built image

Checks the reset stop path that 0.1.22 added, on every pull request's built
amd64 image: does a start that the reset check stops really leave code-server
down and the pre-seeded data exactly as it was, and how does an update from
the released 0.1.21 go, with its receipt cleared first (U1) or still there
(U2, U2b)? Since 0.1.23 it also checks `acknowledge_reset_receipt`: a receipt
in 0.1.21's format acknowledged with its id (A1, U3), a wrong id (A2) and a
receipt symlink (A3). The `stop-path` job in `.github/workflows/build.yml` ("Reset stop
path (built amd64 image)"; pull requests only, not a required check, see
[On every pull request](#on-every-pull-request)) runs this run's amd64 image,
the one Build (amd64) saved for the upgrade test, under the Woow_HA_App_Store
mock Supervisor. `stop_path.py` imports the Store's
`.addon-sync/upgrade_runtime.py` at a pinned commit and uses its
`UpgradeTestEnv`, so the network, the mock, the data directories, the options
and the `docker run` arguments are the upgrade test's own. The argv is
captured from `UpgradeTestEnv.start()`, not rewritten; only S3 adds one `-e`.

| scenario | before the start | expected |
|---|---|---|
| S0 control | no receipt, `reset_pi_state: false` | starts as the upgrade test judges it (watchdog `/healthz`, then 60 s up); if not, the environment is broken and no other scenario runs |
| S1 | `/data/.woow-reset-pi-state` present (65 bytes of text, not a receipt id; over the 64-byte limit, so the helper rejects it by its size without reading it) | the helper's message for a receipt whose content is not a receipt id and init-woow's stop line are logged, neither `init-woow: done` nor init-woow's step-4 line is (it stops at the first check); code-server never starts; the container exits |
| S2 | `reset_pi_state: true` in `/data/options.json` and the mock | the same, with the helper's option message |
| S3 | `/data/not-a-dir` is a regular file, `WOOW_RESET_RECEIPT=/data/not-a-dir/receipt` | the same, with the receipt message for that path (the lookup fails with ENOTDIR) |
| S1b | as S1, plus pre-seeded `/data/pi-agent` and `/data/claude` | the same stop as S1, and the pre-seeded data is exactly as it was |
| S2b | as S2, plus the same pre-seeded data | the same stop as S2, and the pre-seeded data is exactly as it was (with the option on and no receipt, 0.1.21 deleted both trees) |
| A2 | a receipt in 0.1.21's format (`2026-12-12T01:02:03Z` and a newline), `acknowledge_reset_receipt: 2026-12-12T01:02:04Z`, the S1b pre-seeded data | the same stop as S1b, with the mismatch message (it names the receipt's id); no other name of the receipt exists afterwards and init-woow logs no acknowledgement |
| A3 | `/data/.woow-reset-pi-state` is a symlink to `reset-receipt-target`, a file holding `2026-12-12T01:02:03Z`; `acknowledge_reset_receipt` set to that id; the S1b pre-seeded data | the same stop, with the "not a regular file" message; the symlink (its target included) and the file it points to are as they were, and no other name of the receipt exists |

S1-S3, S1b, S2b, A2 and A3 are the stop scenarios. A1 is a start that must
go through:

| scenario | before the start | expected |
|---|---|---|
| A1 | the S1b pre-seeded data with a `tuiMode` key in `/data/pi-agent/settings.json` (as in the upgrade scenarios, below), a receipt in 0.1.21's format, `reset_pi_state: false`, `acknowledge_reset_receipt` set to the receipt's id | starts as S0 does (watchdog, then 60 s up) and is stopped with `docker stop`; init-woow logs `init-woow: reset receipt <id> acknowledged ...` exactly once and not the leftover-option warning; afterwards `/data/.woow-reset-pi-state` does not exist and `/data/.woow-reset-pi-state.acknowledged-<id>` is the same file (inode, content, size, mode, owner, mtime, one link), with no other name of the receipt; every pre-seeded file is the same file in every key and every pre-seeded directory the same directory, as in U1; the listings show the normal start's own writes |

The mock lists the whole data root and `/share` for A1 right before
`docker run` and after `docker stop` (`manifests.json`); the two listings'
times must bracket the run.

S3 uses the helper's own override: a symlink at the default receipt path is
simply present (the helper uses `lstat`), and an unsearchable `/data` does not
stop root with `CAP_DAC_OVERRIDE`, so a lookup error needs another path.

S1b and S2b write a few files and directories with known content and modes
under `/data/pi-agent` (`auth.json`, `settings.json`, `sessions/`, `claude/`)
and `/data/claude` (`settings.json`, `projects/`, an empty `todos/`) before the
start; the content is synthetic. Right before `docker run`, and again after
the container stops, the mock's container lists both trees as root (every
entry at any depth: type, inode, mode, owner, size, `mtime_ns`, link count,
`ctime_ns`, the sha256 of each file). The first listing must show exactly the
seed (otherwise INVALID); the two listings must be identical. Both are kept in
the evidence (`preseed-manifests.json`).

Each listing also records `taken_at` and `taken_until`, when it began and
ended, from the same host clock as docker's `StartedAt` and `FinishedAt`. The
listings are compared only when their own times show that the first one ended
before the container started and the second one began after it finished (or
after it started, when it still runs); otherwise the scenario is INCONCLUSIVE.
So a listing reused as the second one, or taken at the wrong moment, cannot
pass. `ctime_ns` changes with any write to an entry (content, mode, owner,
links, times, xattrs) and cannot be set back from user space: a `chmod 700` on
a directory that is already 0700, or a file deleted and written back with the
same content, inode number, mode and mtime, still shows. When only the ctime
changed the entry is counted as written (CONTRADICTED); when a directory's
size, mtime or link count changed, an entry inside it was added or removed.

## Upgrade from the released 0.1.21 (U1, U2, U2b, U3)

These run the released 0.1.21 image, `ghcr.io/woowtech/woow-ha-code-server-amd64`
pinned by digest (it is public), and then this run's image, on the same data
directories of one `UpgradeTestEnv`, as the upgrade test runs them: each
version's own `config.yaml`, options built from both, the container names
`-old` and `-new`, and `docker stop` with the version's timeout between them.
The job checks out the v0.1.21 commit (`1ff96e6`); the driver checks the
image's revision and version labels, the digest it was pulled by, and that its
`init-woow` and `woow-reset-pi-state` are that commit's. The pull step may fail
without stopping the job (`continue-on-error`); its outcome is passed to the
driver (`--old-pull`), and a pull that did not succeed is a problem before
anything is inspected, so an image docker happens to have is never used. If
any of this fails, the upgrade scenarios do not run (NOT_RUN, a harness
problem, so the job fails); the other scenarios still run.

Each starts on a fresh data root with the same pre-seeded trees as S1b and
S2b, except that `/data/pi-agent/settings.json` has a `tuiMode` key: pi-seed
rewrites a settings file without one at every start, and these scenarios run
normal starts. The mock lists the whole data root and `/share` three times:
right before 0.1.21's `docker run`, after 0.1.21 stopped (right before this
run's `docker run`), and after this run's version exited or was stopped
(`manifests.json`).

| scenario | before 0.1.21 starts | 0.1.21 | then this run's image |
|---|---|---|---|
| U1 the update procedure | a 0.1.21 receipt (`2026-12-12T01:02:03Z` and a newline), option off | starts once (watchdog, then 60 s up), must log `reset_pi_state is off; removed the receipt of the last reset`, remove the receipt and keep every pre-seeded file; then stopped | option off: must start normally (as S0 is judged) and keep every pre-seeded file; no receipt afterwards |
| U2 stuck, option on | option on, no receipt | the real reset: must delete both trees, write its own receipt, fail to save the options and log `... could NOT turn the option off ...`, then start; then stopped | option still on: must stop at the first check with the option message (its log has no step-4 line); the whole data root and `/share` exactly as 0.1.21 left them, the receipt included |
| U2b stuck, option off | as U2 | as U2 | option turned off: must stop at the first check the same way, with the message that names the receipt id 0.1.21 wrote |
| U3 stuck, then acknowledged | as U2 | as U2 | option off and `acknowledge_reset_receipt` set to the id read (through the mock) from the receipt 0.1.21 left: must start as S0 does and keep that receipt as A1 requires; files 0.1.21 left in `/data/pi-agent` and `/data/claude` that the start deleted or replaced are listed, not judged (0.1.21's reset already deleted the pre-seeded files; A1 judges pre-seeded files) |

The options of both versions come from one `build_test_options` call, as the
upgrade test builds them (so a generated password would be the same in both);
this run's `reset_pi_state` is then set as the user leaves it (U2) or turns it
off (U2b, U3) before the update. In U3 the driver then sets this run's
`acknowledge_reset_receipt` to the receipt id, as a user copies it from the
stop line.

How the receipt is produced: the Store's mock does not mock
`POST /addons/self/options`, so it answers 404. The 0.1.21 helper treats every
status but 200 alike (`if [ "$code" = 200 ]`, v0.1.21
`woow-reset-pi-state` line 69), so this is the same path as a 400 from a real
Supervisor, and the Store needs no change and no local override. The driver
checks the mock's request log for that save and its status.

What counts in U1. A normal start adds entries inside both trees (pi-seed's
skeleton, the agents' configuration), runs `chmod 700` on `/data/pi-agent`,
and pi-seed's `cp -a` gives an existing directory the skeleton's mode, owner
and times. So U1 requires every pre-seeded file to be the same file in every
key (content, inode, mode, owner, size, mtime, link count, ctime) and every
pre-seeded directory to be the same directory (type and inode); changes to a
kept directory's mode, owner, times, size or link count are listed, not
judged. U1 also requires each normal start's own writes to show in the
listings (`init-woow` step 7 replaces `/data/vscode/User/settings.json`, and
`init-user` touches `/data/.zsh_history`); otherwise the listings prove
nothing and U1 is INCONCLUSIVE.

What counts in U2 and U2b. This run's start is judged as a pre-seeded stop
scenario, on the whole data root and `/share` as 0.1.21 left them: any entry
deleted or changed is REFUTED, any entry added, or written with only its ctime
changed, is CONTRADICTED. 0.1.21 already made the workspace
(`/share/projects` and its `tasks.json`), so init-woow step 4 would write
nothing here and the listings alone cannot tell a stop at the first check from
one at the second (after step 4, before pi-seed). The log does: step 4 logs
`init-woow: workspace directory <path> ready` (info) after the first check
passed, so a stop scenario whose log has that line is CONTRADICTED. The check
is reliable because the run fails unless the source logs that line once,
between the first and the second `check_reset_guard` call; S0 must log it (so
info lines reach the log); and every scenario's options must have a
`log_level` that logs info lines (otherwise the scenario is INVALID, or S0
fails). In S1-S3, S1b and S2b on fresh data a stop after step 4 also shows as
the later path `share/projects`.
The 0.1.21 part is the positive control: if 0.1.21 did not delete the
pre-seeded files, did not leave a receipt in its own format
(`date -u +%Y-%m-%dT%H:%M:%SZ` and a newline, read through the mock), did not
log its line, or its options save was not rejected, the scenario did not test
what it claims and is INCONCLUSIVE.

In every upgrade scenario 0.1.21 must have exited after `docker stop` before
this run's version starts (otherwise INCONCLUSIVE), and U1 needs each of the
two normal-start writes across each start, not only one of them.

Each scenario gets a fresh data root. The stop scenarios are watched from
`docker run` until the container exits, or for a window of three times S0's
cold start plus 60 s (180-600 s). The watchdog is probed from the mock about
once a second, and `s6-rc -a list` is polled while the container runs. Every
docker command the driver runs itself has its own time limit.

Verdicts (`verdict.py`; log lines are matched whole against the strings in
`init-woow` and `woow-reset-pi-state`, and the run fails if the source no
longer contains them; the helper's stop messages, which end with a pointer to
the Documentation's "Recovering from a stopped start" section, must each be a
whole `echo ... >&2` line of the helper, quotes included, and init-woow's
acknowledgement and leftover-option lines whole lines of `init-woow`):

- **CONFIRMED**: stopped as documented. The messages are logged, there is no
  `done` line and no step-4 line (stopped at the first check), no watchdog
  answer and no code-server marker that S0 showed. No
  dependent of init-woow (init-code-server, init-user, code-server,
  woow-connectors) started, none of the paths written after the first check
  exists, the receipt is as it was, the pre-seeded data is as it was, and the
  container exited.
- **PARTIAL**: code-server stayed down and nothing was written after the stop
  point, but the container kept running for the whole window or a stop line
  (the reset message or init-woow's stop line) is missing. Reported as a
  warning; the job stays green, so a green job alone is not a confirmation.
- **CONTRADICTED**: code-server stayed down, but the documented stop does not
  hold: init-woow logged its step-4 line (it passed the first check and
  stopped at a later one), a dependent of init-woow started (s6 does not start
  dependents of a failed oneshot), a path written only after the stop point
  exists, or something was written inside the pre-seeded data (an entry added,
  one created and removed again, or one whose ctime alone changed). The job
  fails.
- **REFUTED**: the watchdog answered, code-server started, init-woow logged
  `done`, the receipt changed, or a pre-seeded file or directory was deleted
  or changed. The job fails.
- **INVALID / INCONCLUSIVE / ERROR / NOT_RUN**: the scenario did not test
  what it claims (setup differs, the stop path or the S3 override was not
  observed, the pre-seeded data was not listed completely or its listings'
  times do not bracket the run, an upgrade scenario's 0.1.21 part did not go
  as the released code goes, the released image could not be pulled or used,
  or the driver failed). The job fails; these are not product verdicts.

Since 0.1.23 a stop scenario is also REFUTED when the receipt got another
name (`/data/.woow-reset-pi-state.<anything>`), when the file a receipt
symlink points to changed (A3), or when init-woow logged an acknowledgement.

Upgrade scenarios: U1 is CONFIRMED or REFUTED (0.1.21 left the receipt or
changed pre-seeded data, or this run's image did not start normally, changed or
deleted a pre-seeded file, or left a receipt). U2 and U2b take the stop scenarios'
verdicts for this run's start, the step-4 line included. U3 is CONFIRMED or
REFUTED as A1 is judged (a normal start, and the receipt kept under its new
name), on the receipt 0.1.21 left. A doubt about the setup, the listings or
the 0.1.21 part comes first: INCONCLUSIVE; so does a U3 run whose
acknowledgement is not the id 0.1.21 wrote.

A1 is CONFIRMED or REFUTED (it did not start as S0 does, the receipt is still
at its name or not kept as the same file under its new name, another name of
it exists, the acknowledgement line is missing or logged twice, the
leftover-option warning is logged, or a pre-seeded file changed); a listing
that is incomplete or not taken around the run, a container still running at
the second listing, or a normal start's own write missing from the listings
is INCONCLUSIVE.

Exit codes of `stop_path.py run`: 0 confirmed or partial, 1 refuted or
contradicted, 2 harness problem (including an image that is not this run's
build, found before S0 runs), 3 environment broken (S0 failed). A self-check
step then fails if any scenario's evidence is missing or a verdict does not
follow from it. The evidence artifact `reset-stop-path-evidence-attempt-N`
holds, per scenario, the full add-on log, `docker inspect`, the data listing,
the mock's request log, the argv and, for S1b, S2b, A2 and A3, both manifests
(for A1, `manifests.json`). An
upgrade scenario has them per version (`old/`, `new/`, the request log of that
version's run only) and `manifests.json`; `image-0.1.21.json` records the
check of the released image.

This does not cover a real Supervisor (watchdog restarts, the HA UI state,
AppArmor, devices, its real answer to the options save), a real HA, the
aarch64 image, the image the Release builds after the merge, or data from a
real install (the seed only follows the layout; in U2 and U2b the data
0.1.21 left is what its own reset and start wrote). The upgrade scenarios use
`docker stop` between the versions, as the upgrade test does, not
Supervisor's update, backup or restore.

    python3 -m unittest discover -s tests/stop-path -p 'test_*.py'

`test_verdict.py` tests the verdicts on synthetic observations and the
listing script on real files, and runs the checkout's reset helper on a
temporary receipt path to check that it prints exactly the pinned stop
messages. That run and the source checks read the checkout the tests run in;
in CI that is the pull request's merge commit, so they check the helper and
`init-woow` the pull request would put on `main`. With `STOP_PATH_TOOLING`
(the Store's `.addon-sync` at the pinned commit) the setup tests and
`test_driver_glue.py` also run: the driver's scenario functions with the
Store's `UpgradeTestEnv` and a fake `docker` (`fake_docker.py`, first on
`PATH`; no container runs), including a driver that reuses its first listing
as the second, a 0.1.22 that stops at the second check, an acknowledgement
that leaves the receipt at its name, copies it, is not logged, ignores a
mismatch or follows a symlink, each of the upgrade
driver's precondition checks (another image ID, `/data` mounted elsewhere, a
wrong option or log level, the seed or the 0.1.21 receipt not in place, 0.1.21
leaving no receipt or still running), and a failed pull of the released image
(the stop scenarios run, the upgrade scenarios are NOT_RUN, exit 2).
`STOP_PATH_OLD_SOURCE` (this repository at the v0.1.21 commit) adds the check
of the 0.1.21 lines the upgrade scenarios match.

## On every pull request

The job runs on every pull request, whatever it changes, and not on a push to
`main` or a manual run. Only a pull request's build keeps the amd64 image as
an artifact; a push to `main` builds only a version without a Release and
pushes that image to GHCR, so a run there would test an image already
published, and Release does not wait for this job. It is not one of the
ruleset's required checks: a failure shows on the pull request, with its
evidence uploaded, but does not block the merge by itself. It pushes and
publishes nothing (its token has only `contents: read` and `actions: read`);
it uploads only its evidence artifact.

- The run reads the pull request's merge commit: its `init-woow`, its
  `woow-reset-pi-state`, and the version in its `config.yaml` (the version
  label the image must carry, so a version bump needs no change here). A pull
  request that rewords a stop message, moves the step-4 line or a
  `check_reset_guard` call, or changes what a stopped start does updates
  `verdict.py` (and the scenarios, if needed) in the same pull request.
  Otherwise the job fails before any scenario runs (the unit tests' source
  checks, and the driver's own check before S0, exit 2): a harness problem,
  not a product verdict.
- In scenario titles and verdict reasons, "0.1.22" names this run's image,
  whatever version `config.yaml` has.
- The upgrade scenarios start from the released 0.1.21, the last release
  whose reset deleted data; its commit and image digest are pinned in the job.
  Starting them from another release is a separate change.
- The unit test that runs the checkout's reset helper on the runner relies on
  the helper deleting nothing and never calling Supervisor (true since 0.1.22);
  its only write, since 0.1.23, is the acknowledged rename, which the test makes
  on its own temporary receipt. A pull request that changes that changes this
  test first.
