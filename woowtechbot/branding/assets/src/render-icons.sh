#!/bin/sh
# Re-renders the PNG icons from the SVG sources with headless Chrome (any Chromium works; pi1 has Playwright's
# chrome-headless-shell 1234). Run from omb-patches/assets: sh src/render-icons.sh [path-to-chrome]
#   app-icon-192.png, app-icon-512.png  rounded tile, transparent corners (web app manifest)
#   apple-touch-icon.png (180)          full-bleed square: iOS rounds the corners itself
set -eu
CHROME="${1:-$HOME/.cache/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-linux64/chrome-headless-shell}"
here=$(pwd)
tmp=$(mktemp -d)
render() {
  printf '<!doctype html><html><head><style>html,body{margin:0;padding:0;background:transparent}img{display:block}</style></head><body><img src="file://%s" width="%s" height="%s"></body></html>' "$here/$1" "$2" "$2" > "$tmp/wrap.html"
  "$CHROME" --headless --no-sandbox --disable-gpu --disable-dev-shm-usage --hide-scrollbars --force-device-scale-factor=1 \
    --default-background-color=00000000 --window-size="$2,$2" --screenshot="$here/$3" "file://$tmp/wrap.html" >/dev/null 2>&1
}
render woowtechbot-icon.svg 192 app-icon-192.png
render woowtechbot-icon.svg 512 app-icon-512.png
render src/tile-square.svg 180 apple-touch-icon.png
rm -rf "$tmp"
