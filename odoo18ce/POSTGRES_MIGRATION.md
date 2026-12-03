# Cold PostgreSQL 16 to 17 startup conversion

`rootfs/usr/local/lib/postgres-migrate.py` is a single-host conversion primitive.
It invokes real PostgreSQL utilities; it is not an external coordinator, a backup
verifier, or an automatic rollback mechanism. The supported image contains both
PG16.15 and PG17.12 and their extension libraries. An operator must independently
verify a recoverable backup before allowing the actual addon update.

## Integration contract

Run as root, once, during init, before PostgreSQL, Odoo, or background writers can
start. The caller must maintain exclusive access to the data throughout. The
marker coordinates this startup path; it cannot fence another container or an
uncooperative writer. No Supervisor credentials or addon options are needed.

The agreed integration in `00-postgres-init.sh` is:

```bash
PG_LAYOUT=$(/usr/local/lib/postgres-layout.sh /data init)
if [ "$PG_LAYOUT" = pg16 ]; then
    python3 /usr/local/lib/postgres-migrate.py --data-root /data
    PG_LAYOUT=$(/usr/local/lib/postgres-layout.sh /data init)
fi
# Continue the existing PG17 init only after both commands succeed.
```

The layout guard must validate the existing cluster shape before returning
`pg16` in **init** mode. Its **run** mode must continue to reject PG16. Init must
abort on helper failure; the existing marker guards also prevent services from
starting if supervision continues after a failed init. The helper and tests do
not modify those integration files.

The CLI is `python3 /usr/local/lib/postgres-migrate.py --data-root /data`.
On success it exits 0 and prints `PostgreSQL migration: migrated`, `existing`
(already PG17), or `new` (no cluster and no retained state). Migration failures
exit nonzero and prefix their sanitized diagnostic with `PostgreSQL startup blocked:`.
Malformed CLI arguments use argparse's usage error; integration must use the
fixed invocation above and must not pass credentials as arguments.
Child output, database/role names, SQL dumps and arbitrary exception messages are
never echoed to the startup log. Private evidence may contain sensitive database
metadata and must not be pasted into public logs or issues.

## Preconditions and disk admission

- Linux with `renameat2(RENAME_NOREPLACE)`, `/proc`, directory/file fsync, both
  PostgreSQL binary trees under `/usr/lib/postgresql/{16,17}/bin`, Python 3, and
  an unprivileged `postgres` account. All PostgreSQL binaries run as that account
  with supplementary groups cleared and an allowlisted environment.
- Root needs permission to read source files, create destination files, and set
  ownership of its newly created work/staging directories. It does **not** need
  `SYS_PTRACE`: postmaster `/proc` identity checks run as `postgres` too. Timeout
  process-group signals also run as `postgres`, so root need not have `CAP_KILL`.
- The data root and its ancestors must be real directories with paths containing
  only letters, digits, `_`, `-`, `.`, and `/`. They must allow `postgres` to
  traverse to the work directories. The private socket path must fit `sockaddr_un`.
- PG16 must have no `postmaster.pid`, recovery/standby signal, backup label,
  tablespace map, replication slot or prepared-transaction files. The entire
  source must contain only real directories and singly linked regular files,
  with no symlinks, special files, nested mounts or external tablespaces.
- `pg_controldata` must report `shut down`, not crash recovery or recovery mode.
  This check runs on the fully copied, hash-verified control file as `postgres`,
  so a root-owned restored source does not require any source ownership change.
- Template0 must use UTF8 and the libc locale provider. The source's `datcollate`
  and `datctype` are supplied to PG17 initdb; the actual addon locale `C` is
  accepted. Checksums (0 or 1) are preserved. Other providers/encodings are refused.
  Nondefault tablespaces, slots, prepared transactions and subscriptions are
  also rejected through the copied cluster's catalogs.
- The ownership helper supports `plpgsql` and trusted `pg_trgm` 1.6 in `public`.
  A pg_trgm owner changed by pg_upgrade is restored using supported,
  transactional SQL on staging: drop only validated dependent non-unique
  GIN/GiST indexes with RESTRICT, recreate the extension as its original owner,
  then recreate the indexes as their original owners. Definitions, options,
  comments, member permissions and member behavior must match. Unknown
  dependencies, partitioned/constraint/replica/cluster indexes, other tablespaces
  or unsupported extensions stop the conversion. No catalog UPDATE or broad
  REASSIGN OWNED is used. Rebuilding indexes adds work to the conversion.

Let `S` be the sum of regular-file apparent lengths rounded up to 4096 bytes,
plus 4096 bytes per directory. Before creating work, available space must be at
least **`4*S + 4 GiB + 1 GiB reserve`**. The original is already allocated; the
additional budget covers its full work copy, independent PG17 copy, and temporary
catalog/WAL/output headroom. Sparse files are budgeted by apparent length.
This is conservative admission accounting, not a filesystem reservation or a
proof of peak use for every possible database. Free space is checked during
copying, inspection and child execution; falling below the 1 GiB reserve aborts.
Concurrent disk consumers must be controlled by the caller.

