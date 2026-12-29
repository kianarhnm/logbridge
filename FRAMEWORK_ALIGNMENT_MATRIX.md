# Framework Alignment Matrix

**Important Disclaimer:** LogBridge does **NOT** claim ISO/IEC 27001 certification, ISO/IEC 27035 certification, NIST certification, automatic GDPR compliance, or Iranian AFTA compliance. Every alignment below describes **product capabilities** that support an organization's own governance workflows, alongside explicit limitations.

## 1. ISO/IEC 27001:2022 (`verified` reference metadata)
- **Official Source:** ISO/IEC 27001:2022 (3rd ed., published 2022-10-25), `https://www.iso.org/standard/27001`.
- **Scope:** 93 Annex A controls across 4 themes: Organizational (37), People (8), Physical (14), Technological (34).
| ISMS Concept | LogBridge Capability | Code / API Reference | Status |
|---|---|---|---|
| Context & Scope | Organization, Service, Environment, Asset inventory | `backend/apps/organizations`, `backend/apps/services` | Available |
| Risk Assessment & RTP | `RiskAssessment`, `RiskTreatmentPlan` (L×I=1..25) | `backend/apps/compliance/api.py` (`/compliance/risks/`, `/compliance/rtps/`) | Available |
| Statement of Applicability | `OrganizationControlApplicability` (exclusion requires >=10 chars) | `/compliance/soa/` | Available |
| Control Evidence | `ControlEvidenceLink` (SHA-256 + expiry) | `/compliance/soa/<id>/evidence/` | Available |
| Reviews & Audit | `ControlReviewRecord`, immutable `AuthorizationAuditLog` | `/compliance/soa/<id>/reviews/`, `/audit-logs/` | Available |
| Certification | Formal accredited third-party ISMS audit | External accredited registrar | **Out of Scope / Not Claimed** |

## 2. ISO/IEC 27035 Series (`verified` reference metadata)
- **Official Editions:** 27035-1:2023 (2nd ed.), 27035-2:2023 (2nd ed.), 27035-3:2020 (1st ed.), 27035-4:2024 (coordination). No invented clause numbers.
| Lifecycle Phase | LogBridge Capability | Reference |
|---|---|---|
| Plan and Prepare | Canonical 6 modules, RBAC catalog, alert rules, service ownership | `monitoring`, `alerts`, `rbac`, `services` |
| Detection and Reporting | Telemetry/OTLP ingestion, alert thresholds, Event Explorer | `telemetry`, `alerts`, `/security-demo` |
| Assessment and Decision | Single `Incident` source of truth, correlation, SOC L1/L2/L3 triage, policy check | `incidents`, `policies` |
| Responses | Human-approved Tier 1–4 containment (dry-run default), Tier 5 hard block, independent verification | `remediation`, `incidents/governance_api.py` |
| Lessons Learnt & Improvement | Resolution Reports, Knowledge Base archiving, post-incident review | `collaboration`, `incidents` |

## 3. NIST SP 800-61 Rev. 3 (`verified` reference metadata)
- **Official Source:** *Incident Response Recommendations and Considerations for Cybersecurity Risk Management: A CSF 2.0 Community Profile* (Final, April 3, 2025), `https://csrc.nist.gov/pubs/sp/800/61/r3/final`. Voluntary guidance — not a certification.
| CSF 2.0 Function | LogBridge Capability | Primary Module |
|---|---|---|
| Govern | Operational policies, SoD, Tier 1–5 authorization, RegulatorySource verification | `policies`, `compliance`, `rbac` |
| Identify | Service Registry, CMDB Assets, Dependency Graph, Change Impact | `services`, `changes` |
| Protect | Tenant isolation, Sanitization Gate (SHA-256), immutable `EvidenceShare` | `collaboration`, `organizations` |
| Detect | OTLP/webhook ingestion, alert engine, non-causal event correlation | `telemetry`, `alerts`, `monitoring` |
| Respond | `Incident` workflow, escalation, controlled remediation (dry-run) | `incidents`, `remediation` |
| Recover | Independent action verification, rollback checks, runbook archiving | `incidents`, `collaboration` |

## 4. EU GDPR — Regulation (EU) 2016/679 (`verified` reference metadata)
- **Official Source:** `https://eur-lex.europa.eu/eli/reg/2016/679/oj`.
| Obligation | Distinction in LogBridge | Implementation |
|---|---|---|
| Art. 33(5) Internal Register | Applies when personal data breach is confirmed (even if non-notifiable) | `PersonalDataBreachRecord` + `art33_5_internal_register_required` |
| Art. 33 Supervisory Notification | Conditional 72h clock ONLY when breach + GDPR scope + risk to rights & freedoms + UTC awareness timestamp | `compute_conditional_gdpr_art33_deadline`, `evaluate_gdpr_breach_obligations` |
| Art. 34 Data-Subject Communication | Separate assessment for high risk to individuals | `art34_data_subject_notice_status`, `art34_data_subject_communication_state` |
| Non-PII Outages / Missing Data | Outages return `deadline=None`; missing fields return `insufficient_data` | `backend/apps/compliance/governance.py` |

## 5. Iranian AFTA Framework (`UNVERIFIED`)
- **Official Authority:** Center for Strategic Research of AFTA (مرکز مدیریت راهبردی افتا), `https://www.afta.gov.ir`.
- **Current Status:** **`UNVERIFIED`** — Official clause catalogs and control IDs are **not** hardcoded in LogBridge.
- **Guardrail:** Tenants must import official directive documents with exact 64-char SHA-256 checksums and independent verifier identity via `/compliance/sources/` and `/compliance/sources/<id>/verify/`. Until verified, AFTA entries cannot activate as mandatory controls or support any compliance claim.
