# Native Supervisor synthetic backup and restore on isolated HAOS

On 2026-12-02, the team started a new, disposable HAOS VM on the WOOW k3s
KubeVirt installation. The guest had no network interface or vsock, no
customer disk, no host bind mount, and no guest service exposed. KubeVirt's
admitted VMI showed `autoattachPodInterface: false` and no networks or
interfaces. Guest inspection showed only loopback and Docker's internal
bridges/veths and no default route. The virt-launcher pod does have a cluster
network and the Kubernetes console is an administrative channel: this is not a
security boundary against cluster administrators or the hypervisor.

The image was the official full HAOS 18.4 OVA QCOW2 with preloaded Home
Assistant components, release `stable-7b5dd7264144d0965882290b9d2ae8b529672af9`.
Its published `SHA256SUMS` was verified with Sigstore cosign using the official
GitHub Actions issuer and exact workflow identity; the downloaded QCOW2 XZ
matched SHA-256 `edf809ff03301c7732437559bce5a66354826e226fa7619e6608f0b687ac63c9`.
The image was checked and converted to a fresh sparse 32 GiB raw disk. The
running guest reported HAOS 18.4 and Supervisor 2026.11.0. This differs from
HAOS 18.1 used by existing platform VMs and does not validate their versions.

A new local addon `local_pg17_backup_synthetic` had no shared-folder maps and
used `backup: cold`. Its startup created only `/data/synthetic-marker` with
`synthetic-before-backup`. The addon image was derived solely from the HAOS
full image's preloaded `amd64-hassio-cli:2026.10.1`; to serve it offline, a
small read-only test registry bound only to guest `127.0.0.1:5000`. The guest
has no external NIC. Supervisor installation required temporarily ignoring
`internet_host`. All ignored job conditions were reset after installation.
This bypass is for the disposable offline laboratory only, not an instruction
for a real installation.

1. Start the synthetic addon and verify the original marker.
2. `ha backups new --app local_pg17_backup_synthetic --name pg17-synthetic-cold --filename pg17-synthetic-cold.tar` returned slug `3896a3a3` and job `697504abd3964606a32fcb2e1a6990c4`. Querying Supervisor's job manager showed `done: true`, progress 100 and no errors; backup information showed type partial, only the synthetic addon, and no selected folders. The addon returned to `started`.
3. A second copy of the 10,240-byte archive was made on the same test disk. Both had SHA-256 `1e4aac0ff7a6c0d098bc20aacae173816ef80fe26c15be16cd683c09753aba56`. This is not an independent failure domain. The live synthetic marker was then changed to `synthetic-after-backup`.
4. The first partial restore was refused because Supervisor had no internet. In this disposable guest only, `internet_host` and `internet_system` checks were temporarily ignored, then `ha backups restore 3896a3a3 --homeassistant=false --app local_pg17_backup_synthetic` returned job `5830b605e503466d9a9ceb34d712efd6`. The completed job and child jobs reported no errors. The marker was again `synthetic-before-backup`, the addon was `started`, and both archive hashes remained identical. `ha jobs reset` was run and `ignore_conditions: []` confirmed.

The partial backup and restore job trees also reported Supervisor configuration
backup/restore steps. A selective addon restore must therefore not be assumed
to touch only its addon data. These commands were run on a disposable HAOS VM,
not the existing HAOS installation. The VM is retained for continued work.

This is **native Supervisor backup and restore**, but the addon was a simple
synthetic fixture on the same VM. No Odoo database, file attachment, separate
VM, production backup, encrypted backup, shared folder, PG upgrade or failure
injection was involved. A successful CLI submission alone is not evidence of
completion: inspect the job result and data after restart. Before relying on a
real backup, test an independent restore and all data dependencies in a
suitable isolated environment. No user-facing auto-upgrade is enabled.

After the session restart, the VM was independently inspected read-only on
2026-12-02. The Supervisor job list still reported both jobs and their child
jobs done at 100% with no errors, `ignore_conditions: []`, and the synthetic
addon in `started` state. Its marker still read `synthetic-before-backup`.
The guest root filesystem had 24.3 GiB free. The separately prepared 8 GiB
synthetic image PVC contained a 782 MiB `disk.img`; its contents and identity
were not established by this check and it was not attached to the VM. The
temporary read-only PVC inspection pod was removed.

