/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

/**
 * Authoritative regulatory and security framework reference registry for LogBridge.
 *
 * Mirrors backend/apps/compliance/governance.py CANONICAL_FRAMEWORK_CATALOG.
 * Non-negotiable rules:
 * - LogBridge does NOT claim ISO/IEC 27001 certification, NIST certification, or AFTA compliance.
 * - No clause numbers are invented for ISO/IEC 27035 or Iranian AFTA.
 * - Iranian AFTA remains strictly UNVERIFIED until official checksummed documents are imported
 *   and verified by an authorized reviewer.
 */

export interface FrameworkVerificationDimensions {
  referenceVerified: 'VERIFIED' | 'UNVERIFIED';
  requirementMappingReviewed: 'REVIEWED' | 'PARTIAL' | 'PENDING';
  productImplementationVerified: 'VERIFIED_WITH_LIMITATIONS' | 'PARTIAL' | 'PLANNED';
  orgControlEffectivenessVerified: 'PENDING_TENANT_EVIDENCE';
  externalCertification: 'NOT_CLAIMED';
}

export interface FrameworkRegistryEntry {
  frameworkCode: string;
  frameworkName: string;
  officialDocumentTitle: string;
  issuingAuthority: string;
  version: string;
  publicationDate: string;
  officialSourceUrl: string;
  category: 'isms' | 'guidance' | 'regulation' | 'national_directive';
  mandateType: string;
  verificationStatus: 'verified' | 'unverified';
  verificationDimensions: FrameworkVerificationDimensions;
  lastReviewedDate: string;
  applicabilityConditions: string;
  certificationClaimAllowed: false;
  evidenceRequirements: string[];
  limitations: string;
  mappedPlatformCapabilities: string[];
}

