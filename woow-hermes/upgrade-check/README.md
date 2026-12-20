# Upgrade data checks

The Store runs `seed` on the latest Stable image and `verify` on this PR's
candidate, using the same test-only data directories and mock Supervisor.
Both hooks use Python's standard library and leave no background processes.

`seed` signs in with the mock add-on's generated password, imports one synthetic
conversation through the native Dashboard API, confirms it is readable, saves
the session cookie and account identity, and writes small skill, memory and inactive plugin-data
fixtures. `verify` confirms the old cookie is rejected by 0.23.6's native
credential-bound, revocable session format, signs in with the same persisted
credentials and verifies the same account identity. It checks history and file contents,
and compares the four bootstrap secrets and Supervisor options. Hook state and
cookies remain private in `HOOK_STATE_DIR`; reports contain names and results.

This verifies native history migration and persisted account identity. Users
must sign in again after this core upgrade; old Dashboard cookies do not survive. It does
not install or pair Paseo, contact a model provider, prove real plugin account
continuity, or deliver a mobile notification. The rollout owner must verify
those on its selected HA instance. Never run these hooks against live data.
