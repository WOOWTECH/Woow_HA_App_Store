#!/usr/bin/env node
/**
 * The CJK path fix on the Pi SDK that a Pi Web tree really carries (docs/OPERATIONS-GOTCHAS.md, rootfs/bin/
 * fix-unicode-space-paths.mjs).
 *
 * Woow containers: copied from native v0.2.25 tests/pi-sdk-cjk-paths.mjs; the only change is PATCHER, which
 * here sits one level up (patches/fix-unicode-space-paths.mjs next to patches/tests/).
 *
 *   node tests/pi-sdk-cjk-paths.mjs <Pi Web package dir, or a dir that holds lib/node_modules/@agegr/pi-web>
 *
 * Why this exists. Up to Pi SDK 1.4 (Pi Web 0.10.0 with the combined adapter) the SDK's tools folded U+3000 and
 * the other Unicode spaces to an ASCII space on every read, write and edit; the kit patched the compiled
 * path-utils.js at install time. Pi SDK 1.11.0 (Pi Web 0.25.0, native 0.2.25) fixed it upstream: writes resolve
 * the path as written and reads try the written path before the folded one. The patcher now recognises that
 * file and leaves it alone. This checks, with the SDK's own write, read and edit tools in a temp directory, that
 * the behaviour the patch existed for is really there, and that the patcher says "upstream already fixed" for
 * that file, changes nothing in it, and still stops on a file it does not know:
 *
 *   1  a write to `新建<U+3000>檔案.txt` creates exactly that name (no ASCII-space twin)
 *   2  `Q1<U+3000>報告.txt` and `Q1<U+0020>報告.txt` side by side: each read returns its own file
 *   3  an edit of the U+3000 one changes that file and not its ASCII twin
 *   4  the folded spelling is still a READ fallback: a U+3000 path with only the ASCII file present reads it
 *   5  the patcher on a copy of the SDK's dist/core/tools/path-utils.js: exit 0, "upstream already fixed", the copy
 *      byte for byte unchanged; on a file of neither known shape: exit 1
 *
 * Exit 0: all passed; 1: a check failed; 2: could not run (no SDK found). Prints names and booleans only.
 */
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PATCHER = path.join(HERE, '..', 'fix-unicode-space-paths.mjs');
const IDEOGRAPHIC = '\u3000';

let passed = 0;
let failed = 0;
const check = (name, value, detail) => {
  if (value === true) { console.log(`  PASS  ${name}`); passed += 1; } else { console.log(`  FAIL  ${name}${detail ? `  (${detail})` : ''}`); failed += 1; }
};

function packageDir(arg) {
  for (const dir of [path.join(arg, 'lib', 'node_modules', '@agegr', 'pi-web'), arg]) {
    if (fs.existsSync(path.join(dir, 'package.json')) && fs.existsSync(path.join(dir, 'node_modules', '@earendil-works', 'pi-coding-agent'))) return dir;
  }
  return null;
}

const textOf = (result) => (result && Array.isArray(result.content) ? result.content.filter((c) => c.type === 'text').map((c) => c.text).join('\n') : '');

