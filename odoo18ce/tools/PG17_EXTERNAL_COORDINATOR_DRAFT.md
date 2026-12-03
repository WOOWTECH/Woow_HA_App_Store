# External PG16 → PG17 coordinator: offline design draft

This is a **simulation only**, not an upgrade implementation or authorization.
`pg17_external_coordinator_draft.py` is standalone, is not installed or wired
into addon startup, has no CLI, real adapters, network, subprocesses, backup
reader, restore, fencing, cutover, or service operations. Its evidence consists
of caller-supplied synthetic values. `True` and a well-formed digest do not prove
anything about a real system. Never use real data or secrets with it. The PG16
startup refusal and all addon release behavior remain unchanged.

## Contract exercised by the model

A private external registry contains one SQLite row, a revision, an active run
and completed synthetic runs. Each stage has a separate committed `begin`
(request ID and `pending`) and `resolve` transaction. A crash before or after
an external call would leave the same pending intent; pending does not mean an
operation did or did not occur. A response must match the pending request and
revision. `failed` and `unknown` persist and block all subsequent runs, retries
and rollback; there is no automatic recovery or cleanup. A pending request may
be resolved only through an explicit matching synthetic response. This models
an interface, **not** an authenticated reconciliation protocol.

Stages and mandatory synthetic proof:

1. `capacity`: current service and dependencies fit while minimums remain;
   source and backup occupancy are separately reported; database and backup
   schedule are within the migration boundary. This stage repeats per run.
2. `fence`: all writers are stopped and restart/schedulers blocked, with an
   epoch. Later results must assert continuous fencing and match that epoch.
3. `backup_submit`: record the accepted backup identity. Submission is not
   completion; losing the response remains pending or unknown.
4. `backup_verify`: the same backup completed, its digest matches that of the
   restored artifact, storage is independent, data, `/share`, `/app_config`
   and external dependencies are covered, an isolated restore starts PG16 and
   Odoo, and rows, attachments and restored permissions are verified. All
   claims and identities are retained in the registry. A real implementation
   must determine exact required paths and exclusions, not assume coverage from
   a single-addon archive. An affirmative scope value here is only a placeholder.
5. `convert` and `validate`: require the same fence, converted data and working
   destination application.
6. `expose`: commit `exposure_intent` before any simulated target write
   exposure. The flag survives failure, unknown outcome and process restart.
   No rollback decision is accepted after that intent, even if a response says
   exposure failed: the target may have accepted writes.
7. `postcheck`: require public routes/MCP, permissions, sole active writer and
   scheduler, and backup schedule. Only completion permits another synthetic
   run, starting again with capacity. A simulated pre-exposure rollback requires
   verified backup, matching fence and a ready state; it merely records a
   decision and leaves the fence in place. It blocks further runs.

Proofs are persisted and their stages and bindings checked on subsequent reads.
The registry uses SQLite `BEGIN IMMEDIATE`, revision comparison, `FULL`
synchronous mode and a private directory; schema and state shape are checked.
This provides useful process-crash and cooperative concurrency behavior on one
local registry, **not** tamper resistance or a distributed lock. Completed
runs are retained on starting the next run. No source or backup is deleted and
no capacity safeguard is reduced.

## Requirements before any real implementation

* A separately supervised worker and registry must live outside both the addon
  and restore target. All participants must use one enforced authoritative
  registry. This draft can initialize independent registries and cannot enforce
  `max_in_flight=1` across them, other hosts, or non-cooperating workers.
  A production implementation needs a durable, fenced single-writer authority,
  failover design, and control over bypasses, not merely a SQLite filename.
* Use a real all-writer fence that stops and prevents Odoo, PostgreSQL,
  integrations, external clients, old images, automated restarts and schedulers
  from writing. Authenticate its identity and verify continuity across crashes,
  backup, conversion and cutover. An epoch string or point-in-time check is not
  fencing; define safe restart, expiry, ownership and loss-of-fence behavior.
* Persist intent and an idempotency/correlation identity before submission;
  establish Supervisor's actual API and privileges, job identity, cold-stop and
  restart behavior. Reconcile timeouts, crashes and duplicate submissions against
  authenticated authoritative job state. If the platform cannot uniquely
  establish the outcome, remain stopped for investigation; never blindly retry.
* Collect immutable, authenticated evidence bound to the run, fence, source,
  completed backup, exact artifact digest and independently restored artifact.
  Verify backup encryption, scope and exclusions, storage failure domains,
  retention and isolated Supervisor restore, actual PG16/Odoo startup, database,
  filestore, external addons/config and permissions. Test with the installed
  versions. Boolean assertions and a syntactically valid hash cannot replace it.
* Make capacity checks quantitative and fresh, including dependencies and
  database/schedule boundary; verify actual destination application, public
  routes/MCP, permissions and sole writer/scheduler before a next item. Report
  retained source/backup occupancy separately. Stop on any failure, attention
  state, lost fence or unknown outcome.
* Design recovery and operator procedures separately. Before write exposure,
  prove a fenced rollback/restore and preserve the original plus verified
  backup. After exposure intent, regard PG16 as potentially stale: returning
  to it requires a separately reviewed data reconciliation or recovery plan.
  No state reset, fence release or rollback is implemented here.

SQLite/fsync durability depends on the filesystem and hardware; this model has
no power-loss or storage-failure proof, authenticated log, secrets handling,
clock/lease semantics, or defense against a same-UID attacker. Stored synthetic
proofs are caller assertions, not verified evidence, and completed runs do not
authorize a real migration. Do not operate HAOS, k3s, Supervisor, a real addon,
or customer services with this draft.

## Offline tests

```sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 \
  python3 -m pytest -q -p no:cacheprovider \
  odoo18ce/tests/test_pg17_external_coordinator_draft.py
```

Tests use disposable temporary registries and simulated evidence, including
competing processes and abrupt process exit. They do not test HA integration,
real backup/restore, actual fencing, electrical power loss or production data.
