"""Static contract checks for the add-on manifest, translations and ingress adapter."""
import pathlib
import re
import sys

import yaml

ADDON = pathlib.Path(__file__).resolve().parent.parent
config = yaml.safe_load((ADDON / "config.yaml").read_text())
nginx = (ADDON / "rootfs/etc/nginx/nginx.conf").read_text()
common = (ADDON / "rootfs/etc/nginx/woow/proxy-common.conf").read_text()
dockerfile = (ADDON / "Dockerfile").read_text()

# s6-overlay in the base image only starts when it is PID 1.
assert config["init"] is False
assert re.fullmatch(r"\d+\.\d+\.\d+", config["version"]), "plain X.Y.Z only"
assert config["arch"] == ["amd64"]
assert config["ingress"] is True and config["ingress_port"] == 9120 and config["ingress_stream"] is True
assert config["ports"] == {"8642/tcp": 8642, "9119/tcp": 9119, "8644/tcp": 8644}
assert "8642" not in config["watchdog"], "the gateway can be stopped from the dashboard"
assert config["panel_title"] == "Hermes"
assert "homeassistant_api" not in config
assert {"type": "addon_config", "path": "/opt/data", "read_only": False} in config["map"]
# Supervisor's backup filter only prunes a directory when the directory itself matches.
assert all(not p.endswith("/**") for p in config["backup_exclude"])


def backed_up(relative):
    """Replay Supervisor's filter (supervisor/apps/app.py, _is_excluded_by_filter) for one path
    under the add-on's config folder: PurePath.match on the full path, checked for the item and
    for every directory above it, because a matching directory is never entered."""
    root = pathlib.PurePosixPath("/data/app_configs/1b7b4ce7_woow-hermes")
    path = root / relative
    for item in [path, *path.parents]:
        if item == root:
            break
        if any(item.match(pattern) for pattern in config["backup_exclude"]):
            return False
    return True


# What the add-on rebuilds by itself stays out of the backup ...
for gone in (
    "logs/agent.log",
    "lazy-packages/ddgs/__init__.py",
    ".cache/uv/archive-v0/a/b",
    "home/.npm/_cacache/index",
    "cache/uv/archive-v0/a/b",
    "installs/351f81cc06284494/environments/55080c5a/venv/bin/python",
    "installs/351f81cc06284494/environments/55080c5a/workspace/uv.lock",
    "installs/351f81cc06284494/facts.json",
    # 0.1.21
    "cache/scratch/tmpk2j1/upload.bin",
    "cache/plugin-catalog.json",
    "plugin-data/hermes-paseo/daemon/daemon.log",
    "plugin-data/hermes-paseo/daemon/20261227-1005-01-daemon.log",
    "omnigent-plugin/uv/cache/archive-v0/a/b",
    ".woow-wal-rescue/routine/latest/state.db",
    ".woow-wal-rescue/routine/.staging-41/state.db-wal",
):
    assert not backed_up(gone), gone
# ... and nothing else does: the rest of an install generation, the other caches, and the data.
for kept in (
    "installs/351f81cc06284494/bootstrap/default.json",
    "installs/351f81cc06284494/.install.lock",
    # The member's media next to the caches, and same-named entries elsewhere.
    "cache/images/photo.png",
    "cache/audio/note.ogg",
    "cache/documents/report.pdf",
    "cache/videos/clip.mp4",
    "cache/screenshots/s.png",
    "workspace/cache/scratch/notes.md",
    "workspace/cache/plugin-catalog.json",
    "plugin-data/hermes-paseo/daemon/daemon-keypair.json",
    "plugin-data/hermes-paseo/daemon/config.json",
    "plugin-data/hermes-paseo/daemon/server-id",
    "plugin-data/other/daemon/daemon.log",
    "plugin-data/hermes-paseo/daemon/daemon.log.txt",
    "omnigent-plugin/uv/tools/omnigent/bin/omnigent",
    "omnigent-plugin/state.json",
    ".woow-wal-rescue/held/state.db",
    ".woow-wal-rescue/held/REASON.txt",
    "config.yaml",
    "auth.json",
    ".env",
    "state.db",
    "sessions/20261219_abc.jsonl",
    "skills/.hub/index.json",
    "plugins/homeassistant/plugin.yaml",
    "plugin-data/hermes-achievements/state.json",
    "bin/tirith",
    "facts.json",
    "environments/notes.txt",
    ".local/share/uv/tools/tirith/bin/tirith",
    "home/notes.txt",
    "memories/2026-12.md",
    "cron/jobs.json",
    "models_dev_cache.json",
    "SOUL.md",
    "uv/notes.txt",
):
    assert backed_up(kept), kept