async function main() {
  const arg = process.argv[2];
  const pkg = arg ? packageDir(path.resolve(arg)) : null;
  if (!pkg) {
    console.error('usage: node tests/pi-sdk-cjk-paths.mjs <Pi Web package dir with node_modules/@earendil-works/pi-coding-agent>');
    return 2;
  }
  // The SDK Pi Web itself loads: the top-level copy in its node_modules (the package exports only an ESM entry, so
  // require.resolve cannot name it; the shared runtime links this same directory).
  const sdkDir = fs.realpathSync(path.join(pkg, 'node_modules', '@earendil-works', 'pi-coding-agent'));
  const sdkJson = path.join(sdkDir, 'package.json');
  const sdkVersion = JSON.parse(fs.readFileSync(sdkJson, 'utf8')).version;
  console.log(`Pi SDK @earendil-works/pi-coding-agent ${sdkVersion}`);
  const sdk = await import(pathToFileURL(path.join(sdkDir, 'dist', 'index.js')).href);

  const work = fs.mkdtempSync(path.join(process.env.TMPDIR || os.tmpdir(), 'pi-sdk-cjk-'));
  try {
    const write = sdk.createWriteTool(work);
    const read = sdk.createReadTool(work);
    const edit = sdk.createEditTool(work);

    // 1. write lands at the path as written
    const wanted = `新建${IDEOGRAPHIC}檔案.txt`;
    await write.execute('w1', { path: wanted, content: 'ideographic' });
    const names = fs.readdirSync(work);
    check('1 a write to a U+3000 name creates exactly that name', names.includes(wanted) && fs.readFileSync(path.join(work, wanted), 'utf8') === 'ideographic');
    check('1 and no ASCII-space twin', !names.includes('新建 檔案.txt'));

    // 2. two names that differ only in the kind of space do not cross-read
    const wide = `Q1${IDEOGRAPHIC}報告.txt`;
    const narrow = 'Q1 報告.txt';
    fs.writeFileSync(path.join(work, wide), 'CONFIDENTIAL-WIDE\n');
    fs.writeFileSync(path.join(work, narrow), 'PUBLIC-NARROW\n');
    const readWide = textOf(await read.execute('r1', { path: wide }));
    const readNarrow = textOf(await read.execute('r2', { path: narrow }));
    check('2 reading the U+3000 name returns its own file', readWide.includes('CONFIDENTIAL-WIDE') && !readWide.includes('PUBLIC-NARROW'));
    check('2 reading the ASCII-space name returns its own file', readNarrow.includes('PUBLIC-NARROW') && !readNarrow.includes('CONFIDENTIAL-WIDE'));

    // 3. edit changes the file named, not its twin
    await edit.execute('e1', { path: wide, edits: [{ oldText: 'CONFIDENTIAL-WIDE', newText: 'EDITED-WIDE' }] });
    check('3 an edit of the U+3000 name changes that file', fs.readFileSync(path.join(work, wide), 'utf8') === 'EDITED-WIDE\n');
    check('3 and leaves the ASCII-space twin as it was', fs.readFileSync(path.join(work, narrow), 'utf8') === 'PUBLIC-NARROW\n');

    // 4. folding is a read-only fallback
    fs.writeFileSync(path.join(work, 'only ascii.txt'), 'ASCII-ONLY\n');
    const fallback = textOf(await read.execute('r3', { path: `only${IDEOGRAPHIC}ascii.txt` }));
    check('4 a U+3000 path with only the ASCII file present still reads it (fallback)', fallback.includes('ASCII-ONLY'));

    // 5. the patcher
    const sdkPathUtils = path.join(sdkDir, 'dist', 'core', 'tools', 'path-utils.js');
    const copy = path.join(work, 'path-utils.js');
    fs.copyFileSync(sdkPathUtils, copy);
    const before = fs.readFileSync(copy);
    const run = spawnSync(process.execPath, [PATCHER, copy], { encoding: 'utf8' });
    check('5 the patcher accepts the SDK\'s path-utils.js (exit 0)', run.status === 0, `exit ${run.status}`);
    check('5 it says "upstream already fixed"', /upstream already fixed/.test(run.stdout));
    check('5 and leaves the file byte for byte as it was', Buffer.compare(before, fs.readFileSync(copy)) === 0);
    const unknown = path.join(work, 'unknown-path-utils.js');
    fs.writeFileSync(unknown, 'export function somethingElse() {}\n');
    const refused = spawnSync(process.execPath, [PATCHER, unknown], { encoding: 'utf8' });
    check('5 a path-utils.js of no known shape stops the patcher (exit 1)', refused.status === 1, `exit ${refused.status}`);
  } finally {
    fs.rmSync(work, { recursive: true, force: true });
  }
  console.log(`${passed} passed, ${failed} failed`);
  return failed === 0 ? 0 : 1;
}

try {
  process.exitCode = await main();
} catch (error) {
  console.error(`pi-sdk-cjk-paths: could not run (${error && error.code ? error.code : 'error'})`);
  console.log(`${passed} passed, ${failed} failed`);
  process.exitCode = 2;
}
