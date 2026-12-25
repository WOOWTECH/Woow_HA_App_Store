# Woow Odoo 18 — Home Assistant Add-on

Odoo 18 Community Edition + PostgreSQL 17, bundled as a single Home Assistant add-on
for SME deployment.

**Release candidate:** Cleanly stopped PostgreSQL 16 data now has a guarded
startup conversion using a separate working copy. The original cluster is
retained, and interrupted attempts require operator recovery. Before updating,
verify an independent backup and a restore rehearsal; this candidate still
requires complete image and actual-service acceptance. See
[PostgreSQL migration requirements](POSTGRES_MIGRATION.md).

## Features

- Odoo 18 Community Edition (nightly APT)
- PostgreSQL 17 (bundled, container-internal)
- CJK fonts + wkhtmltopdf for PDF report generation
- Opens on the login page: the first start creates the database as Odoo 18 itself starts, with the Woow PaaS defaults; the WoowTech modules wait in Apps
- Multi-arch: amd64 + aarch64 (Raspberry Pi 5)
- Traditional Chinese / English translations
- Cold backup with automatic exclusions
- Prebuilt images on GHCR for both architectures; updates are pulls, not rebuilds

## Quick Start

1. Set **Odoo Login Password** and **Database Password** in the add-on settings
2. (Optional) Set **Administrator login** to your email; it is `admin` otherwise
3. Click **Start**; the first start creates the database and takes a few minutes
4. Open the **Woow Odoo** sidebar panel (HA Ingress) and sign in with that login and the Odoo Login Password; the LAN origin on port 8069 is described in the Documentation tab
5. For public access, point Cloudflare Tunnel to the add-on internal origin `http://<repo-hash>-odoo18ce:8069`

## Ports

| Port | Description |
|------|-------------|
| 5691 | HA Ingress adapter (internal) |
| 8069 | Odoo web origin, published on the host by default: the trusted LAN (`lan_networks`) gets full access, the Cloudflare tunnel stays restricted |
| 8070 | Odoo localhost HTTP backend |
| 8072 | WebSocket origin, published on the host by default, behind the same LAN gate as 8069 (forwarded to the gevent worker on 8073 when `workers` > 0, otherwise to 8070) |

## Documentation

See the **Documentation** tab for detailed configuration reference and architecture.

## License

LGPL-3.0
