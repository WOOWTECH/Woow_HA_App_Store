# PostgreSQL 17 vector and locale runtime

The candidate provides pgvector 0.8.7 and `en_US.utf8` for logical restores.
It does not bootstrap extensions, alter existing databases, or change the
default locale of a new add-on cluster. Logical restore orchestration must
bootstrap an untrusted extension separately from the unprivileged dump
restore, preserving the required extension version, schema and owner.

## Supply chain checked on 2026-12-03

- Official upstream: <https://github.com/pgvector/pgvector>.
- Official tag `v0.8.7` resolves to
  `f37c13f68b57d2c3472b2214fbcff699d6d34876`.
- Official announcement:
  <https://www.postgresql.org/about/news/pgvector-087-released-3392/>.
- Binary supplier: PGDG, `https://apt.postgresql.org/pub/repos/apt/`,
  suite `bookworm-pgdg`, source package `pgvector`, binary package
  `postgresql-17-pgvector=0.8.7-1.pgdg12+2`.
- `InRelease` was verified with the PostgreSQL repository key fingerprint
  `B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8`, obtained from
  <https://www.postgresql.org/media/keys/ACCC4CF8.asc>.
  Its SHA-256 was
  `99013b48d12ac1d74476ee5238d1dd06fbb7dac05b60a68fbe4f80dbd7a9dd9a`.
- Both architecture indexes were checked against that signed release; each
  downloaded `.deb` matched its index's size and SHA-256. The immutable
  checksums used by the build are in `pgvector-packages.sha256`.
- amd64 package size: 273432 bytes; arm64 package size: 243232 bytes.
  Both depend on `postgresql-17 (>> 17.12)`. The existing pinned
  `17.12-1.pgdg12+1` satisfies that Debian version relation.
- The source deployment's `vector.so`, `vector.control` and
  `vector--0.8.7.sql` matched the official amd64 package byte for byte.
  Deployment identities and database metadata are retained in private
  operator evidence, not this repository.

APT verifies its repository metadata at build time. Before installation,
the downloaded package must also match the committed architecture-specific
checksum. No third-party binary mirror, version relabeling or runtime
package installation is used. `localedef` generates `en_US.UTF-8` from the
distribution's `locales` package; `locale -a` exposes it as `en_US.utf8`.

## Compatibility scope

The image test creates synthetic vector data and both index types under an
application role, with the extension bootstrapped as postgres in `public`.
It verifies `0.8.7`, the untrusted/superuser-required extension metadata,
the database's original libc/UTF8 locale, and data/index usability after a
clean stop and restart. CI also exercises the unchanged cold PG16 migration
and real Odoo upgrade hooks from both 0.4.2 and 0.4.14.

The existing PG16 migrator's supported-extension contract is unchanged.
This does not add PG16 vector migration support or prove a customer backup
restore. Candidate builds do not publish a release or update a running HA
installation; the add-on version remains 0.4.14 pending a separate release.
