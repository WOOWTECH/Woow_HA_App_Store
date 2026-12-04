# Base = the shared WoowTech OpenDesign "core" image: the PaaS open-design image
# built from the WoowTech fork (OpenDesign 0.24.1 + WoowTech daemon/web changes,
# white-label / zh-TW / export patches, Claude Code, Codex, Pi, OpenCode, the
# bundled woowtech-brand skill, no brainstorming skill). This file adds only the
# Home Assistant shell: nginx Ingress adaptation, the ttyd CLI Terminal, the
# root PID-1 launcher, the /data layout, the headless export renderer and the
# built-in Woow OpenDesign MCP server (mcp-runtime/).
#
# Omnigent is managed by the native daemon, including its private host state.
# The w2.11 core is promoted and imported publicly only after Gitea approval;
# it contains the native integration and preinstalled SDK. Keep Dockerfile, CI,
# tests and the Supervisor local-build tag aligned with pin-core.sh.
ARG BUILD_FROM=ghcr.io/woowtech/open-design-core:20261125.0309@sha256:b14344ab0fb661971f8557f8de1b12429e623ede6b4da6f073f28791b6cdbe08

# --- Built-in Woow OpenDesign MCP server: admin UI assets (mcp-runtime/, see mcp-runtime/README.md) ---
# Built with the core image's own Node/npm from the vendored, lock-pinned UI sources; only dist/ is kept.
# --include=dev because the core sets NODE_ENV=production.
FROM ${BUILD_FROM} AS woow-mcp-ui
USER root
WORKDIR /ui
COPY mcp-runtime/vendor/packages/mcp-admin-ui/ ./
RUN /usr/local/bin/npm ci --include=dev --ignore-scripts --no-audit --no-fund \
    && /usr/local/bin/npm run build \
    && test -f dist/index.html

FROM ${BUILD_FROM}

# Versions the core image must provide; the contract RUN below fails the build
# on any mismatch instead of shipping a different core silently.
# OpenDesign 0.24.1 ships its daemon as package version 0.23.1.
ARG CORE_OPENDESIGN_VERSION=0.24.1
ARG CORE_DAEMON_PACKAGE_VERSION=0.23.1
ARG CORE_CLAUDE_CODE_VERSION=2.1.296
ARG CORE_CODEX_VERSION=0.162.1
ARG CORE_PI_VERSION=1.1.0
ARG CORE_OPENCODE_VERSION=1.18.33

USER root

# The core defaults target the PaaS chart (HOME=/home/opendesign, daemon on
# 7457). Home Assistant persists only /data,
# so everything stateful moves below /data/opendesign and the daemon listens on
# loopback 7456 behind nginx :8099 (the HA ingress_port).
ENV NODE_ENV=production \
    OD_BIND_HOST=127.0.0.1 \
    OD_PORT=7456 \
    OD_DATA_DIR=/data/opendesign \
    HOME=/data/opendesign/home \
    PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 \
    PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/chromium-browser

