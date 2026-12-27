#!/bin/sh
# pi-web for the Woow containers (PaaS k3s, HA add-on, Podman). Installed in
# place of upstream's bin symlink: <prefix>/bin/pi-web next to
# <prefix>/lib/node_modules/@agegr/pi-web (build stage /opt/piweb, image
# /usr/local).
#
# Pi Web 0.25.0 added `pi-web update`, which installs the newest @agegr/pi-web
# from npm. This tree is not that package: it is built from a pinned commit
# with the container patches and ships inside the image. Upstream's update
# refuses a tree that is not a global npm install, but then suggests
# `npm install -g @agegr/pi-web@latest`, which would put an unpatched Pi Web
# next to this one. Refuse `update` here (upstream matches commands only as the
# first argument) and send every other command and a bare start to Pi Web
# unchanged. The "newer version available" notice is off too, unless the
# environment already says otherwise: the image, not npm, decides the version.
if [ "${1:-}" = update ]; then
  echo "pi-web update is turned off in this container: Pi Web is built and pinned into the image (with the Omnigent, Agent Connect and AI 帳號 settings). Update the add-on, image or service to get a newer Pi Web." >&2
  exit 1
fi
export PI_WEB_SKIP_VERSION_CHECK="${PI_WEB_SKIP_VERSION_CHECK:-1}"
SELF=$(readlink -f "$0") || exit 1
exec node "$(dirname "$SELF")/../lib/node_modules/@agegr/pi-web/bin/pi-web.js" "$@"
