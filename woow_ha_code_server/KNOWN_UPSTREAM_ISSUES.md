# Known upstream issues (pi 0.83.0; carried forward to 1.7.0)

Bugs that live in pi itself, not in our packaging. Recorded here so nobody
re-investigates them from scratch, and so a pi version bump has a checklist.

F1 is the one we *did* patch out of the shipped image
(`patches/fix-unicode-space-paths.mjs`), because the fix is a local rewrite with
no contract change. F4 was fixed upstream and is kept here as history.

---

## F1 — Unicode spaces in tool paths are silently folded to ASCII spaces

**Status: present upstream in 0.83.0 through 1.7.0. Patched in our images by
`patches/fix-unicode-space-paths.mjs`; the bundle half of that patch only since
pipeline #222. Images shipped with pi 0.84.3 – 0.99.1 before #222 did NOT
have the fix in the code the `pi` command runs** (see "Scope" below).
Re-checked on 1.7.0 for PARITY_CONTRACT 1.4: both hunks still match exactly
once and `f1-verify.mjs` passes all 11 checks.

### Symptom

pi rewrites U+00A0, U+2000–U+200A, U+202F, U+205F and U+3000 to an ASCII space
in every path a read, write or edit tool is given, and builds the read fallback
chain from the already-folded path, so the exact path is never tried:

- reading `Q1<U+3000>報告.txt` next to `Q1<SPACE>報告.txt` returns the second
  file's contents with `isError:false` (a confidential/public pair cross-reads);
- writing `新建<U+3000>檔案.txt` reports success and creates
  `新建<SPACE>檔案.txt`, or overwrites it if it exists;
- an existing file whose name contains U+3000 cannot be read at all.

U+3000 is an ordinary character in Traditional Chinese and Japanese filenames.

### Root cause

`resolveToCwd` passes `normalizeUnicodeSpaces: true` to the generic
`resolvePath`, and the pi-agent-core harness `normalizeToolPath` folds
unconditionally. There are two copies of that code in the package:

1. the module files, `dist/core/tools/path-utils.js` (pi-coding-agent) and
   `dist/harness/tools/path-utils.js` (pi-agent-core). Only library users
   that import `@earendil-works/pi-coding-agent` load these;
2. since **0.84.3**, the bundle. `package.json` `bin.pi` is
   `dist/bundle/cli.js`, which loads `dist/bundle/cli-runtime.js` for every
   mode, `--mode rpc` included. It imports one large chunk under
   `dist/bundle/chunks/` that carries its own minified copy of both
   implementations (the `./rpc-entry` package export imports it too). In 0.99.1 that is `chunk-GUORCHFS.js`,
   in 1.7.0 `chunk-Q6QBNASS.js`; the name changes every release.
   `dist/bundle/index.js` re-exports the same tools.

Terminal `pi`, the ACP sidebar (`pi-code` → `pi-acp` → `pi --mode rpc`) and
Omnigent all run copy 2.

### Scope of our patch

`patches/fix-unicode-space-paths.mjs` makes folding a read-only fallback in
both copies:

- write and edit resolve the exact path; nothing is rewritten;
- read tries the exact path first, then the folded path, then upstream's own
  fallbacks (macOS AM/PM U+202F, NFD, curly quote);
- the leading `@` strip is kept.

Left alone on purpose: the generic `normalizePath` helper (only folds when a
caller opts in) and extension loading, which opts in for extension paths.

The image build passes every `dist/*/tools/path-utils.js` and every bundle
chunk that defines `resolveToCwd` or `normalizeToolPath` (found by content).
The script fails the build when a hunk does not match exactly once, when a
file matches no known shape, or when a required shape (module core tools,
bundle core tools) is not in the list. The pi-agent-core harness shapes are
optional, because pi 1.x no longer ships them (pi-agent-core 1.0.0 removed the
harness): on 1.7.0 the list is one `path-utils.js` and one bundle chunk.
Since PARITY_CONTRACT 1.4 the search root is the locked install,
`/opt/woow-pi/node_modules/@earendil-works`, on all three deployments.

Before #222 the script only received the module files and `f1-verify.mjs`
only imported the module files, so both passed while the CLI kept folding.

### Verifying after a pi bump

