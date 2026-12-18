#!/bin/sh
# The add-on's store icons from the PaaS app icon, rendered the same way as assets/src/render-icons.sh renders the web
# icons. Run from the repository root: sh branding/render-store-icons.sh [path-to-chrome]
#   icon.png (128)  the app store and the apps list        logo.png (256)  the add-on's own page
set -eu
CHROME="${1:-$HOME/.cache/ms-playwright/chromium_headless_shell-1228/chrome-headless-shell-linux64/chrome-headless-shell}"
here=$(pwd)
tmp=$(mktemp -d)
render() {
  printf '<!doctype html><html><head><style>html,body{margin:0;padding:0;background:transparent}img{display:block}</style></head><body><img src="file://%s" width="%s" height="%s"></body></html>' "$here/branding/assets/woowtechbot-icon.svg" "$1" "$1" > "$tmp/wrap.html"
  "$CHROME" --headless --no-sandbox --disable-gpu --disable-dev-shm-usage --hide-scrollbars --force-device-scale-factor=1 \
    --default-background-color=00000000 --window-size="$1,$1" --screenshot="$here/$2" "file://$tmp/wrap.html" >/dev/null 2>&1
}
render 128 icon.png
render 256 logo.png
rm -rf "$tmp"
