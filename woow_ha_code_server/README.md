# Woow Code Server (Home Assistant Add-on)

三代理版本：預裝 Pi、Claude Code、Codex；skills 與 MCP 共同設定及登入方式見 [THREE_AGENTS.md](THREE_AGENTS.md)。


[![HA add-on](https://img.shields.io/badge/Home%20Assistant-Add--on-41BDF5)](https://www.home-assistant.io/)
[![code-server](https://img.shields.io/badge/code--server-4.151.0-blueviolet)](https://github.com/coder/code-server)
[![pi-coding-agent](https://img.shields.io/badge/pi--coding--agent-1.7.0-blue)](https://www.npmjs.com/package/@earendil-works/pi-coding-agent)
[![ACP](https://img.shields.io/badge/ACP%20client-formulahendry.acp--client%400.2.0-green)](https://open-vsx.org/extension/formulahendry/acp-client)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**English** · [繁體中文](README_zh-TW.md)

[`code-server`](https://github.com/coder/code-server) (the browser IDE) as a Home Assistant Supervisor add-on, layered on the Community App Store's [Studio Code Server](https://github.com/hassio-addons/addon-vscode) — everything upstream provides (HA ingress, the `ha` CLI, the Home Assistant/YAML/MDI extensions) stays intact. On top: the [pi coding agent](https://github.com/earendil-works/pi), [pi-acp](https://www.npmjs.com/package/pi-acp), and the [ACP Client](https://open-vsx.org/extension/formulahendry/acp-client) chat sidebar, pre-wired.

This is one of three aligned WOOWTECH code-server deployments — this add-on, a [podman package](https://github.com/WOOWTECH/Woow_podman_code_server_package), and the [WOOW PaaS cloud service](https://github.com/WOOWTECH/Woow_k3s_code_server_package) (the k3s leg) — sharing the same pi version and pi state layout. See [`PARITY_CONTRACT.md`](PARITY_CONTRACT.md).

pi's state here is **private to this add-on** — not shared with the separate `Woow HA Pi Agent` add-on or with the podman/k3s deployments.

---

## What you get

| | |
|---|---|
| **UI** | Home Assistant sidebar (ingress), auto-enabled on first boot |
| **IDE** | code-server 4.151.0 layered on `hassio-addons/vscode:8.0.0` — its Spook and YAML extensions, `ha` CLI, oh-my-zsh all still present |
| **Agent** | pi 1.7.0 in the ACP right-side chat panel, and as `pi` on every terminal PATH |
| **Claude Code** | Claude Code 2.1.331: `claude` on every terminal PATH, a second **Claude Code** agent in the ACP chat panel (`claude-agent-acp` 0.114.0), and the official extension. Sign in once with `claude` in the terminal, or set the optional `anthropic_api_key` option; state lives in `/data/pi-agent/claude` |
| **Codex** | Codex CLI 0.172.0 in every terminal and `codex-acp` 2.12.1 as a separate ACP sidebar agent. Sign in with `codex login`; both use the backed-up `/data/pi-agent/codex` directory. Pi's `openai-codex` login remains separate. |
| **Workspace** | Configurable `config_path` (default `/share/projects`) |
| **Persistence** | pi state in this add-on's own `/data/pi-agent`; IDE settings in `/data/vscode` (both Supervisor-managed, both backed up) |
| **Fallback** | If the chat webview ever doesn't render for you: a seeded terminal `pi` task (always available) and an optional direct HTTP-Basic-gated port (opt-in) |

## How the pi wiring works — 30 seconds

A new s6-rc oneshot, `init-woow`, runs **before** upstream's own `init-code-server` (a dependency edge this add-on adds). It seeds `/data/pi-agent` from the same skeleton the podman package and k3s chart use, merges the ACP + workspace-trust keys into `settings.json` with an idempotent `jq` merge, and publishes the `PI_*` environment to every later service — including code-server's own extension host and every integrated terminal. Since 0.1.7, the image also patches one upstream `code-server/run` assignment so the IDE's Claude state uses `/data/pi-agent/claude`, matching the terminal and ACP adapter. If 0.1.6 left a login under `/data/claude`, startup copies it into an empty canonical directory and retains the original for rollback. Since 0.1.22 the `reset_pi_state` option is disabled: an enabled option or a receipt left by an earlier reset stops startup for review before code-server starts (seen on a CI-built amd64 image under a mock Supervisor; not yet with a real Supervisor or Home Assistant; see DOCS.md). Since 0.1.23 the `acknowledge_reset_receipt` option lets such an install start again by keeping a receipt left by 0.1.21 under a new name; it deletes nothing (see DOCS.md, "Recovering from a stopped start"). Since 0.1.27 the `reset_code` option resets the agent state once per confirmation code, which the add-on prints in its log (see DOCS.md, "Resetting the agent state").

```
init-woow (new)  →  init-code-server (upstream)  →  code-server (upstream, longrun)
     │
     ├─ pi-seed → /data/pi-agent (byte-identical script across all 3 deployments)
     ├─ jq merge → /data/vscode/User/settings.json
     └─ /run/s6/container_environment/PI_* → inherited by code-server + extension host + terminals
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full s6-rc graph and why the settings-merge ordering is safe against upstream's own default-settings logic.

## Install

Via the WOOWTECH HA App Store, or directly:

1. HA → Settings → Add-ons → Add-on Store → ⋮ → Repositories → add `https://github.com/WOOWTECH/Woow_ha_code_server_add_on`.
2. Install **Woow Code Server**, start it.
3. Open the Web UI from the sidebar using your Home Assistant HTTPS address. Up to 0.1.27 an HTTP LAN address could not load the ACP chat webview; from 0.1.28 it may load, but that is untested.
4. Open a terminal and run `pi login` for Pi and `codex login --device-auth` for the separate Codex agent. Each has its own private credential under `/data/pi-agent`.

Full checklist: [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

## The ACP chat webview

**Open Home Assistant from its HTTPS address.** If you open it from an `http://` address instead (for example `http://<HA-IP>` on your LAN, or `http://<HA-IP>:8123` on older installations), the editor still loads and the ACP sidebar can even show the agent as connected, but up to 0.1.27 the chat panel stays blank and no error or hint appears. This is a browser security rule, not a fault in the add-on. From 0.1.28 the new base lets webviews open on HTTP pages, but the chat sidebar has not been tested that way, so keep using HTTPS.

**How to check:** on the blank chat panel, open the browser's developer tools (F12), go to the Console, and type `window.isSecureContext`. If it prints `false`, this is the cause.

**What to do,** in this order:

1. Open Home Assistant from its HTTPS address (or from `localhost`), then open the add-on from the sidebar again.
2. Use `pi` in a terminal instead. The terminal is not affected (fallback F1).
3. Use the opt-in direct port: set `direct_password` and put a tunnel with a trusted certificate in front of it (fallback F2).

Steps for F1 and F2 are on the add-on's **Documentation** tab, section "The ACP chat webview — status and fallback ladder" ([`DOCS.md`](DOCS.md#the-acp-chat-webview--status-and-fallback-ladder)).

Why: the chat panel is a VS Code webview, and the browser only lets a webview load (register its ServiceWorker) on a secure connection, meaning HTTPS with a certificate the browser trusts, or `localhost`. An `http://` address never counts, and neither does a self-signed certificate you clicked through.

When Home Assistant is opened from an HTTPS address, this has been verified end to end against a live Home Assistant instance: the ingress path prefix does not interfere with the webview's ServiceWorker registration (code-server emits every asset URL as relative), and a built-in webview (Markdown preview) renders and its ServiceWorker activates through the real ingress URL. See [`tests/smoke-acp-webview.md`](tests/smoke-acp-webview.md) for the 2-minute manual check.

## Layout

```
config.yaml / build.yaml         HA add-on manifest + per-arch base image
Dockerfile                       layers Node 22 + pi + pi-acp + ACP extension onto hassio-addons/vscode
rootfs/
  usr/local/bin/pi-code          HOME-scoping ACP command wrapper (byte-identical across all 3 deployments)
  usr/local/bin/pi-seed          idempotent pi-state seeder (byte-identical)
  etc/profile.d/pi.sh            terminal pi env scoping (byte-identical)
  opt/acp-settings.json          the 6 required settings.json keys
  opt/SHA256SUMS                 hashes of the 3 shared files above
  etc/s6-overlay/scripts/init-woow           the new oneshot's actual script
  etc/s6-overlay/s6-rc.d/init-woow/          type=oneshot, up->the script above
  etc/s6-overlay/s6-rc.d/init-code-server/dependencies.d/init-woow   dependency edge (upstream service, our marker)
  etc/s6-overlay/s6-rc.d/init-user/dependencies.d/init-woow          dependency edge: packages/init_commands wait for init-woow
  etc/s6-overlay/s6-rc.d/nginx-direct/       F2 fallback longrun (self-gates on direct_password)
  etc/s6-overlay/user-bundles.d/user/contents.d/{init-woow,nginx-direct}  s6 bundle membership markers
docs/ARCHITECTURE.md             s6-rc graph, settings-merge safety proof, "why no nginx shim"
docs/DEPLOYMENT.md               install checklist, store registration steps
DOCS.md                          the HA add-on page text (config reference, first run, fallback ladder)
tests/
  lib/parity.sh                  portable adapter, shared with the podman/k3s repos (PARITY_TARGET=ha)
  smoke-container.sh / smoke-acp.sh / smoke-pi-integration.sh   same assertions as the other two repos
  smoke-addon.sh                 checks the add-on's own state via the Supervisor REST API
  smoke-acp-webview.md           the manual 2-minute browser gate
translations/{en,zh-Hant}.yaml   HA UI strings for every option
.github/workflows/build.yml      amd64 + aarch64 CI, ghcr on push/release, shared-hash verification gate
```

## Verifying a deployment

```bash
# Against a running container (needs a way to exec into it — see tests/lib/parity.sh):
SSHHA=/path/to/sshha.sh HA_ADDON_CONTAINER=app_woow_ha_code_server \
  PARITY_TARGET=ha bash tests/smoke-container.sh
PARITY_TARGET=ha bash tests/smoke-acp.sh
PARITY_TARGET=ha EXPECTED_PI_VERSION=1.7.0 bash tests/smoke-pi-integration.sh

# Against the Supervisor's own view of the add-on:
HA_URL=https://your-ha-host HA_TOKEN=... bash tests/smoke-addon.sh
```

All three container-internal scripts were run end-to-end during development against a real built image and a mock Supervisor API (not just eyeballed) — see `CHANGELOG.md` and `docs/ARCHITECTURE.md` for what was actually verified.

## Security

- HA Supervisor ingress is the only authentication gate by default — code-server itself runs `--auth none`.
- `/config`, `/backup`, `/addons`, `/share`, `/ssl`, `/media` and every other add-on's config are mounted read-write. This add-on has broad HAOS access by design — treat it like root shell access to your Home Assistant.
- The optional F2 direct port (1338) adds HTTP Basic auth via `direct_password` and must never be mapped without it set.
- pi's only credential is an OAuth pair in `/data/pi-agent/auth.json`. Anyone with a shell in this add-on's container can read it.

Full detail: [`DOCS.md`](DOCS.md#security).

## Related

- [`Woow_podman_code_server_package`](https://github.com/WOOWTECH/Woow_podman_code_server_package) — the same pi/ACP wiring, packaged for rootless Podman
- [`Woow_k3s_code_server_package`](https://github.com/WOOWTECH/Woow_k3s_code_server_package) — the k3s leg: the WOOW PaaS code-server cloud service (read-only mirror of its chart and image layer, built on the same podman image)
- [ACP Client (formulahendry)](https://open-vsx.org/extension/formulahendry/acp-client) — the VS Code extension that renders the chat panel
- [pi-acp](https://www.npmjs.com/package/pi-acp) — community bridge from ACP JSON-RPC to pi's `--mode rpc`
- [Woow_ha_pi_agent_add_on](https://github.com/WOOWTECH/Woow_ha_pi_agent_add_on) — a separate, unrelated HA add-on bundling pi-web; no state is shared with this add-on

## License

MIT

### Codex container sandbox compatibility

Native Codex and the ACP adapter use the same scoped bubblewrap compatibility launcher. See [sandbox setup and isolation verification](security/codex/README.md) for optional host profiles and the live probe. Existing sandbox and login settings are retained.

**On this HA add-on the Codex sandbox does not work.** Under the HA Supervisor, bubblewrap cannot set up its mounts: every sandboxed Codex command (terminal or ACP sidebar) fails with `bwrap: Failed to make / slave: Permission denied`. Commands you approve, or that Codex runs with escalated permissions, do run, outside the sandbox. This was already the case in 0.1.18 (observed 2026-12-03 on 0.1.18 and 0.1.19); it is not a regression. The cause is Docker's default AppArmor policy, which the Supervisor applies and which denies mounts; the add-on keeps it and does not ask for `privileged`. Since 0.1.20 the error is preceded by one line pointing to the add-on Documentation, section "Codex sandbox" ([`DOCS.md`](DOCS.md#codex-sandbox)).

## 50-project regression and application lab

The opt-in [qa/project-lab/README.md](qa/project-lab/README.md) contains 50 runnable prototypes, 510 functional fixtures, HTTP/UTF-8 regressions, extracted-download execution, and configurable browser/IDE tooling. CI runs local acceptance without model credentials. Historical three-platform results and remaining limitations are documented separately. The suite is source-only and does not change image versions or start services automatically.