for lang in ("en", "zh-Hant"):
    tr = yaml.safe_load((ADDON / f"translations/{lang}.yaml").read_text())
    assert set(tr["configuration"]) == set(config["schema"]), lang
    assert set(tr["network"]) == set(config["ports"]), lang

# Hermes prefixes Location headers itself; proxy_redirect would double-prefix.
assert not re.search(r"^\s*proxy_redirect\b", nginx, re.M)
assert "allow 172.30.32.2;" in nginx and "deny all;" in nginx
assert "X-Forwarded-Prefix $safe_ingress_path" in common
# A location with its own proxy_set_header does not inherit the server's, so every
# proxied location must include the shared set.
for block in re.findall(r"location[^{]*\{(.*?)\n        \}", nginx, re.S):
    if "proxy_pass" in block:
        assert "include /etc/nginx/woow/proxy-common.conf;" in block, block[:80]

# Ingress proof (Agent Connect close direction): the Supervisor-only server sends a
# per-boot secret on every proxied location, replacing a client-sent header of the
# same name. The value defaults to empty (nginx then sends no proof), so a missing
# file can never let a client-supplied value through.
server = nginx.split("listen 9120 default_server;", 1)[1]
assert server.count("server {") == 0, "one ingress server only"
assert 'set $woow_ingress_proof "";\n        include /run/woow-ingress-proof/nginx/*.conf;' in server
assert "proxy_set_header X-Forwarded-Woow-Ingress-Proof $woow_ingress_proof;" in common
assert nginx.count("listen ") == 1, "9119 is Hermes itself; nginx has no LAN server"
options_script = (ADDON / "rootfs/etc/cont-init.d/00-woow-options").read_text()
for line in ("proof=$(od -An -tx1 -v -N32 /dev/urandom | tr -d ' \\n')",
             "[[ $proof =~ ^[0-9a-f]{64}$ ]]",
             'printf \'set $woow_ingress_proof "%s";\\n\' "$proof" >"$proof_dir/nginx/proof.conf"',
             'chmod 0600 "$proof_dir/nginx/proof.conf"',
             'chown hermes:hermes "$proof_dir/proof"',
             'chmod 0600 "$proof_dir/proof"',
             'setenv HERMES_PASEO_INGRESS_PROOF_FILE "$proof_dir/proof"'):
    assert line in options_script, line
assert "HERMES_PASEO_INGRESS_PROOF_FILE|" in options_script.split("reserved=", 1)[1].splitlines()[0]
assert not any("echo" in l and "proof" in l and "$proof" in l for l in options_script.splitlines()), "never log the proof"
nginx_run = (ADDON / "rootfs/etc/s6-overlay/s6-rc.d/woow-nginx/run").read_text()
assert "[ ! -s /run/woow-ingress-proof/nginx/proof.conf ]" in nginx_run
assert '"X-Forwarded-Woow-Ingress-Proof",' in (ADDON / "rootfs/opt/woow/ws_relay.py").read_text()
# One header name everywhere (nginx, WebSocket relay, the vendored host adapter that the
# plugin's /stop shares). It must start with x-forwarded-: Hermes core drops every
# x-forwarded-* request header when it relays to another gateway (webapp_relay_proxy) or
# to an agent's API server (peer), so the secret never leaves this host;
# test-core-relay-drops-proof-image.py proves it with the image's own core.
PROOF_HEADER = "x-forwarded-woow-ingress-proof"
assert PROOF_HEADER.startswith("x-forwarded-")
assert f"INGRESS_PROOF_HEADER = '{PROOF_HEADER}'" in (ADDON / "vendor/paseo/dashboard_control.py").read_text()
for path in [*(ADDON / "rootfs").rglob("*"), *(ADDON / "vendor").rglob("*")]:
    if path.is_file() and not path.is_symlink():
        text = path.read_bytes().decode("utf-8", "replace").lower()
        assert "x-woow-ingress-proof" not in text, f"round-1 header name left in {path}"

