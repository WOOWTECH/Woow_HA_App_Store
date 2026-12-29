#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$root"
export OMB_TEST_SOURCE="${1:?supply unmodified pinned OSS source}"
node --test scripts/test-audio-download-acceptance.test.cjs
test -f "$OMB_TEST_SOURCE/package.json"
python3 scripts/check-release-inputs.py
python3 scripts/test-release-inputs.py
python3 -B scripts/test-dockerfile-parity.py
python3 -B scripts/test-prepare-source.py
python3 -B scripts/test-patch-test-files.py
python3 -B scripts/test-fetch-vendor.py
python3 -B scripts/test-check-ghcr-write.py
python3 -m py_compile toolchain/scripts/fetch-vendor.py
sh -n toolchain/scripts/validate-inputs-aarch64.sh
python3 -B scripts/check-distribution.py --self-test
python3 -B scripts/check-distribution.py
python3 -B scripts/check-internal-names.py
node --test scripts/test-engine-auth-recovery.test.mjs scripts/test-phone-reconnect-live.test.mjs scripts/test-installed-engine-application.test.cjs
node --test scripts/test-phone-event-replay.test.mjs scripts/check-codex-quota.test.cjs
node --check scripts/test-phone-event-replay.mjs
node --check scripts/check-codex-quota.cjs
node --check scripts/test-candidate-document-read.mjs
node --check scripts/test-installed-engine-application.cjs
python3 -m py_compile scripts/prepare-store-distribution.py
node --check addon/launcher.cjs
node --check addon/android-push-settings.cjs
node --test addon/test-android-push-settings.cjs
node --check addon/server-name.cjs
node --test addon/test-server-name.cjs
node --check addon/data-format-notice.cjs
node --test addon/test-data-format-notice.cjs
node --check addon/supervisor.cjs
node --check addon/child-env.cjs
node --test addon/test-child-env.cjs
node --check addon/hosting-relay.mjs
node --check addon/published-edge.cjs
node --test addon/test-auth-cache.cjs addon/test-publication-settings.cjs addon/test-published-edge.cjs
node --check addon/managed-mcp.cjs
node --check addon/odoo-mcp-settings.cjs
node --check addon/odoo-mcp-readonly.mjs
node --test addon/test-mail-settings.cjs addon/test-hosting-settings.cjs addon/test-supervisor.cjs addon/test-odoo-mcp-settings.cjs addon/test-managed-mcp.cjs
node --test addon/test-odoo-mcp-readonly.mjs
node addon/test-hosting-relay.mjs
node addon/test-proxy.cjs
# 0.1.9: every option is optional; options.json {} and half-filled features must still start.
node --check addon/option-notices.cjs
node --check addon/llm-gw-settings.cjs
node --test addon/test-option-notices.cjs addon/test-llm-gw-settings.cjs addon/test-launcher-options.cjs
node --test addon/test-ingress-path.cjs addon/test-gateway.mjs addon/test-admin-email.cjs addon/test-ha-admin.cjs addon/test-pairing-portal.cjs addon/test-pairing-ui.cjs addon/test-pairing-transport.cjs
# The Ingress transformation runs after the patch series (prepare-source.py), and since 0.1.219 some of its anchors exist
# only in the patched tree (0006 keeps the brand icon where upstream now shows its tile), so it is tested on a patched copy.
patched=$(mktemp -d "${TMPDIR:-/tmp}/woowtechbot-patched.XXXXXX")
trap 'rm -rf "$patched"' EXIT
python3 -B - "$OMB_TEST_SOURCE" "$patched/source" <<'PY'
import importlib.util, shutil, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("prepare_source", "scripts/prepare-source.py")
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)
source, copy = Path(sys.argv[1]), Path(sys.argv[2])
top = lambda folder, names: {".git", "node_modules", "enterprise"} & set(names) if Path(folder) == source else set()
shutil.copytree(source, copy, symlinks=True, ignore=top)
prepare.check_series(prepare.ROOT / "patches", prepare.SERIES)
prepare.apply_series(copy, prepare.ROOT / "patches", prepare.SERIES)
PY
OMB_TEST_SOURCE="$patched/source" node --test frontend/test-transform.mjs
node --experimental-strip-types --test frontend/test-runtime.mjs
node --test branding/test-branding.mjs
python3 -m py_compile scripts/prepare-source.py scripts/patch-test-files.py scripts/check-ghcr-write.py
python3 -m py_compile scripts/check-ha-admin-live.py scripts/test-ha-pairing-live.py scripts/test-ha-non-admin-live.py
python3 -m py_compile scripts/pr7_pairing_ui_overlay.py scripts/test_pr7_phone_manual_live.py scripts/test_pr7_phone_manual_active_live.py scripts/test_pr7_phone_manual_expiry_live.py
python3 -m py_compile scripts/run-commercial30-ha.py scripts/commercial30_validate.py scripts/commercial30_delivery.py
python3 -m py_compile scripts/test-installed-pairing-live.py scripts/test-installed-published-apps-live.py
python3 -m py_compile scripts/test-publication-browser.py scripts/test-installed-auth-cache-live.py scripts/test-installed-published-origin-live.py
node --check scripts/fixtures/publication-browser.cjs
python3 -B scripts/test-commercial30-harness.py
bash -n scripts/build.sh
bash -n scripts/verify-image.sh
node --check scripts/file-delivery-smoke.mjs
FILE_DELIVERY_SELF_TEST=1 node --input-type=module < scripts/file-delivery-smoke.mjs
python3 -m py_compile scripts/file-generation-smoke.py
bash -n scripts/test-candidate-browser.sh
bash -n scripts/test-candidate-lifecycle.sh
bash -n scripts/test-candidate-pairing.sh
bash -n scripts/test-candidate-pairing-loopback.sh
bash -n scripts/test-candidate-email-seed.sh
bash -n scripts/test-candidate-upgrade.sh
bash -n scripts/test-candidate-published-apps.sh
bash -n scripts/test-candidate-load.sh scripts/test-candidate-model.sh scripts/test-candidate-signin.sh
bash -n scripts/test-installed-ha-load.sh
node --check scripts/test-candidate-browser.mjs
node --check scripts/test-candidate-lifecycle.mjs
node --check scripts/test-candidate-pairing.mjs
node --check scripts/test-candidate-email-seed.mjs
node --check scripts/test-candidate-upgrade.mjs
node --check scripts/test-candidate-published-apps.mjs
node --check scripts/test-candidate-load.mjs
node --check scripts/test-candidate-model.cjs
node --check scripts/fixtures/model-proxy.cjs
node --check scripts/test-candidate-signin.mjs
node --check scripts/fixtures/simulated-supervisor.mjs
node --check scripts/fixtures/ha-auth-fixture.cjs
node --check scripts/fixtures/company-relay-tls.cjs
node --check scripts/test-company-relay.mjs
python3 -m py_compile scripts/fixtures/smtp-sink.py
node --check addon/pairing-ui/app.js
for test in toolchain/tests/*.sh; do bash -n "$test"; done
