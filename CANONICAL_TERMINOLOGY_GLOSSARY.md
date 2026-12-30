# Canonical Terminology Glossary — LogBridge (EN / FA)

Shared authoritative glossary ensuring consistent English and Persian terminology across the public site, workspace consoles, API specs, and project dossier.

| Canonical Term (EN) | Persian Term (FA) | Definition & Boundary |
|---|---|---|
| **Event** | رویداد | Raw or normalized telemetry signal ingested from a monitoring tool, OTLP endpoint, or webhook. Not yet an Incident. |
| **Alert** | هشدار | Threshold or policy trigger generated from one or more events; duplicate storm alerts are suppressed while unacknowledged. |
| **Incident** | رخداد | Single source of truth tracking both IT operational and security incidents across the 6 canonical modules (no separate `SecurityIncident` model). |
| **Evidence** | شواهد | Logs, payloads, artifacts, or verification records attached to an Incident or PolicyEvaluation. Raw evidence stays private inside the tenant. |
| **TechnicalCase** | پرونده فنی | Sanitized, shareable package prepared from an Incident for controlled collaboration with verified external specialists. |
| **Sanitization** | پالایش اسرار | Deterministic redaction of secrets, JWTs, DSNs, private IPs, and PII. Editing a sanitized artifact bumps version/digest and invalidates prior approval. |
| **EvidenceShare** | اشتراک‌گذاری شواهد | Immutable SHA-256-hashed snapshot created only after explicit human approval of sanitized evidence. |
| **Policy** | خط‌مشی / سیاست | Tenant or regulatory rule evaluated fail-closed by the Policy Engine (`MET`, `NOT_MET`, `INSUFFICIENT_DATA`). |
| **Control** | کنترل | Specific safeguard or practice mapped from a Framework Requirement (with explicit Statement of Applicability justification if N/A). |
| **Requirement** | الزام | Obligation or clause referenced inside a canonical Framework (`ISO/IEC 27001:2022`, `ISO/IEC 27035`, `NIST SP 800-61 Rev. 3`, `GDPR`, or `AFTA UNVERIFIED`). |
| **Compliance** | انطباق | Evidence-backed alignment tracked by an organization using LogBridge workflows. Never implies LogBridge itself holds third-party certification. |
| **Remediation** | اقدام اصلاحی | Bounded response action governed by Action Authorization Tiers 1–5; currently defaults strictly to safe `dry_run_completed` simulation. |
| **Verification** | راستی‌آزمایی مستقل | Independent post-execution check performed by an actor distinct from the executor before closing an Incident or action. |
| **SOC Tier** | سطح SOC (L1/L2/L3) | Operational triage responsibility only — **never** grants action execution authority. |
| **Action Authorization Tier** | سطح مجوز اقدام (۱ تا ۵) | Independent execution authority model (Tier 1 advisory, Tier 2 scoped auto, Tier 3 human-approved, Tier 4 L3+independent, Tier 5 permanently blocked). |
| **Expert / Specialist** | متخصص تأییدشده | Vetted external practitioner verified by Platform Admin who accesses only approved sanitized evidence in a scoped room. |