In a later stop-before-backup investigation, the same synthetic addon was
stopped using Supervisor and the command reported success. Supervisor then
reported `state: error`, and the addon container was no longer present. The
Supervisor log reported that this old fixture did not handle SIGTERM and had
exit code 143. The planned subsequent backup was **not submitted**; no
conclusion can be drawn about cold backup behavior for an already-stopped
Odoo addon. The synthetic addon was left stopped for investigation and the
existing backup retained. This is not an observation of the real Odoo addon.
Read-only inspection of the installed Supervisor 2026.11.0 source showed that
its Docker monitor classifies a nonzero exit as `ContainerState.FAILED`, and
the app state derives `ERROR` from that classification. This matches the
observed exit 143 and error state; it is not proof about Odoo shutdown.

The prepared image PVC was subsequently inspected without attaching it to the
VM. Its `disk.img` is a gzip-compressed container image archive, not an Odoo
database backup. Its 819,536,986 bytes have SHA-256
`d823d284424105729295c77306003ee8482534a2295665c727c1baa560c25f9c`.
The OCI image config digest matches the previously tested local Odoo image
`sha256:8cc89a1e86186c7175095b1002803fa1eba9c65e450833fa3330cd90c9456da4`;
its labels identify Odoo 0.4.2 and Linux amd64. Blob digests were checked.
The preparation provenance and every image layer's contents have not been
independently verified; at that point the archive had not been loaded into the guest.

### Real Odoo on a synthetic Supervisor fixture (2026-12-02)

In the same isolated VM, the team made a separate 2 GiB test PVC containing
the previously described 819,536,986-byte compressed image archive. Hotplug
dry-run was refused because the cluster feature gate was disabled; the test
VM was stopped and a read-only virtio disk was attached instead. In the guest
the disk serial matched, `/sys/block/vdb/ro` was `1`, and the SHA-256 of the
archive bytes matched `d823d284424105729295c77306003ee8482534a2295665c727c1baa560c25f9c`.
Docker loaded an image with ID `sha256:7ed4cf2b0324064a21dbdfb22d3e43383fcbc7b7949b654e102705b39e551706`;
although that ID differs from the source image ID, all seven RootFS diff IDs
matched and Docker's JSON `Config` SHA-256 matched
`a41bd1236e8d809db294b34e7c115c8d58845ad4e2de2e5111edb4ba6ea3ae53`.
The image reported PostgreSQL 16.15. A loopback-only test registry and a
local addon definition based on upstream 0.4.2 were used. Supervisor install
temporarily ignored `internet_host` in this offline VM; job conditions were
reset. No real application, backup or credentials were used.

The new `local_pg17_odoo_042` addon became healthy. A newly created
`pg17_synthetic` database was initialized with real Odoo 18 base, one ORM
partner and one real ORM filestore attachment. Synthetic markers were also
created in the mapped share and app configuration. After stopping the addon,
PG16 `pg_controldata` reported `shut down`. Supervisor backup `9c7c8229`
selected the addon and `share`; job `00aad2d363f44f19a20f91a6d263edcd`
and its children completed with no errors, and the addon remained stopped.
The 14,233,600-byte archive and a separate copy both had SHA-256
`97f6e66a1c405c0ed91da7e7e30bc4f00ff527e35e173222a9036b5702dc3a46`.
Both copies are on the same VM disk and are **not** independent storage.

The test then started Odoo, changed the synthetic partner, attachment and
both markers, stopped the addon, and submitted a Supervisor partial restore
selecting the addon and share. In this offline VM `internet_host` and
`internet_system` were temporarily ignored and then reset. Restore job
`31f6805f2fed4ea3a683af67d3394d22` and all children completed without
errors; Supervisor configuration was also restored. The share and addon
configuration markers matched their pre-backup hashes.

**Important failure:** Supervisor restored the PG16 files as root. Odoo 0.4.2
then failed to start with permission denied on `postmaster.pid`. Only in the
synthetic test VM, the cluster ownership was manually repaired to its
postgres UID/GID and mode 0700. Odoo then became healthy, and its ORM read
the original partner and attachment bytes successfully. Thus the native
backup/restore and synthetic data were validated, but 0.4.2 did **not**
automatically recover after native restore. This did not test Odoo 0.4.13,
automatic PG17 upgrade, truly independent storage, customer modules/data,
failure injection during restore, or restoration on a second VM. Do not use
this evidence to authorize a real upgrade.

### Supervisor-restored synthetic Odoo PG16 → PG17 (2026-12-02)

The restored Odoo was stopped again and its backup hash rechecked. A separate
48,793,600-byte read-only tools disk was prepared and copied into the offline
test VM. Its SHA-256 was
`f9465a92f28d44f9c08f00c0e10c61f615d8f91bbecc3a2e3aeab94ec7dad2ff`
at source, PVC and in the guest. The VM was restarted to attach it without
altering cluster-wide hotplug settings; both transfer disks were read-only in
the guest. The addon remained stopped and its PG16 control data reported
`shut down`.