export const CANONICAL_FRAMEWORK_REGISTRY: FrameworkRegistryEntry[] = [
  {
    frameworkCode: 'ISO_27001_2022',
    frameworkName: 'ISO/IEC 27001:2022',
    officialDocumentTitle:
      'Information security, cybersecurity and privacy protection — Information security management systems — Requirements',
    issuingAuthority: 'ISO/IEC JTC 1/SC 27',
    version: 'Third edition (2022)',
    publicationDate: '2022-10-25',
    officialSourceUrl: 'https://www.iso.org/standard/27001',
    category: 'isms',
    mandateType: 'voluntary_standard',
    verificationStatus: 'verified',
    verificationDimensions: {
      referenceVerified: 'VERIFIED',
      requirementMappingReviewed: 'PARTIAL',
      productImplementationVerified: 'VERIFIED_WITH_LIMITATIONS',
      orgControlEffectivenessVerified: 'PENDING_TENANT_EVIDENCE',
      externalCertification: 'NOT_CLAIMED',
    },
    lastReviewedDate: '2026-12-29',
    applicabilityConditions:
      'Organizations establishing and maintaining an ISMS. Annex A provides 93 controls across 4 themes: Organizational (37), People (8), Physical (14), and Technological (34).',
    certificationClaimAllowed: false,
    evidenceRequirements: [
      'Documented ISMS scope and organizational context',
      'Risk assessment and Risk Treatment Plan (RTP) records',
      'Statement of Applicability (SoA) with justified exclusions',
      'Control implementation evidence links with SHA-256 digests',
      'Periodic control review records and audit trail',
    ],
    limitations:
      'LogBridge provides software workflows supporting an organization’s ISMS evidence and SoA. LogBridge itself is NOT ISO/IEC 27001 certified.',
    mappedPlatformCapabilities: [
      'RiskAssessment & RiskTreatmentPlan (compliance app)',
      'OrganizationControlApplicability / SoA (compliance app)',
      'ControlEvidenceLink with SHA-256 & expiry (compliance app)',
      'ControlReviewRecord periodic verdicts (compliance app)',
      'Immutable AuthorizationAuditLog (rbac app)',
    ],
  },
  {
    frameworkCode: 'ISO_27035_SERIES',
    frameworkName: 'ISO/IEC 27035 Series',
    officialDocumentTitle:
      'Information technology — Information security incident management (Parts 1–3; Part 4 coordination)',
    issuingAuthority: 'ISO/IEC JTC 1/SC 27',
    version: '27035-1:2023 (2nd ed.), 27035-2:2023 (2nd ed.), 27035-3:2020 (1st ed.), 27035-4:2024',
    publicationDate: '2023-02',
    officialSourceUrl: 'https://www.iso.org/standard/78973.html',
    category: 'guidance',
    mandateType: 'guidance',
    verificationStatus: 'verified',
    verificationDimensions: {
      referenceVerified: 'VERIFIED',
      requirementMappingReviewed: 'PARTIAL',
      productImplementationVerified: 'VERIFIED_WITH_LIMITATIONS',
      orgControlEffectivenessVerified: 'PENDING_TENANT_EVIDENCE',
      externalCertification: 'NOT_CLAIMED',
    },
    lastReviewedDate: '2026-12-29',
    applicabilityConditions:
      'Concept-level alignment across five lifecycle phases: Plan and Prepare, Detection and Reporting, Assessment and Decision, Responses, and Lessons Learnt.',
    certificationClaimAllowed: false,
    evidenceRequirements: [
      'Prepared roles, escalation rules, and monitoring connections',
      'Structured detection, alert correlation, and incident timelines',
      'Assessment and decision records with immutable audit history',
      'Controlled response approval, dry-run/live execution, and independent verification',
      'Post-incident lessons learned archived in Knowledge Base',
    ],
    limitations:
      'Operational guidance only; no certification applies. Specific clause-level mappings require licensed full-text verification in the tenant RegulatorySource registry.',
    mappedPlatformCapabilities: [
      'Alert Rules & Correlation Engine (alerts & monitoring apps)',
      'Incident Single Source of Truth & SOC Workflow (incidents app)',
      'TechnicalCase & EvidenceShare Immutability (collaboration app)',
      'Controlled Remediation & Independent Verification (remediation app)',
      'Knowledge Base Resolution Reports (collaboration app)',
    ],
  },
  {
    frameworkCode: 'NIST_SP_800_61_R3',
    frameworkName: 'NIST SP 800-61 Rev. 3',
    officialDocumentTitle:
      'Incident Response Recommendations and Considerations for Cybersecurity Risk Management: A CSF 2.0 Community Profile',
    issuingAuthority: 'National Institute of Standards and Technology (NIST)',
    version: 'Revision 3 (Final)',
    publicationDate: '2025-04-03',
    officialSourceUrl: 'https://csrc.nist.gov/pubs/sp/800/61/r3/final',
    category: 'guidance',
    mandateType: 'guidance',
    verificationStatus: 'verified',
    verificationDimensions: {
      referenceVerified: 'VERIFIED',
      requirementMappingReviewed: 'REVIEWED',
      productImplementationVerified: 'VERIFIED_WITH_LIMITATIONS',
      orgControlEffectivenessVerified: 'PENDING_TENANT_EVIDENCE',
      externalCertification: 'NOT_CLAIMED',
    },
    lastReviewedDate: '2026-12-29',
    applicabilityConditions:
      'Voluntary incident-response guidance aligned with the six NIST CSF 2.0 functions: Govern, Identify, Protect, Detect, Respond, and Recover.',
    certificationClaimAllowed: false,
    evidenceRequirements: [
      'Govern: Operational policies, SoD rules, Action Authorization Tiers 1–5',
      'Identify: Service inventory, CMDB assets, and dependency graph',
      'Protect: RBAC, sanitization SHA-256 gates, tenant isolation',
      'Detect: Telemetry ingestion, anomaly/alert rules, event correlation',
      'Respond: Triage prioritization, human approval, containment simulation',
      'Recover: Independent verification, rollback checks, lessons learned',
    ],
    limitations:
      'Voluntary guidance, NOT a certification. Operational priority scores and correlation links are deterministic heuristics, never calibrated breach probabilities.',
    mappedPlatformCapabilities: [
      'Govern: Policy Engine & Action Tiers 1–5 (policies, remediation)',
      'Identify: Service Registry & Dependency Graph (services)',
      'Protect: Sanitization & EvidenceShare SHA-256 Gate (collaboration)',
      'Detect: OTLP & Webhook Telemetry Ingestion (telemetry, alerts)',
      'Respond/Recover: Incident Timeline & Action Verification (incidents)',
    ],
  },
  {
    frameworkCode: 'GDPR_2016_679',
    frameworkName: 'EU GDPR (Reg. 2016/679)',
    officialDocumentTitle:
      'Regulation (EU) 2016/679 — Articles 33(5), 33, and 34 (Personal Data Breach Obligations)',
    issuingAuthority: 'European Parliament and Council of the European Union',
    version: 'Regulation (EU) 2016/679 (Consolidated)',
    publicationDate: '2016-04-27',
    officialSourceUrl: 'https://eur-lex.europa.eu/eli/reg/2016/679/oj',
    category: 'regulation',
    mandateType: 'regulation',
    verificationStatus: 'verified',
    verificationDimensions: {
      referenceVerified: 'VERIFIED',
      requirementMappingReviewed: 'REVIEWED',
      productImplementationVerified: 'VERIFIED_WITH_LIMITATIONS',
      orgControlEffectivenessVerified: 'PENDING_TENANT_EVIDENCE',
      externalCertification: 'NOT_CLAIMED',
    },
    lastReviewedDate: '2026-12-29',
    applicabilityConditions:
      'Conditional legal obligation ONLY when GDPR territorial/material scope applies and an incident involves a personal data breach. Art. 33(5), Art. 33, and Art. 34 remain separate assessments.',
    certificationClaimAllowed: false,
    evidenceRequirements: [
      'Awareness timestamp (UTC) recorded per incident',
      'Categories of personal data and estimated affected data subjects',
      'Risk-to-rights-and-freedoms and high-risk evaluation rationale',
      'Distinct decision records for Art. 33(5), Art. 33 (72h clock), and Art. 34',
      'Approver identity, containment summary, and statutory deadline record',
    ],
    limitations:
      'Software tracks workflow facts and conditional 72-hour deadline math only; legal determinations and regulatory filings require qualified legal/DPO counsel.',
    mappedPlatformCapabilities: [
      'PersonalDataBreachRecord (compliance app)',
      'compute_conditional_gdpr_art33_deadline (compliance/governance.py)',
      'evaluate_gdpr_breach_obligations (compliance/governance.py)',
      'Fail-closed INSUFFICIENT_DATA when awareness/risk fields are missing',
    ],
  },
  {
    frameworkCode: 'AFTA_IRAN_UNVERIFIED',
    frameworkName: 'Iranian AFTA Framework',
    officialDocumentTitle:
      'Center for Strategic Research of AFTA Directives & Criteria (Unverified Baseline)',
    issuingAuthority: 'Center for Strategic Research of AFTA (مرکز مدیریت راهبردی افتا)',
    version: 'UNVERIFIED',
    publicationDate: 'Pending official import',
    officialSourceUrl: 'https://www.afta.gov.ir',
    category: 'national_directive',
    mandateType: 'national_directive',
    verificationStatus: 'unverified',
    verificationDimensions: {
      referenceVerified: 'UNVERIFIED',
      requirementMappingReviewed: 'PENDING',
      productImplementationVerified: 'PLANNED',
      orgControlEffectivenessVerified: 'PENDING_TENANT_EVIDENCE',
      externalCertification: 'NOT_CLAIMED',
    },
    lastReviewedDate: '2026-12-29',
    applicabilityConditions:
      'Applies only to organizations within the statutory scope of AFTA directives (critical infrastructure, public bodies, accredited vendors). Exact clauses MUST be imported from official checksummed documents and independently verified.',
    certificationClaimAllowed: false,
    evidenceRequirements: [
      'Official directive document obtained from afta.gov.ir',
      'Exact 64-character SHA-256 checksum digest',
      'Independent verifier identity and verification timestamp',
    ],
    limitations:
      'UNVERIFIED: Zero AFTA clause IDs or mandatory obligations are hardcoded. Unverified entries CANNOT activate as mandatory rules or support any AFTA compliance claim.',
    mappedPlatformCapabilities: [
      'RegulatorySource starts strictly as verification_status="unverified"',
      'RegulatorySourceVerifyView enforces 64-char SHA-256 + verifier identity',
      'Policy Engine blocks unverified mandatory regulatory rules (fail-closed)',
    ],
  },
];

