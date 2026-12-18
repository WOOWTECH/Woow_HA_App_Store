# Frontend ingress transformation

Home Assistant shows the add-on at `/api/hassio_ingress/<token>/`, so every address the page uses must stay below that path. The page is built from upstream's source with a build-time transformation, `frontend/transform.mjs`, and a small runtime adapter, `frontend/runtime/ingress-runtime.ts`. Both are separate from the edge (`addon/ingress-path.cjs`, `addon/launcher.cjs`) and do not modify the sibling source tree.

Apply it to a clean checkout of the upstream version named in `source.lock.json` before building:

```sh
node frontend/transform.mjs /path/to/clean/OpenMausBot
node frontend/version-brand-assets.mjs /path/to/clean/OpenMausBot
cd /path/to/clean/OpenMausBot
pnpm build
```

`scripts/prepare-source.py` does this for the pinned source (after the patches) and then hands the tree to the upstream builder stage in `scripts/build.sh`. The transformation pins the package name and the version in `SOURCE_VERSION` (a test compares it with `source.lock.json`), and fails unless every expected source fragment occurs exactly once. Run it once per tree.

## What the page does

- The Vite build uses relative entry and chunk URLs (`base: "./"`) and the manifest's URLs are relative. An early inline script sets `<base>` from the document path, which is what lets relative URLs resolve from nested documents such as `/pair/continue`; a plain `./` base is not enough there. Upstream's CSP has no `script-src`; an integrator that adds one must nonce or hash this script.
- The prefix is derived only from a document path that matches `/api/hassio_ingress/<token>`. Direct, Electron and preview pages have no such prefix, install no adapter and keep their `/` behaviour. Without a page at all, or with a location that has no path (upstream's tests import the modules that use the helpers in Node, or stub the location), the helpers return what they are given.
- The runtime adapter scopes same-origin root paths under `/api`, `/vps-viewer`, `/.well-known/openmausbot`, `/assets` and the packaged metadata files (icons, manifest, `novnc-NOTICE.txt`) for: `fetch` (strings, `URL` and `Request`), `EventSource`, `WebSocket`, `setAttribute` of `src`, `href` and `poster`, the same properties assigned directly (`img.src`, `a.href`, `video.poster`, `iframe.src`, `script.src`, `link.href`, `object.data` and the media elements), `new Audio(url)` and `window.open`. External absolute URLs, protocol-relative URLs, `data:` and `blob:` are left alone.
- The transformation edits only what the adapter cannot reach: the page's route (`routePath()` instead of `location.pathname`), navigation to a route (`appRoute`: the rail and point pages' redirect, the pairing page's next destination and its link), the Workspace backup download link, the settings and about icons and the touch icon (`appPath`), and the server-supplied `/vps-viewer/...` links and custom-theme `url(/api/...)` tokens.
- Navigations that leave the app on purpose stay as they are, and `frontend/test-transform.mjs` lists them (a Cloud computer's address, a connector's sign-in page). The same test is a tripwire: it fails when the transformed source gains another way out of the prefix (a `location.replace` or assignment, `history.pushState` to a root path, `sendBeacon`, `XMLHttpRequest`, a service worker, `importScripts`, a `new Worker` with a string path, WebAssembly streaming, a `.wasm` file, a form `action` assignment, `import("/...")`). Review that list for every upstream version.
- Workers are `new Worker(new URL("...", import.meta.url))` and the PDF assets come from `import.meta.glob(...?url)`; Vite emits both relative to the chunk. Vite's dynamic imports are covered by `base: "./"` and the document base. The result still has to be looked at in a browser after each upstream version.

## What the edge does

The edge owns what the page cannot: framing headers, cookie paths, redirects and Supervisor trust. `addon/ingress-path.cjs` rewrites a redirect `Location` and cookie `Path` into the prefix, and replaces the page's `frame-ancestors 'none'` and `X-Frame-Options: DENY` with the configured Home Assistant origin for `/`, `/index.html`, `/pair` and `/desktop-viewer`. That holds for a `304 Not Modified` too: upstream answers a revalidation with the page's headers and no body, and a browser keeps those headers for the page it holds, so the answer must carry the same framing policy as the page. Without that, a page that was loaded once could not be shown in Home Assistant's frame again.

## Tests

```sh
OMB_TEST_SOURCE=/path/to/clean/OpenMausBot node --test frontend/test-transform.mjs
node --experimental-strip-types --test frontend/test-runtime.mjs
node --test addon/test-ingress-path.cjs
node addon/test-proxy.cjs
```

`scripts/test-candidate-browser.sh` runs the whole image in a real browser behind a simulated Supervisor and fails on any response outside the prefix. No claim of Home Assistant compatibility should be made for a new upstream version until that test, and a real Supervisor and browser test of pair/revoke, nested-path refresh, lazy assets, uploads and downloads, the event stream, both WebSocket stream families, `/vps-viewer` and hostile origins, have passed. See `acceptance.md` for earlier browser checks and the remaining hardware requirements.
