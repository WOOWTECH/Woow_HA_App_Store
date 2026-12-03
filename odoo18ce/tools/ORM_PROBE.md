# Experimental Odoo ORM probe: execution disabled

`pg17_orm_probe.py` is a laboratory draft. **The ORM execution gate is closed
unconditionally:** every worker that reaches it returns `safety` without
connecting to PostgreSQL, importing Odoo, loading addons, or reading records.
There is no configuration or environment override. The CLI therefore cannot
produce an ORM success result in this revision. It is not installed in the
addon, an upgrade hook, or PaaS acceptance. Do not use it on customer data.

## Why the gate is closed

`role_preflight(cursor)` is a testable, conservative SQL check retained for
future development, not an authorization decision and not invoked by the CLI.
It examines all schema CREATE grants and application relations outside the
exact `pg_catalog` and `information_schema` namespaces, including names such as
`pgdata`. It checks table writes, column-level INSERT/UPDATE, sequence writes,
role attributes and memberships, database ownership and CREATE. It also
flags executable `SECURITY DEFINER` or volatile functions outside
`pg_catalog`, including privileges inherited from PUBLIC. This last check is
intentionally conservative and can refuse harmless functions. It does not
revoke or modify privileges. It does not enumerate every possible side effect
or prove role safety: for example, system functions, system views, TEMP,
functions with misleading volatility declarations, nested functions,
extensions, and external code require separate consideration.

A synthetic PG17 test demonstrates that a function declared `IMMUTABLE
SECURITY INVOKER` can take an advisory lock even in a read-only transaction.
Consequently neither the absence of flagged functions nor a read-only
transaction proves harmless execution. Odoo registry loading runs Python addon
code, which may use other connections or Unix sockets, write files, or bypass
an Odoo cursor guard. Addon and database code may read sensitive data; the
intended ORM identity used Odoo's superuser ID. Do not reopen the gate without
an independently reviewed isolation design, stronger privilege controls and
synthetic adversarial evidence for the exact runtime and module set.

## Output and isolation limits

The disabled CLI retains its input validation, namespace/capability checks,
seccomp worker filter, timeout, process-group cleanup, suppressed worker
stdout/stderr and aggregate-only categories. It reads database names and
credentials from stdin and never puts them in command-line arguments. Output
reveals requested and checked database counts and aggregate outcomes. It may
also refuse before starting a worker. Do not treat suppression of this tool's
output as protection against logs, process inspection, filesystem writes,
core dumps or output from any other process. Restrict access to input and
runtime memory; never supply customer secrets to this draft.

`--network none` does not block Unix socket connections or file writes. The
filter permits Unix sockets and cannot authenticate their destinations. If the
gate is ever reconsidered, independent containment must exclude host mounts,
host namespaces, socket proxies, runtime credentials and unintended services;
it must also control PostgreSQL and system logs, scratch files, process
inspection and teardown. A literal no-user-mount container would need PG and
its disposable data copy available inside the same private container
filesystem. PG itself can write its data directory, even with an ORM read-only
role. Retain a separate, independently restore-tested backup and fence writers;
no backup or Supervisor restore assurance is supplied by this tool.

## Synthetic tests

`tests/test_pg17_orm_role_real.py` optionally starts a fresh PG17 on a private
Unix socket and denies IP socket creation in the PG server process using
seccomp. Set `SYNTHETIC_PG17_BIN` to the directory containing `initdb` and
`postgres`, and `SYNTHETIC_PG17_LIB` to the libraries needed by those binaries;
run pytest in a Python environment with psycopg2 and pytest installed. The
test creates synthetic roles, objects and data only. It checks the `pgdata`
schema, column-level writes, callable function grants, and the misleading
function example above. Failures print synthetic identifiers only.

`tests/test_pg17_orm_probe.py` checks the unconditional gate, aggregate output,
network filter and timeout cleanup. Historical Odoo/PG synthetic success from
the earlier draft is not a success of this revision. The old Odoo integration
harness now expects `safety`; when enabled, it uses a test-only bypass of the
network namespace precheck because this host cannot create one. No complete
`--network none` container test on the target HAOS/Odoo image has been shown.
This draft does not verify real addons, attachments, Supervisor restore, Odoo
startup, upgrade readiness or PaaS acceptance.

## Separate synthetic application exercise

`tests/test_pg17_odoo_application_synthetic.py` is a separate opt-in test. It
never calls or re-enables `probe_orm`. It accepts paths to trusted runtime
artifacts, but **no database host, socket, data directory, database names,
credentials or addon paths**: the fixture always runs `initdb` in a fresh
private temporary directory, starts its own private PG17, creates its own
synthetic database and role, and deletes the directory afterwards. It refuses
an Odoo checkout unless its HEAD is exactly
`759e02af99868f9ed4bfa93d08ee7077173d92eb` and its tracked, untracked and
ignored files are clean. Only that official Odoo source tree's core addons are
used; do not point it at a customer runtime or customer addons. This check is
not a substitute for verifying the provenance and integrity of the interpreter,
Python packages, PostgreSQL binaries and Odoo checkout.