1. Build the image. The patch step and `node /opt/patches/f1-verify.mjs` run
   in the build; any hunk that no longer matches fails it with the expected
   text. A renamed minifier identifier is absorbed by the regex hunks; a
   restructured function needs the hunk rewritten and re-verified.
2. `f1-verify.mjs` checks the marker in every copy, then drives the module
   resolvers AND the bundle's own `createReadTool` / `createWriteTool` /
   `createEditTool` against a real directory with a U+3000 file next to its
   ASCII-space sibling, plus the NBSP and AM/PM fallbacks. It must print
   `F1 OK`.
3. On a deployed instance, run it again (`tests/smoke-pi-integration.sh`
   does), and check once by hand in terminal `pi` and in the ACP sidebar:
   ask pi to read a U+3000 file that has an ASCII-space sibling, and to write
   a new U+3000 file, then `ls | od -c` to see which bytes landed.
4. If upstream fixes it (the exact path is tried first and writes are not
   rewritten), the hunks stop matching: delete the patch and this section.

---

## F4 — a signal-killed bash command is reported as success

**Status: fixed upstream. The bash tool reports a signal death as an error since
pi 0.86.0, and `pi.exec` (the extension API) since 1.6.0. `f4-signal-repro.mjs`
was removed from the image in PARITY_CONTRACT 1.4.**

### Symptom (pi 0.83.0)

A command killed by a signal from outside pi's control — the OOM killer, a
`kill` from another process, SIGSEGV, a `timeout`/`ulimit` inside the user's own
command string — was returned to the model as a *successful* tool call with
whatever partial output it managed to produce:

```
shell:  BEFORE_KILL / EXIT=143 / Terminated
pi:     {"type":"tool_execution_end","toolName":"bash",
         "result":{"content":[{"type":"text","text":"BEFORE_KILL\n"}]},
         "isError":false}
```

This cost four rounds of the 2026-09 field test before it was spotted.

### Root cause and fix

Node hands `exit` and `close` two arguments, `(code, signal)`; for a
signal-killed child `code === null`. pi's `waitForChildProcess`
(`dist/utils/child-process.js`) takes only the first argument and still
resolves `null` in 1.7.0. The 0.83.0 bash tool then excluded `null` from its
error path.

The fix landed in the callers, not in the helper:

- 0.86.0 changelog: "Fixed signal-terminated local shell commands being
  reported as successful with partial output"
  ([#9577](https://github.com/earendil-works/pi/issues/9577)). The bash tool
  reads `child.signalCode` and uses the shell convention 128 + signal number;
  `null` alone throws `Command terminated without an exit code`. The bundle the
  `pi` command runs carries the same code.
- 1.6.0 changelog: "Fixed `pi.exec` reporting exit code 0 for commands ended by
  a signal" ([#12088](https://github.com/earendil-works/pi/issues/12088)).

The old `f4-signal-repro.mjs` called `waitForChildProcess` directly, so it kept
reporting "still broken" after the bash tool was fixed. That was a false alarm,
which is why it was removed rather than kept as a check.

### How it was verified

The check goes through pi's real bash tool, the bundled copy the `pi` command
runs (`createBashTool` from `dist/bundle/index.js`), with
`sh -c 'echo X; kill -TERM $$'`:

- 1.7.0, local container for PARITY_CONTRACT 1.4: `isError: true`, text ends
  with `Command exited with code 143`.
- The same check on the live add-on is part of the 1.4 acceptance on the HA
  reference box. If it ever disagrees, reopen this section and add the repro
  back as a bash-tool check.

### Upstream history

Two earlier reports of the same bug were **closed** before the 0.86.0 fix:

- [earendil-works/pi#8882](https://github.com/earendil-works/pi/issues/8882) —
  "NodeExecutionEnv reports signal-terminated commands as exit code 0"
- [earendil-works/pi#8992](https://github.com/earendil-works/pi/issues/8992) —
  "Signal-killed shell commands report exit code 0" (labelled `no-action`)

They were **auto-closed by a bot, not rejected on merit**: that repo auto-closes
every issue from a new contributor and maintainers reopen the worthwhile ones.
Both name the same root helper and propose the same fix (map a signal death to
the shell's 128 + signum convention).

Nothing more to report. Keep in mind for any future report there: that repo's
`CONTRIBUTING.md` says agent-generated issue spam gets the submitting GitHub
account permanently blocked, and issue text must be written in the
submitter's own voice.
