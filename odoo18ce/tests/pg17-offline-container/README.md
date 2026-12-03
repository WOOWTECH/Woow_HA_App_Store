# PG16→17 synthetic end-to-end test in a network-disabled container

This is a **test harness**, not an upgrade procedure. It runs the actual
`pg16_to_pg17_logical.py`, the actual format-3 hold-epoch cutover candidate,
and actual PostgreSQL 16 and 17. No HA, customer data or existing data are accepted. Optional Odoo mode
uses only a newly created fixed synthetic fixture. The test creates its own clusters and SQL inside a newly created
private `/tmp` directory. **Do not run it directly on a shared host.**

## Coverage

1. Seed a new PG16 with two synthetic databases, a role, database ownership,
   bytea data and an identity sequence. Start an empty, distinct PG17.
2. Invoke the real helper, injecting a failure at restore by a test-only psql
   wrapper which creates a synthetic partial table and returns failure. Check
   the source remains readable, a retry against this dirty PG17 is refused,
   and no cutover is attempted. Start a fresh PG17 for the successful run.
3. Invoke the real logical helper successfully and compare both databases,
   role ownership, attachment-like bytes and sequence values. Stop both and
   establish the laboratory hold.
4. Kill the actual cutover after the first successful rename; check the
   persistent journal and execute rollback, then perform another begin.
5. Verify the addon startup guard still refuses. Deliberately start PG17 only
   inside the disposable test container, commit a PG17-only row, stop PG17,
   and assert rollback refuses while preserving PG16, PG17 and the journal.
   Read the new row back from PG17 and verify it is absent from preserved PG16.

The three cutover confirmation flags are synthetic test inputs, **not** proof
of a backup. The helper's source is trusted test-generated SQL. The default PG-only mode does not
restore an HA Supervisor backup, launch Odoo, exercise a real filestore,
prove crash/power-loss durability, verify all Odoo addons or extensions, or
fence other controllers. The test deliberately bypasses the normal startup
gate to write to PG17; it does not exercise the exposure-intent action.

## Offline image prerequisites and execution

Prepare and verify a trusted **local base image** in advance; no image build
or test should pull from a registry. It must contain GNU `timeout`, bash,
Python 3, runnable PG16 binaries at `/opt/pg16/bin`, runnable PG17 binaries at
`/opt/pg17/bin`, their `initdb` share files and runtime libraries, UTF-8 support,
and `pg_dumpall`/`pg_dump`/`psql`/`pg_controldata`/`pg_isready`/`postgres`.
The PG17 client must be able to connect to both servers. Pin and independently
verify the base image digest and PostgreSQL provenance before the offline run.
The Containerfile deliberately has no `RUN`, package installation or fetch.

From this checkout on a **separate disposable test host**, substitute the local
image reference/digest and use a compatible local Docker or Podman runtime:

```sh
podman build --pull=never --network=none \
  --build-arg PG_LAB_IMAGE='localhost/verified-pg16-pg17:local' \
  -f odoo18ce/tests/pg17-offline-container/Containerfile \
  -t localhost/pg17-synthetic-e2e:local .

podman run --rm --pull=never --init --network=none --read-only \
  --user 65532:65532 --cap-drop=all --security-opt=no-new-privileges \
  --memory=1536m --cpus=2 --pids-limit=128 \
  --tmpfs /tmp:rw,exec,nosuid,nodev,size=1g,mode=1777 \
  localhost/pg17-synthetic-e2e:local
```

Use an **otherwise empty container**, no bind mounts, host networking, secrets,
credentials, customer images or shared volumes. The runtime provides a private
PID/network/mount namespace; configure disk and memory quotas appropriate to the
remote host. The harness refuses root, missing container marker, non-loopback
network interfaces, and `/tmp` that is not an executable tmpfs. These checks
are defense in depth and **cannot prove** container isolation, image trust,
absence of host mounts or a hostile co-tenant; the runtime flags and operator
must provide those guarantees. Loopback TCP exists only inside the container
because the existing logical helper requires `127.0.0.1`. Each contacted
server is checked against its newly created data directory before test writes.

