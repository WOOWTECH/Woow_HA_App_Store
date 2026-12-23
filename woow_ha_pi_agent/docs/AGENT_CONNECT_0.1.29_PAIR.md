# Agent Connect 0.1.29 / Omnigent 0.3.44 pair — 2026-12-23

HA `0.15.42` pairs the Agent Connect `0.1.29` and Omnigent `0.3.44` GitHub
Release archives (`candidate-packages/manifest.json` records their
`releaseUrl`). Paseo runs the official 0.18.1 daemon with runtime
`0.18.1-r1-650ff47586d4`.

| Package | Source | Archive SHA-256 |
| --- | --- | --- |
| Agent Connect 0.1.29 | `d6952702252477412e26e3ab7f3ee6bd8d892b7f` (source and archive build commit) | `49ac82a60d8ef0bcd71acb1ca822bcec83e80ac7a34f13e37ae1f0582715adb7` |
| Omnigent 0.3.44 | `22fd01dd5ba51f884ed5ed6b56374444231432ab` | `bcad5ea3d032240f943c1b55266c3e0c110785efe61b1ac11757f5e442bb7091` |

Both release tags (`v0.1.29`, `v0.3.44`) point at these commits. The assets
match their `SHA256SUMS` and, downloaded anonymously, the vendored bytes.
`git archive` of the Agent Connect commit followed by `npm pack --ignore-scripts`
(umask 022, npm 10.9.9) reproduces its archive.

The Agent Connect adapter patch is byte-identical to 0.1.28
(`22d3a604d0c3ddc9305afe07f9f68524bec906fddb16636c08ac2783b4442a6c`). Omnigent
0.3.44 is 0.3.43's plugin code; its combined adapter
(`5762db121641d8c686003d57c45a0b31264022d9357f1bcbcf35e0246e7356b6`, Omnigent
`adapter.patch` `19b0751f90065798ea08370264079cf4a72b1c9a767c93e070fb07a57080e6f2`)
names Agent Connect `0.1.29` and lists `0.1.28` in
`paseo.compatiblePackageVersions`, so either package can be rolled back alone.
Its installer refuses every other Agent Connect version. The combined adapter
moved only because both Pi Web adapter patches now pin dependency fixes for
the `npm audit` findings published on 2026-12-22. HA does not apply the
combined adapter (the official Pi Web 0.12 bridge remains in use);
`tests/versions.test.mjs` checks the binding.

What Agent Connect 0.1.29 changes:

- An explicit start records that an off left by Paseo 0.11.2 was handled, so a
  stop followed by a start no longer stays at 「啟動中」 (found on pi1 on
  2026-12-23).
- An identity file (`daemon/.pi-paseo-owner.json` and the like) that the owner
  owns as a single file but with group bits (for example 0660) is corrected to
  0600 after O_NOFOLLOW and same-inode checks. Files owned by someone else,
  hard links and other-writable files are still refused; new files are 0600.
- `status()` carries a safe `errorCode`, and supervisor-side failures are
  recorded in the state. The 0.15.42 settings page explains these codes.
- Dictation is off by default: when `config.json` has no
  `features.dictation.enabled`, the plugin writes `false`; a set value is kept.
  Paseo 0.18.1 would otherwise download a speech model of about 630 MB on its
  first start. `PASEO_DICTATION_ENABLED` in the daemon environment would still
  win; nothing in the HA image sets it.
- Provider detection and `paseo --version` run in parallel and the supervisor
  asks for the daemon status once less.
- The runtime lock pins `hono` 4.13.28, `parse5` 8.1.1 and `cross-spawn` 7.1.2,
  so the runtime revision is `0.18.1-r1-650ff47586d4` (lock SHA-256
  `650ff47586d46437f4c838fbd43af5b9c1b262109b1123ef0905ca5d3c3509d3`). The
  official npm CLI/server stays 0.18.1, and the brand-identity, PID-lock and
  Tasks patch ids are those of 0.1.28. 0.1.28's
  `0.18.1-r1-5c179b2ea977` is in the prior-release list (only its exact lock,
  receipt and patch bytes), so the plugin can still control a running 0.1.28
  daemon and rollback works.

The Better Paseo 1.7.0 builtin is unchanged (woowtech-smart
`15153f0c178973d02e679e8bdbe2430404317ffe`, provenance SHA-256
`d99accbcccfe8edcc7809e71c89a5565fe0411944bff659181fd07b8bd860442`).

After the update:

- Supervisor restarts the container, so the 0.1.28 daemon has ended. The first
  start runs the new runtime from the image on the existing daemon home; server
  ID, keys, pairing, workspaces, Tasks data and configuration are kept.
- If an older daemon is still serving, the plugin keeps it running and reports
  `RESTART_REQUIRED` once; stop and start in Settings → Agent Connect to move to
  the new release.
- A speech model downloaded under 0.15.29–0.15.41
  (`/data/pi-agent/pi-paseo/daemon/models/local-speech`) is not deleted.

Checked before this change: Agent Connect CI (check, host, macOS arm64/x64),
its `npm test` (420 tests, 418 passed, 2 skipped) and a real daemon upgrade
from 0.1.28 to 0.1.29 and back; Omnigent CI including combined-ui with Agent
Connect 0.1.29; both release-package runs and anonymous downloads matching
`SHA256SUMS`. No HA image was built locally. HA image CI on both
architectures, the Store upgrade comparison and the mock-Supervisor
upgrade/startup check gate publication; the real HAOS check of this branch is
recorded in the PR.