export const CSF_2_FUNCTION_ALIGNMENT = [
  {
    fn: 'Govern',
    labelFa: 'حاکمیت (Govern)',
    description:
      'Operational policies, separation of duties (SoD), Action Authorization Tiers 1–5, and verified regulatory source governance.',
    capability: 'Policy Engine · Compliance Registry · SoD Gates',
    status: 'Available',
  },
  {
    fn: 'Identify',
    labelFa: 'شناسایی (Identify)',
    description:
      'Canonical 6-module service registry, CMDB assets, environments, and directed service dependency impact graph.',
    capability: 'Services & Assets · Dependencies · Change Impact',
    status: 'Available',
  },
  {
    fn: 'Protect',
    labelFa: 'محافظت (Protect)',
    description:
      'Multi-tenant RBAC, sanitization review gate with FIPS 180-4 SHA-256 digests, and immutable EvidenceShare snapshots.',
    capability: 'RBAC · Sanitization Gate · EvidenceShare',
    status: 'Available',
  },
  {
    fn: 'Detect',
    labelFa: 'کشف (Detect)',
    description:
      'OTLP/webhook ingestion across 6 canonical modules, deterministic alert rules, and event correlation (distinct from causation).',
    capability: 'Telemetry · Alerts · Event Explorer',
    status: 'Available',
  },
  {
    fn: 'Respond',
    labelFa: 'پاسخ (Respond)',
    description:
      'Incident single source of truth, SOC L1/L2/L3 triage, expert collaboration, human-approved remediation, and Tier 5 hard block.',
    capability: 'Incidents · TechnicalCase · Controlled Remediation',
    status: 'Available (Dry-Run)',
  },
  {
    fn: 'Recover',
    labelFa: 'بازیابی (Recover)',
    description:
      'Independent post-action verification, rollback obligations for destructive actions, resolution approval, and runbook archiving.',
    capability: 'Action Verification · Resolution Reports · Knowledge Base',
    status: 'Available',
  },
];