The test uses newly selected loopback ports, short PG startup/SQL timeouts,
small PG buffers and 600 seconds total (`timeout` in the Containerfile).
Subprocess timeout kills its own command process group; PostgreSQL cleanup
signals only the exact direct child started by the test. `--init`/`--rm` and
the disposable container are required to clean up descendants after uncatchable
termination. A nonzero exit, refusal, timeout or missing `PASS` is **not** a
pass. If `initdb` cannot discover its share directory in the base image, append
`--pg16-share /opt/pg16/share --pg17-share /opt/pg17/share` to the run command
using the actual locations inside that verified image.

## Present evidence

The host-side preflight tests use doubles and do not start PostgreSQL.

On 2026-12-02 this harness was run on HAOS inside a disposable Docker
container based on the existing local Odoo image
`sha256:8cc89a1e86186c7175095b1002803fa1eba9c65e450833fa3330cd90c9456da4`,
with PG16.15 from the image and separately staged PG17.12 Bookworm binaries.
The container used `--network none --read-only --init --cap-drop ALL`,
`no-new-privileges`, no bind mounts, an executable private tmpfs, 2 GiB
memory, one CPU and 200 PIDs. The source and binaries were copied into tmpfs;
the harness ran as `postgres` with:

```text
python3 /tmp/odoo18ce/tests/pg17_offline_e2e.py --synthetic-only \
  --pg16-bin /usr/lib/postgresql/16/bin --pg16-share /usr/share/postgresql/16 \
  --pg17-bin /tmp/usr/lib/postgresql/17/bin --pg17-share /tmp/usr/share/postgresql/17
PASS: helper failure + dirty target; migration data; interrupted cutover; PG17 write blocks rollback
```

The command exited 0. The first container attempt exited before running the
test because the image's normal entrypoint overrode `sleep`; the successful
attempt explicitly selected `sleep` as the entrypoint. Both test containers
were removed. An independent check found the existing Odoo container still
running with its original `2026-11-24T09:06:05.471914003Z` start time. This
does not establish a customer-safe upgrade, real Supervisor recovery, real
Odoo/filestore migration, exposure-intent behavior or power-loss durability.

## Optional Odoo ORM and filestore extension

The same harness now supports explicit `--with-odoo`. It creates an extra
`synthetic_app` database owned by a dedicated `synthetic_odoo` login on the
new PG16, initializes only Odoo `base` as that owner, and uses the shared fixed synthetic fixture to create a `res.partner` and linked
`ir.attachment` via real ORM. After the Odoo writer exits, it verifies the
source attachment and copies only the newly created synthetic filestore into a
separate target directory, refusing links or special files. After the actual
logical helper restores the databases to PG17, a restricted Odoo child connects
via the private Unix socket and checks the partner, attachment link, metadata,
ORM raw bytes and fixed-path filestore bytes. Missing and corrupt target-file
injections must fail, then recover; source bytes must remain intact. It also
rechecks the migrated attachment after the PG17-only write in the cutover test.
The owner is LOGIN but NOSUPERUSER, NOCREATEDB, NOCREATEROLE and NOREPLICATION;
the harness checks this ownership and role state before and after migration.
The ORM read uses a different database role granted SELECT and a read-only
transaction; PostgreSQL default PUBLIC privileges are not revoked. `postgres`
is used only for synthetic SQL administration, never as the Odoo account. No Odoo HTTP service,
cron, customer addons, real backup or customer filestore is involved.

Prepare a local base image containing **both** PostgreSQL majors and a trusted
Odoo Python environment, `git`, `libseccomp`, plus the pinned clean official
Odoo checkout at `/opt/odoo` (commit
`759e02af99868f9ed4bfa93d08ee7077173d92eb`). The container runs `git rev-parse`
and refuses tracked, untracked or ignored modifications. Independently verify
image digest, checkout provenance and Python packages; Git metadata alone is
not a supply-chain attestation. The HAOS test used image Python 3.11.2 and the
pinned checkout. The combined test also needs PG16 and PG17 binaries available
in the same container.
The image must contain no customer configuration, credentials or mounted data.

Build exactly as above with that verified local base image. For the longer Odoo
initialization, override the entrypoint and allow at most 1200 seconds; use a
separate disposable host/container with sufficient resources, for example:

