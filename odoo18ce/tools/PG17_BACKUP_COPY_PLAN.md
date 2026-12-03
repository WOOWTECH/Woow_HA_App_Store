# PG16 → PG17: verified artifacts and future backup-copy laboratory

This document prepares a future controlled exercise. No HA host, Supervisor,
customer addon or real backup is accessed by these commands. The included
script accepts no database or backup path; its smoke test creates only a new
synthetic cluster. This is not a production migration or restore procedure.

## What the earlier synthetic test actually used

The 2026-12-02 local run used PGDG's Ubuntu 24.04 amd64
`postgresql-17_17.12-1.pgdg24.04+1_amd64.deb`, downloaded from
`https://apt.postgresql.org/pub/repos/apt/pool/main/p/postgresql-17/`. Its
SHA-256 is `b514c145a5bab6a984ffb9c457f590fce79d574a68e7b8672c6511030f803428`.
That initial download compared a hash from the HTTPS package index but did
not verify the index's signature. A subsequent signed-index verification
matched that package hash, and the old and newly extracted `postgres`,
`initdb` and `pg_controldata` files have matching SHA-256 values. This is
retrospective evidence; it does not establish that the original run verified
the signature at the time.

The previous test set `LD_LIBRARY_PATH` to a separate PG16 test environment
to obtain `libpq.so.5`. That enabled the synthetic run, but is not a valid
dependency solution for this package: its metadata requires `libpq5 >= 17`.
The new proof uses the signed PGDG `libpq5 18.7-1.pgdg24.04+2` plus signed
`postgresql-client-17 17.12-1.pgdg24.04+1`. It does not certify the host's
other libraries or prove ABI compatibility with a different OS.

An earlier isolated Kubernetes experiment recorded the private image
`jcr-prod.woowtech.io/woow-paas-docker-local/paas-postgres:17.12-20261123.0013`
with digest `sha256:47a1daf88f22bca5121d111d48be2e064e0d31877c21cfc9e8ef79fc76657e69`.
This is a historical identifier from the local laboratory setup, not an
independently verified image, signature, SBOM, registry availability, or
permission to pull it onto HA. No image or registry was contacted in this
exercise. A digest identifies bytes; a trusted builder, signature or other
independent provenance must also be established before an image is proposed.

## Verifiable local artifacts

`pg17_verified_lab.py` is standard-library Python plus `gpg`, `gpgv`,
`dpkg-deb`, and, for the smoke test, `ldd`. It uses no `sudo`, apt install,
Docker, HA API, or user-provided database path. For each fixed suite and
amd64, it downloads only the PostgreSQL key and PGDG `InRelease`, index and
three pinned `.deb` files. It checks the primary key fingerprint
`B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8`, verifies `InRelease` with
`gpgv`, checks its signed SHA-256 for `Packages.gz`, and requires each exact
package/version/path/hash in that index. The online index must be recent;
offline mode verifies saved signatures and hashes but deliberately permits
historical metadata. Neither establishes current vulnerability status or
detects a later key revocation while offline.

Package files and signed metadata are saved under the new private output's
`evidence/`; `manifest.json` records hashes and declared dependencies.
The script extracts the verified packages without running maintainer scripts.
It is not a dependency solver or a complete, reproducible OS image. A failed
run may leave a partial output; discard it from consideration. If the pinned
versions disappear from the current signed index, the online run fails closed;
replay a previously retained evidence bundle or independently re-research and
review new pins. A key change also fails closed and needs independent review.

On an unprivileged Ubuntu 24.04 amd64 machine, with network access only to the
two official domains and a short, **nonexistent** output path:

```sh
python3 odoo18ce/tools/pg17_verified_lab.py \
  --suite noble-pgdg --output /tmp/pg17-proof-new --smoke
```

The smoke test checks dynamic dependencies, creates a fresh synthetic PG17
inside that output, listens on a private Unix socket with TCP disabled, writes
and reads a synthetic row, then requests a clean shutdown. It leaves the
synthetic `pg_dumpall` output, checks the clean shutdown with
`pg_controldata`, and leaves the private directory for inspection. An uncatchable process
kill can leave a synthetic server or files behind; investigate the output and
the test-owned process rather than deleting arbitrary processes or directories.
The private socket is not a security boundary against other processes with the
same host user. No untrusted or real SQL is loaded.

Revalidate the saved evidence with **no network**, writing a separate new
output (use a different pathname for every run):