The operator copied the Supervisor-restored PG16 cluster and synthetic
filestore into a separate test directory; the original addon data and both
backup files were retained. A Docker container based on the same Odoo 0.4.2
image ran with `--network none`, a read-only root, dropped capabilities,
2 GiB memory, 1.5 CPUs and a 160 PID limit. Only this new test directory and
the read-only PG17 tools were mounted. The copy's PG16 authentication was
changed to trust only for this private test. PG16.15 and a new PG17.12 were
started on distinct container-local loopback ports. The actual
`pg16_to_pg17_logical.py` completed with exit 0, reporting 2 roles and 3
databases, no cutover, and a retained bootstrap role.

Odoo 18 from the image connected to the migrated PG17 database and read the
original synthetic partner and attachment using ORM (`PG17_ODOO_VERIFY_EXIT=0`).
The target reported PostgreSQL 17.12 and one expected partner. Both PG
servers were cleanly stopped, the test container removed, and the synthetic
addon remained stopped. The two native archive hashes still matched. The
retained migration directory occupied about 154 MiB; the test VM had about
17 GiB available. The SQL dump and bootstrap role are retained and must not
be treated as a production-ready upgrade artifact.

This is a combined real Supervisor restore and real PostgreSQL migration
using synthetic Odoo 0.4.2 data, followed by an Odoo ORM read. It does not
prove automatic addon upgrade, Supervisor-driven migration, rollback after
target writes, live or customer data safety, Odoo 0.4.13, all addons or ARM.
The archived backups and test copy remain in one VM storage failure domain.

### Supervisor starts migrated PG17 synthetic Odoo (2026-12-03)

In the same isolated HAOS 18.4 VM, a **test-only overlay image** was built
offline from the 0.4.2 image above plus the staged PG17.12 binaries and the
draft branch's PostgreSQL initialization, service and layout-guard scripts.
It is not the full draft image or a released addon. The overlay archive's
source scripts had SHA-256
`ee59857a0a2c2765fb73755d041ac78b7e50be10cc061f310d267c4925482d8e`;
the resulting image ID was
`sha256:383fd7b3fb90408ee2f3d8ebbcad862a53a849d4605b979013c5fa4809c904c7`.
A separate local addon `local_pg17_odoo_17lab92de` and loopback-only registry
were created in that disposable VM; no existing addon was overwritten. Its
data were copies of the synthetic Supervisor-restored source and migrated
PG17 cluster above; the PG16 source, migration target and backup were retained.
The test addon's randomly generated credentials were confined to the VM.

Supervisor started the test addon, which became healthy, and `SHOW
server_version` returned 17.12. Odoo ORM read the expected synthetic contact
and real attachment. The test wrote a synthetic contact comment, restarted
the addon through Supervisor, and checked the same contact, persisted comment
and attachment with Odoo ORM; the verification exited 0. The first assertion
incorrectly expected plain text although Odoo stored the HTML field as
`<p>...</p>`; querying the synthetic row and correcting the expected format
made the independent verification pass. Both original native backup copies
retained SHA-256 `97f6e66a1c405c0ed91da7e7e30bc4f00ff527e35e173222a9036b5702dc3a46`.
The two synthetic addons and temporary registry were then stopped; test data
and images were retained. Supervisor ignored-job conditions were reset to `[]`.
The VM had 12.4 GiB free; both archive copies still occupy the same fault
domain. PG17 accepted a write, so its old PG16 counterpart is stale and must
not be treated as an automatic rollback target.

This proves startup and restart for an isolated, manually assembled 0.4.2
overlay with synthetic data after manual migration. It does **not** validate
the complete candidate image, a 0.4.13-to-17 upgrade, automatic migration,
independent backup, failure recovery, external writers, customer addons, ARM,
or production release readiness. The existing production addon was not touched.

The operator then simulated the restore-ownership problem on this **test-only
PG17 copy**: after verifying the addon was stopped, the cluster was PG17 and
had no postmaster PID or init marker, its files were assigned to root. On
Supervisor start, the draft initialization script repaired the cluster root
and contents to postgres UID/GID 100:102. The addon became healthy, and the
same Odoo ORM test re-read the written comment and attachment successfully.
The addon was stopped again. This tests the draft initialization script against
a simulated ownership change; it is not a native Supervisor PG17 restore nor
an end-to-end automatic PG16 upgrade or a test of the full release image.

