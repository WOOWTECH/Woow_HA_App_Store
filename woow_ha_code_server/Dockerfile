ARG BUILD_FROM=ghcr.io/hassio-addons/vscode/amd64:8.0.0
FROM docker.io/library/node:22.23.4-bookworm-slim AS connector-vsix
WORKDIR /build/extensions
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
COPY extensions/ ./
RUN npm ci --ignore-scripts --no-audit --no-fund && npm run package

FROM ${BUILD_FROM}

# Explicit, backed-up GPT-6 gateway migration; never runs on startup.
COPY patches/configure-pi-responses.mjs /opt/woow-agent-tools/configure-pi-responses.mjs
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

ENV LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PI_AGENT_DATA_DIR=/data/pi-agent \
    PI_CODING_AGENT_DIR=/data/pi-agent \
    PI_TELEMETRY=0 \
    PI_SKIP_VERSION_CHECK=1 \
    CLAUDE_CONFIG_DIR=/data/pi-agent/claude \
    CODEX_HOME=/data/pi-agent/codex \
    WOOW_CODE_EXTENSIONS_DIR=/data/vscode/extensions \
    DISABLE_AUTOUPDATER=1

# The upstream vscode run script resets CLAUDE_CONFIG_DIR to /data/claude just
# before exec'ing code-server. That overrides both the image ENV and the s6
# environment published by init-woow, splitting the terminal's Claude login
# from the extension host and ACP adapter. Patch the one pinned upstream line;
# fail the build if the upstream script changes so the state path is reviewed.
RUN set -euo pipefail; \
    run=/etc/s6-overlay/s6-rc.d/code-server/run; \
    grep -Fxq 'export CLAUDE_CONFIG_DIR="/data/claude"' "$run"; \
    sed -i 's|^export CLAUDE_CONFIG_DIR="/data/claude"$|export CLAUDE_CONFIG_DIR="/data/pi-agent/claude"|' "$run"; \
    grep -Fxq 'export CLAUDE_CONFIG_DIR="/data/pi-agent/claude"' "$run"

# The upstream run script (hassio-addons vscode 8.0.0) frees the IDE session of
# a disconnected browser after 10 minutes. The chat sidebar runs in that
# session and often runs long tasks, so keep code-server's own default of
# 3 hours (the 0.1.27 behaviour; owner decision 2027-01-01). Replace the one
# pinned upstream line; fail the build if upstream changes it.
RUN set -euo pipefail; \
    run=/etc/s6-overlay/s6-rc.d/code-server/run; \
    old='options+=(--reconnection-grace-time 600)'; \
    new='options+=(--reconnection-grace-time 10800)'; \
    grep -Fxq "$old" "$run"; \
    OLD="$old" NEW="$new" python3 -c 'import os,sys; p=sys.argv[1]; s=open(p).read(); o=os.environ["OLD"]+"\n"; assert s.count(o)==1; open(p,"w").write(s.replace(o, os.environ["NEW"]+"\n"))' "$run"; \
    grep -Fxq "$new" "$run"; \
    [ "$(grep -c -- '--reconnection-grace-time' "$run")" = 1 ]; \
    bash -n "$run"

# log_level also sets code-server's own log level. The upstream run script
# passes no --log, and the LOG_LEVEL the base image writes into the s6
# environment is bashio's numeric level, which code-server ignores (it accepts
# only its own level names), so log_level used to reach the boot scripts only.
# Add one line after the pinned --disable-update-check line;
# woow-code-server-log-level maps bashio's levels to code-server's. Fail the
# build if upstream changes that line so the flag is reviewed.
RUN set -euo pipefail; \
    run=/etc/s6-overlay/s6-rc.d/code-server/run; \
    old='options+=(--disable-update-check)'; \
    new="options+=(--log \"\$(/usr/local/bin/woow-code-server-log-level \"\$(bashio::config 'log_level' 'info')\")\")"; \
    grep -Fxq "$old" "$run"; \
    OLD="$old" NEW="$new" python3 -c 'import os,sys; p=sys.argv[1]; s=open(p).read(); o=os.environ["OLD"]+"\n"; assert s.count(o)==1; open(p,"w").write(s.replace(o, o+os.environ["NEW"]+"\n"))' "$run"; \
    grep -Fxq "$new" "$run"; \
    [ "$(grep -c -- '--log' "$run")" = 1 ]; \
    bash -n "$run"

