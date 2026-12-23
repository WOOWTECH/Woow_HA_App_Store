# Upgrade data checks

The Store runs `seed` on the latest Stable image and `verify` on this PR's
candidate, using the same test-only data directories and mock Supervisor.
Both hooks use Python's standard library and leave no background processes.

`seed` signs in with the mock add-on's generated password, imports one synthetic
conversation through the native Dashboard API, confirms it is readable, saves
the session cookie and account identity, and writes small skill, memory and inactive plugin-data
fixtures. For Stable 0.1.18 to candidate 0.1.19, both versions use core 0.23.6.
`verify` reuses the saved cookie without signing in again, verifies the same
account identity, and fails on a rejected cookie. It checks history and file contents,
and compares the four bootstrap secrets and Supervisor options. Hook state and
cookies remain private in `HOOK_STATE_DIR`; reports contain names and results.

This verifies retained history, the existing Dashboard session and account identity.
The prior 0.1.16 to 0.1.17 core upgrade intentionally required re-login;
that release-specific cookie rejection is not expected for this same-core upgrade. It does
not install or pair Paseo, contact a model provider, prove real plugin account
continuity, or deliver a mobile notification. The rollout owner must verify
those on its selected HA instance. Never run these hooks against live data.