Commands have a 30-minute timeout, the attempt a two-hour deadline, and each
captured command output a 16 MiB limit. Utility shutdown uses bounded 30-second
pg_ctl waits and a 40-second runner limit per cleanup command. Each inventory
allows at most two million entries. These bounds do not make uninterruptible
kernel I/O interruptible; a host power loss or SIGKILL requires operator recovery.
Ordinary commands drain both child streams into private bounded logs and refuse
to start if a log cannot be created. Emergency cleanup creates no logs and does
no log writes or flushes, so full disk space or exhausted inodes cannot prevent
the runner from invoking identity checks and shutdown. It still drains both
streams, enforces output/time limits and captures only stdout for identity
checks. PostgreSQL itself may need to flush data during shutdown. Metadata
capture always uses stdout only, so libpq's stderr warning that `/dev/null` is
not a plain password file cannot corrupt the catalog JSON.

## Transaction and exact filesystem effects

1. Validate source structure and compute its complete content/identity inventory.
   Atomically create `/data/postgres-migration` and fsync `/data`; an existing
   marker is never adopted. Append and fsync phase records in `journal.jsonl`.
2. Copy all source files into `postgres-migration/pg16-work` using explicit
   read/write loops. Never hardlink, reflink, clone, or start the original. Verify
   copied hashes and re-inventory the original. Only work/staging trees receive
   postgres ownership and restrictive file/directory modes.
3. Verify clean PG16 control state. Replace the **work copy's** PostgreSQL
   configuration with a private-socket-only configuration. Discard copied
   includes and ALTER SYSTEM settings; disable archive/recovery commands,
   preload libraries, background workers and TCP listeners. Start the copy on
   private port 55416, inspect its catalog/locale and snapshot supported extension
   ownership/dependencies privately, then stop it.
4. Exclusively create `/data/postgres17-staging`, initialize it with matching
   locale and checksums, and configure it for the same private socket directory
   at `postgres-migration/socket`, port 55417.
5. Execute PG17 `pg_upgrade --copy --jobs=1 --retain --check`, then
   `pg_upgrade --copy --jobs=1 --retain`. Both point `--old-datadir` at the work
   copy, never `/data/postgres`. No `--link`, `--clone`, or `--no-sync` is used.
6. Check clean target control state/checksums. Start staging on the private socket
   and verify/restore extension ownership before running
   `vacuumdb --all --analyze-in-stages --jobs=1` through that socket.
   Compare database identities, owners, locales and connection flags, and
   postgres/custom-role identities and privilege flags with the work cluster.
   Stop staging and verify both temporary clusters are cleanly shut down.
7. Restore PG17's initdb-generated production configuration; migration-only
   data/socket paths must not enter normal startup. The normal addon init then
   writes its authentication/port settings and synchronizes the Odoo role.
   Flush every target file and directory. Re-inventory the untouched original;
   any content/ownership/mode/identity change prevents cutover.
8. Durably journal intent, then no-clobber rename `/data/postgres` to
   `/data/postgres16-preserved`; fsync `/data`. No-clobber rename staging to
   `/data/postgres`; fsync `/data` again. The marker remains present between
   renames. Neither retained nor active target directories may be overwritten.
9. After the durable cutover and final process checks, journal completion and
   no-clobber rename the marker to `/data/postgres-migration-completed`, followed
   by parent fsync. That archived name does not block normal PG17 startup.

Success retains **both** the original PG16 directory and the PG16 work copy in
the completed evidence directory. It also retains private logs and a source
inventory. No source, temporary tree, rollback image or backup is deleted. This
uses cumulative space after cutover; do not budget as though work is removed.
Odoo configuration, addon options and filestore paths outside `postgres` are
neither read nor modified by this primitive.

## Failure, recovery, and limits

Before cutover, errors leave the original at `/data/postgres`. After the first
rename it is at `/data/postgres16-preserved`. A crash between renames leaves the
active path missing but the marker present, so init must refuse rather than
create a new database. A crash after activation but before evidence archival
also leaves the marker and requires review. Once the final archival commit is
durable, the transaction is complete and PG17 startup is allowed.

Work/staging are preserved on failure, **not reverted to their pre-command
bytes**: PostgreSQL necessarily writes into its working copy. Error handling
attempts fast, then immediate shutdown only for a postmaster whose PID file,
same-UID `/proc` executable and exact `-D` argument match a directory created by
this attempt. It never sends shutdown to the original. Cleanup failure leaves
the marker and reports that operator recovery is required. SIGKILL or a power
loss cannot execute cleanup; the next invocation refuses the existing marker.
There is no resume, automatic retry, marker removal, or automatic rollback path.

Operators must first establish that all temporary postmasters have stopped,
inspect the journal and directory layout, and retain evidence. Restoring the
old addon requires the original PG16 data and matching Odoo/filestore backup.
Once PG17/Odoo has accepted new writes, reverting to the old snapshot loses those
writes unless a separate reconciliation plan is used. Never run PG16 binaries
against the PG17 active directory or execute pg_upgrade's generated deletion
script against retained recovery data.

