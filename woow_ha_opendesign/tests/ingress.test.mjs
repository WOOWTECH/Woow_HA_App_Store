import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';

const prefix = '/api/hassio_ingress/abcdefghijklmnop';
const nginx = await readFile(new URL('../rootfs/etc/nginx/nginx.conf', import.meta.url), 'utf8');
const shim = await readFile(new URL('../rootfs/opt/ha-opendesign/ha-ingress.js', import.meta.url), 'utf8');

function applyDocumentRewrites(html) {
  return html
    .replaceAll('href="/', `href="${prefix}/`)
    .replaceAll('src="/', `src="${prefix}/`)
    .replaceAll('action="/', `action="${prefix}/`)
    .replaceAll('\\"/_next/', `\\"${prefix}/_next/`)
    .replace('</head>', `<link rel="stylesheet" href="${prefix}/_woow/od-plugins.css"><script defer src="${prefix}/_woow/od-plugins.js"></script></head>`)
    .replace('<head>', `<head><script>window.__OD_INGRESS_PATH__="${prefix}";</script><script src="${prefix}/ha-ingress.js"></script><script src="${prefix}/ha-export-bridge.js"></script>`);
}

function runIngressShim(initialPath) {
  const location = {
    pathname: initialPath,
    search: '',
    hash: '',
    href: `http://localhost${initialPath}`,
    host: 'localhost',
    origin: 'http://localhost',
  };
  const replaceCalls = [];
  const historyCalls = [];
  const updateLocation = (url) => {
    if (typeof url !== 'string') return;
    const next = new URL(url, 'http://localhost');
    location.pathname = next.pathname;
    location.search = next.search;
    location.hash = next.hash;
    location.href = next.href;
  };
  const history = {
    state: null,
    pushState(state, _title, url) {
      historyCalls.push({ method: 'pushState', url });
      this.state = state;
      updateLocation(url);
    },
    replaceState(state, _title, url) {
      replaceCalls.push(url);
      historyCalls.push({ method: 'replaceState', url });
      this.state = state;
      updateLocation(url);
    },
  };
  const originalSetAttributeCalls = [];
  class Element {
    constructor() { this._attrs = new Map(); }
    setAttribute(name, value) {
      originalSetAttributeCalls.push({ target: this, name, value });
      this._attrs.set(String(name).toLowerCase(), String(value));
    }
    getAttribute(name) {
      const key = String(name).toLowerCase();
      return this._attrs.has(key) ? this._attrs.get(key) : null;
    }
    hasAttribute(name) { return this._attrs.has(String(name).toLowerCase()); }
  }
  class XMLHttpRequest { open() {} }
  class CSSStyleDeclaration { setProperty() {} }
  class CSSStyleSheet { insertRule() {} }
  const mutationObservers = [];
  class MutationObserver {
    constructor(callback) { this.callback = callback; mutationObservers.push(this); }
    observe(target, options) { this.options = options; }
  }
  const iframeSetterCalls = [];
  class HTMLIFrameElement extends Element {}
  Object.defineProperty(HTMLIFrameElement.prototype, 'src', {
    configurable: true,
    enumerable: true,
    get() {
      const raw = this._attrs.get('src');
      if (raw === undefined) return '';
      // Simulate browser canonical URL resolution against page location.
      try { return new URL(raw, location.href).href; } catch { return raw; }
    },
    set(value) {
      iframeSetterCalls.push(String(value));
      this._attrs.set('src', String(value));
    },
  });
  const openCalls = [];
  const window = {
    open: (...args) => { openCalls.push(args); return "opened"; },
    __OD_INGRESS_PATH__: prefix,
    location,
    fetch() {},
    addEventListener() {},
    HTMLIFrameElement,
  };
  vm.runInNewContext(shim, {
    window,
    location,
    history,
    XMLHttpRequest,
    Element,
    CSSStyleDeclaration,
    CSSStyleSheet,
    MutationObserver,
    document: { documentElement: {} },
    navigator: {},
    URL,
    Request,
  });
  return { window, openCalls, history, historyCalls, location, replaceCalls, Element, HTMLIFrameElement, originalSetAttributeCalls, iframeSetterCalls, mutationObservers };
}

