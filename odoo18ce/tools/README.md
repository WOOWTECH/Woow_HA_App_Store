# Experimental PostgreSQL 16 → 17 logical migration

Artifact provenance, reproducible synthetic PG17 checks, and the proposed
future backup-copy isolation plan are in [PG17_BACKUP_COPY_PLAN.md](PG17_BACKUP_COPY_PLAN.md).
The separate, default-disabled durable coordination model is documented in
[PG17_SYNTHETIC_COORDINATOR.md](PG17_SYNTHETIC_COORDINATOR.md); it performs no
real migration or Supervisor action and does not enable the addon startup.
A separate offline external-coordinator design and simulation is in
[PG17_EXTERNAL_COORDINATOR_DRAFT.md](PG17_EXTERNAL_COORDINATOR_DRAFT.md);
it does not implement or authorize real service operations.
The separate experimental ORM read probe and its required isolation are
documented in [ORM_PROBE.md](ORM_PROBE.md).

The draft addon starts PG17 only for new or existing PG17 clusters. It fails
closed on PG16 and known migration remnants; this helper is not wired into
startup. In particular, it is not a procedure for bypassing that guard.
An interrupted addon initialization leaves `postgres-init-in-progress`; the
guard blocks even if `PG_VERSION` and `pg_control` already exist. Preserve
the directory and investigate rather than removing this marker blindly.

The startup gate also recognizes `postgres-upgrade-hold`. While it exists,
the PostgreSQL init and service, Odoo config generation and service, and the
rewrite/canonical catch-up service refuse to begin work. The rewrite loop
checks again before each round and catch-up. The hold is not a stop command:
it cannot stop a running PostgreSQL, Odoo, scan, external writer or older
addon version, and checking a marker is not a lock against concurrent starts.
Services and external writers must already be stopped and kept isolated.
The laboratory coordinator below can create the hold; this draft never
removes it automatically. An incomplete migration or init marker remains
independently blocking. Restore and startup under an older image do not
inherit this guard.

## Laboratory writer and hold coordination

`pg17_lab_quiesce.py` is not installed in the addon and is **not customer
automation**. `init` creates a new private disposable laboratory directory and
never adopts an existing directory. `serve` runs one synthetic PG16 as its
own direct child, listening only on the lab's private Unix socket. The lab
runner takes an exclusive nonblocking flock on the `data` directory, checks
the stopped cluster, and fsyncs `postgres-lab-writer-active` before launching
the child. On SIGINT or SIGTERM it requests fast shutdown from that child and
waits for it; only a successful exit and clean stopped-cluster inspection
permit removal of the marker. An exec failure, unclean exit, interruption, or
crash may leave the marker behind; no command automatically clears it. The
addon gate, backup CLI, and cutover tool reject an unresolved writer marker.

After the laboratory writer has stopped, `hold` takes the same flock, checks
for the marker and a clean stopped PG16, then creates and fsyncs the persistent
upgrade hold and a random 256-bit laboratory epoch in its identity file. The
hold and cutover commands refuse an incomplete or old empty hold; retain it
for manual investigation. The backup CLI takes that lock and requires the hold, and the
cutover tool takes that lock and requires both the hold and no writer marker.
The backup CLI checks the same hold identity including its epoch before and
after comparison; its result is not a cutover authorization. The cutover journal binds the hold's device, inode and epoch, rechecking them
before each move and before journal removal; a replaced hold or identity
refuses recovery. The hold remains after `rollback`, `resume`, and `finish`, including when the
cutover journal is removed. Thus restarting these cooperating lab processes
cannot silently release the barrier; stale or incomplete state requires
manual investigation. The low-level HTTP/stream comparison functions do not
take this lock and are not part of this coordination protocol.