The configuration isolation prevents inherited startup hooks and network
listeners; it is not a sandbox for untrusted extensions or database functions.
`pg_upgrade`, catalog comparison and statistics rebuilding do not prove business
data equivalence, attachment integrity, application compatibility, independent
backup location, or actual rollback recoverability. Those checks belong to the
operator's real runtime validation and backup rehearsal.

## Focused validation

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider \
  odoo18ce/tests/test_postgres_migrate.py
```

The suite uses tiny synthetic files and fake PostgreSQL command responses to
exercise real filesystem copying, durable markers, no-clobber renames, catalog
checks, failure retention, environment filtering and child cleanup. A separate
same-UID subprocess test covers `/proc` identity access. These are unit tests,
not evidence of an actual PostgreSQL conversion. Rename-boundary tests inject
operation failures; they do not simulate filesystem behavior during power loss.
The actual helper ran on 2026-12-03 in a network-isolated container on
woowtechshowha, using the installed 0.4.2 image and checksum-verified PG17.12
tools. The fixture in `tests/in_image/pg16_upgrade_startup.py` exercised a
root-owned restored PG16 cluster, ordinary table inheritance, a PL/pgSQL trigger,
sequences, pg_trgm, JSONB/numeric values and an attachment with real file bytes.
Conversion and before/after fingerprints completed in 18.6 seconds; the reports
matched with no differences. The original cluster retained its root ownership
and content hash after PG17 started:
`9733acf8cdceebaf5ec3bd48babf48233a29793d6cf6c9c4dbcc9e921e938051`.
The helper baseline tested in that run, before the later emergency-cleanup
logging fix, has SHA256
`2434e2a631f4fa821e1a46ca65d12cd5a944c1ae65f1088075eafb07da1eec81`.
This small-fixture duration is not an estimate for the six real databases.

The live source's six databases passed read-only metadata compatibility checks:
2,839 ordinary tables and 2,085 sequences in total, including Odoo's ir_actions
inheritance and existing triggers. This was not a quiescent data snapshot,
application-level check or migration of those databases. The actual service
remained on PG16. Full candidate-image upgrade, independent real-backup restore,
Supervisor recovery and actual cutover are separate gates.

CI runs the fixture with the built candidate and fingerprint tool, then the
existing full 0.4.2-to-candidate Odoo upgrade test with its seeded record,
filestore attachment and module validation. Adding that job does not establish
a passing CI run; its actual results must be checked before release.

The initial integrated commit `c00a00b` passed
[CI run 47029888682](https://github.com/WOOWTECH/Woow_ha_odoo/actions/runs/47029888682).
Its amd64 job completed the cold-copy fixture, native-restore ownership startup
check, and actual 0.4.2-to-0.4.14 image upgrade. Odoo login, the seeded partner,
filestore attachment, a committed write/read and all twelve seeded modules
passed verification. This run used a mock Supervisor and synthetic Odoo data;
it did not upgrade the actual HAOS addon. The Store comparison skipped the
version transition because that run's original PR base already had 0.4.14.
The PR now targets main, so subsequent commits must also pass the full release
comparison and aarch64 build. Later cleanup changes require their own CI result.

PostgreSQL's command contract is documented at
<https://www.postgresql.org/docs/17/pgupgrade.html>.

### Real backup rehearsal findings on 2026-12-03

The complete earlier candidate passed CI run 47031712139, including both
0.4.2 and 0.4.13 upgrade paths. A protected native cold backup of woowtechshow
was then independently copied, authenticated/decrypted and compared against
the stopped source. Its 20,847 included files matched; declared cache/log/session
exclusions were accounted for. The original service was resumed on PG16.

The actual six-database restore converted in 164.88 seconds in an isolated
container. Full comparison found 2,839 tables / 257,457 rows, all sequences and
2,701 attachment references unchanged, but exposed two gaps in the synthetic
fixture: four pg_trgm owners changed from the Odoo role to postgres, and the
deparser changed constant varchar ARRAY-to-text casts in 50 SQL definitions.
The owner repair recreated 62 dependent indexes on this isolated target and
verified their metadata; fingerprint v3 narrowly recognizes the equivalent
array-cast forms. Fresh v3 captures then matched all six databases and files.
The preserved PG16 content/mode/ownership/inodes remained intact; renaming its
root directory necessarily changes that directory's ctime.

The updated automatic helper subsequently passed a real synthetic conversion
with a non-superuser extension owner, dependent GIN index, CHECK/partial-index/
view array casts, inherited table, trigger and attachment. It used the verified
candidate runtime with these updated scripts staged separately. This is not a
claim that the updated release image or actual service has been upgraded.
Odoo application acceptance, native Supervisor recovery, the new commit's CI
and a fresh cutover backup remain separate gates. The real source is still
0.4.2 / PG16.15 at this evidence point.
