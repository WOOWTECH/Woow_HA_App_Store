# Experimental Supervisor backup adapter: synthetic HAOS test

`pg17_supervisor_backup.py` was recovered from the isolated HAOS test VM;
its SHA-256 is `6aae7933e1b11b759b07d47ef000206d5855f05e2412790e1c21e7fac457a041`.
It is an experiment, not a production upgrade or a writer fence. It is not
installed in the addon or connected to automatic startup. It requests an
entire share-folder backup, which can include unrelated applications' data.

On 2026-12-03 the exact file was exercised against Supervisor 2026.11.0 in
the disposable no-external-NIC HAOS VM `haos-pg17-offline`. The target was
the previously created synthetic Odoo 0.4.2 addon `local_pg17_odoo_042`, with
no customer data. The external state was created outside that addon's data.
A separate temporary container initialized the state, observed the addon
stopped, submitted one backup and reconciled the Supervisor response. Job
`bf21d3967a96453cb7dd0e27ceb6951a` and its returned child job tree completed;
backup `0c1402f0` was reported as partial with the addon and entire share.
The adapter returned `job_and_scope_observed`, explicitly reporting both
`fence_verified: false` and `restore_verified: false`. The addon remained
stopped and no job conditions were ignored. A repeated submission using the
same durable state was refused with exit status 1. The Supervisor token was
passed through an in-memory pipe and not recorded in the state or this file.

A second, fresh adapter state was used to exercise stopping a running addon.
The operator started the same synthetic Odoo and independently observed
`state: started`. The adapter then sent the stop request and returned
`state: stopped` with exit 0. Supervisor independently reported stopped,
the addon container was absent, and PG16 `pg_controldata` reported
`shut down`. The durable stop-intent and stop-confirmed files remained in
the external state directory. This test establishes a clean stop at that
moment; it does not prevent subsequent restarts or external writers.
The operator then restarted that same test addon before backup submission.
The adapter refused submission with `addon is not confirmed stopped`, exited
1, and did not create a backup-intent file. The test addon was stopped again.
This verifies a point-in-time restart check, not a continuous fence.

The adapter checks that an addon is stopped at specific times; it does not
prevent another controller, scheduler or external writer restarting it. A
recorded job is not proof of a consistent or independently restorable backup.
The same synthetic backup was then tested with a native Supervisor partial
restore selecting the addon only, without restoring `share`. A marker created
in its data after the backup was removed by the restore. Restore job
`759d92330fff4225a0e3c5dd0b0abe69` and its returned children completed at
100% with no errors; Supervisor also restored its own configuration. The
archive SHA-256 was
`8f20bd9dccac9b01e0fe880049963ce637d8cd6eeafbd574dd85f385c8739f41`
before and after restore. This disconnected VM temporarily ignored the
`internet_host` and `internet_system` job conditions for restore, then reset
them to `[]`. Supervisor restored the synthetic PG16 files owned by root,
so the old 0.4.2 addon could not independently repair them. The operator
manually restored the synthetic cluster's postgres ownership; Odoo became
healthy and its ORM read the original partner and raw attachment. The test
addon was then stopped. The adapter's own durable evidence deliberately remains
`restore_verified: false`: this separate manual result is not fed back into it.

Lost replies, actual startup orchestration, automatic cutover, full migration
recovery, custom addons, permissions, and production storage still need real
integration and tests. Do not use this experimental adapter against a customer
installation.
