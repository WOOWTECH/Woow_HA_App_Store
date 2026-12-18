const INGRESS_PATH = /^\/api\/hassio_ingress\/[A-Za-z0-9_-]+(?=\/|$)/;
const LOCAL_ROOT = /^(?:\/api(?:\/|$)|\/vps-viewer(?:\/|$)|\/\.well-known\/openmausbot(?:\/|$)|\/assets(?:\/|$)|\/(?:app-icon\.svg|app-icon-(?:192|512)\.png|apple-touch-icon\.png|manifest\.webmanifest|novnc-NOTICE\.txt)(?=[?#]|$))/;

// The tests of the patched source import the modules that use this one without a page, or with a location stub that has no path.
export const ingressPrefix = (): string =>
  (typeof location !== "undefined" && typeof location.pathname === "string" ? location.pathname.match(INGRESS_PATH)?.[0] : undefined) ?? "";

export function appPath(path: string): string {
  const prefix = ingressPrefix();
  if (!prefix || !path.startsWith("/") || path.startsWith("//") || !LOCAL_ROOT.test(path)) return path;
  if (path === prefix || path.startsWith(`${prefix}/`)) return path;
  return `${prefix}${path}`;
}

export function appRoute(path: string): string {
  const prefix = ingressPrefix();
  if (!prefix || !path.startsWith("/") || path.startsWith("//")) return path;
  return `${prefix}${path}`;
}

export function routePath(pathname: string = location.pathname): string {
  const prefix = ingressPrefix();
  if (!prefix || !pathname.startsWith(prefix)) return pathname;
  const path = pathname.slice(prefix.length);
  return path.startsWith("/") ? path : `/${path}`;
}

export function appUrl(input: string | URL): string | URL {
  if (!ingressPrefix()) return input;
  if (typeof input === "string") {
    if (input.startsWith("/")) return appPath(input);
    try {
      const url = new URL(input);
      if (url.origin !== location.origin) return input;
      const original = `${url.pathname}${url.search}${url.hash}`;
      const rewritten = appPath(original);
      return rewritten === original ? input : `${url.origin}${rewritten}`;
    } catch {
      return input;
    }
  }
  if (input.origin !== location.origin) return input;
  const path = appPath(`${input.pathname}${input.search}${input.hash}`);
  return path === `${input.pathname}${input.search}${input.hash}` ? input : new URL(path, location.origin);
}

function installFetch(): void {
  const nativeFetch = globalThis.fetch.bind(globalThis);
  globalThis.fetch = ((input: RequestInfo | URL, init?: RequestInit) => {
    if (input instanceof Request) {
      const url = new URL(input.url);
      const rewritten = appUrl(url);
      return nativeFetch(rewritten === url ? input : new Request(rewritten, input), init);
    }
    return nativeFetch(appUrl(input), init);
  }) as typeof fetch;
}

function installEventSource(): void {
  if (!("EventSource" in globalThis)) return;
  const Native = globalThis.EventSource;
  globalThis.EventSource = class extends Native {
    constructor(url: string | URL, init?: EventSourceInit) { super(appUrl(url), init); }
  };
}

function installWebSocket(): void {
  if (!("WebSocket" in globalThis)) return;
  const Native = globalThis.WebSocket;
  globalThis.WebSocket = class extends Native {
    constructor(url: string | URL, protocols?: string | string[]) {
      let value: string | URL = url;
      try {
        const parsed = new URL(url);
        if ((parsed.protocol === "ws:" || parsed.protocol === "wss:") && parsed.host === location.host) {
          const path = appPath(`${parsed.pathname}${parsed.search}${parsed.hash}`);
          value = path === `${parsed.pathname}${parsed.search}${parsed.hash}` ? url : `${parsed.protocol}//${parsed.host}${path}`;
        }
      } catch {
        if (typeof url === "string" && url.startsWith("/")) value = appPath(url);
      }
      const absolute = typeof value === "string" && value.startsWith("/")
        ? `${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}${value}`
        : value;
      super(absolute, protocols);
    }
  };
}

export function ingressCss(css: string): string {
  if (!ingressPrefix()) return css;
  return css.replace(/url\(\s*(["']?)(\/[^)'"\s]+)\1\s*\)/gi, (whole, quote: string, path: string) => {
    const rewritten = appPath(path);
    return rewritten === path ? whole : `url(${quote}${rewritten}${quote})`;
  });
}

// Elements get their URLs through setAttribute (what React calls), through their properties and through Audio's argument:
// only the first is one function, so each of the others is wrapped where the page's own code reaches it.
const URL_PROPERTIES: ReadonlyArray<readonly [string, string]> = [
  ["HTMLAnchorElement", "href"], ["HTMLAreaElement", "href"], ["HTMLLinkElement", "href"],
  ["HTMLImageElement", "src"], ["HTMLMediaElement", "src"], ["HTMLSourceElement", "src"], ["HTMLTrackElement", "src"],
  ["HTMLIFrameElement", "src"], ["HTMLEmbedElement", "src"], ["HTMLScriptElement", "src"],
  ["HTMLVideoElement", "poster"], ["HTMLObjectElement", "data"],
];

function installLocalDomUrls(): void {
  const native = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name: string, value: string): void {
    const text = String(value);
    native.call(this, name, (name === "src" || name === "href" || name === "poster") ? String(appUrl(text)) : text);
  };
  for (const [owner, property] of URL_PROPERTIES) {
    const prototype = (globalThis as unknown as Record<string, { prototype?: object } | undefined>)[owner]?.prototype;
    const descriptor = prototype && Object.getOwnPropertyDescriptor(prototype, property);
    if (!prototype || !descriptor?.set || !descriptor.configurable) continue;
    const set = descriptor.set;
    Object.defineProperty(prototype, property, {
      ...descriptor,
      set(this: unknown, value: unknown) { set.call(this, typeof value === "string" || value instanceof URL ? appUrl(value) : value); },
    });
  }
}

function installAudio(): void {
  if (typeof globalThis.Audio !== "function") return;
  const patched: typeof Audio = new Proxy(globalThis.Audio, {
    construct: (target, args, newTarget) =>
      Reflect.construct(target, typeof args[0] === "string" ? [appUrl(args[0])] : args, newTarget === patched ? target : newTarget),
  });
  globalThis.Audio = patched;
}

function installOpen(): void {
  const native = globalThis.open;
  if (typeof native !== "function") return;
  globalThis.open = function (this: unknown, url?: string | URL, target?: string, features?: string) {
    return native.call(this, typeof url === "string" || url instanceof URL ? appUrl(url) : url, target, features);
  } as typeof globalThis.open;
}

export function installIngressRuntime(): void {
  if (!ingressPrefix()) return;
  installFetch();
  installEventSource();
  installWebSocket();
  installLocalDomUrls();
  installAudio();
  installOpen();
}

installIngressRuntime();