The test initializes Odoo `base` on synthetic PG17, creates one synthetic
partner, then runs `odoo-bin --stop-after-init --no-http` with zero cron
threads and a synthetic PG role granted SELECT on its application objects; it
separately reads that partner through the actual Odoo registry. PostgreSQL
default PUBLIC privileges remain, so this is not a fully SELECT-only role. It checks the role and transaction read-only
setting at read time, and verifies direct UPDATE is denied. It also injects a
missing DB, revoked SELECT (then restores it), a worker timeout with a forked
child, and PostgreSQL shutdown. Child output is limited to fixed `ok`/`error`
markers; database and Odoo process stderr is discarded. The fixture uses a PG
superuser to initialize and seed only its own synthetic cluster. The Odoo ORM
identity for the read is its superuser ID; the PG role is restricted, but
function side effects or arbitrary Python still cannot be ruled out by grants.

Run with the same `SYNTHETIC_PG17_BIN` and `SYNTHETIC_PG17_LIB` described above,
plus `SYNTHETIC_ODOO_ROOT` pointing to the clean pinned official checkout and
`SYNTHETIC_ODOO_PYTHON` pointing to a trusted Python 3.12 environment containing
Odoo's dependencies, psycopg2 and pytest:

```sh
"$SYNTHETIC_ODOO_PYTHON" -m pytest -q odoo18ce/tests/test_pg17_odoo_application_synthetic.py
```

For this development run the official Odoo 18.0 git source was checked out at
the pinned commit; dependencies followed that checkout's requirements except
`psycopg2-binary==2.9.9` replaced the source psycopg2 build and python-ldap was
not installed. PostgreSQL was Ubuntu PGDG 17.12, not the HAOS image. The PG
binaries used a local bundled libpq from psycopg2-binary 2.9.13. These are
experiment inputs, not a verified lockfile or image supply-chain attestation.

Before Python or Odoo starts, the test child installs seccomp to deny non-Unix
sockets and listeners; PostgreSQL starts with its own filter denying non-Unix
sockets and with `listen_addresses` empty. Each Odoo process has a timeout and
process-group cleanup. On this host user/network namespace creation was denied,
so there is **no filesystem, mount, PID or network namespace boundary**: Unix
socket connections and files accessible to the local user remain reachable,
and PG's Unix listener is required. Only trusted runtime code and synthetic
data are acceptable in this local test. A disposable VM or properly isolated
container with no host mounts/sockets, credentials or other processes is still
required for stronger containment, and timeout/crash cleanup must include the
whole VM/container. These results do not establish compatibility with the HAOS
image, customer addons or real backups; they do not validate Supervisor,
attachments, HTTP, business workflows, or PaaS acceptance.

### Synthetic attachment consistency extension

On 2026-12-02 this extended opt-in test was run on the user-designated HAOS
host in a new disposable container from HA Odoo image
`sha256:8cc89a1e86186c7175095b1002803fa1eba9c65e450833fa3330cd90c9456da4`.
It used PostgreSQL 17.12, image Python 3.11.2 and psycopg2 2.9.10, plus pytest
8.4.2 and an offline checkout of the pinned official Odoo source commit above.
The source Git pack and test file SHA-256 matched the local copies; the checkout
was clean. The container had `--network none`, no mounts or published ports,
2 GiB memory, 1 CPU and 200 PID limits. PostgreSQL used a private Unix socket;
the test additionally installed its seccomp restrictions. The fixture created
its own new synthetic cluster, database, partner, attachment and filestore.

**All eight tests passed in 73.95 seconds**, including application startup and
ORM read, denied writes, missing or revoked access, missing and corrupt
attachment followed by recovery, timeout cleanup and database shutdown. The
test container and host staging directory were independently confirmed absent
afterward; the existing Odoo container was running with the same StartedAt as
before. No existing Odoo data, addon mount, credentials, or real backup was
used. This is a fresh PG17 test, **not** PG16-to-PG17 data migration, true
Supervisor backup/restore, addon auto-upgrade, custom-addon or customer-data
acceptance. The test stops Odoo after initialization and does not verify HTTP or
complete business workflows; PostgreSQL role privileges have the limitations
noted above. The real-backup ORM probe remains unconditionally disabled.

The opt-in application test now creates a fixed binary `ir.attachment` linked
to its synthetic partner. On each ORM read it requires the correct partner
link, Odoo `file_size`, `checksum`, `store_fname` and raw content, and compares
the bytes read from the expected fixed synthetic filestore path. The direct
file read is bounded to the fixture's length plus one byte. It deliberately
does not derive a path from a database value. Separate synthetic cases remove
or corrupt the file, require failure, restore it, and require success. This is
important because Odoo's `_file_read` can return empty bytes when a file is
missing; successfully loading a registry or finding an attachment row alone
is not evidence that its file exists or matches.

The lightweight `tests/test_synthetic_odoo_attachment.py` checks these
invariants, including a fake-runtime exercise of the embedded ORM program. It
does not start or import Odoo or PostgreSQL and does not prove real ORM or
filestore behavior. The extended real Odoo/PG17 test was **not run** after this
change due to host resource constraints; its previous six-pass result predates
the attachment extension and must not be attributed to it.

There is still no automated PG16→PG17 Odoo+filestore test in this exercise.
The logical migration helper copies databases but not filestore, and its
loopback TCP requirement does not fit the existing Unix-only synthetic Odoo
harness as-is. A future end-to-end test needs disposable PG16 and PG17 servers,
a fenced source, a separately copied synthetic filestore, safe private network
isolation, the real Odoo test and missing/corrupt-file injection against the
restored target. It must demonstrate that PG16 source and original filestore
remain intact, and account for failed/partial target cleanup. Never use a real
backup, customer addon or the disabled real-data probe for this test. Successful
synthetic checks would still not establish backup recoverability, Supervisor
behavior or production readiness.
