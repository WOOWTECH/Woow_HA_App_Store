# Relay JSON Response Validation Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Treat a relay request as sent only when a bounded JSON response has `application/json` content type and `ok === true`.

**Architecture:** Keep the existing request timeout signal, redirect refusal, 429 handling, and credential headers. Read at most 4097 response bytes from 2xx responses, reject wrong media types, malformed/false/oversized payloads without logging bodies, and delete the pending OTP on every refusal.

**Tech Stack:** TypeScript fetch/ReadableStream, Node test runner, Vitest, loopback HTTP fixtures.

---

### Task 1: Red response-contract tests

**Files:**
- Modify: `scripts/test-signin-relay.mjs`
- Modify: `patches/ha-signin-relay.patch` (`server/sign-in-relay.test.ts`)

1. Make every success fixture return explicit `application/json` and `{\"ok\":true}`.
2. Add a real loopback HTTP 200 HTML regression that must reject and erase the code.
3. Add fetch-contract cases for malformed JSON, `ok:false`, missing/wrong content type, and over 4096 bytes; assert no payload reaches logs.
4. Run focused relay tests against the current patch and observe failure.

### Task 2: Bounded response validation

**Files:**
- Modify: `patches/ha-signin-relay.patch` (`server/sign-in-relay.ts`)

1. Reuse the existing request `AbortSignal.timeout` for fetch and response-body reads.
2. For 2xx only, require JSON media type, collect at most 4097 bytes, parse an object, and accept only literal `ok === true`.
3. Cancel remaining response data, erase the pending code on every validation/read failure, and emit only bounded generic errors with host/status—not payloads.
4. Preserve non-2xx behavior, especially 429 and `redirect: \"error\"`.

### Task 3: Focused verification and commit

1. Recreate a patched tree from the unmodified pinned source.
2. Run addon relay contract, upstream relay Vitest, patch application checks, and syntax checks only.
3. Inspect the staged diff and commit as WOOWTECH with the required Claude Opus 5.5 trailer.