test('representative initial HTML rewrite matches the fixture', async () => {
  const upstream = await readFile(new URL('./fixtures/upstream-response.html', import.meta.url), 'utf8');
  const expected = await readFile(new URL('./fixtures/ingress-response.html', import.meta.url), 'utf8');
  assert.equal(applyDocumentRewrites(upstream), expected);
});

test('initial project raw and scoped preview iframe paths retain ingress transport prefix', () => {
  for (const initialPath of [
    `${prefix}/api/projects/project-123/raw/index.html`,
    `${prefix}/api/projects/project-123/preview/scope-456/index.html`,
  ]) {
    const result = runIngressShim(initialPath);
    assert.deepEqual(result.replaceCalls, [], `iframe must not transport-swap ${initialPath}`);
    assert.equal(result.location.pathname, initialPath);
  }

  const spaRoute = runIngressShim(`${prefix}/settings`);
  assert.deepEqual(spaRoute.replaceCalls, []);
  assert.equal(spaRoute.location.pathname, `${prefix}/settings`);
});

test('project preview iframe history retains ingress transport prefix', () => {
  const previewPath = '/api/projects/project-123/preview/scope-456/index.html';
  const result = runIngressShim(`${prefix}${previewPath}`);

  result.history.replaceState({ page: 'editor' }, '', `${previewPath}?mode=edit`);
  assert.deepEqual(result.historyCalls.at(-1), {
    method: 'replaceState',
    url: `${prefix}${previewPath}?mode=edit`,
  });
  assert.equal(result.location.pathname, `${prefix}${previewPath}`);
  assert.equal(result.location.search, '?mode=edit');

  result.history.pushState({ panel: 'assets' }, '', '#/assets');
  assert.deepEqual(result.historyCalls.at(-1), {
    method: 'pushState',
    url: `${prefix}${previewPath}?mode=edit#/assets`,
  });
  assert.equal(result.location.pathname, `${prefix}${previewPath}`);
  assert.equal(result.location.hash, '#/assets');

  const spaRoute = runIngressShim(`${prefix}/settings`);
  spaRoute.history.pushState({}, '', '/settings/profile');
  assert.deepEqual(spaRoute.historyCalls.at(-1), {
    method: 'pushState',
    url: `${prefix}/settings/profile`,
  });
  assert.equal(spaRoute.location.pathname, `${prefix}/settings/profile`);
});

test('nginx validates the ingress prefix and preserves streaming upgrades', () => {
  assert.match(nginx, /map \$http_x_ingress_path \$safe_ingress_path/);
  assert.match(nginx, /\^\/api\/hassio_ingress\/\[A-Za-z0-9_-\]\{16,128\}\$/);
  assert.match(nginx, /proxy_pass http:\/\/127\.0\.0\.1:7456/);
  assert.match(nginx, /proxy_buffering off/);
  assert.match(nginx, /proxy_request_buffering off/);
  assert.match(nginx, /proxy_set_header Upgrade \$http_upgrade/);
  assert.match(nginx, /proxy_set_header Connection \$connection_upgrade/);
  assert.match(nginx, /proxy_set_header Accept-Encoding ""/);
  assert.match(nginx, /client_max_body_size 256M/);
  assert.match(nginx, /sub_filter_types[^;]*text\/javascript/, 'Turbopack chunks are served as text/javascript and must be rewritten');
  assert.ok(nginx.includes("sub_filter '\\\"/_next/' '\\\"$safe_ingress_path/_next/'"), 'RSC chunk references must use the ingress prefix');
  assert.ok(nginx.includes("sub_filter '\"/_next/' '\"$safe_ingress_path/_next/'"), 'Turbopack runtime asset base must use the ingress prefix');
  assert.match(nginx, /location ~ \^\/api\/projects\/\[\^\/\]\+\/export/);
  assert.match(nginx, /location = \/ha-export-bridge\.js/);
  assert.doesNotMatch(nginx, /ha-byok|byok\/profiles|127\.0\.0\.1:7457/);
  assert.match(nginx, /ha-ingress\.js.*ha-export-bridge\.js/);
  assert.ok(nginx.indexOf('sub_filter $od_head_start') > nginx.indexOf('location / {'));
  assert.ok(nginx.indexOf('location ~ ^/api/projects/') < nginx.indexOf('location / {'), 'download bypass must precede the filtered shell location');
});