This is an advisory lock and a laboratory process supervisor, not a way to
stop Odoo, external connections, other containers, an older addon, or a PG
process started outside the wrapper. Another process can ignore the lock or
marker. A check of `postmaster.pid` and `pg_controldata` is not fencing. The
operator must keep all other writers isolated, and no production startup uses
this coordinator. The confirmations and hold do not prove backup integrity,
application consistency, or independent storage. Never apply it to customer
data. No automatic removal of a stale writer marker or hold is implemented.
The epoch is not an authenticated lease, a durable distributed fence, or
proof of continuous isolation; a non-cooperating actor can change and restore
state between checks. Startup gates still have a check-to-use race with hold
creation, and do not stop already-running services. Storage or mount changes
may also prevent matching an old device/inode after restart, which fails closed.

## Laboratory backup inspection

`pg17_backup_preflight.py` is a **lab-only, read-only content comparison**,
not installed in the image or called during startup. Its CLI requires the
private lab initialized by `pg17_lab_quiesce.py init`, with its `data` and
`share/odoo_addons` directories and a single-link regular archive directly
inside the lab. Linked share directories and archives, paths outside the lab,
incomplete holds and legacy empty holds are refused. It also requires addon and
backup slugs and a statement that writers are stopped. It holds the data
directory flock and checks the same hold epoch before and after comparison,
refusing an unresolved writer or migration marker. The CLI makes no network
request. It supports only unencrypted
Supervisor-style archives. It checks selected addon `/data` and
`share/odoo_addons` files and mode bits against the source, metadata, missing
components, duplicate or unsafe paths, gzip integrity and download length.
It rejects absent shared addon directories, links and unsupported files in
the compared trees, and backup exclusions inside PostgreSQL. The current
`postgres-upgrade-hold` is excluded from the source comparison, so an archive
created before that marker can match; an archive containing the marker is
rejected. These comparisons can be expensive and do not stop writers.

The lab marker, path and mode checks prevent common accidental path selection;
they do not prove contents are synthetic, enforce mount isolation, stop
non-cooperating writers, or defend against a malicious same-UID process.
The hold can change and be restored between checks; the result is not bound to
a later cutover and must not authorize one. Never copy customer data into this lab.

The tests create synthetic nested archives, compare them, and extract the
synthetic contents to a disposable directory. This is not a Supervisor
restore, a PostgreSQL startup test, or evidence that an archive can be
restored on a real installation. The matching files are not an independent
backup, do not prove that every needed external path is included, and do not
verify consistency, backup storage independence, permissions after Supervisor
restore, or source stability after comparison. A restored PG16 cluster still
requires a compatible PG16 image; the PG17 startup gate rejects it. The HTTP
discovery function is exercised only with a local stub and has no CLI or
startup integration. Unlike the CLI, that function can contact a caller-selected
`supervisor` endpoint and download a backup; it is not an isolated HAOS test
tool and must not be called against a customer Supervisor. It is not evidence
that the addon's current Supervisor role permits these calls. The predecessor's automatic startup diagnostic was
not adopted.

### Reproducible synthetic restore evidence

`tests/test_pg17_synthetic_restore_evidence.py` creates a tiny **simulated**
application with a SQLite database (not PostgreSQL), an Odoo-shaped attachment
reference and file, and local/shared addon manifests. It creates a separate
Supervisor-style archive copy, runs the existing archive preflight, then removes
the original source paths from view before extracting into disposable scratch.
It opens the restored SQLite database read-only, reads expected rows, checks an
attachment against its database reference, and checks a synthetic addon
dependency without executing addon code. The archive copy and scratch happen on
the same test filesystem; this tests pathname independence, not independent
storage failure domains. No real backup, PG16, Odoo or Supervisor is used.

The negative cases show why the comparison alone is insufficient: the archive
can exactly match an internally inconsistent source while its simulated database,
rows, attachment or addon dependency cannot be used. Truncated or missing archive
and injected EIO/ENOSPC restore-write failures are also refused; partial
synthetic scratch is removed while the source, backup (when present) and
unrelated sentinel remain.
The local extractor is test-only, not an archive restore implementation for real
inputs. These checks cannot establish PostgreSQL physical integrity, clean stop,
source/filestore consistency, HA ownership repair, encrypted backup handling,
retention, independent storage, or a restore by Supervisor. The real restore and
Odoo/PG16 startup remain mandatory acceptance work and were not run here.

