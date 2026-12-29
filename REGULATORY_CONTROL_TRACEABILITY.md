# Regulatory Control Traceability

**Non-Certification Statement:** LogBridge supports organizational governance, evidence management, and regulatory traceability. LogBridge itself is **NOT** certified under ISO/IEC 27001, NIST, GDPR, or Iranian AFTA.

## Authoritative Backend & Frontend Source of Truth
- Backend catalog & validators: `backend/apps/compliance/governance.py` (`CANONICAL_FRAMEWORK_CATALOG`, `validate_regulatory_registry_entry`, `can_activate_regulatory_control`, `evaluate_gdpr_breach_obligations`)
- Backend models: `backend/apps/compliance/models.py` (`ComplianceFramework`, `RegulatorySource`, `Control`, `OrganizationControlApplicability`, `RiskAssessment`, `RiskTreatmentPlan`, `ControlEvidenceLink`, `ControlReviewRecord`, `PersonalDataBreachRecord`)
- Backend API: `backend/apps/compliance/api.py`, `backend/apps/compliance/urls.py` (`GET /api/v1/organizations/<slug>/compliance/registry-catalog/`)
- Policy Engine trace: `backend/apps/policies/governance.py` (`evaluate_incident_policy_obligations`)
- Frontend mirror & UI: `src/data/socRegulatoryRegistryData.ts`, `src/pages/organization/OrgCompliancePage.tsx`, `src/pages/organization/OrgSecurityOperationsPage.tsx`
- Tests: `backend/tests/test_stage5h_regulatory_and_soc.py`, `src/tests/stage5hSecurityOpsDemo.test.tsx`

## Unified Regulatory Source Registry Fields
Every source entry tracks:
- Framework name & code
- Official document title
- Issuing authority
- Version & publication date
- Official source URL / reference
- Requirement identifier / exact clause (never invented)
- Applicability conditions
- Verification status (`unverified`, `under_review`, `verified`, `superseded`, `rejected`)
- SHA-256 document checksum (64 hex characters required to verify)
- Verifier identity & verification timestamp
- Evidence requirements & explicit limitations

## Verified vs Unverified Sources
| Framework | Authority | Version / Publication | Status | Mandatory Activation |
|---|---|---|---|---|
| ISO/IEC 27001:2022 | ISO/IEC JTC 1/SC 27 | 3rd ed., 2022-10-25 (93 Annex A controls) | `verified` (metadata) | Voluntary ISMS standard; org chooses SoA applicability |
| ISO/IEC 27035 Series | ISO/IEC JTC 1/SC 27 | 27035-1:2023, -2:2023, -3:2020, -4:2024 | `verified` (metadata) | Guidance only; no clause certification |
| NIST SP 800-61 Rev. 3 | NIST | Final, 2025-04-03 (CSF 2.0 Profile) | `verified` (metadata) | Guidance only; not a certification |
| EU GDPR (Reg. 2016/679) | European Parliament & Council | Consolidated (2016-04-27) | `verified` (metadata) | Conditional on breach + GDPR scope |
| Iranian AFTA | Center for Strategic Research of AFTA (`afta.gov.ir`) | `UNVERIFIED` | `unverified` | **BLOCKED** — zero clauses hardcoded; cannot activate as mandatory |

## Fail-Closed Activation Rule
`can_activate_regulatory_control(...)` and `RegulatorySource.clean()` block activation unless:
1. `verification_status == "verified"`
2. `document_checksum_sha256` is present and valid (64-char hex enforced by API serializer)
3. `verified_by_id` is recorded

Unverified sources (including Iranian AFTA until officially imported and checksummed) can **never** activate as mandatory rules or evaluate as `MET`.
