// Finds the product name in readable text of the code that ships, and says for each hit what rules.mjs does with it.
// A hit in a comment or an identifier is not readable text and is left out (the scanner counts those separately).
import { readdirSync, readFileSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { join, relative } from "node:path";

import { CODE_TOKEN, DEV_ONLY, keepReason, NAME, NOT_SHIPPED, SHIPPED_DIRS, SHIPPED_FILES } from "./rules.mjs";

export function loadTypescript(root) {
  const require = createRequire(join(root, "package.json"));
  for (const name of ["@typescript/typescript6", "typescript"]) {
    try {
      const ts = require(name);
      if (typeof ts.createSourceFile === "function") return ts;
    } catch {}
  }
  throw new Error(`no TypeScript compiler API in ${root}/node_modules (@typescript/typescript6): run pnpm install first`);
}

export const isTestFile = (file) => /\.(?:test|spec)\.[mc]?[jt]sx?$|(?:^|\/)(?:testing|test)\//.test(file);
const CODE_FILE = /\.(?:[mc]?[jt]s|[jt]sx)$/;
const TEXT_FILE = /\.(?:md|json|html|txt|ya?ml|svg|webmanifest)$/;
const SKIP_DIRS = new Set(["node_modules", "dist", "dist-server", "locales", ".git", "vendor", "resources"]);

/** Shipped files under `root`, as relative paths. The catalogs (src/locales/*.json) are left out: rebrand.mjs reads those
 * key by key. The code and tests that sit beside them are shipped files like any other. */
export function* shippedFiles(root) {
  const walk = function* (dir) {
    for (const name of readdirSync(dir)) {
      if (SKIP_DIRS.has(name) && name !== "locales") continue;
      const path = join(dir, name);
      const info = statSync(path);
      if (info.isDirectory()) yield* walk(path);
      else {
        const file = relative(root, path).split("\\").join("/");
        if (/(^|\/)locales\//.test(file) && !CODE_FILE.test(name)) continue;
        if ((CODE_FILE.test(name) || TEXT_FILE.test(name)) && !DEV_ONLY.test(file)) yield file;
      }
    }
  };
  for (const dir of SHIPPED_DIRS) {
    try { yield* walk(join(root, dir)); } catch (error) { if (error.code !== "ENOENT") throw error; }
  }
  for (const file of SHIPPED_FILES) yield file;
}

const lineIndex = (text) => {
  const starts = [0];
  for (let i = 0; i < text.length; i++) if (text.charCodeAt(i) === 10) starts.push(i + 1);
  return starts;
};
const lineOf = (starts, pos) => {
  let low = 0, high = starts.length - 1;
  while (low < high) {
    const mid = (low + high + 1) >> 1;
    if (starts[mid] <= pos) low = mid; else high = mid - 1;
  }
  return low;
};

function readableNodes(ts, sf) {
  const found = [];
  const K = ts.SyntaxKind;
  const visit = (node) => {
    const parent = node.parent;
    const isText = node.kind === K.StringLiteral || node.kind === K.NoSubstitutionTemplateLiteral || node.kind === K.TemplateHead
      || node.kind === K.TemplateMiddle || node.kind === K.TemplateTail || node.kind === K.JsxText || node.kind === K.RegularExpressionLiteral;
    if (isText && parent) {
      const name = parent.name === node || parent.propertyName === node;
      const moduleRef = (ts.isImportDeclaration(parent) || ts.isExportDeclaration(parent)) && parent.moduleSpecifier === node
        || ts.isExternalModuleReference(parent) || ts.isLiteralTypeNode(parent) || ts.isImportTypeNode?.(parent) === true
        || ts.isCallExpression(parent) && (parent.expression.kind === K.ImportKeyword || ts.isIdentifier(parent.expression) && parent.expression.text === "require");
      const element = ts.isElementAccessExpression(parent) && parent.argumentExpression === node;
      if (!name && !moduleRef && !element) {
        const compared = ts.isBinaryExpression(parent) && [K.EqualsEqualsEqualsToken, K.ExclamationEqualsEqualsToken, K.EqualsEqualsToken, K.ExclamationEqualsToken].includes(parent.operatorToken.kind)
          || ts.isCaseClause(parent);
        found.push({ node, compared });
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

/** The longest catalog copy that has a name at offset `at` of `value`: { kept, length } or null. A short copy must be the
 * whole text. */
function copyAt(copies, value, at) {
  let best = null;
  for (const copy of copies) {
    if (copy.text.length < 12 ? value !== copy.text : !value.includes(copy.text)) continue;
    for (let from = value.indexOf(copy.text); from !== -1; from = value.indexOf(copy.text, from + 1)) {
      const name = copy.names.find((n) => from + n.start === at);
      if (name && (!best || copy.text.length > best.length)) best = { kept: name.kept, length: copy.text.length };
    }
  }
  return best;
}

/** Every name token in readable text of one file: { start, end, token, line, column, kind, keep }, keep null = rewrite.
 * `copies` (catalogCopies): a name inside a copy of an English catalog sentence follows the catalog: kept where the catalog
 * keeps it, rewritten where the catalog rewrites it, and the longest copy decides. */
export function findHits(ts, text, file, copies = []) {
  if (!CODE_TOKEN.test(text)) return { hits: [], total: 0 };
  CODE_TOKEN.lastIndex = 0;
  const starts = lineIndex(text);
  const lineText = (n) => text.slice(starts[n], (starts[n + 1] ?? text.length + 1) - 1);
  const total = [...text.matchAll(CODE_TOKEN)].length;
  const hits = [];
  const add = (start, token, kind, extra, regex = false) => {
    const n = lineOf(starts, start);
    const ctx = { file, line: lineText(n), column: start - starts[n], token, regex };
    const keep = extra && "keep" in extra ? extra.keep : keepReason(ctx);
    hits.push({ start, end: start + token.length, token, line: n + 1, column: ctx.column, kind, keep, lineText: ctx.line });
  };
  if (CODE_FILE.test(file)) {
    const kind = /\.tsx$/.test(file) ? ts.ScriptKind.TSX : /\.[cm]?js$/.test(file) ? ts.ScriptKind.JS : /\.jsx$/.test(file) ? ts.ScriptKind.JSX : ts.ScriptKind.TS;
    const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, kind);
    for (const { node, compared } of readableNodes(ts, sf)) {
      const from = node.getStart(sf), raw = text.slice(from, node.getEnd());
      const value = typeof node.text === "string" ? node.text : raw;
      const regex = node.kind === ts.SyntaxKind.RegularExpressionLiteral;
      const inRaw = [...raw.matchAll(CODE_TOKEN)];
      const inValue = value === raw ? inRaw : [...value.matchAll(CODE_TOKEN)];
      inRaw.forEach((match, i) => {
        const copy = inValue.length === inRaw.length ? copyAt(copies, value, inValue[i].index) : null;
        const extra = copy?.kept ? { keep: { cls: "catalog-kept-copy", why: "a copy of an English string the catalog keeps as upstream wrote it" } }
          : copy ? { keep: null }
          : compared && !isTestFile(file) ? { keep: { cls: "compared", why: "compared with data, not shown: left as it is (review)" } } : undefined;
        add(from + match.index, match[0], ts.SyntaxKind[node.kind], extra, regex);
      });
    }
  } else {
    for (const match of text.matchAll(CODE_TOKEN)) add(match.index, match[0], "text");
  }
  return { hits, total };
}

/** The text with every rewritable hit replaced (and "an" made "a" before it). */
export function rewrite(text, hits) {
  let out = text;
  for (const hit of [...hits].filter((h) => !h.keep).sort((a, b) => b.start - a.start)) {
    let from = hit.start;
    const before = out.slice(Math.max(0, from - 3), from);
    if (/(?:^|[^A-Za-z])[Aa]n $/.test(before)) { out = out.slice(0, from - 2) + out.slice(from - 1); from -= 1; }
    out = out.slice(0, from) + NAME + out.slice(from + hit.token.length);
  }
  return out;
}

/** Name tokens in the folders no image builds, counted per folder by lines (no parsing: nothing there is rewritten). */
export function* notShippedFiles(root) {
  for (const [dir] of NOT_SHIPPED) {
    const walk = function* (path) {
      let names;
      try { names = readdirSync(path); } catch { return; }
      for (const name of names) {
        if (SKIP_DIRS.has(name)) continue;
        const child = join(path, name);
        const info = statSync(child);
        if (info.isDirectory()) yield* walk(child);
        else if (CODE_FILE.test(name) || TEXT_FILE.test(name) || /\.(?:mdx|css|sh|ps1)$/.test(name)) yield relative(root, child).split("\\").join("/");
      }
    };
    yield* walk(join(root, dir));
  }
  // Dev-only gallery pages sit in shipped folders but are not built.
  for (const file of ["src", "."]) {
    let names;
    try { names = readdirSync(join(root, file)); } catch { continue; }
    for (const name of names) if (DEV_ONLY.test(file === "." ? name : `src/${name}`)) yield file === "." ? name : `src/${name}`;
  }
}

export const readText = (root, file) => readFileSync(join(root, file), "utf8");

/** True for a path under a folder or file the rewrite covers. */
export const isShipped = (file) => SHIPPED_FILES.includes(file) || SHIPPED_DIRS.some((dir) => file.startsWith(`${dir}/`));

/** Every shipped file with a name token in it: [{ file, text, hits, total }]. `total` counts tokens anywhere in the file. */
export function scanShipped(root, ts, copies = []) {
  const files = [];
  for (const file of shippedFiles(root)) {
    let text;
    try { text = readText(root, file); } catch (error) { if (error.code === "ENOENT") continue; throw error; }
    const { hits, total } = findHits(ts, text, file, copies);
    if (total) files.push({ file, text, hits, total });
  }
  return files;
}
