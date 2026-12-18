# Cloudflare Access Relay Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add optional, paired Cloudflare Access Service Auth credentials to the fixed HA sign-in relay without weakening the separate Odoo bearer or redirect/TLS protections.

**Architecture:** Validate HA options at the `mailSettings()` boundary, pass four server-only relay values into the patched upstream server, and add the two Cloudflare headers only on the existing fixed relay fetch. Keep `Authorization: Bearer <Odoo token>`, HTTPS/exact-path validation, and `redirect: "error"` unchanged.

**Tech Stack:** Home Assistant app manifest YAML, CommonJS launcher, TypeScript upstream patch, Node test runner/Vitest, Markdown documentation.

---

### Task 1: HA option contract

**Files:**
- Modify: `config.yaml`
- Modify: `addon/test-mail-settings.cjs`
- Modify: `addon/mail-settings.cjs`

1. Add failing public-contract tests for a valid pair, either member missing, credentials without a complete relay, CR/LF, length limits, and compatibility with non-hex Cloudflare secrets.
2. Run `node --test addon/test-mail-settings.cjs` and confirm the new assertions fail.
3. Add the two optional manifest fields and minimal validation/env mapping. Credentials must be paired, bounded, header-safe, and absent when unset.
4. Re-run the test and confirm it passes.

### Task 2: Server relay HTTP contract

**Files:**
- Modify: `patches/ha-signin-relay.patch`
- Modify: `scripts/test-signin-relay.mjs`

1. Add failing tests proving distinct CF headers plus the Odoo bearer, missing-one rejection before fetch, CR/LF/oversize rejection, redirect refusal, wrong-HTTP refusal, and caller-env filtering.
2. Prepare a disposable patched OSS tree and run the targeted Node/Vitest tests to observe failure.
3. Extend the patch so `createEmailSignIn()` passes the optional pair, `createSignInRelay()` validates it and sets only the two CF headers, and both values are server-only/control-plane credentials.
4. Re-prepare and re-run targeted tests until green. Never follow redirects or replace `Authorization`.

### Task 3: User-facing configuration documentation

**Files:**
- Modify: `translations/zh-Hant.yaml`
- Modify: `README.md`
- Modify: `docs/pairing-options.md`

1. Document the two optional paired settings, their distinct CF-vs-Odoo roles, server-only handling, path/TLS restriction, and unverified real-CF status.
2. Keep version and `source.lock.json` unchanged.

### Task 4: Verification and commit

**Files:**
- Verify all changed files.

1. Run targeted addon tests, patch preparation, relay Node tests, and relevant upstream Vitest tests using the existing pinned OSS checkout/tooling.
2. Run `scripts/check.sh` against the unmodified pinned OSS source; do not install tools or build an image.
3. Inspect `git diff --check`, the full diff, version/source-lock invariants, and worktree status.
4. Only if every check passes, commit once as `WOOWTECH <WOOWTECH@users.noreply.github.com>` with the required `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` trailer, without changing Git configuration.