```sh
python3 odoo18ce/tools/pg17_verified_lab.py \
  --suite noble-pgdg --offline-bundle /tmp/pg17-proof-new/evidence \
  --output /tmp/pg17-proof-replay --smoke
```

For the addon draft's Debian Bookworm package, obtain and verify artifacts
without starting a server:

```sh
python3 odoo18ce/tools/pg17_verified_lab.py \
  --suite bookworm-pgdg --output /tmp/pg17-bookworm-proof
```

The Bookworm server package is `17.12-1.pgdg12+1`, SHA-256
`40b74e0b676bab321b3d41acf7d5bed9a34ade59ac640b3e24c2fa87905e2ffd`;
the draft Dockerfile pins that package version. This proves neither the
Dockerfile's built image digest nor the actual customer's installed image.
The current Ubuntu host lacks Bookworm's `libldap-2.5.so.0` and ICU 72, so
this script refuses the Bookworm smoke test here. Do not copy the Ubuntu
executable into a Bookworm addon or assume package extraction produces a
portable image. Build an independently isolated, versioned Bookworm runtime
with its full verified dependency closure, extensions and architecture; pin
and verify the resulting image and its provenance before any future exercise.

Ubuntu PG17's declared dependencies include glibc >= 2.38, ICU 74, LDAP 2.6,
OpenSSL 3, `libpq5 >= 17`, LZ4, Zstandard, PAM, GSSAPI, libxml2 and systemd
libraries; the client also needs readline and `libpq5 >= 17.12`. Some packages
such as LLVM and PostgreSQL common/client packages are declared dependencies
even when a particular binary's `ldd` does not load them. The smoke test uses
the verified extracted libpq and the host's remaining libraries, not a sealed
runtime. `ldd.txt` records the resolved libraries for this host. Extension
libraries, collations, locales, timezone data, system architecture and Odoo
modules need their own compatibility checks.

## Future controlled backup-copy validation: prerequisites and sequence

The following are design requirements, not commands performed by this work:

1. Establish the exact source addon/image and PostgreSQL 16 build, architecture,
   locale, extensions, tablespaces, filestore, external addon paths and backup
   exclusions. Obtain a complete cold, consistent backup including application
   data and required shared files, and separately verify an independent backup
   and its actual restore. A SHA-256 match or a preserved PG16 directory alone
   is not a verified recoverable backup.
2. Use a disposable isolated host or VM with no route, mounts, credentials,
   APIs or network path to HA, customer services or shared storage. Disable
   outgoing mail, webhooks, schedulers, cron and automatic module updates.
   Handle copied secrets and personal data under the applicable access and
   retention policy. Sanitizing a copy can alter the system under test, so
   record any changes and their impact on validity.
3. Keep the independently verified backup immutable. Restore only to a new
   isolated destination, take a separate immutable baseline and run all
   PostgreSQL/Odoo tests on further disposable copies. PostgreSQL startup,
   including recovery after a crash, may write even when the intended query is
   read-only. Never mount the only baseline read-write or connect it to the
   existing addon. Verify actual Supervisor restore semantics separately in an
   isolated HA instance; a handcrafted tar extraction is not equivalent.
4. In the isolated copy, verify PG16 starts with the matching PG16 binaries,
   data and attachments, then test a separately provisioned PG17 target and
   logical migration under the documented laboratory constraints. Source SQL
   and extensions can execute code chosen by the source superuser; only treat
   a source as trusted inside a suitable sandbox. Check identities, roles,
   owners, extensions, row-level application invariants and attachment hashes.
5. Inject start, migration and rename failures, including loss of the
   coordinator and lock; verify markers survive and the original baseline
   remains available. The present flock and hold coordinate only cooperating
   processes and cannot fence external writers, an older addon, Supervisor,
   or another container. No power-loss durability or concurrent-writer safety
   is established by the synthetic tests.
6. For recovery before PG17 accepts writes, demonstrate a PG16 restore from
   the independent backup as well as the experimental rollback. Once PG17 has
   accepted writes, the old PG16 tree is stale: switching back loses later
   writes unless a separately designed reconciliation or restore strategy is
   proven. Do not release the hold or promote any result automatically.

Primary references: [PGDG APT instructions and key](https://wiki.postgresql.org/wiki/Apt),
[PostgreSQL 17 pg_upgrade safety guidance](https://www.postgresql.org/docs/17/pgupgrade.html),
and [Supervisor backup implementation](https://github.com/home-assistant/supervisor/blob/main/supervisor/backups/backup.py).
