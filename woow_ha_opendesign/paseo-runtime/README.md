# Shared Paseo runtime input

`package.tgz` is npm pack output from the reviewed source commit recorded in
VENDOR.json. npm excludes package-lock.json from packs, so the source lock is
retained separately and independently hashed. `install.sh` verifies both before
extracting/installing; tests verify metadata, lock dependencies and required
runtime files. Package licences are included in the archive.

This directory owns no OpenDesign source patch. Native launcher and MCP CAS
come from the shared core. Follow the [0.3.2 release and upgrade checks](../docs/paseo-runtime-0.3.2.md)
for HA 0.2.23. The [previous release gate](../docs/paseo-runtime-0.3.1.md)
links to earlier versions.