# bashio prints secrets at trace and debug: bashio::jq traces its arguments,
# and bashio::config passes it the add-on's whole options (direct_password,
# anthropic_api_key, env_vars); bashio::api.supervisor logs full Supervisor
# responses at debug, which for the mysql and mqtt services include their
# passwords. bashio::log.log is the one function every level goes through, so
# stop it there: no script prints above INFO, whatever log_level or an env_vars
# LOG_LEVEL entry says. log_level keeps all its values and code-server still
# gets its own level (--log, above); code-server's own lines are patched below,
# after Node. Fail the build if upstream changes the line, and check the result
# with a made-up value.
RUN set -euo pipefail; \
    lib=/usr/lib/bashio; \
    old='    if [[ "${level}" -gt "${__BASHIO_LOG_LEVEL}" ]]; then'; \
    new='    if [[ "${level}" -gt "${__BASHIO_LOG_LEVEL}" || "${level}" -gt "${__BASHIO_LOG_LEVEL_INFO}" ]]; then'; \
    [ "$(grep -Fxc "$old" "$lib/log.sh")" = 1 ]; \
    OLD="$old" NEW="$new" python3 -c 'import os,sys; p=sys.argv[1]; s=open(p).read(); o=os.environ["OLD"]+"\n"; assert s.count(o)==1; open(p,"w").write(s.replace(o, os.environ["NEW"]+"\n"))' "$lib/log.sh"; \
    [ "$(grep -Fxc "$new" "$lib/log.sh")" = 1 ]; \
    out="$(LOG_LEVEL=8 bash -c 'source "$1/bashio.sh"; bashio::log.level trace; bashio::jq "{\"k\":\"canary-value\"}" .k >/dev/null; bashio::log.debug canary-value; bashio::log.info shown' _ "$lib" 2>&1)"; \
    grep -Fq shown <<<"$out"; \
    if grep -Fq canary-value <<<"$out"; then echo "bashio still prints trace or debug lines" >&2; exit 1; fi

# Upstream init-mysql and init-mosquitto probe the optional mysql / mqtt
# services with `bashio::services.available`, i.e. GET /services/<name>. When
# no provider is running, Supervisor answers "Service not enabled" and bashio
# logs it at ERROR on its own log fd ($LOG_FD), which the probe's
# `>/dev/null 2>&1` cannot silence. Every start without a running MariaDB or
# Mosquitto then logged two ERROR lines (pipeline unattended-pipeline/31). Ask
# GET /services instead: it reports each service's `available` flag without an
# error. Fail the build if upstream changes the probe so it is reviewed.
RUN set -euo pipefail; \
    for svc in mysql:init-mysql mqtt:init-mosquitto; do \
        name=${svc%%:*}; run=/etc/s6-overlay/s6-rc.d/${svc#*:}/run; \
        old="if bashio::services.available \"${name}\"; then"; \
        new="if bashio::var.true \"\$(bashio::api.supervisor GET /services false '.services[] | select(.slug == \"${name}\") | .available')\"; then"; \
        grep -Fxq "$old" "$run"; \
        OLD="$old" NEW="$new" python3 -c 'import os,sys; p=sys.argv[1]; s=open(p).read(); o=os.environ["OLD"]+"\n"; assert s.count(o)==1; open(p,"w").write(s.replace(o, os.environ["NEW"]+"\n"))' "$run"; \
        grep -Fxq "$new" "$run"; \
        if grep -Fq 'bashio::services.available' "$run"; then exit 1; fi; \
    done

# --- nginx (F2 fallback only) + xz-utils (Node tarball below) --------------
# nginx: the upstream vscode image ships no nginx at all — code-server is
# reached purely through HA Supervisor ingress, and that stays true by
# default here too. nginx is only ever invoked by the nginx-direct longrun,
# which itself idles (`sleep infinity`) unless direct_password is set. See
# DOCS.md and docs/ARCHITECTURE.md for why this must never grow a
# `sub_filter` / ServiceWorker-stubbing rule the way a sibling add-on's
# nginx.conf does — that pattern would guarantee a blank ACP chat webview.
# xz-utils: this base's `tar` shells out to a standalone `xz` binary for
# .tar.xz, which is absent by default — needed to unpack the Node tarball.
RUN apt-get update \
 && apt-get install -y --no-install-recommends nginx xz-utils \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default /etc/nginx/conf.d/*

# --- Node 22, from the official nodejs.org tarball -------------------------
# The upstream vscode image ships NO system Node (code-server's own Node is
# private and must not be reused) and exact-pins its Debian 13 (trixie) apt
# versions. A tarball avoids adding an apt source to that pinned world and
# avoids the untested NodeSource-on-trixie path (Woow_ha_pi_agent_add_on's
# NodeSource recipe is only proven on this base's OWN debian-base:9.1.0,
# which may pin a different Debian release). Arch is mapped from BUILD_ARCH,
# set by the CI matrix (amd64/aarch64, matching HA's own {arch} convention).
ARG BUILD_ARCH=amd64
ARG NODE_VERSION=22.23.4
RUN set -euo pipefail; \
    case "${BUILD_ARCH}" in \
      amd64)   NARCH=x64 ;; \
      aarch64) NARCH=arm64 ;; \
      *) echo "unsupported arch ${BUILD_ARCH}" >&2; exit 1 ;; \
    esac; \
    curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-${NARCH}.tar.xz" \
      | tar -xJ -C /opt \
    && mv "/opt/node-v${NODE_VERSION}-linux-${NARCH}" /opt/node22 \
    && ln -sf /opt/node22/bin/node /usr/local/bin/node \
    && ln -sf /opt/node22/bin/npm  /usr/local/bin/npm \
    && node --version | grep -q '^v22\.'

# --- pi + pi-acp, pinned, with a build-time assertion -----------------------
# Version pins match PARITY_CONTRACT.md §2.1 — the podman package and this
# add-on must agree so pi's session/skill/model schema never drifts between
# them (there is no shared state any more, but the SCHEMA must still match
# in case of a future migration tool).
#
# Since contract 1.4 they install with `npm ci` from their own lockfile in
# /opt/woow-pi (a §2.4 shared file, identical to the podman package), not
# with an unpinned global install: pi 1.0.1 stopped shipping
# npm-shrinkwrap.json, so a global install would let every indirect
# dependency float with the build date. The Codex tools keep their separate
# lockfile in /opt/woow-agent-tools.
ARG PI_CODING_AGENT_VERSION=1.7.0
ARG PI_ACP_VERSION=0.0.35
COPY rootfs/opt/woow-pi/package*.json /opt/woow-pi/
RUN set -euo pipefail; \
    /opt/node22/bin/npm ci --prefix /opt/woow-pi --omit=dev --no-fund --no-audit; \
    ln -sf /opt/woow-pi/node_modules/.bin/pi     /usr/local/bin/pi; \
    ln -sf /opt/woow-pi/node_modules/.bin/pi-acp /usr/local/bin/pi-acp
RUN test "$(pi --version)" = "${PI_CODING_AGENT_VERSION}"
RUN test "$(node -p 'require("/opt/woow-pi/node_modules/pi-acp/package.json").version')" = "${PI_ACP_VERSION}"
RUN command -v pi-acp >/dev/null

# --- Claude Code CLI + its ACP adapter (PARITY_CONTRACT.md 1.1) ------------
# Same packages and pins as the podman/k3s image: `claude` on PATH and
# `claude-agent-acp` as the sidebar's second agent. Installed into the
# /opt/node22 prefix and symlinked into /usr/local/bin. State lives in
# CLAUDE_CONFIG_DIR=/data/pi-agent/claude (image ENV above, plus
# /run/s6/container_environment from init-woow and /etc/profile.d/claude.sh).
ARG CLAUDE_CODE_VERSION=2.1.331
ARG CLAUDE_AGENT_ACP_VERSION=0.114.0
RUN set -euo pipefail; \
    /opt/node22/bin/npm install -g --omit=dev --no-fund --no-audit --prefix /opt/node22 \
      "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
      "@agentclientprotocol/claude-agent-acp@${CLAUDE_AGENT_ACP_VERSION}"; \
    ln -sf /opt/node22/bin/claude           /usr/local/bin/claude; \
    ln -sf /opt/node22/bin/claude-agent-acp /usr/local/bin/claude-agent-acp; \
    v="$(claude --version | awk '{print $1}')"; \
    test "$v" = "${CLAUDE_CODE_VERSION}"; \
    test -x "$(command -v claude-agent-acp)"; \
    /opt/node22/bin/npm ls -g --prefix /opt/node22 --depth 0 "@agentclientprotocol/claude-agent-acp" \
      | grep -q "@${CLAUDE_AGENT_ACP_VERSION}"

# Codex CLI and ACP versions are locked with the shared tools below.
ARG CODEX_CLI_VERSION=0.172.0
ARG CODEX_ACP_VERSION=2.12.1

# --- Stop silent Unicode-space path corruption -------------------------------
# pi folds U+00A0, U+2000-200A, U+202F, U+205F and U+3000 to an ASCII space on
# every read/write/edit, and builds its read fallback chain from the
# ALREADY-FOLDED path, so the exact path the caller asked for is never tried.
# Reproduced end to end on pi 0.83.0:
#
#   - read of `Q1<U+3000>報告.txt` returned the contents of the sibling
#     `Q1<SPACE>報告.txt`, with isError:false — a confidential/public pair
#     differing only by space type cross-reads.
#   - write to `V1<U+3000>DOC.txt` reported success and OVERWROTE the
#     ASCII-space sibling instead.
#
# U+3000 IDEOGRAPHIC SPACE is ordinary in Traditional Chinese and Japanese
# filenames, so for a zh-TW deployment this is data loss, not an edge case.
# The patch turns folding into a READ-ONLY FALLBACK (a path pasted with a
# non-breaking space still resolves) while writes are never rewritten.
#
# Since pi 0.84.3 the `pi` command runs dist/bundle/cli.js, which carries its
# own minified copy of the path code in a dist/bundle/chunks/*.js file whose
# name changes every release. Until pipeline #222 only the module files were
# patched, so terminal pi, the ACP sidebar (`pi --mode rpc`) and Omnigent kept
# folding. The file list is therefore every path-utils.js plus every bundle
# chunk that defines resolveToCwd/normalizeToolPath, picked by content. The
# script fails the build on any hunk that does not match exactly once, on an
# unrecognised file, and when a required shape (module core tools, bundle
# core tools) is missing from the list — that replaced the old ">= 2
# path-utils.js" count; pi 1.x has a single path-utils.js and one bundle chunk
# (checked on 1.7.0 for contract 1.4: both hunks still apply).
#
# patches/ is byte-identical with Woow_podman_code_server_package (since 4.151.0
# also patch-code-server-log-secrets.mjs, which podman applies to
# /usr/lib/code-server), and since contract 1.4 so is the search root: both
# install pi into /opt/woow-pi.
#
# f1-verify.mjs ships alongside it, and tests/smoke-pi-integration.sh runs it
# against the LIVE add-on. That check is the important half: the original
# incident was not a broken patch script, it was a patch script that was never
# invoked, and no build-time assertion can catch that. It drives the bundle's
# own read/write/edit tools, not just the module files.
COPY patches/ /opt/patches/
RUN set -euo pipefail; \
    ROOT=/opt/woow-pi/node_modules/@earendil-works; \
    { find "${ROOT}" -path '*/dist/*/tools/path-utils.js' -print0; \
      find "${ROOT}" -path '*/pi-coding-agent/dist/bundle/chunks/*.js' \
        -exec grep -lZE 'function (resolveToCwd|normalizeToolPath)\(' {} +; } \
    | xargs -0 node /opt/patches/fix-unicode-space-paths.mjs; \
    node /opt/patches/f1-verify.mjs

# --- npm global prefix, for RUNTIME installs only ---------------------------
# Same path as the podman package and the k3s chart, deliberately: with three
# deployments the recipe "install a CLI tool and use it" has to be one recipe.
#
# Declared AFTER the pi and Claude installs above, which use their own
# locations (/opt/woow-pi, /opt/node22) and symlink into /usr/local/bin, so
# this cannot move them. What it fixes is the user-facing half: npm's prefix here was
# /opt/node22, whose bin dir is NOT on the login PATH (only the two symlinks
# are), so `npm install -g <pkg>` reported success and the binary was then
# "command not found" in the very terminal it was installed from. Verified on
# the live add-on before this change.
#
# rootfs/etc/profile.d/npm-global.sh puts this prefix's bin dir back on PATH
# for login shells, and also picks up the opt-in persistent prefix on the pi
# state volume (/data/pi-agent/npm-global) for globals that should survive a
# restart. Both entries are guarded on existence, so the same file is correct
# on all three deployments.
ENV NPM_CONFIG_PREFIX=/opt/npm-global
RUN mkdir -p /opt/npm-global/bin /opt/npm-global/lib

# --- Keep secrets out of code-server's own debug and trace log --------------
# At debug and trace code-server logs whole environments (at start and for
# every new terminal) and what is typed and printed in terminals; the
# environment holds the Anthropic API key, the env_vars values and the
# Supervisor token. The patch logs variable names only and keeps the terminal
# process at info; an OAuth token request is logged with its field names only,
# and a statement of the settings database without its values (since 4.151.0).
# log_level still sets code-server's level. It fails the build
# on another code-server version or when a line does not match exactly once;
# the grep fails it when the script does nothing.
RUN node /opt/patches/patch-code-server-log-secrets.mjs /usr/local/lib/code-server \
  | grep -Fx 'code-server logs environment variable names only; no terminal content'

# --- ACP Client extension, into the BUILTIN dir -----------------------------
# Upstream's init-code-server purges /data/vscode/extensions/<id>* for every
# line in /root/vscode.extensions on each boot (confirmed by reading its run
# script), so installing into /data would self-delete on the next restart.
# The builtin dir is the only stable slot, and appending our own line to
# vscode.extensions makes a stale user-installed copy in /data get purged
# instead of silently shadowing this one.
ARG ACP_CLIENT_VERSION=0.2.0
RUN set -euo pipefail; \
    EXT_DIR="/usr/local/lib/code-server/lib/vscode/extensions/formulahendry.acp-client-${ACP_CLIENT_VERSION}"; \
    mkdir -p "${EXT_DIR}" /tmp/acp-vsix; \
    curl -fJL -o /tmp/acp.vsix \
      "https://open-vsx.org/api/formulahendry/acp-client/${ACP_CLIENT_VERSION}/file/formulahendry.acp-client-${ACP_CLIENT_VERSION}.vsix"; \
    unzip -q /tmp/acp.vsix -d /tmp/acp-vsix; \
    cp -a /tmp/acp-vsix/extension/. "${EXT_DIR}/"; \
    rm -rf /tmp/acp.vsix /tmp/acp-vsix; \
    test -f "${EXT_DIR}/package.json"; \
    node /opt/patches/patch-acp-permission-queue.mjs "${EXT_DIR}/dist/extension.js"; \
    echo "formulahendry.acp-client#${ACP_CLIENT_VERSION}" >> /root/vscode.extensions

# The official Claude Code extension, same pin as podman/k3s. Open VSX ships
# it per target platform; the VSIX carries its own native claude binary
# (mode 0755 in the archive — re-asserted below in case an unzip drops it).
ARG CLAUDE_CODE_EXTENSION_VERSION=2.1.331
RUN set -euo pipefail; \
    case "${BUILD_ARCH}" in \
      amd64)   TP=linux-x64 ;; \
      aarch64) TP=linux-arm64 ;; \
      *) echo "unsupported arch ${BUILD_ARCH}" >&2; exit 1 ;; \
    esac; \
    V="${CLAUDE_CODE_EXTENSION_VERSION}"; \
    EXT_DIR="/usr/local/lib/code-server/lib/vscode/extensions/anthropic.claude-code-${V}"; \
    mkdir -p "${EXT_DIR}" /tmp/claude-vsix; \
    curl -fJL -o /tmp/claude.vsix \
      "https://open-vsx.org/api/Anthropic/claude-code/${TP}/${V}/file/Anthropic.claude-code-${V}@${TP}.vsix"; \
    unzip -q /tmp/claude.vsix -d /tmp/claude-vsix; \
    cp -a /tmp/claude-vsix/extension/. "${EXT_DIR}/"; \
    rm -rf /tmp/claude.vsix /tmp/claude-vsix; \
    test "$(jq -r .version "${EXT_DIR}/package.json")" = "${V}"; \
    chmod 0755 "${EXT_DIR}/resources/native-binary/claude"; \
    echo "anthropic.claude-code#${V}" >> /root/vscode.extensions

# --- pi state skeleton -------------------------------------------------------
# NOT baked into /data here (unlike the podman image) — HA's /data is a
# per-addon Supervisor mount that does not exist at build time. init-woow's
# runtime call to pi-seed (which copies from /opt/pi-agent-skel) is what
# actually populates it, on every boot, idempotently.
RUN mkdir -p /opt/pi-agent-skel/home/.pi/agent \
             /opt/pi-agent-skel/sessions \
             /opt/pi-agent-skel/skills \
             /opt/pi-agent-skel/npm-global/bin \
             /opt/pi-agent-skel/claude \
             /opt/pi-agent-skel/codex \
 && touch /opt/pi-agent-skel/.woow-pi-store \
 && chmod 700 /opt/pi-agent-skel/codex

# Codex CLI + maintained ACP adapter. npm lock also pins transitive dependencies.
COPY rootfs/opt/woow-agent-tools/package*.json /opt/woow-agent-tools/
RUN npm ci --prefix /opt/woow-agent-tools --omit=dev \
 && ln -sf /opt/woow-agent-tools/node_modules/.bin/codex /usr/local/bin/codex \
 && ln -sf /opt/woow-agent-tools/node_modules/.bin/codex-acp /usr/local/bin/codex-acp \
 && test "$(codex --version)" = "codex-cli ${CODEX_CLI_VERSION}" \
 && test "$(codex-acp --version)" = "@agentclientprotocol/codex-acp ${CODEX_ACP_VERSION}"
ENV CODEX_HOME=/data/pi-agent/codex \
    CODEX_PATH=/usr/local/bin/codex

# bzip2: Paseo's local speech models (dictation, voice mode) are .tar.bz2
# archives and GNU tar runs the standalone `bzip2` program for them. The base
# ships only libbz2, so every model download failed with "tar exited with
# code 2" and the archive stayed in /data. The probe below unpacks a real
# .tar.bz2 so a base change that drops it fails the build.
COPY connectors/ /opt/woow-connectors/
COPY --from=connector-vsix /build/extensions/dist/ /opt/woow-connector-vsix/
RUN apt-get update \
 && apt-get install -y --no-install-recommends tmux bubblewrap util-linux procps python3 bzip2 \
 && rm -rf /var/lib/apt/lists/* \
 && probe="$(mktemp -d)" && echo ok > "${probe}/f" \
 && tar -cjf "${probe}/f.tar.bz2" -C "${probe}" f && rm "${probe}/f" \
 && tar -xjf "${probe}/f.tar.bz2" -C "${probe}" && grep -qx ok "${probe}/f" && rm -rf "${probe}" \
 && chmod +x /opt/woow-connectors/install-runtime.sh \
             /opt/woow-connectors/paseo/install-runtime.sh \
             /opt/woow-connectors/omnigent/install-runtime.sh \
 && /opt/woow-connectors/install-runtime.sh

COPY rootfs/ /
# Replace the npm symlink after copying rootfs; never write through it into npm.
RUN chmod 0755 /usr/local/bin/woow-codex /opt/woow-agent-tools/sandbox-bin/bwrap \
 && rm -f /usr/local/bin/codex && ln -s /usr/local/bin/woow-codex /usr/local/bin/codex \
 && sh -n /usr/local/bin/woow-codex && bash -n /opt/woow-agent-tools/sandbox-bin/bwrap \
 && test -x /usr/bin/bwrap && codex --version
RUN chmod +x /usr/local/bin/pi-code /usr/local/bin/pi-seed \
             /usr/local/bin/codex-code /usr/local/bin/woow-agent-sync \
             /usr/local/bin/woow-connectors /usr/local/bin/woow-connectors-service \
             /etc/s6-overlay/s6-rc.d/woow-connectors/run \
             /usr/local/bin/migrate-claude-state \
             /usr/local/bin/woow-reset-pi-state \
             /usr/local/bin/woow-reset-by-code \
             /usr/local/bin/woow-code-server-log-level \
             /etc/s6-overlay/scripts/init-woow \
             /etc/s6-overlay/s6-rc.d/nginx-direct/run \
 && sha256sum -c /opt/SHA256SUMS

ARG BUILD_ARCH=amd64
ARG BUILD_VERSION \
    BUILD_DATE \
    BUILD_DESCRIPTION \
    BUILD_NAME \
    BUILD_REF \
    BUILD_REPOSITORY
LABEL io.hass.name="${BUILD_NAME}" \
      io.hass.description="${BUILD_DESCRIPTION}" \
      io.hass.arch="${BUILD_ARCH}" \
      io.hass.type="addon" \
      io.hass.version="${BUILD_VERSION}" \
      maintainer="WOOWTECH <woowtech@designsmart.com.tw>" \
      org.opencontainers.image.title="${BUILD_NAME}" \
      org.opencontainers.image.description="${BUILD_DESCRIPTION}" \
      org.opencontainers.image.vendor="WOOWTECH" \
      org.opencontainers.image.authors="WOOWTECH <woowtech@designsmart.com.tw>" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/${BUILD_REPOSITORY}" \
      org.opencontainers.image.created=${BUILD_DATE} \
      org.opencontainers.image.revision=${BUILD_REF} \
      org.opencontainers.image.version=${BUILD_VERSION}
