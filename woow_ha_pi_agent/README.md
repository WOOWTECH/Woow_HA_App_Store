<p align="center">
  <img src="docs/screenshots/main_ui.png" alt="Woow HA Pi Agent — pi-web workspace inside Home Assistant" width="820"/>
</p>

<h1 align="center">Woow HA Pi Agent Add-on</h1>

<p align="center">
  <b>The <a href="https://github.com/agegr/pi-web">pi-web</a> workspace, packaged as a Home Assistant Supervisor add-on with the full <code>pitch_video</code> pipeline baked in.</b><br/>
  <sub>AI providers (GLM · MiniMax · OpenAI · OpenRouter · Anthropic · DeepSeek · Groq · …) configured <b>inside pi-web</b> — no HA config edit, no restart.</sub>
</p>

<p align="center">
  <a href="https://github.com/WOOWTECH/Woow_ha_pi_agent_add_on/releases"><img src="https://img.shields.io/github/v/release/WOOWTECH/Woow_ha_pi_agent_add_on?label=release&color=blue" alt="Release"/></a>
  <img src="https://img.shields.io/badge/HA%20add--on-Supervisor-41BDF5?logo=home-assistant&logoColor=white" alt="Home Assistant Add-on"/>
  <img src="https://img.shields.io/badge/arch-amd64%20%7C%20aarch64-lightgrey" alt="Architectures"/>
  <img src="https://img.shields.io/badge/base-debian--base%209.1.0-red?logo=debian&logoColor=white" alt="Base image"/>
  <img src="https://img.shields.io/badge/node-22.x-339933?logo=node.js&logoColor=white" alt="Node 22"/>
  <img src="https://img.shields.io/badge/pi--web-0.25.0-8A2BE2" alt="pi-web version"/>
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT"/>
</p>

<p align="center">
  <a href="#quick-start">Quick Start</a> ·
  <a href="#features">Features</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#skills-system">Skills</a> ·
  <a href="#related-packages">Packages</a> ·
  <a href="#security">Security</a> ·
  <a href="#troubleshooting">Troubleshooting</a> ·
  <a href="README_zh-TW.md">中文文件</a>
</p>

---

## Overview

