# Agent Connect 0.1.30 / Omnigent 0.3.45 pair — 2026-12-26

HA `0.16.0` pairs the Agent Connect `0.1.30` and Omnigent `0.3.45` GitHub
Release archives (`candidate-packages/manifest.json` records their
`releaseUrl`). Paseo still runs the official 0.18.1 daemon with runtime
`0.18.1-r1-650ff47586d4` (the runtime lock is unchanged from 0.1.29).

| Package | Source (release tag) | Archive SHA-256 | Release `SHA256SUMS` SHA-256 |
| --- | --- | --- | --- |
| Agent Connect 0.1.30 | `0cf022b7d4e17eea8e84e220e6fb7075eabbfe16` (`v0.1.30`, source and archive build commit) | `1d2b00f4aa04c59b09e81d797a78e2679c0a7ce0d8931b498834d8582d7816f8` | `94aad717a0832bd8e3479bc20e0f18ca632eb0dec3f7aac6549c6cf6d4dbbe8e` |
| Omnigent 0.3.45 | `c4176e0c8b26e64b77fb48cc33e1f6568b1a2adc` (`v0.3.45`) | `89b69e8fe989d240cd2522bd3462f245e7d7da37a1dd2523885120ceeee25ccc` | `90aa08ebd71cb8c5b4c71b750e8cf9ba834d2f4eb2989135a5f2a3e226692b56` |

Release pages:
<https://github.com/WOOWTECH/pi-paseo-plugin/releases/tag/v0.1.30>,
<https://github.com/WOOWTECH/pi-omnigent-plugin/releases/tag/v0.3.45>.
The vendored bytes are the anonymously downloaded assets and pass
`sha256sum -c SHA256SUMS`.

Why: Pi Web 0.25 (Pi SDK 1.11) warns in every new conversation about an
extension package that lists a host-provided Pi package in `dependencies`.
Agent Connect 0.1.29 listed `@earendil-works/pi-coding-agent` there, so HA
0.16.0 showed `Extension: /opt/woow/pi-paseo-plugin/package.json: Host-provided
extension packages must be declared in peerDependencies with a "*" range …` at
the top right of the chat, covering the first reply. Agent Connect 0.1.30:

- declares the SDK only in `peerDependencies` (`"*"`) and loads it from the host:
  the extension passes the SDK module Pi Web loaded it with to the supervisor,
  and a background supervisor gets that package directory in
  `PI_PASEO_SDK_ROOT`. In the HA image the plugin's `node_modules` is a link to
  Pi Web's, so it is Pi Web's SDK either way;
- no longer fails `postinstall` when the SDK cannot be found (`PI_SDK_UNAVAILABLE`
  leaves the binding disabled until the host loads the extension);
- awaits the restore-time enabled check (`packageEnabled`).

The adapter patch (`22d3a604d0c3ddc9305afe07f9f68524bec906fddb16636c08ac2783b4442a6c`),
the runtime lock, the Better Paseo 1.7.0 builtin (woowtech-smart `15153f0c`)
and the dictation default are unchanged.

Omnigent 0.3.45 is 0.3.44's plugin code. Only its combined adapter metadata
changed: it names Agent Connect `0.1.30` and lists `0.1.29` and `0.1.28` in
`paseo.compatiblePackageVersions`, so either package can be rolled back
alone. The combined patch (`5762db121641d8c686003d57c45a0b31264022d9357f1bcbcf35e0246e7356b6`)
and Omnigent `adapter.patch` (`19b0751f90065798ea08370264079cf4a72b1c9a767c93e070fb07a57080e6f2`)
are byte-identical to 0.3.44. HA does not apply the combined adapter.

`tests/versions.test.mjs` checks the pins and that no vendored extension lists
a host-provided Pi package in `dependencies`.

Checked before this change: both plugins' CI and release-package runs; the
release assets rebuilt from the tags reproduce the published bytes;
`verify-combined` passes for 0.3.45 + 0.1.30 and reports
`COMBINED_ADAPTER_MISMATCH` for 0.3.44 + 0.1.30; both archives loaded together
by Pi Web 0.25's loader (SDK 1.11) give 0 errors, 0 warnings and 0 notices
(0.3.44 + 0.1.29 gives the warning above). The real HAOS check of this branch
is recorded in the PR.
