# GDPR Breach Assessment Guide — LogBridge

> **Legal Disclaimer:** LogBridge provides workflow tracking and conditional 72-hour deadline math only. It does **NOT** provide legal advice, determine legal liability, or submit regulatory notifications. Qualified DPO / legal counsel must make all formal filings.

## 1. Separate Obligations (Never Collapsed)
- **Article 33(5) — Internal Breach Register:** Required whenever a personal data breach is confirmed, even if it does not meet the threshold for supervisory notification.
- **Article 33 — Supervisory Authority Notification:** Conditional 72-hour UTC clock starts **only** when all four are explicitly true/present:
  1. `is_personal_data_breach == True`
  2. `gdpr_scope_applies == True`
  3. `risk_to_rights_and_freedoms == True`
  4. Valid `awareness_at` timestamp (normalized to UTC; offset-aware timestamps like `UTC+03:30` converted before adding 72h).
- **Article 34 — Data-Subject Communication:** Separate high-risk assessment (`high_risk_to_individuals`), tracked independently from Art. 33.

## 2. Nullable Tri-State Boolean Semantics (Stage 5J)
| Value | Meaning | Evaluator Outcome |
|---|---|---|
| `True` | Explicitly assessed as present | Advances conditional check |
| `False` | Explicitly assessed as absent | Non-PII outage returns `deadline=None` (does not start 72h clock) |
| `None` | Unassessed / unknown | **Fail-closed:** returns `insufficient_data` with `missing_fields` listed; **never** treated as `False` |

## 3. Fail-Closed Contradiction Guards
- `is_personal_data_breach=False` combined with `risk_to_rights_and_freedoms=True` or `high_risk_to_individuals=True` → flagged as `contradictory_breach_assessment`, `deadline=None`.
- `risk_to_rights_and_freedoms=False` combined with `high_risk_to_individuals=True` → flagged as contradictory, `deadline=None`.

## 4. Migration Note
Additive `ALTER COLUMN ... DROP NOT NULL` preserves historical `False` rows as explicit `False` rather than rewriting history to `None`. Initial PostgreSQL 16 migration remains pending external execution via `generate-django-migrations.yml`.