```sh
podman run --rm --pull=never --init --network=none --read-only \
  --user 65532:65532 --cap-drop=all --security-opt=no-new-privileges \
  --memory=3g --cpus=2 --pids-limit=200 \
  --tmpfs /tmp:rw,exec,nosuid,nodev,size=1500m,mode=1777 \
  --entrypoint timeout localhost/pg17-synthetic-e2e:local \
  --signal=TERM --kill-after=10s 1200s python3 \
  /opt/pg17-e2e/tests/pg17_offline_e2e.py \
  --pg16-bin /opt/pg16/bin --pg17-bin /opt/pg17/bin --synthetic-only \
  --with-odoo --odoo-root /opt/odoo --odoo-python /usr/bin/python3
```

Set `--odoo-python` to the image's trusted interpreter with its Odoo dependencies
(e.g. the HAOS image Python path), and optionally pass the PostgreSQL share
paths described above. Runtime paths identify preinstalled code, never a DB,
filestore or customer data path. Every Odoo subprocess reuses the previous
seccomp filter: only Unix sockets, no listener, with bounded execution and
process-group cleanup; failure to install the filter fails the test. Container
`--network=none`, no mounts and no secrets remain mandatory since seccomp does
not isolate reachable Unix sockets or the filesystem. The PG migration helper
itself still requires container-local loopback TCP.

The Odoo/PG16→PG17 mode was run with actual synthetic PG and Odoo runtimes on
HAOS on 2026-12-02. The disposable, no-network, no-bind-mount container used
image `sha256:8cc89a1e86186c7175095b1002803fa1eba9c65e450833fa3330cd90c9456da4`,
PG16.15, staged PG17.12, Python 3.11.2 and the pinned clean Odoo source above.
It had a read-only root, executable private tmpfs, `--init`, all capabilities
dropped, `no-new-privileges`, 3 GiB memory, 1.5 CPUs and 200 PIDs. With the
actual paths below, the command exited zero:

```text
python3 /tmp/odoo18ce/tests/pg17_offline_e2e.py --synthetic-only \
  --pg16-bin /usr/lib/postgresql/16/bin --pg16-share /usr/share/postgresql/16 \
  --pg17-bin /tmp/usr/lib/postgresql/17/bin --pg17-share /tmp/usr/share/postgresql/17 \
  --with-odoo --odoo-root /tmp/synthetic-odoo --odoo-python /usr/bin/python3
PASS: helper failure + dirty target; migration data; interrupted cutover; PG17 write blocks rollback; Odoo ORM and filestore synthetic checks
```

An independent check found the test container absent and the existing Odoo
container still running with its original `2026-11-24T09:06:05.471914003Z`
start time. This is not evidence for automatic upgrade, actual Supervisor
restore, real business workflows, custom addons or production rollback.


### Running in an already prepared disposable HAOS test container

If the existing **test** container already has the required isolation, both PG
majors, libseccomp, git, the pinned clean Odoo checkout and Odoo dependencies,
copy this checkout's `odoo18ce/tests`, `odoo18ce/tools` and
`odoo18ce/rootfs/usr/local/lib/postgres-layout.sh` into a new private directory
under its executable `/tmp`, preserving the `odoo18ce` tree. Do not copy or
mount real HA data or credentials. With the placeholder paths replaced by
verified paths *inside that container*, run as its non-root test user:

```sh
timeout --signal=TERM --kill-after=10s 1200s python3 \
  /tmp/pg17-e2e/odoo18ce/tests/pg17_offline_e2e.py \
  --pg16-bin /opt/pg16/bin --pg17-bin /opt/pg17/bin --synthetic-only \
  --with-odoo --odoo-root /opt/odoo --odoo-python /usr/bin/python3
```

The `/tmp/pg17-e2e` path here denotes the freshly copied test code only; the
harness independently creates and deletes a new `/tmp/pg17-e2e-*` data
laboratory. Container marker, loopback-only network and a separate executable
`/tmp` tmpfs are enforced. If the existing container fails those checks, lacks
one of the runtime prerequisites, or has host mounts or customer credentials,
stop and prepare a new disposable container; do not relax the checks. Require
a zero exit and a final `PASS` line explicitly mentioning Odoo ORM and
filestore, and capture the image digest and component versions.


