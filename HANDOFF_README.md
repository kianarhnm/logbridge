# LogBridge — L0 Integration & CI Handoff Package

- **Repository**: `kianarhnm/logbridge`
- **Original Base Commit**: `737637a377ab905d6e339d25a0bdcd5677acaeae`
- **Archive**: `logbridge_l0_ci_handoff.zip` (complete updated repository)
- **Manifest**: `logbridge_l0_ci_handoff_manifest.json`
- **Scope**: Run #15 fixes + Run #16 test repairs + L0 Live Logs & Real-Time Telemetry Foundation + L0 integration/hardening fixes. **No L1 work included.**

## Review Before GitHub Integration

Because `.git` is unavailable in the source workspace, this archive MUST be reviewed and diffed against `737637a377ab905d6e339d25a0bdcd5677acaeae` in a real Git checkout before committing or opening a PR.

Do **not** blindly overwrite protected repository files (`package.json`, `bun.lock`, `.github/workflows/backend-postgres-ci.yml`). Their SHA-256 hashes are verified unchanged in `logbridge_l0_ci_handoff_manifest.json`.

## Key L0 Hardening Fixes Applied During Handoff Review

1. `backend/apps/telemetry/live_logs.py`:
   - Stop echoing unvalidated incoming `cursor` in `tail_cursor` when `allowed_env_ids` is empty.
   - Include `id` in the single `latest_row` freshness lookup query so `history` mode seeds `tail_cursor` atomically without a redundant DB query.
2. `src/hooks/useAdaptiveLogTail.ts`:
   - Track and abort `loadOlder()` requests on unmount/filter change/tab hide; reset `loadingOlder` on `fetchInitialHistory()`, and stop polling on `404` in `loadOlder()`.
   - Cap automatic `cursor_expired` recovery resets to at most 1 per healthy cycle (prevents infinite reset loops on persistent HTTP 400 cursor errors).
   - Respect `Retry-After` / exponential backoff after `fetchInitialHistory()` transient failures (including HTTP 429).
   - Add `pollEpoch` counter so live-tail polling always re-arms after `cursor_expired` recovery even when React 18 batches `loading` `true -> false` into a single commit.
3. `src/tests/liveLogsL0.test.tsx`:
   - Added 3 regression tests covering initial history `429 Retry-After`, bounded `cursor_expired` recovery (no infinite loop), and `loadOlder()` abort on unmount.

## Verification Status (Honest Distinction)

- **Frontend Runtime Tested**: `tsc --noEmit` (0 errors), Vite production build (`compile_applet` succeeded), `npm test && npx vitest run` (**25/25 files, 117/117 tests passed**).
- **Backend Static Checked**: `python3 -m compileall -q` and Python AST checks passed on `backend/apps/telemetry/*`, `backend/config/settings/base.py`, and `backend/tests/test_live_logs_l0.py`.
- **NOT Executed Locally (Required in GitHub Actions Run #17 / PostgreSQL 16)**:
  - `python manage.py makemigrations --check --dry-run`
  - `python manage.py migrate` against PostgreSQL 16 (including `telemetry.0003_logevent_live_logs_indexes`)
  - `pytest` (including `backend/tests/test_live_logs_l0.py`, focused Run #15/#16 suites, and full backend regression)
  - `ruff check`
  - Observability query budget verification

## Residual Risks for Post-L0 / L1

- Under burst ingestion exceeding `limit` rows inside `TAIL_OVERLAP_SECONDS` (5s), `tail` mode's `created_at__gte=overlap_start` filter can re-return the oldest window repeatedly until pagination/composite tie-breaking cursor semantics are introduced in a future milestone. Preserved as-is for L0 to honor the documented overlap recovery invariant (`test_live_tail_recovers_late_arriving_events_via_overlap`).
