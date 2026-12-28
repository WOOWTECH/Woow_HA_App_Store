# Shared application source

The candidate uses OpenMausBot 0.1.219. The add-on version is independent.
The shared lock covers the upstream revision, ordered patches including the workspace export fix, engine versions, branding and the Git listing before the Ingress transformation.
The native Linux amd64 archive applies to editions that preinstall the native CLI.

Regenerate the shared inputs together with the other editions. Run
`python3 -B scripts/check-core.py ha --labels` and prepare from the pinned Git object.
Build and inspect both full architectures. Each must carry the same three
`io.woowtech.core.*` labels. The OCI revision on the published package identifies
the add-on checkout. Only a released amd64 manifest and configuration with a matching
core may become the Podman base.

Never point a 0.1.169 process at a workspace opened by 0.1.207 or later. Restore the verified
pre-upgrade backup before returning to the old version. Upstream 0.1.219 keeps the data
format of 0.1.207 (`server/data-format.ts`: writes 2, reads 3), so 0.1.8 does not convert
the data folder again; a pre-upgrade backup is still the supported way back.