A next-step real-PG16 synthetic container test is drafted in
[`tests/in_image/PG16_COLD_BACKUP_LAB.md`](../tests/in_image/PG16_COLD_BACKUP_LAB.md).
It creates its own PG16 cluster and checks a cold backup restore; it has **not**
been run against PG16 in this revision. Use only a separate resource-sufficient
isolated runner; the current shared host is not suitable for this test.

Audit boundaries: the direct archive comparison checks `PG_VERSION` and the
presence of `pg_control`, but does not run `pg_controldata` or verify a clean
shutdown; its stopped-writers confirmation is an operator assertion. The
separate Supervisor discovery helper uses `pg_controldata`, but its API access
is not integrated and has only local-stub tests. The addon also maps
`app_config:rw` in addition to `share:rw`; the preflight compares `/data` and
`share/odoo_addons` only, not that mapped config tree or other external
dependencies. The exact backup scope and whether those paths are needed must be
established independently. The preflight refuses encrypted backups, so it does
not validate the encrypted backup needed for sensitive data.

```sh
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q \
  odoo18ce/tests/test_pg17_backup_preflight.py \
  odoo18ce/tests/test_pg17_synthetic_restore_evidence.py
```

Supervisor's [backup implementation](https://github.com/home-assistant/supervisor/blob/main/supervisor/backups/backup.py)
currently uses nested app/share archives and excludes mounted network paths
from the share folder. Its [API](https://github.com/home-assistant/supervisor/blob/main/supervisor/api/backups.py)
has version-dependent `addons`/`apps` fields and backup/download/restore paths;
the [app role](https://contributors.home-assistant.io/apps/reference/configuration/)
limits API access. Real Supervisor tests must confirm the exact installed
version, token permissions, cold-backup stop and restart ordering, archive
format and exclusions, and a partial restore into an isolated HA instance.
They must start the restored PG16 and Odoo, compare database and attachment
data, test encrypted backups and failures, and show writers remain stopped
through verification and cutover. Independent, restore-tested backups remain
a prerequisite; no result here authorizes an automatic customer migration.

`pg16_to_pg17_logical.py` is a **laboratory migration primitive**, not an
addon upgrade or production restore procedure. It is not installed in the
image, run on startup, or connected to the PaaS interface. The migration must
not be applied to a shared PostgreSQL server. The source is trusted: restoring
its dump executes SQL chosen by its superusers as a target superuser.

The helper connects only to separate PostgreSQL servers on IPv4 loopback. It
requires a PG16 source, a fresh dedicated PG17 target initialized with a
unique `ha_migration_...` superuser, a private dump directory, and explicit
confirmation that every source writer has been stopped. Both servers must be
isolated from applications and other users for the entire migration. Checking
active connections once does not prevent a new writer from connecting later.
It rejects incompatible template0 locale/encoding, source connections,
non-default tablespaces, prepared transactions, replication slots and
subscriptions, inaccessible databases, and common signs of an already-used
target. The target is also rejected if it has inaccessible non-template
databases, non-default tablespaces, prepared transactions, replication slots,
or subscriptions; an unconnectable database is not an empty database.
PostgreSQL stderr is discarded rather than retained in memory or logs. These
checks are defense in depth, not proof that an arbitrary target
is pristine: create a fresh isolated cluster for each attempt.

PG17 `pg_dumpall` dumps the complete source and `psql` restores into the new
target with errors treated as fatal. The helper restores database owners,
compares the database and role inventories, retains the temporary superuser,
and never switches, removes or overwrites the source. The SQL dump contains
password hashes and other private information. Directory mode is checked,
but encryption, storage capacity, secure deletion and retention remain the
caller's responsibility. A failure can leave a partially restored target and a
dump; never reuse either without a separate, safe recovery procedure.

The helper does not coordinate an Odoo stop, make or validate a Supervisor
backup, copy the filestore or addons, validate application data, resolve
external dependencies, remove the temporary superuser, switch directories,
recover after interruption, or start Odoo on PG17. Those are release blockers
for an automated HA addon upgrade and PaaS portability. Do not use it for a
customer migration or claim addon backup/restore is implemented.

## Laboratory directory-switch candidate

`pg17_cutover_candidate.py` is a separate, operator-run experiment. It is not
installed in the addon or invoked at startup. In a sandbox containing a
cleanly stopped PG16 `postgres` and a cleanly stopped, already migrated and
independently validated `postgres17-staging`, `begin` requires three explicit
operator attestations (`--confirm-backup`, `--confirm-data`, and
`--confirm-isolation`). These flags are assertions, not automatic proof of
backup integrity, application consistency or exclusive access. This tool
does not perform the logical migration or validate its result.

`begin` writes and fsyncs a journal before moving PG16 to
`postgres16-preserved` and PG17 to `postgres`, using no-replace renames and
fsync after each move. The startup gate blocks while the journal exists.
After interruption, `resume` completes the moves and `rollback` restores
PG16 while retaining PG17 in staging. An incomplete or corrupt journal,
unexpected layout, interrupted initialization, active PID, unclean shutdown,
external WAL/tablespaces, links or special files anywhere in a cluster, or
changed cluster identity or contents stops recovery without deletion. Each
inspection reads and hashes every regular file in both clusters, including
WAL, and records paths and permission bits; this may take substantial time
and I/O. It compares the result at each recovery step, and refuses changes
even if `pg_control` is unchanged. Format 3 journals include these hashes and
the original hold identity. Older format 1 or 2 journals lack the hold epoch
and cannot be resumed with this version; preserve them for manual investigation.
An incomplete journal created before `state.json` is durable requires manual
investigation. The guard also blocks the retained staging directory after a
rollback. `finish` removes the journal only in the switched layout and with
all three attestations repeated; after that, this tool refuses rollback. The
hold must exist for every cutover action and remains after `finish` or
`rollback`; older laboratory journals without a hold require the operator to
restore a safe hold and investigate before attempting recovery.
Once PG17 has accepted writes the retained PG16 directory is stale. A cluster
tree hash is not proof of a valid or consistent migration, nor does it cover
Odoo filestore/addons outside the clusters. It cannot exclude a concurrent
writer or changes made and undone between inspections, and the flock
only coordinates cooperating invocations; all writers and services must stay
isolated until the operator finishes. Neither the journal nor a second
directory is a backup. The journal and rename durability depend on filesystem
and storage honoring fsync. Do not use this experiment on customer data.

Real-PG laboratory tests are opt-in via `SYNTHETIC_PG16_BIN`,
`SYNTHETIC_PG17_BIN`, and `SYNTHETIC_PG17_SHARE`; see
`tests/test_pg17_lab_real.py`. They create and destroy fresh temporary
clusters and use synthetic data only. The test's attestations and locally
generated archive are test inputs, not evidence of a Supervisor backup or
an independent failure domain. They exercise lock contention, normal stop,
logical dump/restore, both directory-switch interruptions, supervised-child
failure and coordinator death. They do not test physical power loss,
Supervisor lifecycle, Odoo writers, encrypted backups, or a customer restore.
On 2026-12-02 the five opt-in cases passed locally on synthetic PG16.2 and
PG17.12, using private Unix sockets and temporary directories. One case also
compared a locally generated Supervisor-style archive containing real stopped
PG16 files and a synthetic attachment before the switch. The two interrupted
switch cases started the retained PG16 in the lab and read the original row
after rollback. These are process-kill tests, not a simulated storage power
failure or a Supervisor restore.

On 2026-12-02, after adding the hold epoch and exposure-intent tests, the same
five opt-in cases were rerun on the user-designated HAOS host, using **only
synthetic data** in a newly created disposable Docker container. The fixed HA
Odoo image supplied PostgreSQL 16.15; locally staged PGDG Bookworm binaries
supplied PostgreSQL 17.12. The container had `--network none`, no mounts or
published ports, 1 CPU, 1200 MiB memory and 160 PID limits; PG connections
used its private Unix socket. The tested cutover tool at commit `67e07ed` and
the PG17 `postgres`/`initdb` files were checked against their local SHA-256
before this run. Result: **5 passed** in 43.30 seconds. These cover synthetic
PG dump/restore, a successful directory switch and rollback, two interrupted
switch points followed by PG16 readback, killed coordinator and immediate
shutdown markers. They exercise the epoch-enabled cutover but do **not** start
PG17 after the new exposure-intent marker, test actual power loss, execute an
Odoo application, use a real backup, or run Supervisor restore. The test uses
its own PG dump/restore steps; it is not an end-to-end test of the logical
migration helper.

The first attempt stopped before PostgreSQL tests because the copied pytest
runtime lacked `py.py`; the container and staging directory were removed.
After adding that dependency the five tests passed. Both attempts used only
test-owned containers and files. The final independent check confirmed the
container and host staging directory absent, while the existing Odoo container
was still running with its original `2026-11-24T09:06:05.471914003Z`
StartedAt. That observation is not a complete assessment of unrelated services.

Sandbox evidence (2026-12-01): PG16.16 and PG17.12 were run in an isolated
amd64 Kubernetes pod with synthetic data. Logical restore preserved 100 rows,
a sequence, a large object and `pgcrypto`. A missing PG17 `adminpack`
extension caused a real partial restore failure; PG16 and the dump remained.
A simulated interruption after the first fsynced rename blocked startup;
resume, pre-start rollback, a second cutover and PG17 data reads succeeded.
In another sandbox trial PG17 was started manually while the journal blocked
normal startup, then written and stopped; the changed control file caused
rollback to refuse, retaining both clusters. This did not test a power loss,
Supervisor, Odoo or application attachments.

Isolated amd64 proof (2026-12-01): a real HA Odoo 18 / PG16.15 source with
32 synthetic contacts and 4 filestore attachments was restored to a dedicated
PG17.12 cluster. Odoo ORM data and hashes from an independently copied
filestore matched; source/target database owners, a test role, a sequence and
`pgcrypto` also matched. Missing stop confirmation, same port, an active
source client, a used target and an inaccessible source database were rejected.
The tests do not establish customer module, interruption, HA Supervisor,
aarch64 or PaaS end-to-end compatibility.

### Laboratory-only PG17 exposure intent

The journal now has an optional `mark-target-exposed` action for a controlled
experiment, after the directory layout is switched and while the upgrade hold
still exists. It verifies both stopped cluster fingerprints, then creates and
fsyncs `postgres-migration/target-exposure-intent` and its parent before
returning success. A cooperating laboratory caller **must wait for success
before permitting PG17 to start or accepting any target write**. A marker of
any type, including an incomplete marker, blocks subsequent `rollback`,
`resume`, `finish`, and repeated exposure marking. Both clusters and the marker
are retained for manual investigation; there is no automated reconciliation or
marker removal. An fsync failure or lost reply is an unknown outcome, not
permission to start PG17 or automatically return to PG16.

This marker records an intended exposure, not proof of a write or of target
completion. It strengthens a cooperating experimental workflow against the
case where PG17 was exposed but its current files happen to equal the original
snapshot; matching hashes alone do not establish write history. It does not
stop a caller bypassing the action, older tool versions, direct PostgreSQL
starts, or non-cooperating processes. The existing hold still blocks normal
addon startup; this action does not start PostgreSQL or unblock it. `finish`
without exposure still removes the journal as before, after which this tool
refuses rollback; the preserved PG16 must never be treated as current after
PG17 writes. Filesystem fsync guarantees, storage durability, external
writers and independent verified backups remain essential. This is not a
production migration or permission to deploy the draft addon.

Offline tests use small synthetic directory trees and fake `pg_controldata`;
they include fsync errors, process death around intent persistence, missing or
foreign markers, and target bytes changed and restored to the same value.
They do not execute a real PostgreSQL server, simulate power loss or prove
physical durability. A real isolated PG16/17 write-and-crash test remains
required; it was not run on the resource-constrained shared host.