# Only the HA-specific packages; chromium, CJK/emoji fonts, fontconfig, bash,
# python3, ripgrep, gcompat, libgcc/libstdc++, tmux and tini come from the core.
# Not pinned: Alpine keeps only the newest revision of each package, so an
# exact `-rN` pin stops resolving as soon as the package is rebuilt. The core's
# /etc/apk/world must hold only `~` range constraints, which newer revisions
# still satisfy, so it needs no rewrite here; .github/scripts/pin-core.sh
# checks this on every re-pin and refuses a core with an exact `=` version.
RUN apk add --no-cache \
      nginx \
      su-exec \
      ttyd \
    && rm -rf /etc/nginx/http.d/* /var/cache/apk/*

# playwright-core for the injected headless export renderer, locked separately
# in /opt/ha-opendesign/package-lock.json. The agent CLIs are NOT installed
# here: the core image provides them (asserted below as UID 1001).
COPY runtime/package.json runtime/package-lock.json /opt/ha-opendesign/
RUN /usr/local/bin/npm ci --omit=dev --prefix /opt/ha-opendesign \
    && /usr/local/bin/npm cache clean --force

# Core contract, as the runtime user: a core that lacks a CLI, has another
# version, or still ships brainstorming fails here, not on a user's HA host.
RUN set -eu; \
    test "$(id -u open-design)" = 1001; \
    test "$(id -g open-design)" = 1001; \
    test -f /app/apps/daemon/dist/server.js; \
    test -d /app/apps/web/out; \
    grep -Fq "\"version\": \"${CORE_DAEMON_PACKAGE_VERSION}\"" /app/apps/daemon/package.json; \
    test -f /app/skills/woowtech-brand/SKILL.md; \
    test ! -e /app/skills/brainstorming; \
    su-exec open-design:open-design sh -ceu "\
      v=\$(claude --version | awk '{print \$1}'); test \"\$v\" = '${CORE_CLAUDE_CODE_VERSION}'; \
      v=\$(codex --version | awk '{print \$2}'); test \"\$v\" = '${CORE_CODEX_VERSION}'; \
      v=\$(pi --version | tr -d '[:space:]'); test \"\$v\" = '${CORE_PI_VERSION}'; \
      v=\$(opencode --version | tr -d '[:space:]'); test \"\$v\" = '${CORE_OPENCODE_VERSION}'"; \
    for b in bash node npm chromium-browser python3 rg tmux flock setsid nginx ttyd su-exec; do \
      command -v "$b" >/dev/null || { echo "missing: $b"; exit 1; }; \
    done; \
    test -x /sbin/tini; \
    test -x /usr/local/bin/node; \
    test -x /usr/local/bin/npm; \
    fc-list | grep -qi 'Noto Sans CJK'; \
    echo "core contract OK: OpenDesign ${CORE_OPENDESIGN_VERSION}, claude ${CORE_CLAUDE_CODE_VERSION}, codex ${CORE_CODEX_VERSION}, pi ${CORE_PI_VERSION}, opencode ${CORE_OPENCODE_VERSION}"

# OpenCode's plugin dependencies, pinned to the version OpenCode asks for
# (its own). On start OpenCode installs @opencode-ai/plugin into its config dir
# unless the tree is already there, and that install leaks a lock that stalled
# the first BYOK run for minutes (release-gating/298). The config dir is under
# /data, mounted over the image, so the launcher copies this tree there on
# start (ha-opendesign-opencode-deps); the check below runs after rootfs/.
COPY runtime/agent-deps/opencode-plugin/package.json runtime/agent-deps/opencode-plugin/package-lock.json /opt/ha-opendesign/agent-deps/opencode-plugin/
RUN /usr/local/bin/npm ci --ignore-scripts --no-audit --no-fund --prefix /opt/ha-opendesign/agent-deps/opencode-plugin \
    && /usr/local/bin/npm cache clean --force \
    && grep -Fq "\"version\": \"${CORE_OPENCODE_VERSION}\"" /opt/ha-opendesign/agent-deps/opencode-plugin/node_modules/@opencode-ai/plugin/package.json

# Native Omnigent comes from the reviewed core. No external host launcher and
# no global Omnigent config-home: the service derives its private host directory
# from OD_DATA_DIR. A stale core must fail here instead of shipping a dead GUI.
RUN set -eu; \
    test -f /app/plugins/_official/woow/woow-omnigent/open-design.json; \
    test -r /app/apps/daemon/dist/integrations/omnigent/adapter.py; \
    test -r /app/apps/daemon/dist/integrations/omnigent/host-kit/supervisor.sh; \
    su-exec open-design:open-design /opt/omnigent/venv/bin/python -I -B -c \
      'import omnigent; from importlib.metadata import version; assert version("omnigent") == "0.16.0"'

# HA wording for the core's white-label "{agent} is not signed in" hint: the
# add-on's CLI Terminal instead of the PaaS /console/ path. The patch fails the
# build when the core text it replaces is missing or ambiguous.
COPY ha-patches/sign-in-hint.py /tmp/ha-patches/sign-in-hint.py
RUN python3 /tmp/ha-patches/sign-in-hint.py /app/apps/web/out \
    && rm -rf /tmp/ha-patches

# Same immutable shared runtime as the PaaS wrapper; it owns no core patches.
# Require the native launcher and atomic MCP CAS in the pinned w2.10 core;
# older cores fail this gate instead of silently omitting Paseo.
COPY paseo-runtime/ /tmp/paseo-runtime/
RUN apk add --no-cache --virtual .agent-connect-build build-base python3 \
    && sh /tmp/paseo-runtime/install.sh \
    && apk del .agent-connect-build \
    && rm -rf /tmp/paseo-runtime /root/.npm

COPY rootfs/ /
RUN set -eu; \
    mkdir -p /data/opendesign/home; \
    chown -R open-design:open-design /data; \
    # Tools that resolve the passwd home instead of $HOME (OpenCode keeps its
    # cache/data/state there) must land in the persistent HA home too, not in
    # the core's /home/opendesign (a PaaS PVC mount point, ephemeral here).
    awk -F: 'BEGIN{OFS=":"} $1=="open-design"{$6="/data/opendesign/home"} {print}' /etc/passwd > /tmp/passwd; \
    cat /tmp/passwd > /etc/passwd; rm -f /tmp/passwd; \
    test "$(getent passwd open-design | cut -d: -f6)" = /data/opendesign/home; \
    chmod 0755 \
      /usr/local/bin/ha-opendesign \
      /usr/local/bin/ha-opendesign-agents \
      /usr/local/libexec/ha-opendesign-opencode-deps \
      /opt/ha-opendesign/shared-agents.mjs \
      /opt/ha-opendesign/headless-entry.mjs \
      /opt/ha-opendesign/headless-renderer.mjs; \
    # Root-owned and not writable by UID 1001: the agents (and any Omnigent
    # session) run as that UID, and nginx serves ha-ingress.js and
    # ha-export-bridge.js from here into the browser of the Home Assistant user.
    # Nothing under this directory is written at runtime.
    chown -R root:root /opt/ha-opendesign; \
    chmod -R go-w /opt/ha-opendesign; \
    # Seeded the way the launcher does it, this OpenCode installs nothing: its
    # install lock (sha1 of "npm-install:<dir>") is never taken and the lock
    # file stays ours. A core with another OpenCode fails here.
    probe=$(mktemp -d); chown open-design:open-design "$probe"; \
    su-exec open-design:open-design env HOME="$probe" XDG_CONFIG_HOME="$probe/.config" sh -ceu ' \
      dir="$HOME/.config/opencode"; \
      /usr/local/libexec/ha-opendesign-opencode-deps /opt/ha-opendesign/agent-deps/opencode-plugin "$dir"; \
      cd "$HOME"; opencode models --verbose >/dev/null 2>&1 || true; \
      lock="$HOME/.local/state/opencode/locks/$(printf "npm-install:%s" "$dir" | sha1sum | cut -c1-40).lock"; \
      test ! -e "$lock" && cmp -s /opt/ha-opendesign/agent-deps/opencode-plugin/package-lock.json "$dir/package-lock.json" \
        || { echo "OpenCode still installs its plugin dependencies"; exit 1; }'; \
    rm -rf "$probe"

# --- Built-in Woow OpenDesign MCP server (mcp-runtime/, see mcp-runtime/README.md) ---
# Pinned Woow MCP gateway + OpenDesign tools (mcp-runtime/VENDOR.json), hash-pinned wheels, users mcp (10001)
# and ha-ingress (1002, nginx). Code is root-owned and read-only; state lives in /data/mcp (uid 10001, 0700).
COPY --from=woow-mcp-ui /ui/dist /opt/woow/packages/mcp-admin-ui/dist
COPY mcp-runtime/ /tmp/mcp-runtime/
RUN sh /tmp/mcp-runtime/install.sh && rm -rf /tmp/mcp-runtime

# amd64 only: the core image is built for linux/amd64.
ARG BUILD_ARCH=amd64
ARG BUILD_VERSION=0.2.12
ENV WOOW_ADDON_VERSION=${BUILD_VERSION}
ARG BUILD_DATE
ARG BUILD_DESCRIPTION="OpenDesign for Home Assistant"
ARG BUILD_NAME="Woow HA OpenDesign"
ARG BUILD_REF
ARG BUILD_REPOSITORY=WOOWTECH/Woow_ha_opendesign_add_on

LABEL io.hass.name="${BUILD_NAME}" \
      io.hass.description="${BUILD_DESCRIPTION}" \
      io.hass.arch="${BUILD_ARCH}" \
      io.hass.type="addon" \
      io.hass.version="${BUILD_VERSION}" \
      org.opencontainers.image.title="${BUILD_NAME}" \
      org.opencontainers.image.description="${BUILD_DESCRIPTION}" \
      org.opencontainers.image.vendor="WOOWTECH" \
      org.opencontainers.image.licenses="Apache-2.0 AND MIT" \
      org.opencontainers.image.source="https://github.com/${BUILD_REPOSITORY}" \
      org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.revision="${BUILD_REF}" \
      org.opencontainers.image.version="${BUILD_VERSION}"

# HA mounts /data at runtime as root. PID 1 starts as root only long enough to
# create/chown owned directories; the launcher drops every application process
# to the open-design UID/GID 1001 with su-exec. The core's PaaS entrypoint
# and CMD (daemon on 7457) are replaced; the native daemon owns Omnigent.
USER root
WORKDIR /
ENTRYPOINT ["/sbin/tini", "--", "/usr/local/bin/ha-opendesign"]
CMD []
