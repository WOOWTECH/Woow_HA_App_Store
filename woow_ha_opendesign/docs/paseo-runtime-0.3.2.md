# Agent Connect 0.3.2 in HA add-on 0.2.23

The [public v0.3.2 release](https://github.com/WOOWTECH/opendesign-paseo-plugin/releases/tag/v0.3.2)
targets `b49e27deb69b7c953c5867a4de91dd7f49310a93`. Its Git tree matches
the reviewed `57a29c8` source. The two HA inputs are the published npm archive
(renamed to `package.tgz`) and the separate top-level `package-lock.json`.
Their SHA-256 values are in [VENDOR.json](../paseo-runtime/VENDOR.json).

Both lockfiles select cross-spawn 7.1.2. The embedded lock changes the managed
runtime from `0.17.5-r2-186f173be43b` to `0.17.5-r2-17794edecfc3`. The Paseo CLI
and server stay at 0.17.5. Build the new runtime into the image. An old receipt
for the same CLI version cannot establish readiness for the new lock.

## Local checks

From this repository, `python3 -B scripts/align032_ha.py` checks the public
release, tag, Git tree, GitHub asset digests, SHA256SUMS, runtime provenance
and package contents. Expect zero changes on an aligned checkout. Add
`--apply` to update the local 0.3.1 inputs on the 0.2.23 branch. The script
leaves the core image, HA version and Git index alone.

Run `./tests/run.sh` with nginx and ShellCheck installed. For the browser
test, use the Playwright dependency locked in `runtime/package-lock.json`.
The validation workflow installs it and points
`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` at Chrome. The fixture routes the
published UI through nginx and the real Unix-socket bridge. A test manager
simulates the CLI. It uses no accounts or external login requests.

The HA copies of `od-plugins.js` and `od-plugins.css` match the Podman
`config/` files byte for byte. When synchronizing the pair, regenerate
`tests/fixtures/od-plugins.sha256` with `sha256sum od-plugins.js od-plugins.css`
from the reviewed source directory. nginx serves the stable Ingress asset
paths with `Cache-Control: no-store`. The HTML fixture tracks those paths.

If a new core is approved and published, use the existing updater with its
immutable tag and full digest (including the `sha256:` prefix).

```sh
.github/scripts/pin-core.sh "$CORE_TAG" "$CORE_DIGEST"
./tests/run.sh
git diff --check
```

Review the CLI versions and the updater's Alpine package check before release.

## Before merging

1. Require the PR checks, including the container/browser smoke, the offline
   managed-runtime smoke and **Upgrade comparison / compare** against the
   latest Stable. Use the normal Store pipeline. Create `upgrade-notes.yaml`
   only if the comparison requests it.
2. Confirm the watchdog and both Store hook reports. They check the synthetic
   project, initial conversation and file, Agent Connect identity and onboarding,
   and the private Claude and Codex directories. The hooks never read CLI
   credentials. The container restore smoke checks synthetic files in both
   homes and compares receipts across restarts **of the same image**.
3. Check the candidate digest on an authorized isolated HA installation.
   Back up the existing add-on. Use the same repository, slug and data for
   the upgrade. Verify the four plugin links, HA return, [quick sign-in](../DOCS.md#cli-quick-sign-in)
   on a phone and desktop, existing account confirmation, a model reply,
   manual stop across restart, pairing and file persistence. Keep codes and
   credential contents out of reports. Verify fresh install separately.
4. Save newer work before rollback and restore the pre-update app and data
   together. A merged version change publishes to the Store. Confirm the
   released digest and catalog entry afterwards.
