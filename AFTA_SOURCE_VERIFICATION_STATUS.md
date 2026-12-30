# AFTA Source Verification Status

**Framework Code:** `AFTA_IRAN_UNVERIFIED`  
**Issuing Authority:** Center for Strategic Research of AFTA (مرکز مدیریت راهبردی افتا) — `https://www.afta.gov.ir`  
**Current Verification Status:** **`UNVERIFIED`**  
**Mandatory Activation Allowed:** **`NO (BLOCKED — fail-closed)`**

## 1. Why AFTA Remains Unverified
1. Official authoritative directive PDFs are **not** stored or verified inside this repository.
2. Zero AFTA clause identifiers, article numbers, or mandatory obligations are hardcoded anywhere in backend or frontend code.
3. LogBridge enforces a fail-closed rule (`can_activate_regulatory_control` in `backend/apps/compliance/governance.py`): no regulatory source can become `verified` or mandatory unless it supplies:
   - Official source reference & metadata
   - Exact **64-character SHA-256 hex checksum** of the obtained document
   - Recorded **independent verifier identity** and verification timestamp

## 2. How to Legitimately Onboard Official AFTA Documents
1. Obtain authoritative directives directly from `https://www.afta.gov.ir`.
2. Compute and independently confirm SHA-256 digests offline.
3. Register each source as `unverified` via `POST /api/v1/organizations/<slug>/compliance/sources/`.
4. Have an authorized independent reviewer verify via `/compliance/sources/<id>/verify/` with the exact 64-char SHA-256 checksum.
5. Never claim AFTA compliance or certification in public UI or documentation until formally audited by an accredited body.