### Cross-node synthetic restore with Odoo ORM (2026-12-03)

The synthetic Supervisor backup `pg17-odoo-cold-7f2a.tar` was copied from the
isolated HAOS VM on `ubuntuserver-z0v3w` to a local-path PVC on the distinct
node `ubuntuserver-31zix`. The source and the complete 14,233,600-byte copy
both had SHA-256
`97f6e66a1c405c0ed91da7e7e30bc4f00ff527e35e173222a9036b5702dc3a46`.
Two initial transfers were truncated and failed verification; their partial
files remain separate from `pg17-odoo-cold-7f2a-verified.tar` and must never
be used as backups.

On `ubuntuserver-31zix`, pod `pg17-remote-orm-d4f6` used image
`ghcr.io/woowtech/woow-ha-odoo-amd64@sha256:e5e532d47960965213934b44eeb23aba46aeb7d6d1ce9578334ddd99fba9ad49`,
a non-root UID, read-only root and backup volume, no service-account token,
a disposable 512 MiB work volume and a deny-all NetworkPolicy. NetworkPolicy
enforcement was not independently verified. The fixed-input synthetic test
script `tests/in_image/pg16_cross_node_orm_lab.py` (SHA-256
`8fce465902512ac8f9b817c2d7b7f0e778805968b9854f03c206455ff6a44a8a`)
verified the backup digest, extracted a fresh copy, started PG16 on a private
Unix socket and used actual Odoo ORM to verify the synthetic partner and raw
attachment. It changed authentication to trust only in its extracted test
copy and stopped PG16 before exiting. Both `CROSS_NODE_ODOO_ORM_ATTACHMENT_PASS`
and `CROSS_NODE_PG16_BACKUP_RESTORE_PARTNER_ATTACHMENT_PASS` were printed;
the pod exited 0. Earlier attempts failed due to a non-writable temporary
directory and a nonexistent addon path; both were corrected in the final test.

This is a test-only script for the exact synthetic archive and disposable pod,
not a general or safe restore tool for customer backups. The test did not run
Supervisor on the destination, verify custom addons or prove separate sites,
power, access controls, encryption or production backup readiness. The
restored database and attachment are synthetic. Existing services and source
backups were not modified by the test.

### PG17 native Supervisor restore and direct SSH HAOS tests (2026-12-03)

On the disposable no-external-network HAOS VM, the previously migrated
synthetic PG17 addon `local_pg17_odoo_17lab92de` was stopped and backed up
with its share folder by Supervisor 2026.11.0. Backup `d0b20ece`, job
`e8f6b8cd21bd43e0bd02d56d667ee089`, and their returned child jobs completed
without errors. Its 12,134,400-byte archive had SHA-256
`ae426726ce57b452f8844dd39306e5ac3e67dfeafefc973e8df9faa0b526809f`.
After a synthetic post-backup marker was added, a partial addon-only restore
`bf3e34c811ce42a99d468b22eb9d45a8` completed without errors and removed the
marker. The disconnected test VM temporarily ignored `internet_host` and
`internet_system` and then reset job conditions to `[]`. Supervisor also
restored its own configuration. The restored cluster was root-owned; the
test-only PG17 overlay repaired ownership automatically. Supervisor then
started the addon healthy on PG17.12, and Odoo ORM verified the synthetic
partner, prior comment and attachment. The addon was stopped and the archive
hash was unchanged. This is an actual native PG17 addon restore using synthetic
data, not an automatic PG16-to-PG17 upgrade; share was backed up but not
restored in this test. The archive is not an independently stored backup.

Separately, using SSH to the user-designated HAOS, the PG16→17 offline harness
ran in a fresh no-network, read-only-root container with no host mounts,
1.5 GiB memory, one CPU and a private 1 GiB tmpfs. The local Odoo image ID was
`sha256:8cc89a1e86186c7175095b1002803fa1eba9c65e450833fa3330cd90c9456da4`;
PG17 tools archive SHA-256 was
`f9465a92f28d44f9c08f00c0e10c61f615d8f91bbecc3a2e3aeab94ec7dad2ff`.
The command exited 0 with `PASS: helper failure + dirty target; migration data;
interrupted cutover; PG17 write blocks rollback`. The test used synthetic
data, not Supervisor, Odoo or customer files. The container was independently
confirmed removed, and the existing Odoo remained running with its original
`2026-11-24T09:06:05.471914003Z` start time. Automatic upgrade, continuous
fencing, independently recoverable production backup and the actual 0.4.13
upgrade gate still require implementation and validation.
