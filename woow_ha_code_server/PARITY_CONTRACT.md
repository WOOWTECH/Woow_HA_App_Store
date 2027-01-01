> **HA reset (add-on 0.1.27 and later):** the HA add-on resets the agent state with a one-time code instead of a switch: `NEW` in the option `reset_code` makes the next start print a code, and that code makes the following start reset once (§3). The old switch `reset_pi_state` stays disabled since 0.1.22: while it is on, or while a receipt left by 0.1.21 exists, startup stops for review before code-server starts, and nothing is deleted. `acknowledge_reset_receipt` (0.1.23, **HA only**) is unchanged: with `reset_pi_state` off and the option equal to the id inside a receipt in 0.1.21's format, startup keeps that receipt under `/data/.woow-reset-pi-state.acknowledged-<id>` and goes on; it resets nothing. Add-ons 0.1.22 to 0.1.26 cannot reset. The reset rows stay `GATE` on HA until P53–P55 are observed on an installed 0.1.27.

> **UNVERIFIED-AT-WRITE-TIME markers.** `GATE` marks what no one had observed end to end when it was written: P32 and P33 in §4 (observed since 2026-09-11, §J) and, since 1.5, the one-time pi-state reset (its §3 row and paragraph, its §6 row, and P53–P55 in §4 K), which no target has been observed passing in full yet (podman has shipped its action since package 4.139.1-14; the HA add-on shipped it in 0.1.21, disabled it in 0.1.22 and has it again, with a one-time code, from 0.1.27 on; the PaaS has had the platform button since platform release f17 on 2026-12-22, with code-server chart 0.1.16, and used it on a production service on 2026-12-23 without P55 being checked; status in §3). Everything else traces to a file path or a command output captured in the recon phase.

# PARITY_CONTRACT.md

**功能完全對齊 — the single source of truth for the WOOWTECH code-server + pi trio**

| | |
|---|---|
| Version | **1.8 (2026-12-31)** — `CODE_SERVER_VERSION` 4.139.1 → 4.151.0 (Code 1.151.0), which fixes GHSA-gcvg-jpfh-4xm8 and GHSA-rxmr-m2mw-855x; the HA base moves to `hassio-addons/vscode` v8.0.0. §2.1, §3 (Image), §5.2, P01, P32 and P34 change. Changes are listed in §9. 1.7 (2026-12-22) — the HA add-on resets again, with a one-time code (0.1.27), and keeps `home/` (except `home/.pi`) and `omnigent/` like the PaaS; the PaaS leg is code-server chart 0.1.16 (published; the platform button followed with platform release f17 later that day); and the reset's description now says that it deletes the git worktrees Agent Connect made, on all three targets. No §2 value changes. Changes are listed in §9. Status sentences updated on 2026-12-27 without a version change (§9). 1.6 (2026-12-19) corrects the record of the one-time pi-state reset: the PaaS leg needs code-server chart **0.1.15** (the published chart 0.1.14 has no `maintenance` support), the HA reset has been unavailable since add-on 0.1.22, and podman has shipped its action since package 4.139.1-14; and makes the three copies one identical file again. No §2 value changes. Changes are listed in §9. 1.5 (2026-12-09) recorded the one-time pi-state reset on all three targets: what it removes and keeps (§3), each platform's trigger (§3), checks P53–P55 (§4 K) and what the PaaS additionally keeps (§6), all `GATE` until shipped and observed; and gave the three copies one identical §6. 1.4 (2026-12-02) moved pi to 1.7.0 / pi-acp 0.0.35 in a locked `/opt/woow-pi` install, Claude Code to 2.1.331 / claude-agent-acp 0.114.0, Codex to 0.172.0 / codex-acp 2.12.1, and added the pi `settings.json` migration (`tuiMode`, `gpt-5.5`). 1.3 (2026-11-13) added Codex CLI/ACP as the third agent, deployment-private shared skills and MCP, and common migration checks. Runtime deployment and account authorization are tracked separately; this contract states the required behavior. 1.2 (2026-10-01) made the k3s leg the WOOW PaaS code-server cloud service; 1.1 (2026-09-30) moved the baseline to code-server 4.139.1, pi 0.99.1, pi-acp 0.0.34 and added Claude Code; 1.0 was 2026-09-10. |
| Baseline | `Woow_podman_code_server_package` @ `2df94fc` — parity is levelled **UP** to this feature set |
| Targets | `Woow_podman_code_server_package`, `Woow_ha_code_server_add_on`, `Woow_k3s_code_server_package` (since 1.2 a read-only mirror of the WOOW PaaS code-server cloud service; source of truth on the internal Gitea) |
| Authority | Where this file and a recon report, a README, or `docs/K3S_BLUEPRINT.md` disagree, **this file wins.** `docs/K3S_BLUEPRINT.md` is stale (StatefulSet / ingress-nginx / oauth2-proxy / Velero) and is superseded here by the realized `Woow_k3s_pi_agent_package` + `opendesign-2.0.0` house style. |
| Change control | Any change to §2 or §3 is one PR per repo, opened the same day (Asia/Taipei), referencing the same contract version bump. A target may not ship a §2 value the other two do not have. |

---

## 1. What "對齊" means

Three deployments are at parity when, for a user sitting in front of the browser IDE:

1. The IDE is the same build, opens on a fixed folder with no picker, and has the same relevant settings.
2. The ACP Client sidebar is present, its agent is `pi`, and the status bar goes green.
3. The chat webview renders and completes a message round-trip.
4. Typing bare `pi` in the integrated terminal starts an **already-signed-in** agent — no re-login prompt.
5. Terminal `pi` and the chat sidebar read and write **the same** state directory, and that directory is **private to this deployment** — no cross-deployment volume, no shared credential file.
6. Killing and recreating the container/pod loses no pi state, no workspace file, and no IDE user setting.

Anything outside that list is either a pinned value in §2/§3 (so it cannot drift) or explicitly out of scope in §6.

---

## 2. Pinned values — copied verbatim by all three targets

These are identical on every platform. A target that cannot reach one of these values is **not at parity**; it does not get a per-platform exception.

### 2.1 Software pins