test('nginx keeps OpenDesign 0.24.1 template-literal icon URLs and redirects on the ingress prefix', () => {
  assert.ok(nginx.includes("sub_filter '`/agent-icons/' '`$safe_ingress_path/agent-icons/';"));
  assert.ok(nginx.includes("sub_filter '`/model-icons/' '`$safe_ingress_path/model-icons/';"));
  assert.match(nginx, /^\s*absolute_redirect off;$/m, 'redirect Locations must stay relative to the HA origin');
  assert.match(nginx, /location = \/_woow\/support \{\s*return 302 https:\/\/aiot\.woowtech\.io\/woow;/);
});

test('nginx exposes ttyd only through the ingress-prefixed /console/ proxy, the PaaS path', () => {
  assert.match(nginx, /location \^~ \/console\/ \{\s*proxy_pass http:\/\/127\.0\.0\.1:7681;/);
  assert.match(nginx, /sub_filter '\"\/console\/' '\"\$safe_ingress_path\/console\/'/);
  assert.match(nginx, /location = \/console \{\s*return 302 \$safe_ingress_path\/console\/;/);
  assert.doesNotMatch(nginx, /sub_filter '\"\/terminal\//, 'ttyd assets are no longer served under /terminal/');
});

test('pre-0.2.5 /terminal links redirect to /console/', () => {
  assert.match(nginx, /location = \/terminal \{\s*return 302 \$safe_ingress_path\/console\/;/);
  assert.match(nginx, /location \^~ \/terminal\/ \{\s*return 302 \$safe_ingress_path\/console\/;/);
});

function mountLinks(initialPath) {
  const appended = [];
  class Node {
    constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.attributes = {}; this.style = {}; }
    append(child) { this.children.push(child); }
    setAttribute(name, value) { this.attributes[name] = String(value); }
  }
  const body = { append(node) { appended.push(node); } };
  const document = {
    body,
    readyState: 'complete',
    documentElement: {},
    createElement: (tag) => new Node(tag),
    getElementById: (id) => (appended.some((node) => node.id === id) ? appended[0] : null),
  };
  const location = { pathname: initialPath, search: '', hash: '', href: `http://localhost${initialPath}`, host: 'localhost', origin: 'http://localhost' };
  vm.runInNewContext(shim, {
    window: { __OD_INGRESS_PATH__: prefix, location, fetch() {}, addEventListener() {} },
    location,
    history: { state: null, pushState() {}, replaceState() {} },
    XMLHttpRequest: class { open() {} },
    Element: class { setAttribute() {} },
    CSSStyleDeclaration: class { setProperty() {} },
    CSSStyleSheet: class { insertRule() {} },
    MutationObserver: class { observe() {} },
    document,
    navigator: {},
    URL,
    Request,
  });
  return appended;
}

test('shim adds no floating entry points; the core Plugins page provides MCP Server and CLI Terminal', () => {
  assert.deepEqual(mountLinks(`${prefix}/`), []);
  assert.doesNotMatch(shim, /od-ha-shell-links|od-agent-terminal-link|od-mcp-admin-link/);
});

test('plugin launcher anchors keep the ingress prefix so they open through Ingress', () => {
  const { Element } = runIngressShim(`${prefix}/plugins`);
  for (const path of ['/console/', '/mcp-admin/']) {
    const anchor = new Element();
    anchor.setAttribute('href', path);
    assert.equal(anchor.getAttribute('href'), `${prefix}${path}`);
  }
});

test('repeated iframe src setAttribute with the same logical URL commits once', () => {
  // React reconciliation writes an unprefixed URL every render; the shim
  // scopes it to the ingress prefix once, then subsequent identical writes
  // must be no-ops so the preview iframe does not reload in a loop.
  const previewPath = '/api/projects/project-123/raw/index.html?v=1';
  const { Element, originalSetAttributeCalls } = runIngressShim(`${prefix}/api/projects/project-123/raw/index.html`);
  const el = new Element();
  originalSetAttributeCalls.length = 0;
  el.setAttribute('src', previewPath);
  el.setAttribute('src', previewPath);
  el.setAttribute('src', previewPath);
  assert.equal(originalSetAttributeCalls.length, 1, 'shim must skip repeated identical URL writes');
  assert.equal(el.getAttribute('src'), `${prefix}${previewPath}`);

  // Changing the URL must still commit.
  el.setAttribute('src', '/api/projects/project-123/raw/other.html');
  assert.equal(originalSetAttributeCalls.length, 2);
  // Reverting to a previously written URL must also commit (attribute differs).
  el.setAttribute('src', previewPath);
  assert.equal(originalSetAttributeCalls.length, 3);
});

test('repeated iframe.src property assignment with the same logical URL commits once', () => {
  const previewPath = '/api/projects/project-123/raw/index.html?v=2';
  const { HTMLIFrameElement, iframeSetterCalls } = runIngressShim(`${prefix}/api/projects/project-123/raw/index.html`);
  const iframe = new HTMLIFrameElement();
  iframeSetterCalls.length = 0;
  iframe.src = previewPath;
  iframe.src = previewPath;
  iframe.src = previewPath;
  assert.equal(iframeSetterCalls.length, 1, 'shim must not re-commit iframe.src for the same canonical URL');

  iframe.src = '/api/projects/project-123/raw/other.html';
  assert.equal(iframeSetterCalls.length, 2);
});

test('inline style URL updates on existing elements keep the ingress prefix', () => {
  // OpenDesign 0.24.1 renders agent icons as React inline styles
  // (style.maskImage = 'url("/agent-icons/x.svg")'); updates reach the DOM as
  // style attribute mutations, not through setAttribute or setProperty.
  const { Element, originalSetAttributeCalls, mutationObservers } = runIngressShim(`${prefix}/`);
  assert.equal(mutationObservers.length, 1);
  const [observer] = mutationObservers;
  assert.equal(observer.options.attributes, true);
  assert.deepEqual([...observer.options.attributeFilter], ['style']);
  const icon = new Element();
  icon._attrs.set('style', 'mask-image: url("/agent-icons/opencode.svg"); width: 36px');
  originalSetAttributeCalls.length = 0;
  observer.callback([{ type: 'attributes', target: icon, addedNodes: [] }]);
  assert.equal(icon.getAttribute('style'), `mask-image: url("${prefix}/agent-icons/opencode.svg"); width: 36px`);
  assert.equal(originalSetAttributeCalls.length, 1);
  // The observer sees its own write; an already-scoped value must not loop.
  observer.callback([{ type: 'attributes', target: icon, addedNodes: [] }]);
  assert.equal(originalSetAttributeCalls.length, 1);
});

test('early shim covers root-relative streaming, navigation, and dynamic URLs', () => {
  for (const token of [
    'window.fetch',
    'XMLHttpRequest.prototype.open',
    'window.EventSource',
    'window.WebSocket',
    "wrapHistory('pushState', nativeHistoryPushState)",
    "wrapHistory('replaceState', nativeHistoryReplaceState)",
    'logicalHistoryUrl',
    'alreadyScoped(pathname) ? pathname : `${prefix}${pathname}`',
    'Element.prototype.setAttribute',
    'HTMLIFrameElement',
    'MutationObserver',
    "wrapWorker('Worker')",
  ]) assert.ok(shim.includes(token), `missing shim behavior: ${token}`);
  assert.ok(shim.includes("startsWith('/api/hassio_ingress/')"), 'must prevent ingress double-prefixing');
  assert.ok(shim.includes('new Request(new URL(next, input.url).href, input)'), 'Request rewriting must use an absolute replacement URL');
  assert.match(shim, /url\.protocol !== 'http:' && url\.protocol !== 'https:'/,
    'blob/data/about URLs used by browser downloads must not be ingress-rewritten');
  assert.ok(shim.includes('Service workers are disabled'), 'must not register a root-scoped service worker on HA');
});


test('native launcher new tabs retain ingress scope and external auth links stay external', () => {
  const f = runIngressShim(`${prefix}/plugins`);
  assert.equal(f.window.open('/paseo/setup/', '_blank', 'noopener,noreferrer'), 'opened');
  f.window.open('http://localhost/paseo/setup/', '_blank');
  f.window.open(`${prefix}/console/`, '_blank');
  f.window.open('https://app.paseo.sh/', '_blank');
  assert.deepEqual(f.openCalls.map(call => call[0]), [
    `${prefix}/paseo/setup/`, `${prefix}/paseo/setup/`, `${prefix}/console/`, 'https://app.paseo.sh/',
  ]);
  assert.deepEqual(f.openCalls[0].slice(1), ['_blank', 'noopener,noreferrer']);
});
