# syntax=docker/dockerfile:1
# Supply a separately built, audited OSS-only amd64 image by digest. No default.
ARG OSS_BASE_IMAGE
FROM ${OSS_BASE_IMAGE}
USER root
COPY locks/conda-explicit.txt /tmp/build/conda-explicit.txt
COPY scripts/ /tmp/build/scripts/
# Inputs are supplied as a complete, independently reviewed offline bundle.
# The manifest is mandatory, and SHA256SUMS must list every artifact exactly once.
RUN --mount=type=bind,source=vendor,target=/tmp/build/vendor cd /tmp/build/vendor && /tmp/build/scripts/validate-inputs.sh && \
    install -m 755 micromamba /usr/local/bin/micromamba && \
    micromamba create -y -p /opt/omb-tools -f /tmp/build/conda-explicit.txt && \
    micromamba clean -a -y && \
    /opt/omb-tools/bin/python -m pip install --no-cache-dir --no-index --no-build-isolation --find-links=/tmp/build/vendor/wheels \
      --require-hashes --no-deps -r /tmp/build/vendor/requirements-hashed.txt && \
    /opt/omb-tools/bin/python -m pip check && \
    mkdir -p /opt/omb-node && cp package.json package-lock.json /opt/omb-node/ && \
    cd /opt/omb-node && npm ci --omit=dev --ignore-scripts --no-audit --no-fund && \
    npm rebuild sharp --offline && \
    cd /tmp/build/vendor && mkdir -p /opt/omb-libreoffice /tmp/lo && \
    tar -xzf libreoffice.tar.gz -C /tmp/lo && \
    find /tmp/lo -name '*.deb' -exec dpkg-deb -x '{}' /opt/omb-libreoffice \; && \
    /tmp/build/scripts/install-assets.sh && \
    micromamba clean -a -y && rm -rf /tmp/lo /tmp/build/scripts /tmp/build/conda-explicit.txt
ENV PATH="/opt/omb-bin:/opt/omb-tools/bin:/opt/omb-node/node_modules/.bin:${PATH}" \
    POLARS_FORCE_PKG="compat" \
    NODE_PATH="/opt/omb-node/node_modules" \
    MPLCONFIGDIR="/tmp/omb-matplotlib" \
    MATPLOTLIBRC="/opt/omb-matplotlib/matplotlibrc" \
    FONTCONFIG_FILE="/opt/omb-fontconfig/fonts.conf" \
    TESSDATA_PREFIX="/opt/omb-tools/share/tessdata"
# Preserve the upstream entrypoint, command, and runtime user.
USER 1001