| Key | Value | Notes |
|---|---|---|
| `CODE_SERVER_VERSION` | `4.151.0` | Code `1.151.0`. Matches the HA base `hassio-addons/vscode` v8.0.0, which ships 4.151.0 (its Dockerfile `CODE_SERVER_VERSION`). |
| `PI_CODING_AGENT_VERSION` | `1.7.0` | npm `@earendil-works/pi-coding-agent@1.7.0` (1.4), installed with `npm ci` from the shared `/opt/woow-pi/package.json` + `package-lock.json` (§2.4), separate from the Codex lockfile; `/usr/local/bin/pi` links into it. `patches/fix-unicode-space-paths.mjs` patches the `path-utils.js` module and the bundle chunk the CLI runs. Bumping it is a three-repo operation on the same Asia/Taipei day (§8). |
| `PI_ACP_VERSION` | `0.0.35` | npm `pi-acp@0.0.35` (1.4), same `/opt/woow-pi` lockfile; `/usr/local/bin/pi-acp` links into it. 0.0.x — expect churn; pin hard. |
| `CLAUDE_CODE_VERSION` | `2.1.331` | npm `@anthropic-ai/claude-code@2.1.331` (1.4; the npm `stable` tag on the day of the bump) (native binary via its optionalDependencies). Installed in npm's default prefix like pi. Self-update off (`DISABLE_AUTOUPDATER=1`). |
| `CLAUDE_AGENT_ACP_VERSION` | `0.114.0` | npm `@agentclientprotocol/claude-agent-acp@0.114.0` (1.4) — the ACP adapter the sidebar's `claude` agent runs. |
| `CODEX_CLI_VERSION` | `0.172.0` | npm `@openai/codex@0.172.0` (1.4; the version `codex-acp` 2.12.1 depends on, so the lockfile holds a single copy), locked with its transitive dependencies in the shared `/opt/woow-agent-tools/package-lock.json`. `codex` on `PATH` is the `woow-codex` wrapper around this CLI (§2.3). |
| `CODEX_ACP_VERSION` | `2.12.1` | npm `@agentclientprotocol/codex-acp@2.12.1` (1.4) — the ACP adapter the sidebar's `codex` agent runs through `codex-code`. Same lockfile. |
| `CLAUDE_CODE_EXTENSION_VERSION` | `2.1.331` | `anthropic.claude-code`, from **open-vsx only**, per-platform build (linux-x64 / linux-arm64). |
| `ACP_CLIENT_VERSION` | `0.2.0` | `formulahendry.acp-client`, fetched from **open-vsx only**. |
| `NODE_MAJOR` | `22` | pi runs as a subprocess and needs Node ≥ 22. code-server's own bundled Node is never touched. |
| Extension gallery | `https://open-vsx.org/vscode/gallery` / `https://open-vsx.org/vscode/item` | MS Marketplace ToS forbids third-party clients. Never `marketplace.visualstudio.com`. |
| Installed extension set | exactly `formulahendry.acp-client@0.2.0` + `anthropic.claude-code@2.1.331` (+ whatever the platform's base image already ships) | Three ACP adapters are pre-configured: `pi`, `claude`, and `codex`. See THREE_AGENTS.md for shared skills/MCP and separate authorization. |

The three-agent baseline (1.3) adds deployment-private shared skills and MCP; this contract is a requirement, not a claim that a running tenant has been upgraded.

### 2.2 pi data directory layout (identical on all three)

```
/data/pi-agent/                        # PI_AGENT_DATA_DIR / PI_CODING_AGENT_DIR. Must be a directory
├── .woow-pi-store                     #   marker shipped in the skeleton; proves the store was seeded
├── auth.json          0600            #   THE credential. OAuth pair, rewritten by pi on refresh -> must be RW, never a read-only Secret mount
├── settings.json      0600            #   {defaultProvider, defaultModel, tuiMode, packages[], theme}; pi-seed migrates it (§7)
├── models.json        0600            #   provider overrides; {"providers":{}} today
├── models-store.json  0600            #   refetchable catalogue cache — never migrated, never backed up
├── claude/            0700            #   CLAUDE_CONFIG_DIR (1.1): Claude Code login + settings + .claude.json, shared by terminal claude, the sidebar agent and the extension
├── home/                              #   $HOME of the pi subprocess (set by pi-code ONLY)
│   └── .pi/
│       ├── agent/skills -> ../../skills
│       └── pi-acp/session-map.json    #   ACP<->pi bridge state, authored only by the IDE side
├── sessions/                          #   transcripts
└── skills/
```

Image also ships `/opt/pi-agent-skel/` — the canonical empty skeleton (`home/.pi`, `sessions`, `skills`, `.woow-pi-store`) that `pi-seed` copies from.

### 2.3 Environment variables

| Variable | Value | Where it must be set |
|---|---|---|
| `PI_AGENT_DATA_DIR` | `/data/pi-agent` | container env (default inside `pi-code` too) |
| `PI_CODING_AGENT_DIR` | `/data/pi-agent` | container env **and** `/etc/profile.d/pi.sh` |
| `PI_TELEMETRY` | `0` | container env + `pi.sh` + `pi-code`. pi 1.7.0 removed telemetry reporting and this variable, so it is a no-op since 1.4. Kept so the three environments stay identical without a PaaS chart change and so a pi build that still reads it stays opted out; drop it in all three together. |
| `PI_SKIP_VERSION_CHECK` | `1` | container env + `pi.sh` + `pi-code` |
| `CLAUDE_CONFIG_DIR` | `/data/pi-agent/claude` | container env **and** `/etc/profile.d/claude.sh` (1.1). Must reach the code-server process so the extension host, the sidebar adapter and the Claude Code extension all inherit it. |
| `CODEX_HOME` (1.3) | `/data/pi-agent/codex` | container env + `codex.sh`; ACP and terminal use one private Codex state |
| `CODEX_PATH` (1.3) | `/usr/local/bin/codex` | container env + `codex-code`. ACP uses the same CLI as the terminal: `/usr/local/bin/codex` is the `woow-codex` wrapper, which puts the bubblewrap compatibility shim on `PATH` and execs the pinned CLI at `/opt/woow-agent-tools/node_modules/.bin/codex` (since HA #19 / podman #19 / k3s #7). |
| `DISABLE_AUTOUPDATER` | `1` | container env + `claude.sh` (1.1) |
| `TZ` | `Asia/Taipei` | container env |
| `LANG`, `LC_ALL` | `C.UTF-8` | container env |
| `HOME` (pi subprocess only) | `/data/pi-agent/home` | exported **inside `pi-code` only**. Never globally — overriding the IDE's HOME breaks code-server's own config/extension lookups. |
| **BANNED** `PI_CODING_AGENT_SESSION_DIR` | must be unset | the live HA `pi-ha` wrapper sets it; the contract drops it. Sessions live at `$PI_CODING_AGENT_DIR/sessions`. |
| **BANNED** `DEFAULT_WORKSPACE` | must be unset | proven no-op (commit `1e7c35d`); `workingDir` is the only mechanism that works. |
| **BANNED** `--default-workspace` flag | must not be used | does not exist in code-server. |

### 2.4 Shared files — byte-identical across the three repos

Podman and HA vendor the common files at the same paths and check `rootfs/opt/SHA256SUMS`. PaaS inherits those files from its digest-pinned Podman base. The manifest also covers `codex-code`, `woow-agent-sync`, `codex.sh`, and the shared tools/lockfile. Changes must reach all three source sets. Since 1.4 the manifest also covers `/opt/woow-pi/package.json` and `/opt/woow-pi/package-lock.json`.

| Path | sha256 (current) | Role |
|---|---|---|
| `/usr/local/bin/pi-code` | `8c8c840803a42c8b5c4d494d423320563a87e87326768326ea4e96e722d91f17` | the Pi ACP entrypoint. exits `78` if `$PI_AGENT_DATA_DIR` is not a dir; exports `HOME`, `PI_CODING_AGENT_DIR`, `PI_TELEMETRY`, `PI_SKIP_VERSION_CHECK`, and `GIT_CONFIG_GLOBAL` (pointed at the **login** HOME's `.gitconfig`, captured before `HOME` is overwritten — see P45); `exec pi-acp "$@"`. |
| `/etc/profile.d/pi.sh` | `8be97cdabbf7998db582b64382e5e4c5bc01ef494b967d6131c35772c60d4116` | terminal-pi env. Exports the three PI_* vars, deliberately **not** `HOME`. |
| `/usr/local/bin/pi-seed` | `3185ea206886586b1e6aa5c3c358bb84dcada49238e238d49e1dc3fc262a61f4` | idempotent `cp -an /opt/pi-agent-skel/. "$PI_AGENT_DATA_DIR"/` + `chmod 700`; seeds an absent `settings.json` with `tuiMode: "regular"` plus `PI_DEFAULT_PROVIDER`/`PI_DEFAULT_MODEL` when set (only `{"tuiMode":"regular"}` without a model); migrates an existing one (1.4, §7). Runs at every start. |
| `/etc/profile.d/claude.sh` | `40cb570db992ef5bc64c8712cbf325d260268643ae2860ce51c104b6b4deb6b8` | terminal-claude env (1.1): `CLAUDE_CONFIG_DIR` + `DISABLE_AUTOUPDATER`. |
| `/opt/woow-pi/package.json` | `32b592da1ca6631aedde12f7623adeae7402f3cac816f9c1202816d23186c381` | pi + pi-acp exact pins (1.4). |
| `/opt/woow-pi/package-lock.json` | `a947548c37eb62ce10bb875071aa69691966af971442385f991a8eebbfe70b40` | the full pi dependency tree, installed with `npm ci` (1.4). |
| `settings.json` seed | `00fab09d47e6015e28df5322e928e17ff6499d44266b4d014fc69239ca5e312a` (podman form; 1.0 was `399023d5…`; HA and k3s merge the seven keys of §2.5 instead of seeding this file) | see §2.5. |

### 2.5 Required VS Code settings keys

Seven keys are load-bearing and must be present with these exact values, whatever the file path (§3). 1.1 adds the `claude` agent:

```json
{
  "acp.agents": {
    "pi":     { "command": "pi-code",          "args": [], "env": {} },
    "claude": { "command": "claude-agent-acp", "args": [], "env": {} },
    "codex":  { "command": "codex-code", "args": [], "env": {} }
  },
  "security.workspace.trust.enabled": false,
  "security.workspace.trust.startupPrompt": "never",
  "security.workspace.trust.banner": "never",
  "security.workspace.trust.emptyWindow": false,
  "extensions.autoUpdate": "off"
}
```

`acp.agents.pi.command` is the **bare name** `pi-code`, resolved via `PATH`. Any platform that overrides `PATH` must keep `/usr/local/bin` on it. Workspace Trust must be off on all four keys: the ACP Client extension declares no `untrustedWorkspaces.supported`, so under Restricted Mode its view container never activates and the sidebar icon silently never appears.

Cosmetic, podman only since 1.2 (HA and k3s merge only the seven keys; see §6): `workbench.colorTheme: "Default Dark Modern"`, `terminal.integrated.defaultProfile.linux: "bash"`, `files.exclude` for `**/.git`, `**/.DS_Store`, `**/node_modules`.

### 2.6 Wrapper / binary names on `PATH`

| Name | Resolves to | Present on |
|---|---|---|
| `pi` | pi CLI 1.7.0 (link into `/opt/woow-pi`) | all three |
| `pi-acp` | pi-acp 0.0.35 (link into `/opt/woow-pi`) | all three |
| `claude` | Claude Code CLI 2.1.331 | all three (1.1) |
| `claude-agent-acp` | claude-agent-acp 0.114.0 | all three (1.1) |
| `pi-code` | `/usr/local/bin/pi-code` | all three |
| `pi-seed` | `/usr/local/bin/pi-seed` | all three |
| `codex` / `codex-acp` | Codex CLI 0.172.0 / ACP 2.12.1 | all three |
| `codex-code` | `/usr/local/bin/codex-code` | all three |
| `woow-agent-sync` | shared skills/MCP migration | all three |
| `node` | Node 22.x | all three |
| `pi-ha` | symlink → `pi` | **HA only**, muscle-memory compatibility with the current live add-on. Not a distinct behaviour. |

### 2.7 Health endpoint

`GET /healthz` on the container's own listening port → `200`. Probe cadence mirrors the podman `HEALTHCHECK`: interval 30 s, timeout 10 s, start period 15 s, 3 retries.

---

## 3. Per-platform values — where identical is impossible

| Value | podman | HA add-on | k3s | Why it cannot be identical |
|---|---|---|---|---|
| Listening port | `8080` (published `127.0.0.1:18443` by default; `CODE_SERVER_BIND`/`CODE_SERVER_PORT`) | `1337` | `8080` (Service `8080`) | HA Supervisor ingress is wired to upstream's `ingress_port: 1337` and its `code-server/run` hardcodes `--port 1337`. Changing it would mean replacing upstream's s6 run script. |
| Workspace path | `/workspace` ← host `~/Desktop` | `/share/projects` (option `config_path`) | `/workspace` ← Longhorn PVC `<release>-code-server-workspace` (20 Gi) | HA has no host bind; `/share` is the supervisor-granted, HA-visible surface and is already where the live add-on points. |
| How the folder is fixed | quadlet `WorkingDir=/workspace` | add-on option `config_path` (upstream's `code-server/run` `cd`s there and passes it positionally) | pod `workingDir: /workspace` | upstream `codercom` entrypoint hardcodes `code-server --bind-addr 0.0.0.0:8080 .`; only the CWD is honoured. HA's upstream run script takes the folder as an argument. |
| Run user / `HOME` | `coder` uid 1000, `HOME=/home/coder` | `root` uid 0, `HOME=/root` | `coder` uid 1000, `HOME=/home/coder` | HA add-ons run as root by supervisor convention; the upstream image is built that way. |
| VS Code user-data dir | `/home/coder/.local/share/code-server` | `/data/vscode` (upstream passes `--user-data-dir /data/vscode`) | `/home/coder/.local/share/code-server` | fixed by upstream's run script on HA. |
| settings.json path | `/home/coder/.local/share/code-server/User/settings.json` | `/data/vscode/User/settings.json` | same as podman | follows the user-data dir. |
| How settings get there | baked in the image (`/etc/skel` **and** the real path), then `install.sh` runs `pi-seed` and an idempotent merge into the persistent `User` volume | s6 oneshot `init-woow` seeds from `/root/.code-server/settings.json` if absent, then **idempotent `jq` merge** of the seven keys | initContainer seeds from ConfigMap if absent, then the same `jq` merge | Persistent `User` settings hide a new image default; each platform merges the pinned agent/trust keys while preserving unrelated edits. |
| Extension install mechanism | `code-server --install-extension` at build, then move the two pins into `/usr/lib/code-server/lib/vscode/extensions`; user installs go to a private volume | unpack the open-vsx `.vsix` into `/usr/local/lib/code-server/lib/vscode/extensions/formulahendry.acp-client-0.2.0` **and** append `formulahendry.acp-client#0.2.0` to `/root/vscode.extensions` | the 2026-10-01 PaaS image layer moves the pinned extensions from the older Podman base's user directory to the built-in directory, and adds the zh-hant pack | On all three, pinned extensions must stay image-owned while runtime user extensions survive recreation. The current PaaS derivative assumes an older Podman base layout and must be revised before changing its base digest. |
| Node 22 source | NodeSource apt `node_22.x` | official `nodejs.org` tarball → `/opt/node22`, symlinks in `/usr/local/bin` | the podman image (the PaaS layer builds on it) | upstream vscode image exact-pins Debian 13 apt versions and ships **no** system node; a tarball avoids fighting those pins and avoids an untested NodeSource-on-trixie path. |
| pi state persistence | internal named volume `woow-code-server-pi-data` → `/data/pi-agent` | add-on `/data/pi-agent` (supervisor-managed persistent dir) | Longhorn PVC `<release>-code-server-pi-data` (5 Gi) → `/data/pi-agent` | different storage substrates; the **mount path is identical and that is what the contract requires**. |
| IDE user-data persistence | internal volume `woow-code-server-ide` → `/home/coder/.local/share/code-server/User` | already persistent (`/data/vscode`) | pi-data PVC subPath `ide-user` → same path | — |
| Front door | code-server password (a YAML config from the podman secret `code-server-config`, read through `$CODE_SERVER_CONFIG`), loopback HTTP plus an SSH forward, the optional tailscale sidecar (tailnet HTTPS) or a same-host proxy | HA Supervisor ingress, `--auth none` | PaaS Cloudflare tunnel subdomain → ClusterIP; code-server's own password (`PASSWORD` from a k8s Secret); `--trusted-origins` = the public host | one authenticated gate per platform; the mechanism differs, the property does not. |
| Credential storage | podman secret `code-server-config`, mounted read-only (never in the unit, `podman inspect` or the create command) | none (HA session is the gate) | Secret `<release>-code-server-secret`, key `admin_password`, managed by the PaaS platform (shown once at launch; reset or tenant-set from the service page) | never a literal in git. |
| Supervision | Quadlet `Restart=always` + health timer | HA Supervisor + `watchdog:` | Deployment + kubelet probes | the systemd health timer has **no** counterpart elsewhere and must not be recreated. |
| Image | `localhost/woow-code-server:<VERSION>`, built locally by `scripts/install.sh` (`Pull=never`); the GHCR `main-<sha>` images from build.yml are not consumed by the podman target | `ghcr.io/woowtech/woow-ha-code-server-{arch}:<ver>` | `jcr-prod.woowtech.io/woow-paas-docker-local/code-server:<tag>@sha256:…` — a thin PaaS layer (`woow-paas/paas-odoo-ci` `code-server/`) on **the podman image** `ghcr.io/woowtech/woow-code-server-amd64`, consumed by digest through its JCR mirror | HA must layer on `ghcr.io/hassio-addons/vscode/<arch>:8.0.0` to keep ingress + s6 + `ha` CLI + the 5 vendored extensions; podman and k3s can and must share one base image so the pi layer cannot drift; the PaaS layer adds only non-§2 extras (§6). |
| Public hostname | none by default (loopback `:18443`); optionally `https://<TS_HOSTNAME>.<tailnet>.ts.net/` through the tailscale sidecar | `https://woowtech-ha.woowtech.io/api/hassio_ingress/<token>/` | per tenant, `https://paas-cs-<workspace>-<id>.woowtech.io` | — |
| One-time pi-state reset (1.5, `GATE`) | Cockpit maintenance action `reset-pi-state` (podman #33, package 4.139.1-14 and later), i.e. `scripts/reset-pi-state.sh --yes`: stops a running `code-server.service`, removes the volume `woow-code-server-pi-data` (all of `/data/pi-agent`), lets its Quadlet volume unit create it empty and starts the service again; `pi-seed` seeds at start. One invocation is one reset. | Option `reset_code` (add-on 0.1.27 and later). `NEW` makes the next start write a code to `/data/.woow-maintenance/reset-code` and print it in the add-on log; the code, valid for 24 h, makes the next start reset once, after the `reset_pi_state` check and before `pi-seed`, code-server, the connectors, `packages` and `init_commands`. Each item is first renamed into `/data/.woow-maintenance/trash/` and deleted there. It removes everything under `/data/pi-agent` except `home/` (only `home/.pi` goes), `ide-user/`, `extensions/`, `omnigent/`, `.velero/` and `lost+found/`, and `/data/claude`. The receipt `started` in `/data/.woow-maintenance/receipts` is written before anything is moved; a used, expired, unknown or malformed code does nothing and never stops the start. The current code and the trash are left out of add-on backups. A reset that was cut off is recorded as `interrupted` and is **not** repeated: it needs a new code (the PaaS runs such a request again, because the IDE cannot have run in between; on HA it can). `reset_pi_state` stays disabled (top note). | service page「維護」button: the platform writes `maintenance.resetPiState` = `<32 hex>.<epoch s>` (code-server chart 0.1.16, published; 0.1.15 was the first chart with it, the published 0.1.14 has no `maintenance` support; the button itself has been live since platform release f17 on 2026-12-22, see the status below) in the one deploy the button starts and in no later deploy (reset-credentials and rollback send no request and keep the release's current value); the pod is recreated and `files/maintenance.sh` runs in the `pi-seed` initContainer before the image's `pi-seed`. It removes everything under `/data/pi-agent` except `home/` (only `home/.pi` goes), `ide-user/`, `extensions/`, `omnigent/`, `.woow-maintenance/`, `lost+found/` and, since chart 0.1.16, `.velero/` (§6); receipts in `/data/pi-agent/.woow-maintenance/receipts` keep a done request from running again on that volume, and since chart 0.1.16 also a request that could not remove everything, which is recorded `failed` instead of `done`; a request whose init container was killed after `started` runs again at the next start; a request is valid for 24 h (and up to 1 h ahead of the node's clock). | Each platform triggers it from its own control surface (Cockpit action, a code in the add-on's options, PaaS button; HA's old switch is disabled since 0.1.22), and on k3s the pi-data PVC also holds HOME, the IDE data and the Omnigent binding, which podman and HA keep elsewhere or do not have. What it removes and keeps: below, and §6. |

**One-time pi-state reset (1.5, `GATE`).** One action per target signs all three agents out and empties their state. What it removes and keeps is the same on all three, except two directories that the PaaS and HA also keep (fourth bullet, §6):

- **Removed:** the agent state under `/data/pi-agent`: pi's login and state (`auth.json`, `settings.json`, `models.json`, `models-store.json`, `sessions/`, `skills/`, `.woow-pi-store`), the Claude Code login and settings (`claude/`, and on HA the 0.1.6 leftover `/data/claude`), the Codex login and state (`codex/`), the shared skills/MCP source (`shared/`), connector state (`connectors/`), the opt-in persistent npm prefix (`npm-global/`), any other agent state there, and pi's part of HOME (`home/.pi`).
- **Kept:** the workspace, the IDE user settings and user-installed extensions, the front-door credential, the tenant's SSH keys and git identity, and the platform's other settings (podman env file, HA options, PaaS values).
- **Then:** `pi-seed` seeds a fresh store (`PI_DEFAULT_*`, §7) before the IDE starts, and each agent needs one login again (§7). The reset never runs while the IDE runs, and one request resets once: after an interruption the PaaS finishes the same request at the next start and HA needs a new code; a PaaS reset that could not remove something is recorded `failed` and is not run again (chart 0.1.16).
- The PaaS and, since add-on 0.1.27, HA also keep `home/` (except `home/.pi`) and `omnigent/` under `/data/pi-agent`; §6 says why.
- **Agent Connect worktrees are deleted on all three targets.** Agent Connect (Paseo) keeps its daemon state (`PASEO_HOME`) in `/data/pi-agent/connectors/paseo/daemon` on podman, HA and the PaaS alike, and by default creates the git worktrees of its tasks under `worktrees/` there. Every target removes `connectors/` (podman removes the whole volume), so those worktrees go with the reset, uncommitted changes in them included. The workspace itself is not touched. Commit or push work done in an Agent Connect worktree before a reset.
- **Status (`GATE`):** written on 2026-12-09, before any target shipped it, corrected in 1.6 (2026-12-19), updated in 1.7 (2026-12-22) and, for the PaaS, on 2026-12-27. Podman: #33 merged on 2026-12-12 and shipped in package 4.139.1-14 (2026-12-15); a host has the action once it runs that package or later. HA: the fix (`woow-reset-pi-state`, add-on 0.1.21) was merged and released, add-on 0.1.22 disabled the HA reset again, and add-on 0.1.27 (released 2026-12-22) has it back with a one-time code (top note). PaaS: the code-server chart published as 0.1.14 has no `maintenance` support (1.5 named 0.1.14 for the reset while that chart was still unpublished); 0.1.15 carried the first `files/maintenance.sh`; chart 0.1.16, published from the internal Gitea on 2026-12-20 (mirrored to the k3s repository Woow_k3s_code_server_package on 2026-12-27, #25), keeps `.velero/` and records a partial reset as `failed`. Chart 0.1.16 with the image `code-server:20261208.0806` on a real Longhorn volume passed a reset acceptance run in an isolated test environment before the platform release. The platform button that writes the request was released with platform release f17 on 2026-12-22, for the workspace's owners and admins (role checks for other members passed on the staging platform on 2026-12-25); the platform's Code Server template deploys chart 0.1.16 with that image, and an existing service still on an older chart needs a redeploy to 0.1.16 before the button can work. On 2026-12-23 the button reset a disposable member's service on the production platform twice: the pi, Claude Code and Codex logins and state, `connectors/`, `shared/`, `npm-global/` and `home/.pi` were removed, the kept items (workspace, other files in `home/`, `ide-user/`, `extensions/`, `omnigent/`) were still there, the store was seeded again and the receipt recorded `done` (non-author review: accepted with notes). That run covers P53 and P54 in substance, not P55 (a restart without a new request), `.velero/` (that volume had none), a new agent login or Agent Connect worktrees, which have test-environment evidence only. Since platform release f18 (2026-12-26) the button's description and confirmation also say that Agent Connect worktrees are deleted. No target has been observed passing P53–P55 in full.

---

## 4. Parity checklist

Every row is a command. Define the target adapter first:

```bash
# --- podman ---
CX(){ podman exec -u coder code-server "$@"; }
BASE=http://127.0.0.1:18443           # the install default; loopback is a secure context — see P31

# --- HA (run from /home/woowtechcluster1/woow-code-server-align) ---
HAC=$(./sshha.sh 'docker ps --format "{{.Names}}" | grep woow_ha_code_server' | tr -d '\r')
CX(){ ./sshha.sh "docker exec $HAC $*"; }
BASE=https://woowtech-ha.woowtech.io/api/hassio_ingress/<token>   # needs an ingress_session cookie

# --- k3s (WOOW PaaS cloud service: one Helm release per tenant) ---
NS=paas-ws-<workspace>; REL=svc-<id>   # the service page's Namespace / Helm Release
CX(){ kubectl -n "$NS" exec "deploy/$REL-code-server" -c code-server -- "$@"; }
BASE=https://paas-cs-<workspace>-<id>.woowtech.io
```

### A. Identity and versions

| # | Assertion | Command | Expected |
|---|---|---|---|
| P01 | code-server version | `CX code-server --version \| head -1` | starts `4.151.0`, contains `with Code 1.151.0` |
| P02 | pi version | `CX pi --version` | `1.7.0` exactly |
| P03 | pi-acp on PATH | `CX sh -c 'command -v pi-acp'` | non-empty |
| P04 | pi-acp version | `CX jq -r .version /opt/woow-pi/node_modules/pi-acp/package.json` | `0.0.35` exactly (1.4: no longer a global npm package) |
| P05 | Node ≥ 22 | `CX node --version` | `v22.` prefix |
| P06 | Timezone | `CX sh -c 'echo $TZ; date +%Z'` | `Asia/Taipei` / `CST` |
| P07 | Base tooling | `CX sh -c 'for b in git ssh jq curl python3 python pip3 node npm pi pi-acp pi-code pi-seed claude claude-agent-acp; do command -v $b >/dev/null \|\| echo MISSING:$b; done'` | empty output |

### B. Extension + ACP wiring

| # | Assertion | Command | Expected |
|---|---|---|---|
| P08 | Extension installed at the pin | `EXT_INSTALLED` (target-specific built-in extension directory check in `tests/lib/parity.sh`) | exit 0 |
| P09 | The three required ACP adapters, preserving any user-added agents | `CX jq -e '.["acp.agents"] \| has("claude") and has("codex") and has("pi")' "$SETTINGS"` | exit 0 |
| P10 | ACP command is `pi-code` | `CX jq -e '.["acp.agents"].pi.command=="pi-code"' "$SETTINGS"` | exit 0 |
| P11 | Workspace Trust fully off (4 keys) | `CX jq -e '.["security.workspace.trust.enabled"]==false and .["security.workspace.trust.startupPrompt"]=="never" and .["security.workspace.trust.banner"]=="never" and .["security.workspace.trust.emptyWindow"]==false' "$SETTINGS"` | exit 0 |
| P12 | Extension auto-update off | `CX jq -e '.["extensions.autoUpdate"]=="off"' "$SETTINGS"` | exit 0 — **the string `"off"`, not `false`**. code-server 4.135.0 declares this setting as `{type:"string", enum:["on","off"], default:"on"}` and decides with `getAutoUpdateValue() !== "off"`, so a boolean leaves auto-update ON. |
| P13 | `pi-code` present + executable | `CX test -x /usr/local/bin/pi-code` | exit 0 |
| P14 | `pi-code` is byte-identical everywhere | `CX sha256sum /usr/local/bin/pi-code` | `8c8c840803a42c8b5c4d494d423320563a87e87326768326ea4e96e722d91f17` |
| P15 | `pi-code` re-scopes HOME | `CX grep -c '^export HOME="${PI_AGENT_DATA_DIR}/home"' /usr/local/bin/pi-code` | `1` |
| P16 | `pi-code` execs the adapter, not pi | `CX grep -c '^exec pi-acp' /usr/local/bin/pi-code` | `1` |
| P17 | `pi-code` guard fires when the store is gone | `CX sh -c 'PI_AGENT_DATA_DIR=/nonexistent pi-code; echo $?'` | `78` |
| P18 | `/usr/local/bin` is on the extension host PATH | `CX sh -c 'echo $PATH \| tr : "\n" \| grep -qx /usr/local/bin'` | exit 0 |
| P40 | Claude Code version (1.1) | `CX sh -lc 'claude --version'` | starts `2.1.331` |
| P41 | Claude extension at the pin (1.1) | `CLAUDE_EXT_INSTALLED` (target-specific built-in extension directory check in `tests/lib/parity.sh`) | exit 0 |
| P42 | Sidebar claude agent (1.1) | `CX jq -e '.[\"acp.agents\"].claude.command==\"claude-agent-acp\"' \"$SETTINGS\"` | exit 0 |
| P43 | Claude state on the pi volume (1.1) | `CX sh -lc 'echo $CLAUDE_CONFIG_DIR; stat -c %a \"$CLAUDE_CONFIG_DIR\"'` | `/data/pi-agent/claude` / `700` |
| P44 | claude.sh byte-identical (1.1) | `CX sha256sum /etc/profile.d/claude.sh` | `40cb570db992ef5bc64c8712cbf325d260268643ae2860ce51c104b6b4deb6b8` |

`$SETTINGS` = `/home/coder/.local/share/code-server/User/settings.json` (podman, k3s) or `/data/vscode/User/settings.json` (HA).

### C. Terminal pi

| # | Assertion | Command | Expected |
|---|---|---|---|
| P19 | profile.d shipped byte-identical | `CX sha256sum /etc/profile.d/pi.sh` | `8be97cdabbf7998db582b64382e5e4c5bc01ef494b967d6131c35772c60d4116` |
| P20 | An interactive shell sees the state dir | `CX sh -lc 'echo $PI_CODING_AGENT_DIR'` | `/data/pi-agent` |
| P21 | Telemetry + version check off in a plain shell | `CX sh -lc 'echo $PI_TELEMETRY $PI_SKIP_VERSION_CHECK'` | `0 1` |
| P22 | Set at container level, not only in a wrapper | `CX env \| grep -E '^PI_(AGENT_DATA_DIR\|CODING_AGENT_DIR\|TELEMETRY\|SKIP_VERSION_CHECK)='` | 4 lines |
| P23 | `~/.pi` **skills bridge** symlink (NOT a state fallback — only `agent/skills` lives under it; auth/settings/sessions are one level up and reachable only via `PI_CODING_AGENT_DIR`) | `CX sh -c 'readlink -f $HOME/.pi'` | `/data/pi-agent/home/.pi` |
| P24 | Session-dir env is **not** set | `CX sh -lc 'test -z "$PI_CODING_AGENT_SESSION_DIR"'` | exit 0 |
| P25 | Bare `pi` is signed in (no login prompt) | `CX sh -lc 'pi --print "say ok" 2>&1 \| head -3'` | no `login`/`auth` prompt; a model reply |

### D. pi state — internal and private

| # | Assertion | Command | Expected |
|---|---|---|---|
| P26 | Store exists and is writable by the run user | `CX sh -c 'test -d /data/pi-agent && test -w /data/pi-agent'` | exit 0 |
| P27 | Store was seeded | `CX sh -c 'test -f /data/pi-agent/.woow-pi-store && test -d /data/pi-agent/home && test -d /data/pi-agent/sessions && test -d /data/pi-agent/skills'` | exit 0 |
| P28 | Credential present and private | `CX sh -c 'test -r /data/pi-agent/auth.json && stat -c %a /data/pi-agent/auth.json'` | `600` |
| P29 | **No cross-deployment sharing** | podman: `podman inspect code-server --format '{{range .Mounts}}{{.Name}} {{end}}' \| grep -c pi-agent-data` → `0`; k3s: `kubectl -n $NS get pvc $REL-code-server-pi-data -o jsonpath='{.spec.accessModes}'` → `["ReadWriteOnce"]`; HA: `CX sh -c 'ls /data/pi-agent'` reads the add-on's own `/data`, unreachable from any other add-on | no shared store |
| P30 | State survives recreation | recreate the container/pod, then re-run **P27 + P28** | both still pass |

### E. Transport and the chat webview

| # | Assertion | Command | Expected |
|---|---|---|---|
| P31 | Origin is a secure context | browser at `$BASE`, console: `window.isSecureContext` | `true` (HA/k3s via trusted cert; podman via `http://127.0.0.1:18443` or the optional tailscale sidecar) |
| P32 `GATE` | Webview ServiceWorker registers | browser console: `navigator.serviceWorker.getRegistrations().then(r=>console.log(r.map(x=>x.scope)))` | includes a scope ending `/stable-<commit>/static/out/vs/workbench/contrib/webview/browser/pre/`, where `<commit>` is the second field of `CX code-server --version \| head -1` (4.151.0: `65ea9ef6762a592e3cf1bf0d5ca810d8d86b86f4`). HA (base 8.0.0): `/stable-<commit>-<mark>/static/…/pre/`, where `<mark>` is 8 hex characters the base adds at build time |
| P33 `GATE` | Chat webview renders and round-trips | open the ACP sidebar, send "say ok" | a reply renders; console free of `'crypto.subtle' is not available` and `Could not register service worker: SecurityError` |
| P34 | The webview host is served | `C=$(CX code-server --version \| awk 'NR==1{print $2}'); curl -o /dev/null -w '%{http_code}' "$BASE/stable-$C/static/out/vs/workbench/contrib/webview/browser/pre/service-worker.js"` | `200`. HA (base 8.0.0): use `stable-$C-<mark>`, the path segment of P32's scope; `stable-$C` alone is not served there |
| P35 | The PWA SW scope header survives the proxy | `curl -sI "$BASE/_static/out/browser/serviceWorker.js" \| grep -i service-worker-allowed` | `Service-Worker-Allowed: /` |
| P36 | Long-lived WebSocket survives idle | leave the tab idle 150 s, then type in the editor | no "Connection lost" that fails to auto-recover (Cloudflare closes idle WS at 100 s on HA **and** k3s) |
| P37 | No ServiceWorker-stubbing shim is in the path | `CX sh -c 'test ! -f /etc/nginx/nginx.conf \|\| ! grep -q "SW.register" /etc/nginx/nginx.conf'` | exit 0 — the pi-agent add-on's `</head>` shim **must never** be copied here; it neutralises `navigator.serviceWorker` and would blank the chat panel |

### F. IDE behaviour and persistence

| # | Assertion | Command | Expected |
|---|---|---|---|
| P38 | `/healthz` is 200 in-container | `CX sh -c 'curl -sf http://127.0.0.1:$PORT/healthz >/dev/null'` (`PORT`=8080 or 1337) | exit 0 |
| P39 | Root URL is the IDE or the login gate, never anonymous workbench | `curl -o /dev/null -w '%{http_code}' "$BASE/"` | `200` or `302` |
| P40 | Opens on a fixed folder, no picker | `CX sh -c 'cat /proc/1/cmdline \| tr "\0" " "'` (podman/k3s) / `CX pgrep -af code-server` (HA) | contains the workspace path or CWD == workspace |
| P41 | Workspace is persistent | write a file in the workspace, recreate, re-read | file present |
| P42 | IDE user settings persist across recreation | edit an unrelated setting, recreate, re-check | edit still present, and P09–P12 still pass |
| P43 | Credential is not in git | `git -C <repo> grep -nE 'PASSWORD=|SUDO_PASSWORD=' -- . \| grep -v EnvironmentFile` | no literal secret |
| P44 | Same shared files in every repo | `sha256sum -c rootfs/SHA256SUMS` in each repo | all OK |

### J. Real-coding verification (2026-09-11)

Everything above this section tests plumbing — that pi is installed, that a
config key exists, that a path resolves. None of it ever made pi write a line
of code. This section records the first run that did: **5 functional projects
built on each of the 3 deployments through the real pi TUI, then independently
re-run by a different agent that was told to trust nothing.**

Result: **15/15 work, 0 overclaimed.** Each project targets a fix from the
2026-09 field test, so a regression surfaces as a broken project rather than a
silently-passing grep:

| Project | Targets | Independently verified by |
|---|---|---|
| `py-cli` unit converter + pytest | F2 (venv/pip) | `4 passed`, plus CLI values not in the tests |
| `node-lib` CSV parser + `node --test` | F6 (npm/PATH) | `# pass 3`, plus a quoted-comma assertion |
| `web-app` tip calculator + HTTP serve | control case | `COMPUTE_OK`, served page returns `200` |
| `git-flow` branch + `--no-ff` merge | F5 (git identity) | 3 commits, 2-parent merge, one non-empty author |
| `zhtw-unicode` U+3000 vs ASCII filenames | F1 (space folding) | two distinct inodes, `DISTINCT_OK`, byte-level filenames |

**P52 — the panel and the terminal commit as the same person.** This is the F5
fix proven end to end rather than asserted from a wrapper's source. Two real
git repositories were built on the same machine, one through each interface:

```
podman  ACP panel pi : WOOWTECH Code Server <woowtech@designsmart.com.tw>
podman  terminal  pi : WOOWTECH Code Server <woowtech@designsmart.com.tw>
ha      ACP panel pi : root <root@a020c0ec-woow-ha-code-server.local.hass.io>   (through ingress)
ha      terminal  pi : root <root@a020c0ec-woow-ha-code-server.local.hass.io>
```

All three deployments now have the panel side proven with a browser, not
inferred.

**P31/P32/P33 are now OBSERVED, not just specified** — the first time the chat
webview has been driven by a browser on this deployment set:

- **k3s** — over the public trusted-cert tunnel. `isSecureContext true`, the
  webview iframe renders at non-zero size, the agent quick-pick lists `pi`,
  the status bar reaches `ACP: pi`, and a prompt produced a working
  `to_roman()` that passed 7 independent cases.
- **podman** — over an SSH port-forward to `http://127.0.0.1:18443`. Confirms
  the README's workaround: **localhost is a secure context even on plain
  HTTP**, so the service worker registers and the panel works.
- **HA** — **verified through real Supervisor ingress**, which is the transport
  the add-on's own Dockerfile flags as the risky one. Four levels of nesting
  (HA page → ingress iframe → code-server → webview iframe → chat iframe) and
  it still works: the panel renders, the agent quick-pick lists `pi`, the
  adapter reports `pi ACP adapter` on `/share/projects`, and it picked up that
  workspace's `AGENTS.md` as context on its own.

  P32 is satisfied to the letter — the registered scopes include
  `…/api/hassio_ingress/<token>/stable-<commit>/static/out/vs/workbench/contrib/webview/browser/pre/`,
  i.e. the webview service worker registers *under the ingress path*. P33's two
  named errors are absent: `'crypto.subtle' is not available` × 0,
  `Could not register service worker` × 0, `SecurityError` × 0.

  Reaching it needs the sidebar panel route (`/<addon-slug>`) driven through
  the SPA — a hard GET to `/hassio/addon/<slug>/info` returns 404, and the
  `ingress_url` from `ha addons info` returns 401 on its own because the
  ingress session cookie has not been created yet.

  Two things that look like faults and are not: the **ACP Client icon hides in
  the activity bar's "Additional Views" overflow** below roughly 1000 px of
  viewport width, and the console carries ~108 `Error creating chat editing
  session content folder` lines. The latter is VS Code's **built-in** chat
  (no account connected), not the ACP panel, and it is present on all three
  deployments.

**P36 — OBSERVED on all three (2026-09-11).** This was the last unverified
assertion, because it is the only one that needs a genuinely idle wait rather
than a command. Method: open a file in the editor, leave the tab completely
untouched for 180+ s (no polling, no scripted interaction), then type and save
— and confirm the character reached the file **from inside the container**,
which is the only proof that the round trip actually happened.

| | Path | Idle | Result |
|---|---|---|---|
| k3s | Cloudflare tunnel | 180 s | PASS — edit landed |
| HA | Cloudflare **+ Supervisor ingress** | 185 s | PASS — edit landed |
| podman | LAN, no Cloudflare (control) | 185 s | PASS — edit landed |

No `Connection lost` / `Reconnecting` / `Disconnected` appeared on any of them,
and the status bar was unchanged after the wait.

**Why it passes, rather than passing by luck.** Cloudflare really does close
idle WebSockets at 100 s, so the connection must not be idle — and it is not.
code-server's `heartbeat` file was watched for 120 s while the tab sat
untouched:

```
00:56:46  →  00:57:46  →  00:58:46      (every 60 s, browser never touched)
```

The client pings roughly once a minute, comfortably inside the 100 s window, so
the TCP connection never goes quiet long enough for Cloudflare to reap it.
**This is the thing to re-check if a future proxy shortens its idle timeout
below ~60 s** — that, not the 100 s figure, is the real margin.

**Two operational gotchas found while doing this, both worth knowing:**

- **A bare `pi --model <name>` can pick an unauthenticated provider.** In the
  2026-09 test the bare `gpt-5.5` resolved to Azure (named
  `azure-openai-responses` then; `azure` since pi 1.0.3), and the TUI died with
  `No API key found for …`. Only `openai-codex` is logged in. Always qualify:
  **`--model openai-codex/gpt-5.6-sol`** (`gpt-5.5` left the openai-codex
  catalog in pi 1.4.0). `settings.json` is
  unaffected because it stores `defaultProvider` separately — which is exactly
  why this only bites on the command line.
- **`pip install --user` is blocked by PEP 668** on this Debian base
  (`externally-managed-environment`), and **pytest is not in the image**. The
  working route, and the one to put in any Python project's instructions, is a
  venv on the workspace volume:
  `python3 -m venv .venv && .venv/bin/pip install pytest`. Verified: pytest
  9.1.1 installs and runs.

### G. Ship gates

- A target may be tagged **PARITY-A** when P01–P30 + P38–P44 pass.
- A target may be tagged **PARITY-FULL** only when P31–P37 also pass.
- podman is expected to be **PARITY-A**, and PARITY-FULL from `127.0.0.1` (or through the optional tailscale sidecar, which gives a browser-trusted tailnet certificate; `scripts/install.sh --with-tailscale`).
- HA ships **PARITY-A** in `0.1.0`; `0.2.0` claims PARITY-FULL only after P32/P33 are observed in a browser, otherwise the §5.2 fallback ladder applies.
- **P45–P51 (§H below) are part of PARITY-A.** Every one of them exists because something shipped broken and no existing check caught it.

### H. Regressions found by the 2026-09 field test

Every assertion here exists because something shipped broken and no existing
check caught it. They are part of **PARITY-A**.

| # | Assertion | Command | Expected |
|---|---|---|---|
| P45 | Terminal pi and panel pi agree on git identity — the check P15 could not make, because it only greps the wrapper's source | `CX sh -lc 'git config --global --list \| grep ^user.'` **and** `CX sh -lc 'PI_AGENT_DATA_DIR=/data/pi-agent HOME=/data/pi-agent/home GIT_CONFIG_GLOBAL="$HOME_ORIG/.gitconfig" git config --global --list \| grep ^user.'` | identical `user.name` / `user.email`, or both empty |
| P46 | `git commit` works out of the box in a fresh repo | `CX sh -lc 'cd $(mktemp -d) && git init -q . && git commit -q --allow-empty -m t; echo $?'` | `0` (was `128`: git's identity auto-detect needs a hostname containing a dot, which podman and k3s hostnames do not have) |
| P47 | Unicode-space paths resolve exactly — the shipped verifier, not a source grep | `CX node /opt/patches/f1-verify.mjs` | exit 0, `F1 OK` |
| P48 | The Unicode patch is actually present in every copy | `CX sh -c 'grep -lr "PATCHED (Woow pi-agent image)" $(dirname $(dirname $(readlink -f $(command -v pi)))) \| wc -l'` | `>= 2` (the original incident was a patch script that was never invoked — a build-time assertion cannot catch that) |
| P49 | pip and venv work for the run user | `CX sh -lc 'python3 -m pip --version && python3 -m venv /tmp/p49 && echo ok'` | `ok` |
| P50 | `npm install -g` works as the run user, and the result is on PATH in a **login** shell | `CX sh -lc 'npm install -g --silent cowsay@1.6.0 && command -v cowsay'` | a path under the npm prefix |
| P51 | `pi` is on PATH in a login shell, not only via the image ENV | `CX sh -lc 'command -v pi'` and `CX sh -c 'command -v pi'` | same path from both |

### K. One-time pi-state reset (1.5)

Trigger the reset the way §3 describes for the target, then check before anyone signs in again. These rows are `GATE` (header note) and join PARITY-A for a target once it ships the reset and they have been observed there.

| # | Assertion | Command | Expected |
|---|---|---|---|
| P53 `GATE` | The reset signs every agent out and seeds a fresh store | `CX sh -c 'for f in auth.json claude/.credentials.json codex/auth.json; do test ! -e "/data/pi-agent/$f" \|\| echo LEFT:$f; done'`; HA also `CX sh -c 'test -z "$(ls -A /data/claude 2>/dev/null)" \|\| echo LEFT:/data/claude'`; then re-run P27 | empty output; P27 passes |
| P54 `GATE` | The reset keeps the tenant's work | before the reset write `p54` into the workspace and add an unrelated key to `$SETTINGS`; after it read both back and re-run P09–P12 | both present; P09–P12 pass. HA also: `/data/.ssh`, `/data/git/.gitconfig` and files in `/data/pi-agent/home/` other than `.pi` are still there. k3s also: files in `~` other than `~/.pi`, and `/data/pi-agent/omnigent/`, are still there (§6) |
| P55 `GATE` | One request runs once | after the reset `CX sh -c 'touch /data/pi-agent/sessions/p55'`, then restart/recreate the container/pod (HA: restart the add-on) without a new request | `sessions/p55` still exists. HA: restart twice with the used code still in `reset_code`; both starts succeed, and the last line of `/data/.woow-maintenance/receipts` for that code is `resetPiState <code>.<epoch s> done <UTC time>`; k3s: the last line of `/data/pi-agent/.woow-maintenance/receipts` is `resetPiState <request> done` |


---

## 5. Per-target file plan (summary; detail in the three designs)

### 5.1 `Woow_podman_code_server_package` — change, do not rewrite

Change: `quadlet/code-server.container` (external volume out, two internal volumes in), two new `quadlet/*.volume` files, `Containerfile` (`/opt/pi-agent-skel` + `/data/pi-agent` skeleton, `pi-seed`, `SHA256SUMS`), `rootfs/usr/local/bin/pi-seed` (new), `scripts/install.sh`, `scripts/uninstall.sh`, `scripts/migrate-pi-state.sh` (new), `tests/*` (portable adapter + drop the three sibling-artefact checks), both READMEs, `docs/plans/`.
Reason: the wrapper contract (`pi-code`, `pi.sh`, the `~/.pi` symlink) all hardcode `/data/pi-agent`; only the *provider* of that path changes. Everything that documents the path as **shared** becomes false the moment it is internal, and there are 11 files that say so.

### 5.2 `Woow_ha_code_server_add_on` — new, layered

Layer on `ghcr.io/hassio-addons/vscode/{arch}:8.0.0` so HA ingress, s6-rc, the `ha` CLI, oh-my-zsh and the 5 vendored extensions keep working untouched. Add: Node 22, pi, pi-acp, the ACP extension into the *builtin* extensions dir, the three shared rootfs files, one s6 oneshot (`init-woow`) that seeds the store, `jq`-merges the seven settings keys and publishes the PI_* env into `/run/s6/container_environment/`, and one dependency edge so it runs before `init-code-server`.
Reason: the entire pi wiring today lives in unversioned supervisor options (`packages` + 7 `init_commands`) that vanish on any options reset, install network failures abort the whole add-on, and the install is unpinned so it froze at pi 0.74.2 forever.
**Do not** copy the pi-agent add-on's `nginx.conf`. code-server emits relative URLs and needs no prefix rewriting; that shim also stubs out `navigator.serviceWorker`, which would guarantee a blank chat panel (P37).

### 5.3 `Woow_k3s_code_server_package` — read-only mirror of the PaaS cloud service (since 1.2)

Source of truth on the internal Gitea: `woow-paas/woow-paas-charts` `charts/code-server` (the chart) and `woow-paas/paas-odoo-ci` `code-server/` (the image layer); this repo mirrors both byte-for-byte (`chart/`, `image/`, `MIRROR.md`, `scripts/sync-from-gitea.sh`).
Chart: one release per tenant with release-prefixed names; two PVCs (workspace, pi-data); code-server's own password from the platform-managed Secret (a password change never changes the pod template); a `pi-seed` initContainer that seeds `/data/pi-agent` and `jq`-merges the seven §2.5 keys; default-deny NetworkPolicy (DNS + public internet + same namespace); non-root, `capabilities: drop: [ALL]`, `allowPrivilegeEscalation: false`, `automountServiceAccountToken: false`; RWO + `Recreate`; no backup CronJob.
Image: a thin layer on the podman image (by digest), adding only the §6 PaaS extras; built, verified and published by `paas-odoo-ci` behind a prod approval gate. One base image, zero drift in the §2 set; the cluster is amd64-only.
The 1.0/1.1 single-instance chart (`charts/code-server` with its own cloudflared, namespace `code-server`, `code-server-woow-k3s.woowtech.io`) is preserved on the repo's `legacy/k3s-single-instance` branch and `legacy-v0.1.0` tag; that deployment was retired in favour of the PaaS service.

---

## 6. Deliberately NOT aligned

| Item | Decision | Why |
|---|---|---|
| Host-CLI passthrough (`~/.local/bin` → `/mnt/host-local-bin`, PATH-prefixed) | podman only | No HA or k3s analogue. Also non-functional today: its only entry, `claude`, is a symlink into `~/.local/share-vk-host` which is **not** mounted, so `/mnt/host-local-bin/claude` dangles. Kept because the user asked to keep the mounts; the README must stop claiming it works. |
| `~/.ssh` and `~/.gitconfig` host mounts | podman only | HA's analogue is `/data/.ssh` + `/data/git/.gitconfig` (created by upstream `init-user`); k3s uses projected Secrets. Also non-functional on the podman host today: `.gitconfig` is 0 bytes (so `git commit` fails with "Please tell me who you are") and `.ssh` has no private key. Both READMEs currently claim otherwise and must be corrected. |
| `SUDO_PASSWORD` / in-IDE `sudo` | podman only | HA runs as root (moot); k3s drops all capabilities and runs non-root by design. |
| Default terminal shell | podman/k3s `bash`; HA keeps upstream `zsh` + oh-my-zsh | On HA the PI_* env comes from `/run/s6/container_environment`, inherited by every shell, so shell choice no longer affects agent state. Forcing bash would throw away upstream's nicer terminal for no parity gain. |
| Runtime-installed extensions surviving recreation | HA yes (upstream persists `/data/vscode/extensions`); k3s (PaaS) yes (user extensions dir on the pi-data PVC); podman yes since the 2026-11-09 Podman operational update | Podman mounts a private `woow-code-server-extensions` volume over the user extensions dir. Pinned extensions remain in each image's built-in directory; user-installed extensions in the private volume survive recreation. `extensions.autoUpdate: "off"` prevents unplanned updates. This Podman storage change does not alter §2 pins. HA does not adopt Podman's extension volume: upstream already keeps `/data/vscode/extensions` on the add-on's persistent `/data`, and the pinned extensions stay in `/usr/local/lib/code-server/lib/vscode/extensions`, so HA's storage is unchanged. |
| Cross-deployment session visibility | **removed everywhere** | This was the point of the shared volume. After the cut, code-server's `sessions/--workspace--/` is private. pi-web and open-design keep their own; nothing else regresses (they each declare the mount independently). |
| `models-store.json` | never migrated, never backed up | Refetchable provider catalogue cache. |
| Shared pi credential across the three deployments | **not aligned, by design** | `auth.json` is an OAuth pair whose refresh token is rewritten by whichever pi refreshes first. One `pi login` per deployment (§7). "The user does not have to log in again" is explicitly **out of scope**. |
| The systemd health timer | podman only | kubelet probes and the HA watchdog already do this; recreating it elsewhere is dead scaffolding. |
| nginx / ingress path-prefix shim | none of the three | code-server is prefix-agnostic (`serverBasePath:"."`, `rootEndpoint:"."`, all assets relative) and HA Supervisor strips the prefix before proxying. The only nginx anywhere in this trio is the **optional** HA `direct_port` front (§ ha_design F2), and it does no body rewriting. |
| Registering with omnigent (`omnigent host`) | podman/HA not done; k3s (PaaS) ships the `omnigent` CLI but never starts it | On the PaaS the tenant runs `omnigent login <url>` + `omnigent host` themselves to join an Omnigent service; its state lives in `/data/pi-agent/omnigent` (`OMNIGENT_CONFIG_HOME` / `OMNIGENT_DATA_DIR`). pi stays standalone otherwise. |
| Traditional Chinese UI | k3s (PaaS) only | The PaaS image carries the zh-hant language pack as a built-in extension (with its `languagepacks.json` registration) and the chart passes `--locale zh-tw`. |
| Platform-managed password, optional Anthropic / OpenRouter keys and Git token | k3s (PaaS) only | Set from the PaaS service page into the chart Secret; podman and HA keep their own front doors (§3). |
| `pi-agent-env.sh` sourcing in the pi wrapper | dropped | The pi-agent add-on's `/usr/local/bin/pi` sources a file it does not ship. This trio uses the real `pi` binary on PATH; no launcher shim, no silent no-op. |
| What the one-time pi-state reset keeps (1.5, `GATE`) | k3s (PaaS) and HA also keep `/data/pi-agent/home/` except `home/.pi`, and `/data/pi-agent/omnigent/`; podman removes all of `/data/pi-agent` | On the PaaS the pi-data volume is the tenant's whole HOME (`home/` is mounted at `/home/coder`: SSH keys, git identity, shell history, `npm install -g` into `~/.local`, dotfiles) and holds the platform-managed Omnigent host binding (`omnigent/`, `OMNIGENT_CONFIG_HOME`), besides the IDE data (`ide-user/`, `extensions/`) that every target keeps. On podman and HA `/data/pi-agent/home` is pi's private HOME only, and Omnigent or Agent Connect (Paseo) logins made through the bundled connectors live under `connectors/`. HA removes the same items as the PaaS, so that one list holds for both; `omnigent/` exists there only when something else created it. Podman replaces the whole volume. Result: files the agents wrote into HOME (other than `~/.pi`) survive a reset on the PaaS and on HA, not on podman; the Omnigent login survives on the PaaS only. `connectors/` goes on all three, and with it the git worktrees Agent Connect made (§3). |

---

## 7. pi authentication and seeding contract

**The finding that drives this:** the only provider credential on the podman host is `/data/pi-agent/auth.json`, a single `openai-codex` entry of `type: "oauth"` with `access` + `refresh` + `expires` + `accountId`. `models.json` is literally `{"providers": {}}` — there is **no** API key anywhere to put in an env var or a Secret. Both READMEs' claim that "provider keys live in `models.json`" is false and must be corrected in all three repos.

Consequences, binding on all three targets:

1. **`auth.json` is mutable state, not a secret to mount.** pi rewrites it on refresh. It must live on the RW persistent store, never on a read-only Secret/ConfigMap projection.
2. **Default provisioning = one interactive `pi login` per deployment**, run once in that deployment's own terminal. Three deployments, three logins. This is the only design that is safe under rotating refresh tokens.
3. **Copying `auth.json` between deployments is opt-in and warned.** A refresh in one copy may invalidate the others. `scripts/migrate-pi-state.sh` exists for the podman cut-over but defaults to *not* copying `auth.json`.
4. **API-key providers are supported but not required.** If a key-based provider is ever adopted, it is injected as `models.json` `providers.*` by `pi-seed` from `PI_PROVIDER_KEYS_JSON` (k3s Secret / HA option / a podman secret added to the podman unit). Nothing to do today.
5. **Model/provider defaults are seeded, not copied.** `pi-seed` writes `settings.json` `{defaultProvider, defaultModel, tuiMode: "regular"}` only if the file is absent (just `{"tuiMode":"regular"}` when no default model is set), from `PI_DEFAULT_PROVIDER` / `PI_DEFAULT_MODEL` (all three packages seed `openai-codex` / `gpt-5.6-sol`). **Do not expect the live machines to match that.** Because the seed is write-if-absent and `pi login` writes `settings.json` itself about a second after `auth.json`, whoever ran the login picked the live value: as of the 2026-09 field test k3s was on `gpt-5.6-terra` and podman/HA on `gpt-5.5`, i.e. none of the three ran the seeded value. That is by design, not drift — but it means **any cross-platform comparison must pin the model explicitly** (`pi --model <m>`), or differences get misattributed to packaging. **Since 1.4 `pi-seed` also migrates an existing `settings.json` at every start, idempotently:** it adds `tuiMode: "regular"` when the key is missing (pi 1.x defaults to the full-screen TUI; a user-set value is never changed), and replaces `defaultModel` `gpt-5.5` with `gpt-5.6-sol` only when `defaultProvider` is `openai-codex`. It writes only when something changes, keeps the file mode and owner, skips a symlink or non-regular file, and never fails the start (invalid JSON is left alone with a warning).
6. **The `woowtech-odoo-mcp` package** referenced by the live `settings.json` `packages[]` is pi-web state that code-server inherited by accident. It is **not** part of the parity set. If it is wanted later, it is added as an explicit `pi-seed` input, not by copying a `pi-cwd-*` worktree.
7. **Claude Code (1.1) follows the same rules.** Its login lives in `$CLAUDE_CONFIG_DIR` (`/data/pi-agent/claude`), is rewritten on refresh, and is **one `claude` login per deployment** in that deployment's own terminal — never copied between deployments by default. An API key is the platform-specific alternative (`ANTHROPIC_API_KEY` env: k3s = the PaaS service page's optional key, which lands in the chart Secret / HA option / podman env file); nothing is required for the image to start.

---

## 8. Version-bump procedure

One PR set, three repos, opened on the same Asia/Taipei day, in this order:

1. `Woow_podman_code_server_package`: bump the `ARG` in `Containerfile`, regenerate `rootfs/SHA256SUMS`, run the three smoke tests against a rebuilt image, tag → CI publishes `ghcr.io/woowtech/woow-code-server-{amd64,arm64}:<ver>`.
2. k3s (PaaS): copy the new podman image into JCR (`paas-odoo-ci` `mirror-image.yml`), bump `ARG BASE` in `paas-odoo-ci` `code-server/Dockerfile` (and its verify step's version assertions), build + approve, pin the new `code-server:<tag>@sha256` in the platform template (and the chart if it changes), smoke-test a tenant instance, then run `scripts/sync-from-gitea.sh` in `Woow_k3s_code_server_package`.
3. `Woow_ha_code_server_add_on`: bump the matching `ARG`s + `version:` in `config.yaml`, CHANGELOG entry, tag `vX.Y.Z` → CI publishes both arches → store sync picks it up.
4. Bump this file's version and the §2 table in the same PR set.

Never bump one target alone. The old lockstep rationale ("the shared volume schema must not drift") is gone, but a new one replaces it: **this contract is the only thing keeping the three from diverging.**

---

## 9. Contract changelog

### 1.8 — 2026-12-31

- `CODE_SERVER_VERSION` 4.139.1 → **4.151.0** (Code 1.151.0; the HA base `hassio-addons/vscode` moves 7.2.0 → 8.0.0, released 2026-12-30, which ships 4.151.0). 4.151.0 fixes the upstream advisories GHSA-gcvg-jpfh-4xm8 (fixed in 4.141.1) and GHSA-rxmr-m2mw-855x (fixed in 4.151.0). The Node bundled with code-server, which runs only the IDE, moves 24.20.0 → 24.22.3; `NODE_MAJOR` (22, the Node the agents run on) is unchanged.
- P01 expects `4.151.0` and `with Code 1.151.0`; §3 (Image) and §5.2 name the 8.0.0 base. 8.0.0 vendors 5 extensions (7.2.0 had 8; keesschollaart.vscode-home-assistant, LogFileHighlighter, materialdesignicons-intellisense and errorlens are gone).
- P32/P34 no longer hard-code a commit (the literal was code-server 4.135.0's); they take it from `code-server --version`.
- P32/P34 on HA: base 8.0.0 (`webviews_over_http.py`) appends `-<mark>` (8 hex characters, a hash of its changed files) to the static path, so HA serves `/stable-<commit>-<mark>/static/…` and the checks take the path from P32's scope there.
- No other §2 value changes.

### 1.7 — 2026-12-22

- **HA resets again, with a one-time code** (add-on 0.1.27, released 2026-12-22, option `reset_code`). A code identifies one request, and its receipt is written before anything is removed, which the boolean option could not do. The old switch `reset_pi_state` stays disabled and `acknowledge_reset_receipt` is unchanged (top note, §3 HA column).
- **HA keeps what the PaaS keeps:** `home/` except `home/.pi`, and `omnigent/` (§3, §6). HA's reset in 0.1.21 removed all of `/data/pi-agent`.
- **Interrupted resets differ on purpose:** the PaaS finishes the same request at the next start; HA records `interrupted` and needs a new code, because the IDE may already have run and written newer data.
- **PaaS leg: code-server chart 0.1.16, published.** 1.6 named chart 0.1.15 as prepared and not yet published. Chart 0.1.16 was published from the internal Gitea on 2026-12-20; against 0.1.15 its reset also keeps `.velero/`, and a reset that could not remove everything is recorded `failed` and is not run again (0.1.15 recorded `done` in that case too). §3 (PaaS column, paragraph, status) now names 0.1.16. The platform button that writes the request is still not released (it was released with platform release f17 later that day; see the 2026-12-27 status update below).
- **Agent Connect worktrees named in what the reset removes** (§3 paragraph, §6 row). Agent Connect's `PASEO_HOME` is `/data/pi-agent/connectors/paseo/daemon` on all three targets and its git worktrees default to `worktrees/` under it, so every target's reset deletes them, uncommitted changes included; the workspace is not touched. The resets that 1.5 and 1.6 describe already removed them, which was not written down; this entry changes no reset behaviour.
- **P53's HA check corrected:** the base image creates an empty `/data/claude` at every start, so "does not exist" could never pass on a running add-on; the check is now that it is empty. P54 and P55 name what HA 0.1.27 keeps and records.
- No §2 value changes.
- **Status:** the reset rows stay `GATE` until P53–P55 are observed on a target: podman on a host running 4.139.1-14 or later; the PaaS once the platform button is released and the service runs chart 0.1.16 or later; HA on an installed 0.1.27. (For the PaaS, superseded by the 2026-12-27 status update below: the button is released.)
- **Status update, 2026-12-27** (status sentences only, the same bytes in all three copies; no clause, requirement or §2 value changes, so the version stays 1.7): the PaaS platform button went live with platform release f17 on 2026-12-22 and reset a production service on 2026-12-23 (§3 status; the top note, the §3 PaaS column and the version line now say so). The reset rows stay `GATE`: P55 has not been observed on the platform, and nothing new is recorded here for podman or HA. The k3s mirror's (Woow_k3s_code_server_package) `chart/` was synced to 0.1.16 on 2026-12-27 (#25).

### 1.6 — 2026-12-19

- **PaaS leg: code-server chart 0.1.15, not 0.1.14.** 1.5 named chart 0.1.14 for the PaaS reset. The chart published as 0.1.14 on the internal Gitea carries `codeServer.logLevel` but no `maintenance` values and no `files/maintenance.sh`; the reset is in 0.1.15, prepared and not yet published. §3 (row and status) now says 0.1.15; the 1.5 entry below keeps its text with a pointer here. The PaaS column also states the rule the chart relies on: the platform writes the request in the one deploy its button starts and in no later deploy, and the receipts on the volume keep a done request from running again there.
- **HA reset status in all three copies.** Add-on 0.1.22 (HA #41, 2026-12-12) disables the HA reset and 0.1.23 (HA #44, 2026-12-13) adds the HA-only `acknowledge_reset_receipt`; both edited only HA's copy (header note, §3 HA column and status, the 1.5 entry). 1.6 carries that text into the podman and k3s copies; the slip is under "Recorded deviations".
- **Podman status.** #33 and #34 (this contract's 1.5) merged on 2026-12-12; the Cockpit action shipped in package 4.139.1-14 (2026-12-15).
- **One file again.** The k3s copy on k3s `main` was still 1.4 (its 1.5 PR, k3s #21, was opened as a draft on 2026-12-09 and not merged; the k3s PR of this set replaces it) and lacked the "Recorded deviations" section that HA #40 and podman #36 added on 2026-12-15. After this PR set the three copies are byte-identical.
- No §2 value changes.
- **Status:** the reset rows stay `GATE` until P53–P55 are observed on a target: podman on a host running 4.139.1-14 or later; the PaaS once chart 0.1.15 is published, the platform button is released and the service has been redeployed to 0.1.15; HA only if a reset that can identify a request is re-enabled and released (superseded by the 1.7 status: PaaS chart 0.1.16, HA add-on 0.1.27).

### 1.5 — 2026-12-09

- **One-time pi-state reset, recorded for all three targets.** §3 gains a row (each platform's trigger and mechanics) and a paragraph (what is removed and kept on every target), §4 gains K (P53–P55), and §6 a row for what the PaaS additionally keeps (`home/` except `.pi`, and `omnigent/`). Podman: Cockpit action `reset-pi-state` (podman #33). HA: the option `reset_pi_state`, now run by `woow-reset-pi-state`. k3s: chart 0.1.14 `maintenance.resetPiState`, written by the PaaS service page (superseded: the PaaS reset is in chart 0.1.15, see 1.6).
- **The HA reset was broken in two ways; the HA PR of this set, #38, addresses both** (add-on 0.1.21, merged and released). Its auto-revert POSTed `{"options": {"reset_pi_state": false}}`, which the Supervisor rejects because `packages`, `init_commands` and `env_vars` are required, while curl (no `--fail`) reported success: the option stayed on and every start wiped `/data/pi-agent` again. And `migrate-claude-state` copied the 0.1.6 leftover `/data/claude` back into the emptied store, restoring an old Claude login. 0.1.21 saves the full options, reads them back, keeps a receipt, and removes `/data/claude` with the store. Add-on 0.1.22 disables the HA reset again because the boolean option cannot identify a request or show that a reset was interrupted; the reasons are stated in the HA add-on's `CHANGELOG.md` (0.1.22) and in `init-woow` step 3, and the HA status in the top note and §3.
- **One §6 in all three copies.** HA #21 (0.1.12, 2026-11-10) added a sentence to the "Runtime-installed extensions" row of HA's copy only (HA keeps upstream's `/data/vscode/extensions` instead of podman's volume), so the 1.3 and 1.4 copies differed in that sentence (1.4: HA sha256 `a45e7c85…`, podman and k3s `e9f1be65…`). 1.5 carries it in all three.
- The header note on `GATE` covers the new rows.
- No §2 value changes. `woow-reset-pi-state`, `scripts/reset-pi-state.sh` and the chart's `files/maintenance.sh` are platform files, not §2.4 shared files.
- **Status:** every 1.5 row stays `GATE` until its target ships the reset and P53–P55 are observed there (superseded by the 1.6 status): PaaS chart 0.1.14 published from the internal Gitea and the platform button released, podman #33 merged, the HA reset re-enabled and released (add-on 0.1.21 shipped it, 0.1.22 disables it; 0.1.27 has it again, see 1.7).

### 1.4 — 2026-12-02

Target versions were re-checked on 2026-12-02 (latest stable; npm `stable` tag for Claude Code) and are the same in all three repos:

| Pin | 1.3 | 1.4 | Released |
|---|---|---|---|
| `PI_CODING_AGENT_VERSION` | 0.99.1 | **1.7.0** | 2026-11-27 |
| `PI_ACP_VERSION` | 0.0.34 | **0.0.35** | 2026-11-21 |
| `CLAUDE_CODE_VERSION` / `CLAUDE_CODE_EXTENSION_VERSION` | 2.1.285 | **2.1.331** | 2026-11-23 (npm `stable`; open-vsx linux-x64 and linux-arm64) |
| `CLAUDE_AGENT_ACP_VERSION` | 0.84.0 | **0.114.0** | 2026-12-01 |
| `CODEX_CLI_VERSION` | 0.167.0 | **0.172.0** | 2026-11-24 |
| `CODEX_ACP_VERSION` | 2.6.0 | **2.12.1** | 2026-11-26 |

- **pi moves to its own locked install.** pi and pi-acp are installed with `npm ci` from `/opt/woow-pi/package.json` + `package-lock.json` (new §2.4 files, source of truth in podman), separate from the Codex lockfile; `/usr/local/bin/pi` and `/usr/local/bin/pi-acp` are links into it. pi 1.0.1 dropped its `npm-shrinkwrap.json`, so the lockfile is what keeps two builds identical. P04 reads the pi-acp version from that install.
- **pi `settings.json` migration** in the shared `pi-seed` (§2.4, §7): `tuiMode: "regular"` keeps the scrolling terminal UI that pi 1.0.0 replaced with a full-screen default; openai-codex `gpt-5.5`, removed in pi 1.4.0, becomes `gpt-5.6-sol`. A fresh seed includes `tuiMode: "regular"`.
- §2.3 `PI_TELEMETRY`: pi 1.7.0 removed telemetry reporting and the variable; it is kept as a no-op (reason in §2.3).
- Codex 0.172.0 is the version codex-acp 2.12.1 depends on, so `/opt/woow-agent-tools/package-lock.json` holds a single `@openai/codex` (1.3 had a second, nested copy under codex-acp).
- §2.3: `CODEX_HOME` and `CODEX_PATH` are marked as added in 1.3.
- Model example and the Azure provider name (`azure-openai-responses` → `azure`, pi 1.0.3) updated in §4.
- "Same day" is now written into Change control, §2.1 and §8 as the Asia/Taipei day (recorded in 1.3, §9).

### 1.3 — 2026-11-13

- **Codex joins the baseline as the third agent.** New §2.1 pins `CODEX_CLI_VERSION` **0.167.0** (`@openai/codex`) and `CODEX_ACP_VERSION` **2.6.0** (`@agentclientprotocol/codex-acp`), both locked in the shared `/opt/woow-agent-tools/package-lock.json`. No existing §2 value changes.
- §2.3: `CODEX_HOME=/data/pi-agent/codex` (one private Codex state for ACP and terminal) and `CODEX_PATH=/usr/local/bin/codex`, the `woow-codex` wrapper since HA #19 / podman #19 / k3s #7 (the 1.3 candidate named the raw npm binary).
- §2.5: `acp.agents.codex` = `codex-code`; §2.6 adds `codex` / `codex-acp`, `codex-code` and `woow-agent-sync`.
- §2.4: the manifest is `rootfs/opt/SHA256SUMS`, checked by podman and HA; PaaS inherits the files from its digest-pinned podman base. It also covers `codex-code`, `woow-agent-sync`, `codex.sh` and the shared tools/lockfile.
- §3: podman settings are merged into the persistent `User` volume after `pi-seed`; extension install rows updated (pins in the built-in dir, user installs persist on all three).
- §4: P08/P41 use the target-specific built-in extension check in `tests/lib/parity.sh`; P09 requires `claude`, `codex` and `pi` while preserving user-added agents, the same on all three (the HA copy had required codex since 0.1.12; podman and k3s still checked only `claude` and `pi`).
- §6: podman now keeps runtime-installed extensions in a private volume.
- **"Same day" in the change-control rule is measured in Asia/Taipei.**
- **Recorded minor violations.** HA #13 and podman #13 shipped the Codex pins (2026-11-09 23:28 / 23:25 Asia/Taipei) about 3 h before the contract edit (HA #15 / podman #14, 2026-11-10 02:27). k3s #5 (mirror merge 2026-11-10 02:34 Asia/Taipei) landed a Taipei day after HA/podman #13 (same UTC day). No §2 value ever shipped on only one target; recorded, not reverted.

### 1.2 — 2026-10-01

- **The k3s leg is now the WOOW PaaS code-server cloud service.** `Woow_k3s_code_server_package` becomes a read-only mirror of `woow-paas/woow-paas-charts` `charts/code-server` + `woow-paas/paas-odoo-ci` `code-server/`; the single-instance chart and its `code-server-woow-k3s.woowtech.io` deployment are retired (branch `legacy/k3s-single-instance`, tag `legacy-v0.1.0`).
- No §2 value changes: the PaaS image is the podman image (by digest) plus a thin layer.
- §3 k3s column rewritten (per-tenant names, platform-managed password Secret, PaaS image, tunnel subdomain, built-in extension dir); §2.5 notes that only podman seeds the full `settings.json` (HA and k3s merge the seven keys).
- §4 k3s adapter takes the tenant namespace and release; P29 uses the release-prefixed PVC.
- §6: k3s now keeps runtime-installed extensions; new PaaS-only rows (zh-TW UI, platform-managed password and optional keys); the omnigent row reflects the bundled but not auto-started CLI.
- §8 step 2 is the PaaS image/pin procedure.

### 1.1 — 2026-09-30

- `CODE_SERVER_VERSION` 4.135.0 → **4.139.1** (Code 1.139.1; the HA base `hassio-addons/vscode` moves 7.0.0 → 7.2.0, which ships 4.139.1).
- `PI_CODING_AGENT_VERSION` 0.83.0 → **0.99.1**; `PI_ACP_VERSION` 0.0.33 → **0.0.34**.
- **Claude Code joins the baseline**: `claude` CLI 2.1.285, `claude-agent-acp` 0.84.0 as the sidebar's second agent, extension `anthropic.claude-code` 2.1.285. State in `CLAUDE_CONFIG_DIR=/data/pi-agent/claude` (new skeleton dir, 0700). New shared file `/etc/profile.d/claude.sh`; new `settings.json` seed hash; checklist rows P40–P44; §7 item 7.
- Existing deployments keep their own `settings.json` (code-server only seeds an empty one): add the `claude` agent to `acp.agents` by hand when upgrading an existing install.

### Recorded deviations

Change-control slips found after the fact and recorded here without a contract version of their own. Newest first.

- **HA-only contract edits in add-on 0.1.22 and 0.1.23, recorded 2026-12-19 (1.6).** HA #41 (0.1.22, 2026-12-12) and HA #44 (0.1.23, 2026-12-13) changed HA's copy only: the header note, the HA column and the status of the §3 reset row, and HA's text of the 1.5 entry. A §3 change needs one PR per repo on the same Asia/Taipei day and a contract version bump; neither happened, so from 2026-12-12 HA's copy carried text that podman's copy (1.5, merged the same day) and k3s's copy (still 1.4) did not. HA #41's description said the copies were no longer byte-identical and left open how to record it. The edits describe HA's own leg and change no §2 value. 1.6 carries them into all three copies. Recorded, not reverted.

- **Shared bwrap shim hint (pipeline #278), recorded 2026-12-11 (pipeline #331, owner Q255).** The Codex sandbox hint changed `/opt/woow-agent-tools/sandbox-bin/bwrap`, a file in the §2.4 manifest (`rootfs/opt/SHA256SUMS`), in all three source sets. The three PRs were not opened on the same Asia/Taipei day: HA #36 on 2026-12-07, podman #35 and PaaS `paas-odoo-ci` #966 on 2026-12-11. None cited a contract version bump (HA #36's description, as edited on 2026-12-11, says no contract change is needed and 1.5 is unchanged). All three merged on 2026-12-11 with the same shim (sha256 `4c7b095d…`), so the source sets never differed after merge; HA 0.1.20 and podman 4.139.1-13 shipped it that day, and the PaaS image keeps its older shim until chart 0.1.14. The change adds one hint line on stderr and changes no §2.1–§2.3 value. Recorded, not reverted.
