# Agent Connect 0.1.28 / Omnigent 0.3.43 pair — 2026-11-29

HA `0.15.29` pairs the Agent Connect `0.1.28` and Omnigent `0.3.43` GitHub
Release archives (`candidate-packages/manifest.json` records their
`releaseUrl`). Paseo runs the official 0.18.1 daemon with runtime
`0.18.1-r1-5c179b2ea977`.

| Package | Source | Archive SHA-256 |
| --- | --- | --- |
| Agent Connect 0.1.28 | `5f93b865a63a64bbacbdd9a0401c96575d726111` (source and archive build commit) | `da94791ed9dad247766b5e2821736726926e78a1e747c0b90df2dbfc207f59e0` |
| Omnigent 0.3.43 | `90a8fb6f21224bfef494fb4db9111016a9340c82` | `a6a30b4f1180ab9f4efae91bda63a2d94cda0ee60e2714e8422addef3478e420` |

Both release tags point at these commits. The assets match their `SHA256SUMS`
and, downloaded anonymously, the vendored bytes.

The Agent Connect adapter patch is byte-identical to 0.1.27
(`22d3a604d0c3ddc9305afe07f9f68524bec906fddb16636c08ac2783b4442a6c`), so Omnigent's
combined adapter is unchanged
(`8d55d6824307023eed5ead7fa89080650d3981fae1746378db9a400fab8a9632`).
Omnigent 0.3.43 is 0.3.42's code; only its archive metadata now binds Agent
Connect `0.1.28`, and its installer refuses any other Agent Connect version
(`COMBINED_ADAPTER_MISMATCH`). HA does not apply the combined adapter (the
official Pi Web 0.12 bridge remains in use); `tests/versions.test.mjs` checks
the binding.

Agent Connect 0.1.28 pins the official npm CLI/server 0.18.1. Of its three
hash-pinned patches only the brand-identity patch moves: server SHA-256
`36aa84f51bd4cdce66d7b256efbf63c38df9cf292d7d3c9af8ec1c3e977db5bd`, patch id
`c14144596cfe9040ad8ac9f30c186215f763896611adbb06772f3d036906d3a0` (the helper is unchanged).
The Tasks registry and both PID-lock copies are byte-identical to 0.17.5, so
the PID-lock patch id stays
`1451c9714ffd86380ff04cbe0219b4a2b0d5a3cd39e152fa5e5fabc0d5403828`, and the stop
budgets in `src/lifecycle-timeouts.mjs` are unchanged. Outside the
`@getpaseo/*` packages the runtime lock keeps 0.1.27's versions (Claude Agent
SDK 0.3.326). The image prepares the runtime through the plugin's own
`runtimeReady`, which verifies all three patches; the image smoke then checks
both PID writers, the Tasks payload and `paseo --version`.

The Better Paseo 1.7.0 builtin is rebuilt from woowtech-smart
`15153f0c178973d02e679e8bdbe2430404317ffe` (tasks chunk `e760236822f867c7`,
provenance SHA-256 `d99accbcccfe8edcc7809e71c89a5565fe0411944bff659181fd07b8bd860442`).
Tasks stay on by default; chat enhancements, update checks and self-update stay
off.

Runtime layers, measured on 2026-11-29 with `tests/measure-paseo-runtime-layers.mjs`
(amd64, `tar | gzip -6`): 236.3 MiB as one layer; layer a 71.7 MiB and layer b
(`@anthropic-ai`) 164.5 MiB, both below the 256 MiB limit enforced on `main`.

After the update:

- Supervisor restarts the container, so no 0.17.5 daemon keeps running. The
  first start runs 0.18.1 on the existing daemon home; server ID, keys,
  pairing, workspaces, Tasks data and configuration are kept.
- A Paseo switched off under Agent Connect 0.1.4–0.1.23 (Paseo 0.11.2) stays
  off until it is enabled explicitly (pi-paseo-plugin #29).
- The host keeps the official Paseo server behavior.

Checked before this change: Agent Connect CI (check, host and macOS jobs) and
its upgrade smoke (0.1.27 to 0.1.28 on the same daemon home, back to 0.17.5, a
fresh install, no leftover processes); isolated hosts against the Smart web
0.18.1 and 0.17.5 builds and the official web app; Omnigent CI including
combined-ui with Agent Connect 0.1.28; `npm audit --omit=dev --audit-level=high`
of the 0.18.1 runtime lock reports zero findings; the k3s root image and the
PaaS image with the same pair passed their image acceptance. No HA image was
built locally. HA image CI on both architectures, the Store upgrade comparison
and the mock-Supervisor upgrade/startup check gate publication.
