# Experimental external Supervisor backup adapter

**Not production-ready. Do not use on a real HA installation or customer data.**
This implements actual Supervisor API calls for an isolated, disposable test
installation; it does not migrate PostgreSQL and does not authorize any
upgrade. The existing addon startup still fails closed on PG16. No production
release, addon installation, HAOS or k3s changes are included.

The adapter is a separate process: its state must live outside the add-on it
stops. It requires a Supervisor API endpoint and a token that permits add-on
stop, jobs and backups. Authorization and endpoint compatibility are not
established by the mock tests. Calls use v1 Supervisor endpoints. They follow
the [Supervisor backup API at the research baseline](https://github.com/home-assistant/supervisor/blob/0ba7dd2a68e95e2c59dba0513c7040018d997ba6/supervisor/api/backups.py)
and its [job tree API](https://github.com/home-assistant/supervisor/blob/0ba7dd2a68e95e2c59dba0513c7040018d997ba6/supervisor/api/jobs.py);
other versions can differ and must fail closed when required fields differ.
There is no production HA validation in this change.

## What it does

* `stop` checks the exact addon slug and stops it if started. A durable,
  fsynced intent precedes the single stop request. It records confirmation
  only after a separate API read reports `stopped`. It never starts the addon.
* `submit` requires the recorded stop, checks the addon is still stopped and
  that Supervisor is not ignoring job conditions, then persists a durable
  intent before one background partial-backup request. It asks for **only the
  specified addon, no Home Assistant Core, and the entire `share` folder** in
  local backup storage. Supervisor may also capture repository metadata and
  perform global freeze operations. The scope is not a single share subfolder;
  other applications' share data and secrets may be included. Explicit
  `--include-entire-share` acknowledgement is required at initialization.
* The returned job ID and optional slug are fsynced as a receipt. The separate
  `reconcile-backup` command reads that exact job, checks the root identity and
  backup reference, and validates every returned child recursively: unique
  IDs, completed, progress 100, no errors, explicit child arrays, maximum
  depth 32 and 1024 nodes. It checks backup info against the requested name,
  addon, share, location and Core scope, and checks the addon is stopped both
  before and after the job and backup reads. It records an observation only;
  it does not declare the backup restorable or safe for migration.

The process uses a private, fresh, fsynced state directory and a nonblocking
lock within that directory. This prevents concurrent use of the **same** state
but cannot coordinate separate directories, hosts, other backup tools, starts,
external writers, schedules or service migrations. A single owner must enforce
`max_in_flight=1` externally. The stop checks are snapshots: an addon could
restart between observations, and neither the stop nor the lock constitutes a
continuous writer/restart fence. No target conversion, restore, content or
storage independence validation, capacity check, cross-service dependency
coverage, schedule handling, route check, or failover logic is implemented.
Existing [archive preflight](README.md#laboratory-backup-inspection) can
compare synthetic unencrypted archives to stopped synthetic data under its own
lab constraints; it is not wired into this adapter and cannot replace a real
isolated Supervisor restore. The existing offline external coordinator remains
a simulation; adapter observations must not be passed off as its fence or
restore evidence. The server may omit jobs from its returned tree, so a clean
returned tree is not proof of complete execution.

## Uncertain outcomes

Keep the state directory intact. A timeout, lost reply, malformed response,
process crash, error or failed fsync after a request may mean the operation
happened. Repeating `stop` or `submit` is blocked once its intent exists.
`reconcile-stop` makes only a read and records the stopped observation if the
original stop intent exists. If the addon is running or its state is unknown,
it stops and requires investigation; it does not send another stop.

If the backup receipt contains a job ID, rerun `reconcile-backup` as needed;
missing, unfinished, failed or malformed jobs never become success. If the
submission response was lost before the receipt was durable, the outcome is
unknown: **do not infer a successful job by name, resubmit, delete state, or
start another migration**. Retain the intent and investigate Supervisor jobs
and backups read-only. No automatic adoption of a candidate job exists. A
partial or corrupt state file, unexpected permission, fsync failure, or lock
contention also requires investigation. State durability depends on the
filesystem honoring fsync. This does not protect against a malicious user with
the same UID or a second independent state directory.

## Disposable test invocation

Use only an independently verified isolated synthetic Supervisor and a fresh
private directory outside the add-on. The adapter uses the `SUPERVISOR_TOKEN`
environment variable, never stores it, does not use proxies or redirects, and
requires HTTPS for non-loopback endpoints (the in-network name `supervisor` is
also allowed over HTTP). Verify the endpoint and TLS trust separately. The URL
is an origin only; HTTP requests and tokens must not pass through an untrusted
proxy. A token's privilege may be broad.

```sh
TOOL=odoo18ce/tools/pg17_supervisor_backup.py
STATE=/absolute/private-parent/new-synthetic-state
python3 "$TOOL" init --state "$STATE" --url http://127.0.0.1:12345 \
  --addon local_synthetic_odoo --include-entire-share
# Set SUPERVISOR_TOKEN privately in the environment; do not put it in arguments.
python3 "$TOOL" stop --state "$STATE"
python3 "$TOOL" submit --state "$STATE"
python3 "$TOOL" reconcile-backup --state "$STATE"
```

A still-running job or unavailable API requires waiting and a later read-only
reconciliation. No command starts the addon or clears the retained state. A
successful observation requires separate work to validate the archive, restore
on isolated storage, verify PG16/Odoo and attachments and permissions, preserve
independent backups, and implement a continuous fence and a safe cutover before
any real upgrade could be considered.

Local automated tests start only a loopback mock HTTP server:

```sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider \
  odoo18ce/tests/test_pg17_supervisor_backup.py
```