# Every rewritten anchor is proven in the image at build time.
for anchor in re.findall(r"sub_filter\s+(['\"])(.*?)\1\s", nginx):
    text = anchor[1]
    # Generated at runtime by FastAPI; run-local-parity.sh checks them.
    if text in ("</head>", "url: '/openapi.json'", '{"openapi":'):
        continue
    assert text in dockerfile.replace("\\", ""), f"no build proof for anchor {text!r}"

# The relay behind ingress WebSockets runs as an s6 service, and nginx routes
# WebSocket upgrades on /api/ to it.
s6 = ADDON / "rootfs/etc/s6-overlay/s6-rc.d"
assert (s6 / "woow-wsrelay/type").read_text().strip() == "longrun"
assert (s6 / "user/contents.d/woow-wsrelay").exists()
assert "/opt/woow/ws_relay.py 9121" in (s6 / "woow-wsrelay/run").read_text()
assert '"~*^websocket$" 127.0.0.1:9121;' in nginx
assert "location = /__woow/wsclose" in nginx

# The agent runs with upstream's approval defaults (user decision, 2026-09-25):
# the podman stack's sed policy never matched the v2026.8.31 config and must
# not come back looking as if it did.
provision = "\n".join(line for line in (ADDON / "rootfs/usr/local/bin/woow-provision").read_text().splitlines()
                      if not line.lstrip().startswith("#"))
for text in ("cron_mode: yolo", "mode: off", "hooks_auto_accept: true", "sed -i"):
    assert text not in provision, f"woow-provision still carries the approval policy: {text!r}"

# Home Assistant pulls the prebuilt image the publish workflow pushes.
workflow = (ADDON.parent / ".github/workflows/publish-hermes-addon-images.yml").read_text()
assert config["image"] == "ghcr.io/woowtech/woow-ha-hermes-{arch}"
assert "ghcr.io/woowtech/woow-ha-hermes-amd64:${{ steps.addon.outputs.version }}" in workflow
assert config["arch"] == ["amd64"] and "linux/amd64" in workflow

# Store listing artwork: the official Hermes app icon.
from PIL import Image
assert Image.open(ADDON / "icon.png").size == (128, 128)
assert Image.open(ADDON / "logo.png").size == (400, 400)

# Swagger's server comes from the ingress path (P4k).
assert "location = /openapi.json" in nginx and "$openapi_head" in nginx

# v0.23.6 supplies native unattended approval and prefix-aware OAuth/login.
assert (ADDON / "patches/upstream-contract.py").exists()
assert "upstream-contract.py" in dockerfile
assert "approval-unattended.py" not in dockerfile
assert "iss-permissive.py" not in dockerfile

# Defaults the add-on writes while the keys are empty.
provision_run = (ADDON / "rootfs/etc/s6-overlay/s6-rc.d/woow-provision/run").read_text()
for default in ("set_default web.search_backend ddgs", "set_default web.extract_backend parallel",
                "set_default platforms.webhook.enabled true"):
    assert default in provision_run, default
# 0.1.22: Hermes config v52 removed browser.backend; the add-on no longer writes it.
assert "set_default browser.backend" not in provision_run

print("config contract: ok")