**Woow HA Pi Agent** is a single Home Assistant Supervisor add-on that ships [`@agegr/pi-web`](https://www.npmjs.com/package/@agegr/pi-web) — the browser workspace for the [pi coding agent](https://github.com/earendil-works/pi) — plus the full video-production pipeline. Install once, open the sidebar tile, add your providers from inside pi-web, and every HA admin gets a per-session choice of model.

- **Zero-port install.** UI runs behind HA Ingress; no LAN/firewall changes.
- **BYOK inside pi-web.** Add providers from the Models panel — no addon restart, no HA config edit. Since v0.13.0 the addon Configuration tab only holds container-level knobs (log level, timezone, video-tools reset, env-var escape hatch).
- **State survives updates.** Sessions + models + skill worktrees + provider keys live under `/data/pi-agent/` and ride HA snapshots.
- **Skill store built in.** Add skills from GitHub URLs, `owner/repo` shorthand, or local paths straight from the UI (v0.12.0 shipped `git`+`openssh-client` so this works out of the box).
- **Video-production pipeline.** ffmpeg + Playwright + edge-tts + rclone all pre-installed for the `pitch_video` workflow (v0.11.0). One-shot re-download switch in Configuration (v0.13.0).
- **Watchdog.** Supervisor probes `/api/home`; hangs auto-restart.
- **Smart Tasks built in (0.15.26).** Agent Connect bundles Better Paseo 1.7.0 in the official Paseo 0.17.4 daemon. Tasks start enabled; chat enhancements and plugin self-update are disabled. Pairing, server identity, conversations and task data stay in the existing Paseo data directory across updates.
- **AI accounts tab (0.15.38).** Settings → AI 帳號 logs in Claude Code (official sign-in page, code pasted back) and Codex (one-time device code) from the page, keeps several accounts per CLI and switches the active one with one click. This host only; see DOCS.
- **Agent Connect start feedback (0.15.42).** After 啟動服務 the settings page checks every second, says in plain words why a start failed (from the plugin's error code), and says at once when the plugin did not start anything. Bundles Agent Connect 0.1.29 (a stop followed by a start no longer hangs; dictation off by default) and Omnigent 0.3.44.
- **Pi Web 0.25 (0.16.0).** Pi Web 0.25.0 (Pi SDK 1.11) built from pinned upstream source with the same three source patches as PaaS k3s and Podman; `pi-web update` is refused. Bundles Agent Connect 0.1.30 (Pi SDK moved to `peerDependencies`, so new chats no longer show the "Host-provided extension packages…" warning) and Omnigent 0.3.45 ([pairing note](docs/AGENT_CONNECT_0.1.30_PAIR.md)).
- **Secret files private again after a restore (0.16.1).** An HA restore leaves files 0644 and folders 0755; at start the add-on gives `settings.json`, `models.json`, `auth.json`, `mcp.json`, the Claude Code / Codex logins and `rclone.conf` 0600 and their folders 0700 back (only entries owned by the service user, links not followed, contents untouched).

## Quick Start

**Before Install or Update, verify at least 10 GB of available space on the
HAOS data disk.** Check Home Assistant's storage information and recover or
expand capacity first if it is below this threshold. Image download and
unpacking need temporary space alongside existing add-ons and images. In the
2026-10-26 Supervisor test, installing 0.15.0 with only 2.1 GB free filled the
data disk and failed. The 10 GB threshold is an installation prerequisite,
not a measurement of the image's final size.

Local source builds require additional space for dependencies, build layers
and caches; use the official GitHub image build workflow when the HAOS disk
cannot accommodate them. Supervisor downloads the image **before the add-on
starts**, so an add-on startup check cannot prevent an insufficient-space pull.

| Step | Action |
|---:|---|
| 1 | **Settings → Add-ons → Add-on Store → ⋮ → Repositories** |
| 2 | Add `https://github.com/WOOWTECH/Woow_ha_pi_agent_add_on` and install **Woow HA Pi Agent** |
| 3 | **Start** — leave Configuration on defaults, or tweak `log_level` / `timezone` |
| 4 | Open the **Pi Agent** entry from the HA sidebar (admins only) → **Models** panel → add a provider + paste its key |

That's it — a fresh install answers on the sidebar tile within ~10 s. See [`DOCS.md`](DOCS.md) for the addon options reference.

## Features

### Provider catalog (managed in pi-web)

The addon no longer pins a provider list — everything is added from the pi-web **Models** panel at runtime and persisted to `/data/pi-agent/models.json`. Common picks the team runs side-by-side:

| Provider | API mode | Signature model(s) | Why |
|---|---|---|---|
| **GLM-4.6** (智譜清言) | `openai-completions` + `thinkingFormat: "zai"` | `glm-4.6` | China-side reasoner with thinking blocks, competitive pricing |
| **MiniMax M3** | `openai-completions` + `thinkingFormat: "deepseek"` | `MiniMax-M2` / `abab7-chat-preview` | Ultra-long context (up to 1M), cheap draft tier |
| **OpenAI** | `openai-completions` | `gpt-4o` / `gpt-4o-mini` | Baseline, image input |
| **OpenRouter** | `openai-completions` | `anthropic/claude-sonnet-4` · `openai/gpt-4o` · `deepseek/deepseek-chat` · `meta-llama/llama-3.3-70b-instruct` | One key → many models, cheap fallback |
| **Anthropic direct** | `anthropic` | `claude-opus-4-7` · `claude-sonnet-4-6` · `claude-haiku-4-5` | Native thinking blocks + `cache_control` (OpenRouter route drops both) |
| **DeepSeek direct** | `openai-completions` | `deepseek-chat` · `deepseek-reasoner` (R1) | Cheaper than OpenRouter; R1 exposes native thinking tokens |
| **Groq** | `openai-completions` | `llama-3.3-70b-versatile` · `kimi-k2-instruct` | LPU-hosted (~500 tok/s), "cheap fast draft" tier |

Use the Models panel's **Test** button to verify each new provider — the addon no longer runs a boot-time self-check (removed in v0.13.0 along with the api_key options).

### Runtime & operations
- ChatGPT subscription OAuth receives a persistent per-installation device UUID; users still complete account authorization themselves.
- Claude Code 2.1.296 and Codex 0.162.1 are included in new images. User-local versions under `$HOME/.local/bin` take precedence.


- **In-process SDK.** `pi-web` imports `@earendil-works/pi-coding-agent` — one Node process, no separate agent daemon.
- **Browser terminal (v0.14.0).** pi-web (0.25.0 since add-on 0.16.0) serves a real PTY in the UI (`/api/terminal`, output over SSE) with the same `$HOME`, volume and `PATH` as the agent — so `pi install`, `pi config` and an interactive TUI session are reachable from the HA sidebar with no SSH. Requires a native module; see the note under [Container image](#container-image).
- **CJK-safe file paths (v0.14.0).** Upstream folds U+3000 and other Unicode spaces to ASCII on every read/write/edit, which makes a write to `台灣　報告.txt` land at `台灣 報告.txt` while reporting success. Patched at build time.
- **Settings no longer reloads every extension.** Upstream caches extension code for one working folder only, so each move between a chat (project folder) and Settings (`/data/pi-agent`) evaluated all extensions again — 25.9 s with eight extensions, during which Pi Web did not answer. The image keeps one cache per folder (the four most recent). Patched at build time.
- **HA Ingress + sidebar auto-enable.** No published ports; sidebar tile shows on first boot via Supervisor API POST (fixed in v0.8.0).
- **s6-overlay supervisor.** `nginx` (front) + `pi-web` (upstream) + `video-tools` (longrun that runs the first-run install in the background, so a stop never waits for it).
- **Models managed inside pi-web.** `/data/pi-agent/models.json` is owned by the pi-web UI — add / rename / rotate providers without restarting the addon.
- **Persistent worktrees.** `HOME=/data/pi-agent/home` so `pi-cwd-*/` folders and installed skills ride addon updates (v0.10.0).
- **Cold backup policy.** `backup_exclude` skips rebuildable caches (`home/.cache/`, `omnigent-plugin/uv-cache/`, Paseo speech models in `pi-paseo/daemon/models/local-speech/`, Codex helper links in `home/.codex/tmp/`, the Codex app-server self-install in `home/.codex/packages/`, unfinished sign-ins in `ai-accounts/.login-*`, an old Paseo runtime saved in `home/.local/share/pi-paseo/runtime/`, `playwright-cache/`, `venv/`, `**/clips/**`, `**/segments/**`) — snapshots stay small; `rclone.conf` stays inside so Drive tokens survive a restore.
- **Self-repairing video tools.** `reset_video_tools` toggle wipes the Python venv + Playwright cache on next boot and auto-reverts to `false` via Supervisor API — no risk of getting stuck in a redownload loop (v0.13.0).

## Architecture

### Runtime topology

```mermaid
flowchart LR
    Browser["Browser<br/>(HA admin)"] -->|HTTPS + HA cookie| HA["Home Assistant<br/>Core + Supervisor"]
    HA -->|Ingress proxy<br/>X-Ingress-Path| Nginx["nginx (30142)<br/>sub_filter rewrites"]
    Nginx -->|Host: localhost| PiWeb["pi-web (Next.js 16)<br/>Node 22 · port 30141"]
    PiWeb -->|in-process SDK| Agent["@earendil-works/<br/>pi-coding-agent"]
    Agent -->|BYOK HTTPS| GLM[(GLM-4.6)]
    Agent --> Claude[(Anthropic)]
    Agent --> OAI[(OpenAI)]
    Agent --> OR[(OpenRouter)]
    Agent --> DS[(DeepSeek)]
    Agent --> Groq[(Groq LPU)]
    Agent --> MM[(MiniMax)]
    PiWeb -.persistent state.-> Data["/data/pi-agent/<br/>sessions · models.json ·<br/>home/pi-cwd-* · skills/"]
```

**Why nginx in front of pi-web:** upstream ships absolute-path assets (`/_next/...`, `/api/...`, `/manifest.webmanifest`, `/icons/*`) and Home Assistant Ingress rewrites the URL prefix per install. The nginx layer uses `sub_filter` byte-level rewrites plus an injected `</head>` JS shim that wraps `fetch`, `EventSource`, `XMLHttpRequest`, `history.pushState/replaceState`, `Element.setAttribute`, and property setters (`href`/`src`) — so React writes, RSC prefetches, `next/font` runtime injections, and `router.push('/')` all route through the ingress prefix instead of leaking to HA Core. The `X-Ingress-Path` header is whitelist-validated (`^/api/hassio_ingress/[A-Za-z0-9_-]{16,128}$`) before it reaches any body-rewrite, closing the CVE class where a misconfigured upstream proxy lets the client shape the header (v0.7.0).

### Skill install flow (v0.12.0)

```mermaid
sequenceDiagram
    autonumber
    participant U as HA admin (browser)
    participant W as pi-web Skills modal
    participant S as skills CLI 1.5.21
    participant G as git / ssh
    participant D as /data/pi-agent/skills/
    U->>W: Paste GitHub URL, owner-repo, or local path
    W->>S: spawn npx skills add TARGET
    alt GitHub or owner-repo
        S->>G: git clone via simple-git
        G-->>S: repo tree
        S->>G: fallback ssh -o BatchMode=yes if HTTPS auth fails
    else Local path
        S->>D: cp -R via node-tar
    end
    S->>D: Write SKILL.md and assets under skills/NAME/
    S-->>W: exit 0
    W-->>U: Modal refreshes and skill appears in list
    Note over W,D: Next session system prompt picks up available_skills block
```

**Why `git` + `openssh-client` are in the base image:** the `skills` CLI shells out to `git clone` (via `simple-git`) for every repo-backed install — the Skills modal's Search button, `owner/repo` shorthand, and `skills.sh` entries pointing at a repo all take that path. Missing `git` failed 99% of installs with `spawn git ENOENT` (the exact incident that shipped v0.12.0). `openssh-client` enables the CLI's `ssh -o BatchMode=yes` retry for private repos. `gh` is intentionally omitted (20 MB+, only used for a swallowed `gh auth token` fallback).

### s6-overlay boot sequence

```mermaid
flowchart TD
    Start(["Container start"]) --> S6["s6-overlay init"]
    S6 --> Longrun["long-run services<br/>(start together)"]
    Longrun --> Init["video-tools service<br/>(installs in the background)"]
    Init -->|sentinel exists| Skip["idle"]
    Init -->|first boot or unfinished install| Bootstrap["fresh venv → pip install<br/>playwright install chromium<br/>(a stop interrupts it; redone next start)"]
    Bootstrap --> Sentinel["touch .video-tools-installed"]
    Longrun --> Nginx["nginx service<br/>(port 30142)"]
    Longrun --> PiWeb["pi-web service<br/>exec 2>&amp;1<br/>apply log_level / TZ<br/>reset_video_tools (one-shot)<br/>export env_vars<br/>POST ingress_panel=true<br/>exec pi-web"]
    Nginx --> Ready(["watchdog OK<br/>UI live"])
    PiWeb --> Ready
```

Full architecture write-up: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). File-by-file deployment record: [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md). Design brief for the upcoming k3s port: [`docs/K3S_BLUEPRINT.md`](docs/K3S_BLUEPRINT.md).

## Screenshots

Captured live from a working WoowTech HA install (`woowtech-ha.woowtech.io`).

### Home Assistant integration

| ![HA sidebar](docs/screenshots/ha_sidebar.png) | ![HA add-on info](docs/screenshots/ha_addon_info.png) |
|:---:|:---:|
| **Sidebar tile (admins only).** `panel_admin: true` gates the entry; auto-enabled on every boot via the Supervisor API — no toggle hunt on fresh installs. | **Add-on Info tab.** Shows current version, hostname, "Open Web UI" button (Ingress route), and the standard Supervisor controls. |
| ![HA add-on config](docs/screenshots/ha_addon_config.png) | ![HA add-on logs](docs/screenshots/ha_addon_logs.png) |
| **Configuration tab (v0.13.0).** Container-level knobs only: `log_level` radio, `timezone` (IANA), `reset_video_tools` one-shot switch, `env_vars` nested list. AI provider keys moved into the pi-web Models panel. | **Logs tab.** bashio + pi-web (Next.js pino) logs interleaved; `LOG_LEVEL` from Configuration controls verbosity for both. |

### pi-web workspace

| ![Main UI](docs/screenshots/main_ui.png) | ![Session view](docs/screenshots/pi_web_session.png) |
|:---:|:---:|
| **Main workspace.** New-session composer, model dropdown, and mode selector — all embedded inside the HA iframe with no visible ingress plumbing. | **Session view.** Reasoning transcript, tool-call blocks, and inline diffs render the same as standalone pi-web. |
| ![Skills modal](docs/screenshots/skills_modal.png) | ![Models panel](docs/screenshots/models_panel.png) |
| **Skills modal.** Add from GitHub URL, `owner/repo`, or local path — the v0.12.0 fix (`git`+`openssh-client` in the image) unblocked every repo-backed install path. | **Models panel.** Live edit of `/data/pi-agent/models.json` — add providers, rename models, tune `contextWindow`/`maxTokens` without restarting the addon. |

| ![System prompt with skills](docs/screenshots/system_prompt_skills.png) |
|:---:|
| **System prompt with `<available_skills>` block.** Skill discovery happens at session start — the `description` frontmatter of each `SKILL.md` under `/data/pi-agent/skills/` is injected here so the model knows when to invoke each skill. Write descriptions in the imperative "Use when…" form. |

## Configuration

The addon settings page holds **container-level knobs only** (v0.13.0). Everything AI-related moved into the pi-web Models panel.

| Option | Type | Default | Notes |
|---|---|---|---|
| `log_level` | `error` \| `warn` \| `info` \| `debug` | `info` | Controls bashio (startup/init) AND exported as `LOG_LEVEL` for pi-web's Next.js pino logger. `debug` when troubleshooting video pipeline or Playwright; `warn` to silence chatty info messages |
| `timezone` | string (optional) | `Asia/Taipei` | Default for new installations. Enter another IANA time zone, such as `Asia/Tokyo` or `America/New_York`. Leave empty to inherit the container time zone, or enter `UTC` to select it explicitly. Save and restart the app to apply the change to log timestamps, session file names and subtitle timing. |
| `reset_video_tools` | bool | `false` | One-shot: wipes `venv` + `playwright-cache` + install sentinel on next boot, forcing `video-tools-init` to re-download ~720MB. **Auto-toggles back to `false` via Supervisor API** — you don't need to remember to disable it |
| `env_vars` | list of `{name, value}` | `[]` | Advanced escape hatch — each entry becomes a `KEY=VALUE` export into the pi-web process (proxy config, provider base-URL overrides, Playwright download mirrors, etc.). `name` must match `^[A-Za-z_][A-Za-z0-9_]*$` or the entry is skipped with a warning. **Not** the place for AI provider keys |

### Where AI provider keys live

Since v0.13.0 the addon no longer holds any provider API keys. Manage them from **Pi Agent** (sidebar) → **Models** panel — pi-web owns `/data/pi-agent/models.json` and its own key storage. Keys persist across addon updates and are covered by HA snapshot backups.

Reference model configs are kept in [`examples/models/`](examples/models/) as documentation of the file shape only — do not hand-copy them into `/data/pi-agent/`. Add providers through the Models panel so pi-web's write path stays authoritative:
- [`glm-only.json`](examples/models/glm-only.json) — minimal GLM-4.6 setup with `thinkingFormat: "zai"`
- [`multi-provider.json`](examples/models/multi-provider.json) — full 5-provider layout

## Skills System

Skills are user-scope by default — one folder per skill under `PI_CODING_AGENT_DIR/skills/` (the addon pins this to `/data/pi-agent/skills/` so skills persist across image updates).

```
/data/pi-agent/skills/hello-world/
├── SKILL.md            ← required, frontmatter drives discovery
└── scripts/greet.sh    ← referenced from SKILL.md
```

Three install paths, all reachable from **pi-web → Skills → Add skill**:

1. **GitHub URL** — `https://github.com/owner/repo` (branch/subpath supported)
2. **`owner/repo` shorthand** — expands to the same
3. **Local path** — copies from anywhere inside the addon's writable mounts

A minimal reference skill lives in [`examples/skills/hello-world/`](examples/skills/hello-world/). Drop it into `/data/pi-agent/skills/hello-world/` (or use the pi-web Add-skill flow with the local-path option) and it appears in every new session's `<available_skills>` block.

Write your skill's `description` in the imperative "Use when…" form — that's the exact string pi's model sees.

## Related Packages

The runtime is composed from the following packages (all bundled in the image):

| Package | Version | Role |
|---|---|---|
| [`@agegr/pi-web`](https://www.npmjs.com/package/@agegr/pi-web) | `0.25.0` (pinned, built from source with three shared patches) | Next.js 16 browser workspace — served behind nginx on port 30141 |
| [`@earendil-works/pi-coding-agent`](https://www.npmjs.com/package/@earendil-works/pi-coding-agent) | `1.0.0`, transitive | The pi SDK — imported in-process by pi-web, no separate daemon |
| [`node-pty`](https://www.npmjs.com/package/node-pty) | `1.1.0`, transitive | Native PTY behind the browser terminal. **Compiled at image build time** — upstream ships no linux prebuild |
| [`skills`](https://www.npmjs.com/package/skills) | `1.5.21` | CLI for the Add-skill flow; shells out to `git` / `ssh` / `gh` |
| `simple-git` | via `skills` | Wraps `git clone` for repo-backed installs |
| `node-tar` | via `skills` | Extraction for tarball-backed installs |
| Node.js | `22.x` (nodesource) | Runtime — pi-web requires ≥22.19.0 |
| nginx | Debian bookworm | Ingress front; sub_filter rewrites; whitelist-validates `X-Ingress-Path` |
| ffmpeg + ffprobe | Debian bookworm | Video pipeline (v0.11.0) — segments, xfade, subtitle burn |
| Chromium runtime `.so` set | Debian bookworm | Playwright browser (binary itself lands in `/data/pi-agent/playwright-cache/`) |
| edge-tts / pyyaml / mutagen | Python venv | TTS + timeline generation for `pitch_video` |
| rclone | Current .deb from `downloads.rclone.org` | Google Drive upload step |
| s6-overlay | via `hassio-addons/debian-base:9.1.0` | Service supervisor |

**Pinning rationale.** `@agegr/pi-web` is pinned (not `@latest`) because the upstream ships 100+ hardcoded `/api/*` routes and absolute-path assets that the nginx shim depends on. An upstream refactor of `_next` chunk names, RSC prefetch shape, or a new `/api/*` route can silently regress the shim without any local code change — and the failure mode is not an error, it is one panel of the UI quietly breaking. Bump manually, and run [`tests/shim-routes.mjs`](tests/shim-routes.mjs) with the new release's routes added before shipping.

**HA 0.15.42.** Bundles the Agent Connect 0.1.29 GitHub Release archive
(SHA-256 `49ac82a60d8ef0bcd71acb1ca822bcec83e80ac7a34f13e37ae1f0582715adb7`) and the Omnigent 0.3.44 GitHub Release archive
(SHA-256 `bcad5ea3d032240f943c1b55266c3e0c110785efe61b1ac11757f5e442bb7091`, combined adapter SHA-256
`5762db121641d8c686003d57c45a0b31264022d9357f1bcbcf35e0246e7356b6`). Paseo runs the official daemon 0.18.1 with runtime
`0.18.1-r1-650ff47586d4` and the Better Paseo Tasks builtin rebuilt from woowtech-smart `15153f0c` (unchanged).
Omnigent 0.3.44 accepts Agent Connect 0.1.29 and 0.1.28
([pair note](docs/AGENT_CONNECT_0.1.29_PAIR.md); HA 0.15.29–0.15.41: [0.1.28 pair note](docs/AGENT_CONNECT_0.1.28_PAIR.md)).

### Container image

Multi-arch images built by [`.github/workflows/build.yml`](.github/workflows/build.yml) and published to GHCR:

- `ghcr.io/woowtech/woow-ha-pi-agent-amd64:<version>`
- `ghcr.io/woowtech/woow-ha-pi-agent-aarch64:<version>`

Base: `ghcr.io/hassio-addons/debian-base:9.1.0`.

The 0.15.26 stable release used the exact checksum-pinned archives in
`candidate-packages/manifest.json`: `@woowtech/pi-paseo` 0.1.25,
`@woowtech/pi-omnigent-plugin` 0.3.34 and
`@woowtech/pi-agent-shared-runtime` 0.1.6. Both image architectures and the
Store local-source build consume these files directly. No npm publication or
plugin GitHub Release is needed to build this source candidate.

Release preparation stays in a draft PR until the exact artifacts are reviewed.
Merging a version change to `main` starts image publication and the Store release
pipeline; it is a publication action. A manual build defaults to `push: false`.
The published 0.15.25 image is immutable and must not be overwritten with this
candidate. Successful image/mock-Supervisor CI is not a real HAOS upgrade or
user provider acceptance.

**The Dockerfile is multi-stage as of v0.14.0.** pi-web 0.9.0's terminal pulls in `node-pty`, a native addon with no linux prebuild, so `node-gyp rebuild` runs during the build. A compiler is therefore needed to *build* the add-on but not to *run* it — and the agent's bash tool executes model-authored commands inside this container — so `build-essential` lives in a throwaway builder stage and only the finished tree is copied into the shipped image. The builder uses the same `${BUILD_FROM}` base as the runtime stage, not a plain Debian image: the add-on builds for amd64 and aarch64, and a native module compiled against a different glibc or Node ABI than the one that loads it yields a terminal that attaches and never prompts. A cross-stage `require()` assertion turns that into a failed build.

## Security

| Layer | Guarantee | Trust boundary |
|---|---|---|
| HA Ingress | Only HA-authenticated users can reach `/api/hassio_ingress/<token>/*` | HA session cookie |
| Sidebar tile | Admins only (`panel_admin: true`) | HA admin role |
| `X-Ingress-Path` | Whitelist-validated (`^/api/hassio_ingress/[A-Za-z0-9_-]{16,128}$`) before body-rewrite | Defense-in-depth vs. misconfigured upstream proxy |
| API keys | Stored **inside pi-web** under `/data/pi-agent/` (persistent, backed up by HA snapshots). Addon `options.json` no longer holds any AI keys since v0.13.0 | HA host filesystem |
| `env_vars` escape hatch | Values are exported verbatim into the pi-web process — unvalidated content. `name` is regex-validated only | Treat as `/data/options.json` — do not paste secrets you wouldn't otherwise trust there |
| pi-web app auth | **None**, deliberately — access control is delegated to HA. pi-web (0.12.0 and later) includes the upstream password-bypass fix; this add-on does not set `PI_WEB_PASSWORD` (built-in Basic Auth), which this add-on does not set: HA's own login already sits in front of Ingress and a second password would be friction without a matching gain. | Anyone with HA admin login = full pi-web access |
| Browser terminal (v0.14.0) | A real root shell in the add-on container, reachable at `POST /api/terminal`. It is **not** a new trust boundary here — the agent's `bash` tool already ran arbitrary commands in the same container, so anyone who could chat could already do this. What changed is that it is now direct rather than model-mediated. | Same as above: HA admin login |
| `rclone.conf` | Inside HA snapshots (unlike caches) so Drive tokens survive restore | HA backup encryption |

If you need per-user pi-web auth beyond HA login, put an auth-proxy in front of HA itself — do not try to add auth inside pi-web (the ingress layer strips headers before pi-web sees them).

## Testing

- **In-app provider Test button** — use the pi-web Models panel to probe any provider on demand (v0.13.0 replaces the old boot-time self-check).
- **HA Supervisor watchdog** — `http://[HOST]:[PORT:30142]/api/home` polled on interval; auto-restart on hang.
- **Ingress shim regression test** — `node tests/shim-routes.mjs`. Extracts the URL shim straight out of `nginx.conf` (so it cannot drift from what is served) and asserts `fetch` / `EventSource` / `XMLHttpRequest` prefixing across the full pi-web route surface, including the terminal's SSE stream — plus the negative cases: an already-prefixed path must not be double-prefixed, and an absolute external URL must not be touched. **Run this on every `PI_WEB_VERSION` bump.**
- **End-to-end verification cadence.** Every version tag goes through: (a) fresh install → sidebar tile visible → add a provider inside pi-web → first chat succeeds; (b) Skills → Add skill from GitHub URL → skill appears in `<available_skills>`; (c) `pitch_video` dry-run through `python video/verify.py`. See [`tests/`](tests/) for the recorded fixtures.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Add-on Configuration tab shows no api_key fields after update | Expected — v0.13.0 moved keys into pi-web. Open the sidebar tile → **Models** panel to manage providers |
| UI loads but every chat returns `401` | Provider key wrong. Open pi-web **Models** panel → edit the provider → paste a fresh key → hit **Test**. No addon restart needed |
| Chat returns `402` / `429` | Auth OK but out of credits / rate-limited. Refill the provider account, or switch to another model from the Models dropdown |
| "Open Web UI" button 404s | `ha core restart`; ingress token occasionally needs Supervisor re-registration |
| Blank iframe, `/_next/...` 404s in network tab | nginx sub_filter or shim regression. Grep `ha addons logs b9cf5676_woow_ha_pi_agent` for nginx errors; check that `X-Ingress-Path` is present on the request |
| Sidebar tile missing on fresh install | Toggle "Show in sidebar" manually on the Info tab (Supervisor POST occasionally races on slow hosts) |
| Skills → Add fails with `spawn git ENOENT` | Pre-v0.12.0 image. Update to ≥0.12.0 — `git` + `openssh-client` are now baked in |
| Worktree disappeared after addon update | Should not happen since v0.10.0. If you upgraded from ≤v0.9.1, pre-existing worktrees were on ephemeral rootfs — recreate under `HOME=/data/pi-agent/home` |
| Video pipeline fails mid-run | Toggle `reset_video_tools: true` in Configuration → restart the addon → `video-tools-init` re-downloads the venv + Chromium (auto-toggles back off) |
| Log timestamps in the wrong timezone | Set `timezone: Asia/Taipei` (or your IANA name) in Configuration; restart the addon |

Full recipe in [`DOCS.md`](DOCS.md#troubleshooting).

## Development

### Layout

```
Woow_ha_pi_agent_add_on/
├── config.yaml              Add-on manifest — arch, ingress, watchdog, schema
├── build.yaml               Multi-arch build args
├── Dockerfile               Debian base → Node 22 → ffmpeg/rclone → pi-web pin
├── DOCS.md                  User-facing docs shown in HA add-on info tab
├── CHANGELOG.md             Every release, with rationale (0.1.0 → 0.13.0)
├── translations/            HA addon UI translations (en, zh-Hant)
├── README.md                This file
├── README_zh-TW.md          Traditional Chinese mirror
├── repository.yaml          HA add-on repository manifest
├── rootfs/                  s6-overlay service tree + nginx conf + init scripts
│   ├── etc/s6-overlay/
│   │   ├── s6-rc.d/pi-web/run
│   │   ├── s6-rc.d/nginx/run
│   │   ├── s6-rc.d/video-tools/run
│   │   └── scripts/video-tools-init
│   └── etc/nginx/           nginx.conf + sub_filter rules + injected shim
├── examples/
│   ├── ha/panel_iframe.yaml       Sidebar pin as YAML config
│   ├── models/glm-only.json       Minimal single-provider models.json
│   ├── models/multi-provider.json Full 5-provider models.json
│   └── skills/hello-world/        Reference skill template
├── docs/
│   ├── ARCHITECTURE.md      Deep dive — process model, ingress shim, backup
│   └── screenshots/         PNGs used in README + docs
├── tests/                   Boot / self-check / ingress smoke tests
└── .github/workflows/build.yml    Multi-arch GHCR publish
```

### Local build

```bash
docker buildx build \
  --build-arg BUILD_FROM=ghcr.io/hassio-addons/debian-base-amd64:9.1.0 \
  --build-arg BUILD_ARCH=amd64 \
  --build-arg BUILD_VERSION=0.13.0-dev \
  -t local/woow-ha-pi-agent-amd64:0.13.0-dev .
```

### Bump pi-web

Pi Web is pinned in `patches/pi-web-source/build-pins.json` and `Dockerfile`:

```dockerfile
ARG PI_WEB_VERSION=0.25.0   # ← bump here, with PI_WEB_SOURCE_COMMIT and build-pins.json
```

The three source patches in `build-pins.json` are shared byte for byte with the PaaS k3s and Podman packages: rework them there together. Add the new release's browser routes to `tests/shim-routes.mjs` and run the full end-to-end suite before releasing — the shim depends on upstream's exact asset shape.

## Support

- **Issues / feature requests** — [github.com/WOOWTECH/Woow_ha_pi_agent_add_on/issues](https://github.com/WOOWTECH/Woow_ha_pi_agent_add_on/issues)
- **Upstream pi-web** — [github.com/agegr/pi-web](https://github.com/agegr/pi-web)
- **Upstream pi coding agent** — [github.com/earendil-works/pi](https://github.com/earendil-works/pi)
- **Skills CLI** — [github.com/anthropics/skills](https://github.com/anthropics/skills) (upstream `skills` npm package)

## License

MIT © [WOOWTECH](https://github.com/WOOWTECH). See [`LICENSE`](LICENSE) for the full text.

Bundled upstream packages retain their own licenses (`@agegr/pi-web` MIT, `@earendil-works/pi-coding-agent` MIT, `skills` MIT, ffmpeg LGPL/GPL depending on build, Chromium BSD, rclone MIT).

---

<p align="center">
  <sub>Built by <a href="https://github.com/WOOWTECH">WOOWTECH</a> · Powered by <a href="https://github.com/earendil-works/pi">pi</a> · Delivered via <a href="https://www.home-assistant.io/">Home Assistant</a></sub>
</p>


## Omnigent

映像已包含固定的 `pi-omnigent-plugin v0.3.34`、Python 3.12 與 Omnigent SDK 0.16.0。首次啟動自動註冊插件；不建立設定對話，網址、帳號及密碼由 **Settings → Omnigent** 輸入。

1. 開啟 HA 側邊欄的 Pi Agent，進入 **Settings → Omnigent**（緊接 MCP；手機從設定下拉選單選取）。原生設定分頁會開啟受 HA ingress 保護的設定表單。
2. 每次全新設定都需輸入 Server URL、帳號及密碼；不內建預設 server、不沿用另一容器的登入。密碼欄位遮罩，送出／離開頁面後清空，不存於對話。
3. 登入後查看目前已安裝引擎與模型。缺少供應商授權時，在同一 addon 的終端完成 Claude Code／Codex 官方登入，或在 Pi Web Models 設定 Pi 模型。
4. 選擇引擎及模型後按 **驗證實際對話**。此動作才會建立測試對話並使用模型額度；全部已安裝引擎實際回覆並停止測試後才顯示 ready。
5. 按 **開啟 Omnigent**，在服務端選擇主機、引擎、模型與模組進行一般對話。取消連線只影響此 addon；既有歷史對話保留。

主機離線時（例如 host 程序因記憶體不足結束），設定頁會顯示 **重新連線**：以此 addon 先前完成的登入恢復同一個 host，不需輸入密碼，也不發送模型訊息。設定頁會顯示插件回報的問題原因碼；插件提供提示時，依頁面語言顯示下一步。若主機身分已被另一個 Omnigent 帳號使用（`NEEDS_RESET_ID`），在 addon 終端執行 `omnigent host reset-id --yes`，再於設定頁重新登入；server 上原本的 host 記錄不會自動刪除。背景啟動與恢復的結果會以狀態與原因碼寫入 addon 日誌。

此版本使用 **Pi Web 0.25.0**，原生 Omnigent 設定分頁與獨立頁使用相同的私有 bridge。關閉設定會卸載登入表單；在表單按 Escape 可關閉設定。Addon 內的 `pi-omnigent` 會拒絕 `install-ui`、`activate`、`install-host` 與 `launch-web`：它們會建立只支援 Pi Web 0.10 的介面副本或第二個 Pi Web 啟動器；其他指令照常交給插件。綁定僅由設定頁表單提供。

既有自訂插件來源、連線資料與原生 Plugins 停用狀態都保留；移除插件後重啟不會自動裝回。需要恢復時在 Plugins 新增本機來源 `/opt/woow/pi-omnigent-plugin`，或安裝公開 GitHub source。來源與首次註冊記錄位於 `/data/pi-agent/omnigent-plugin/image-seed.json`。底層套件、host 身分及設定沿用原插件路徑並包含於 HA 備份。

本頁經由原有 Supervisor ingress 驗證與 nginx 來源限制，後端只監聽 `/run/pi-agent-settings/omnigent-ha.sock`（0.15.33 起移出資料夾：`/data/pi-agent` 設成 700 也不影響本頁與 Agent Connect 頁）。不新增 LAN 連接埠。映像不包含 server 憑證或模型登入，不自動安裝或更新缺少的引擎。

## Agent Connect Smart Tasks

HA 0.15.26 bundles Agent Connect 0.1.25 with Better Paseo 1.7.0 built into the official Paseo 0.17.4 daemon. It adds the Tasks board, sidebar entry and settings panel without replacing the official daemon or either Smart website. Tasks are enabled by default; chat enhancements and automatic update checks are off, and plugin self-update commands are unavailable because the add-on manages this built-in version.

An add-on restart activates runtime `0.17.4-r2-a651f42711da`. The existing pairing, Paseo server ID, keys, conversations and configuration remain in the same data directory; Tasks settings and records are retained there too. No re-pairing or data-directory reset is needed. To roll back, stop the service and restore the matching earlier add-on package while keeping the Paseo data directory.

## Agent Connect (Paseo, Woowtech Smart, Apporo Smart)

See [HA integration, Ingress and upgrade notes](docs/PASEO_HA.md). The image bundles Agent Connect 0.1.30 (Paseo daemon 0.18.1) and Omnigent 0.3.45, keeps Agent Connect beside Omnigent in Settings and runs Pi Web 0.25.0. Both bindings remain in Settings and create no setup conversation at startup.

**The Paseo option now opens the official Paseo app at https://app.paseo.sh/ in a new tab**, the same way the Woowtech Smart and Apporo Smart options open their own sites. The add-on no longer bundles or serves a copy of the Paseo web app (`/paseo-web`), and the settings page accepts only a pairing link of the exact form `https://app.paseo.sh/#offer=<base64url>` for Paseo (or the selected Smart site's own origin with the same form); anything else is refused.

After updating from 0.15.24 or earlier, restart the add-on (Supervisor does so when it applies the update). A browser that was paired through the old `/paseo-web` page has to pair once more on app.paseo.sh: open **Settings → Agent Connect**, press the pair button and open the link. The host identity, provider logins and conversations are retained; old `/paseo-web` tabs and bookmarks no longer work. Agent Connect's "allow agents to collaborate" switch (0.1.22, off by default) is not part of this settings page, which never changes it.

**Dictation is off by default (0.15.42, Agent Connect 0.1.29).** Paseo 0.18.1 enables local dictation unless told otherwise and then downloads a speech model of about 630 MB. Agent Connect writes `features.dictation.enabled: false` into the daemon's `config.json` when no value is set and keeps a value you chose. To use dictation, turn it on in the Paseo app's host settings or set `features.dictation.enabled` to `true` in `/data/pi-agent/pi-paseo/daemon/config.json`. A model downloaded by an older version stays until you delete `/data/pi-agent/pi-paseo/daemon/models/local-speech`; since 0.15.44 it is no longer backed up. Since 0.15.45 the image has `bzip2`, so a downloaded model is unpacked and dictation becomes ready (before, unpacking failed with `tar exited with code 2`). After restoring an HA backup, the add-on gives the Agent Connect identity files their private modes back at start, so Agent Connect no longer stops with `DAEMON_IDENTITY_UNSAFE`.

The image preinstalls runtime `0.18.1-r1-650ff47586d4`. If the settings page reports `RESTART_REQUIRED` after the update (an older daemon still serving), press stop and then start once. An older runtime saved in HOME no longer hides a ready image runtime and causes an avoidable ~0.7 GB reinstall. A saved runtime that serves the registered plugin remains preferred; an explicit `PI_PASEO_RUNTIME_DIR` is always honored. No saved runtime or daemon identity is moved or deleted by this selection. Paseo migrates some speech settings and agent records on use; rollback has limits. See the [upgrade notes](docs/PASEO_HA.md#upgrade-and-lifecycle) for restart behavior, new defaults and Smart compatibility.