The first HAOS execution stopped when Odoo refused the `postgres` database
user. After the fixture was changed to create and verify a separate synthetic
owner, the remote run above passed. Any new failure or timeout must be reported
as such.

### PG16 cold restored copy → PG17 → Odoo

Add `--cold-restore` to the same isolated Odoo test. The harness stops its new
PG16, uses the existing synthetic cold lab's archive generator and bounded
extractor, and runs the real backup preflight against that archive. It starts
only the extracted PG16 copy, reads the real Odoo fixture and attachment from
that copy, and uses it as the logical helper's source. The PG17 Odoo filestore
is copied from the restored copy, not the earlier seed directory. The existing
failure injection, cutover interruption and PG17-write rollback refusal also
operate on the restored copy. Before success the test checks that the original
stopped PG16, original synthetic attachment and archive remain unchanged.
All are removed with the private temporary test directory on normal completion.

For the already prepared **disposable** HAOS test container described above,
after copying this commit's tree and staging its verified dependencies, the
previously used paths give the following command (change paths only to match
the isolated container, never to point at existing data):

```sh
timeout --signal=TERM --kill-after=10s 1800s python3 \
  /tmp/pg17-e2e/odoo18ce/tests/pg17_offline_e2e.py --synthetic-only \
  --pg16-bin /usr/lib/postgresql/16/bin --pg16-share /usr/share/postgresql/16 \
  --pg17-bin /tmp/usr/lib/postgresql/17/bin --pg17-share /tmp/usr/share/postgresql/17 \
  --with-odoo --odoo-root /tmp/synthetic-odoo --odoo-python /usr/bin/python3 \
  --cold-restore
```

Run as the non-root test user, in a no-network, no-bind-mount container with
no credentials and an executable private tmpfs; preserve the other isolation
and cleanup requirements above. The extra archive and restored PG16 require
additional temporary storage and memory: size the container and tmpfs for the
disposable host, and stop on resource pressure. The unchanged synthetic
extractor refuses more than 384 MiB uncompressed or 12,000 members; do not
raise these limits to turn a refusal into a pass. The `timeout` and the
container's `--init`/`--rm` handle abnormal termination.

Require exit 0 and a final `PASS` containing both `Odoo ORM and filestore
synthetic checks` and `synthetic PG16 cold archive restored and original
retained`. A refusal, timeout, missing line, or container resource failure is
not a pass. On 2026-12-02, the HAOS no-network container described above ran
this mode at commit `1560208`: PG16.15, staged PG17.12, the pinned Odoo source,
3.5 GiB memory, 1.5 CPUs, a 3 GiB private tmpfs and no bind mounts. Exit status
was zero with both required phrases in the final `PASS`; the container was
removed and the existing Odoo retained its original start time. Following the
cold archive API changes, the combined test was rerun at commit `6bf8b01` with
the same isolation and passed again; the test container was removed and the
existing Odoo start time was unchanged. The synthetic archive and extractor
are not Supervisor's native backup/restore, and this does not establish a
separate backup fault domain, test real addons or customer data, or authorize
an HA upgrade or production rollback.

## Experimental startup orchestration

`pg17_startup_harness.py` is a separate, opt-in test controller, **not wired
into the addon**. A fresh private `/tmp` directory is created for every
scenario, and no user-supplied data, cluster, backup, or state directory is
accepted. The parent starts a new worker process for each startup. Each worker
serializes on a local lock and commits an intent to SQLite before running one
stage. Only a successfully returned stage is recorded as complete. Pending and
failed stages refuse restart; complete is a no-op. A lost reply is deliberately
not retried. SQLite and the lock cover cooperating local test processes only.

The success scenario seeds a real PG16 and fixed synthetic database/filestore,
uses the actual cold archive preflight and restore helpers, starts the restored
PG16 and reads the row, rechecks the archive, runs the real logical migration
helper against PG17, checks the row, and runs the cutover helper. It records
the real cutover helper's exposure intent before deliberately starting PG17
inside the test container, writes a PG17-only row, and checks that rollback is
refused and PG16 still contains its original row. The addon gate is checked to
remain blocked. It does not launch Odoo. The helper's required confirmation
flags are supplied only for the generated fixture: they do not establish safety,
a production backup, or a writer fence. The hold marker is a lab mechanism.
The archive and restored cluster are on the same temporary filesystem.

