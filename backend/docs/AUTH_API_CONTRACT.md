# LogBridge Auth & Session Frontend Integration Contract (Phase 2.1 Hardened)

Base URL: `<BACKEND_API_ORIGIN>/api/v1/auth/`

## 1. Token, Cookie & CSRF Architecture
- **Access Token (JWT):** Returned in JSON from `POST /login/` and `POST /refresh/`. Store **only in React in-memory state** (never `localStorage` or `sessionStorage`). Send on authenticated API calls as `Authorization: Bearer <access>`.
- **Refresh Token (JWT):** Issued and rotated exclusively inside an `HttpOnly` cookie (`logbridge_refresh`, path `/api/v1/auth/`). Never returned in JSON responses and unreadable by JavaScript.
- **Cross-Origin Requests:** Frontend requests to `/csrf/`, `/login/`, `/refresh/`, and `/logout/` MUST pass `credentials: "include"`.
- **CSRF Protection (`X-CSRFToken`):** All cookie-issuing and cookie-consuming endpoints (`POST /login/`, `POST /refresh/`, `POST /logout/`) enforce Django CSRF validation (`csrftoken` cookie + `X-CSRFToken` request header).
  - Before calling `POST /login/`, `POST /refresh/`, or `POST /logout/`, call `GET /api/v1/auth/csrf/` with `credentials: "include"`.
  - Read `csrfToken` from the JSON response (required across separate origins where `document.cookie` cannot read the API origin's cookies) and send it in the `X-CSRFToken` header.

## 2. Production Domain & Cookie Deployment Scenarios
- **Scenario A (Separate Default Vercel Domains, e.g. `<app>.vercel.app` & `<api>.vercel.app`):**
  - `.vercel.app` is on the Public Suffix List, so the two origins are **cross-site**.
  - Production settings enforce `AUTH_REFRESH_COOKIE_SECURE=True`, `CSRF_COOKIE_SECURE=True`, `AUTH_REFRESH_COOKIE_SAMESITE="None"`, `CSRF_COOKIE_SAMESITE="None"`, and host-only cookies (`DOMAIN=None`).
  - **Caveat:** `SameSite=None` does **not** guarantee third-party cookie availability in browsers that block/partition third-party cookies (e.g., Safari ITP, Firefox ETP Strict, Chrome Incognito).
- **Scenario B (Recommended — Separate Subdomains of the Same Custom Domain, e.g. `app.<domain>` & `api.<domain>`):**
  - Both origins share the same registrable domain (**same-site**, cross-origin).
  - Set `AUTH_REFRESH_COOKIE_SAMESITE="Lax"` and `CSRF_COOKIE_SAMESITE="Lax"` (with `Secure=True` and host-only `DOMAIN=None`). Browsers send `SameSite=Lax` cookies reliably on same-site `fetch(..., { credentials: "include" })` requests without third-party cookie blocking.

## 3. Unverified Account Policy (`pending_verification`)
- New registrations start with `account_status: "pending_verification"`, `email_verified: false`, and `email_verified_at: null`.
- Unverified users **may** sign in (`POST /login/`), inspect `GET /me/`, refresh (`POST /refresh/`), sign out (`POST /logout/`), change password (`POST /password/change/`), and request/confirm email verification.
- Privileged operational/workspace endpoints (guarded by `IsVerifiedAccount`) reject unverified accounts with `403 Forbidden` (`error.code = "email_verification_required"`).
- `suspended` and `deactivated` accounts are strictly rejected across login, refresh, Bearer access validation, verification, and password reset.

## 4. Standard Error Format
All errors are wrapped by `logbridge_exception_handler`:
```json
{
  "error": {
    "code": "string_error_code",
    "message": "Human-readable error summary.",
    "details": {}
  }
}
```

## 5. Endpoints
- `GET /csrf/` -> `200` `{"csrfToken": "..."}` (+ `Set-Cookie: csrftoken=...`)
- `POST /register/` `{email, password}` -> `201` `{"user": {...}, "verification_required": true, "detail": "..."}`
- `POST /login/` (Cookie + `X-CSRFToken`, `{email, password}`) -> `200` `{"access": "...", "token_type": "Bearer", "expires_in": 900, "user": {...}}` (+ `Set-Cookie: logbridge_refresh=...; HttpOnly`)
- `POST /refresh/` (Cookie + `X-CSRFToken`) -> `200` `{"access": "...", "token_type": "Bearer", "expires_in": 900}` (+ rotated `Set-Cookie`)
- `POST /logout/` (Cookie + `X-CSRFToken`) -> `200` `{"detail": "Signed out successfully."}` (clears refresh cookie & blacklists token)
- `GET /me/` (`Bearer <access>`) -> `200` `{"user": {id, email, account_status, email_verified, email_verified_at, created_at, updated_at}}`
- `POST /password/change/` (`Bearer <access>`, `{current_password, new_password}`) -> `200` `{"detail": "..."}` (revokes all sessions & clears refresh cookie)
- `POST /password/reset/request/` `{email}` -> `200` `{"detail": "..."}` (constant response, no enumeration)
- `POST /password/reset/confirm/` `{token, new_password}` -> `200` `{"detail": "..."}` (single-use, revokes all sessions)
- `POST /email/verification/request/` (`Bearer <access>` or `{email}`) -> `200` `{"detail": "..."}` (no enumeration)
- `POST /email/verification/confirm/` `{token}` -> `200` `{"detail": "...", "user": {...}}` (single-use, transitions `pending_verification -> active`)