export type CapabilityAvailability =
  | 'Available'
  | 'Demonstration Only'
  | 'Planned'
  | 'Requires External Integration';

export type CanonicalCapabilityStatus =
  | 'VERIFIED'
  | 'VERIFIED_WITH_LIMITATIONS'
  | 'BLOCKED'
  | 'FAILED'
  | 'DEMO_ONLY'
  | 'PLANNED';

export interface PlatformCapabilityStatusRow {
  capability: string;
  availability: CapabilityAvailability;
  canonicalStatus: CanonicalCapabilityStatus;
  detail: string;
}

export const PLATFORM_CAPABILITY_STATUSES: PlatformCapabilityStatusRow[] = [
  {
    capability: 'Incident Lifecycle & 6 Canonical Modules',
    availability: 'Available',
    canonicalStatus: 'VERIFIED_WITH_LIMITATIONS',
    detail: 'Single Incident source of truth across software, infrastructure, database, network, security, and storage_backup. PG16 runtime CI pending.',
  },
  {
    capability: 'Sanitization Gate & SHA-256 EvidenceShare',
    availability: 'Available',
    canonicalStatus: 'VERIFIED_WITH_LIMITATIONS',
    detail: 'Deterministic redaction, approval invalidation on edit, immutable EvidenceShare snapshots. Live PG16 tests pending.',
  },
  {
    capability: 'Policy Engine (Fail-Closed · 7-Stage Core Chain → 9-Stage Lifecycle)',
    availability: 'Available',
    canonicalStatus: 'VERIFIED_WITH_LIMITATIONS',
    detail: 'MET / NOT_MET / INSUFFICIENT_DATA semantics; missing evidence never evaluates as MET.',
  },
  {
    capability: 'GDPR Conditional Breach Register (Art. 33(5)/33/34)',
    availability: 'Available',
    canonicalStatus: 'BLOCKED',
    detail: 'Tri-state nullable fields with conditional 72-hour clock; initial compliance migration & PG16 CI pending.',
  },
  {
    capability: 'HyperShop Security Operations Live Playback',
    availability: 'Demonstration Only',
    canonicalStatus: 'DEMO_ONLY',
    detail: 'Deterministic synthetic 14-step scenario isolated in the Demo Sandbox — never touches production DB.',
  },
  {
    capability: 'Controlled Remediation Actions (Tier 1–5)',
    availability: 'Demonstration Only',
    canonicalStatus: 'BLOCKED',
    detail: 'Authorization and SoD engine active; execution stays in safe dry_run_completed mode; initial remediation migration pending.',
  },
  {
    capability: 'Live Firewall / EDR / IAM / Network Connectors',
    availability: 'Requires External Integration',
    canonicalStatus: 'PLANNED',
    detail: 'Disabled by default; requires customer-managed API credentials, TLS transport, and change-control sign-off.',
  },
  {
    capability: 'Official Iranian AFTA Clause Catalog',
    availability: 'Planned',
    canonicalStatus: 'BLOCKED',
    detail: 'AFTA remains UNVERIFIED pending import and independent SHA-256 verification of official afta.gov.ir directives.',
  },
  {
    capability: 'Dedicated OutboxEvent Database Migration & Live PG16 CI Verification',
    availability: 'Planned',
    canonicalStatus: 'BLOCKED',
    detail: 'Code and workflow ready; requires execution against GitHub Actions Django 5.1 + PostgreSQL 16 runner.',
  },
];