Additional fresh scenarios make the target dirty and verify actual conversion
failure blocks a subsequent startup; kill the cutover helper after its first
rename and verify the intermediate layout and blocked restart; kill a worker
after successful cutover but
before its acknowledgement, then verify the journal, gate and blocked restart;
and kill a worker after exposure intent, then verify blocked restart and refused
rollback. These tests do not reconcile a pending operation or resume it. A
successful startup here means only this synthetic test reached its last stage.

Build the same offline image as above, then on a **separate disposable host** run
(with the same trusted binary image, tmpfs, isolation, resource and cleanup
requirements as above):

```sh
podman run --rm --pull=never --init --network=none --read-only \
  --user 65532:65532 --cap-drop=all --security-opt=no-new-privileges \
  --memory=1536m --cpus=2 --pids-limit=128 \
  --tmpfs /tmp:rw,exec,nosuid,nodev,size=1g,mode=1777 \
  --entrypoint timeout localhost/pg17-synthetic-e2e:local \
  --signal=TERM --kill-after=10s 1200s \
  python3 /opt/pg17-e2e/tests/pg17_startup_harness.py --synthetic-only \
  --pg16-bin /opt/pg16/bin --pg17-bin /opt/pg17/bin
```

Add `--pg16-share` and `--pg17-share` if the image needs them. Only exit 0 and
`PASS` indicate this synthetic run passed. Host-side state tests can be run
without PostgreSQL using `python3 -m unittest discover -s odoo18ce/tests -p
test_pg17_startup_harness.py -v`; they do not establish database behavior.

**Verification status:** on 2026-12-03 this harness ran in a newly created
no-network, read-only-root HAOS Docker container with no host mounts, a private
1 GiB executable tmpfs, 1.5 GiB memory, one CPU and 160 PIDs. It used image
`sha256:8cc89a1e86186c7175095b1002803fa1eba9c65e450833fa3330cd90c9456da4`,
PG16.15 and staged PG17.12. It exited 0 after all five synthetic scenarios,
including real PG backup/restore, migration, interrupted rename, lost cutover
reply, exposure intent, target write and rollback refusal. The final output was
`PASS: disposable startup orchestration, restart, dirty target and lost cutover reply`.
The temporary container was independently confirmed absent; the existing Odoo
remained running with its original `2026-11-24T09:06:05.471914003Z` start time.
This harness does not start Odoo, use real Supervisor backup/restore, or prove
independent backups or an actual all-writer fence.

On 2026-12-03 the test was repeated on the same HAOS host using a new,
network-isolated disposable container, the same PG16 image and the previously
checksummed PG17.12 tools. The synthetic database also contained `pg_trgm`
1.6, matching an extension present in the installed service. The test checked
the extension version and `similarity()` result on PG16, on the restored PG16,
and on PG17 before and after the simulated switch. All five scenarios exited
successfully. The test container was removed; no customer data was used.
This validates the extension only in the synthetic fixture, not the installed
databases, the real Odoo startup, or a production upgrade.

Before production, the remaining work includes an independently supervised,
fenced single-writer authority with `max_in_flight=1`; quantitative per-service
capacity and dependency checks; authenticated, durable Supervisor backup job
submission and reconciliation after unknown outcomes; independent backup
storage and isolated restore verification of actual data, shared paths, config,
permissions, addons and schedules; a continuous all-writer/scheduler fence;
real Odoo, filestore, extension and application validation; an approved
restart/cutover/recovery protocol including the post-exposure case; verification
of routes/MCP, permissions, sole active writer and scheduler and backup schedule;
and installed-version, failure, crash and power-loss testing. Production
source and backups must be retained and their occupancy reported separately;
safeguards must not be reduced. This test deletes its own generated clusters
and archives with each temporary directory. Do not enable production startup
or interpret synthetic results as authorization for a real migration.
