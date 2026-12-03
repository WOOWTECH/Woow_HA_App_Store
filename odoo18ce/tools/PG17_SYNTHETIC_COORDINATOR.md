# PG16 → PG17 synthetic coordination state machine

This is an opt-in, standalone **synthetic state-machine experiment**. It does
not start PostgreSQL or Odoo, call Supervisor, invoke the migration or cutover
helpers, operate on a backup, touch addon files, or enable an upgrade. It is
not installed in the addon or called during startup. Real execution has no
enable switch; real Supervisor backup/restore and all-writer quiescence remain
`not_verified`, including after `synthetic_complete`.

The existing lab components remain separate: `pg17_lab_quiesce.py` controls
only its owned synthetic writer, `pg17_backup_preflight.py` compares local
synthetic archive contents, `pg16_to_pg17_logical.py` is a lab migration
primitive, and `pg17_cutover_candidate.py` holds its own rename journal and
exposure intent. None is invoked or attested by this state machine. Their
limitations and the unchanged PG16 startup refusal are in [README.md](README.md).

## Durable synthetic state

A newly created private directory contains a mode-0600 SQLite event log. It
never adopts an existing directory. Each synthetic stage has an explicit
`start` transaction followed by `simulate_success` or `fail`; the caller must
supply the current revision and stage. SQLite serializes competing updates,
and a stale revision is rejected. Only fixed stage names, actions and failure
codes are stored: there is no field for passwords, credentials, arbitrary
messages, backups or source paths. An unfinished action remains
`in_progress`; a failure is terminal and retained. Nothing automatically
retries, rolls back, clears a failure, or proceeds after restart. A failed or
interrupted initialization is retained rather than adopted or deleted.
The complete expected SQLite schema and event history are checked within one
transaction; extra tables, indexes, views or triggers and altered table
definitions cause refusal. A transition also rechecks the resulting history
before commit. This detects unexpected local state, not deliberate tampering.

The stages model source quiescence, cold-backup submission, cold-backup
completion plus restore verification, logical conversion, application
validation, and cutover. **Submission and completion are distinct:** a durable
submission intent is not evidence that Supervisor accepted or completed a
backup. Synthetic success is only a user-driven simulation and is not a
verified external result. The two status flags for real Supervisor backup and
real quiescence remain `not_verified` at every stage.

Supervisor `backup:cold` may stop the addon. A process inside that addon cannot
reliably submit and then wait for its own cold backup. A future real design
needs a separately supervised external worker and durable control state outside
the addon and its restore target. It must persist a request intent before any
external call, reconcile lost replies/unknown outcomes with Supervisor using a
trusted identity, and verify completion and an independent restore before
continuing. No such worker, submission, reconciliation, trusted evidence,
restart hook or real backup verification is implemented here. On startup the
addon does not run this code; an eventual startup integration must default to
reporting/refusing uncertain state, never auto-resume from a partial request.

Backup scope must explicitly account for addon data, `/share`, and
`/app_config` and verify the paths required by the installation and their
restore. A single-addon backup must not be assumed to include either shared
path. This experiment reports all three scopes as `not_verified`. A future real
workflow must also establish a durable all-writer fence throughout backup,
migration and cutover; a process lock, marker, operator assertion or this
synthetic state is not that proof.

SQLite transactions and fsync are subject to the local filesystem's durability
guarantees; tests cover process death, not power or storage failure. The log
is not signed, tamper-resistant, a distributed lease, or safe against a
malicious same-UID process. An in-progress synthetic event has no worker
ownership and no automatic liveness detection. It does not prove that an actual
external action occurred or did not occur. Do not use this on customer data.

Each state directory is independent: neither SQLite nor this experiment
enforces a global `max_in_flight=1` across directories or workers. It also has
no batch controller, capacity preflight, public route/MCP or permissions checks,
backup schedule boundary checks, or proof of a sole active writer/scheduler.
`synthetic_complete` cannot authorize starting another real migration. Any
future real migration must enforce the host's sequential migration policy:
complete and verify backup/restore, destination data and application, public
routes/MCP, permissions, and the sole active writer/scheduler before the next
item. Stop on failure, `needs_attention`, or unknown outcome. Preflight capacity
for the current service and its dependencies and recalculate for each item;
required databases and backup schedules remain within that service's migration
boundary. Retained source and backup occupancy must be reported separately; no
automatic deletion or reduction of replica/minimum-free safeguards is
authorized by this model.

## Small synthetic example

Use a new disposable absolute directory and inspect the returned revision
before each command. These commands perform no external action:

```sh
python3 odoo18ce/tools/pg17_synthetic_coordinator.py init --state-dir /tmp/new-pg17-synthetic-state --synthetic-only
python3 odoo18ce/tools/pg17_synthetic_coordinator.py start --state-dir /tmp/new-pg17-synthetic-state --synthetic-only --stage source_quiescence --revision 0
python3 odoo18ce/tools/pg17_synthetic_coordinator.py status --state-dir /tmp/new-pg17-synthetic-state
```

Run the lightweight synthetic tests with:

```sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider odoo18ce/tests/test_pg17_synthetic_coordinator.py
```
