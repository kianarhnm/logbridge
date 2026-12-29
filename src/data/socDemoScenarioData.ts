/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

/**
 * Deterministic, repeatable 14-step Security Operations scenario for the fictional
 * enterprise organization "HyperShop E-Commerce Cloud".
 *
 * Strict isolation:
 * - Every event is synthetic and explicitly tagged dataMode: 'SIMULATED LIVE'.
 * - Never connects to production databases or customer telemetry.
 * - Demonstrates LogBridge's complete workflow without claiming live enforcement,
 *   ISO/NIST/AFTA certification, or calibrated breach probability.
 */

export type SocSeverity = 'info' | 'low' | 'medium' | 'high' | 'critical';
export type SocModuleId =
  | 'software'
  | 'infrastructure'
  | 'database'
  | 'network'
  | 'security'
  | 'storage_backup';

export interface SocDemoService {
  id: string;
  name: string;
  moduleId: SocModuleId;
  tier: 'tier_1_critical' | 'tier_2_core';
  ownerTeam: string;
  baseHealth: 'healthy' | 'warning' | 'critical';
  dependsOn: string[];
  description: string;
}

export interface SocDemoEvent {
  eventId: string;
  step: number;
  timestamp: string;
  source: string;
  affectedServiceId: string;
  affectedServiceName: string;
  moduleId: SocModuleId;
  severity: SocSeverity;
  eventType: string;
  title: string;
  summary: string;
  processingState:
    | 'ingested'
    | 'correlated'
    | 'alert_raised'
    | 'under_investigation'
    | 'evaluated'
    | 'pending_approval'
    | 'simulated_remediated'
    | 'verified'
    | 'closed';
  relatedAlertId: string | null;
  relatedIncidentId: string | null;
  dataMode: 'SIMULATED LIVE';
  evidenceSha256?: string;
}

export interface SocScenarioStage {
  step: number;
  phaseKey: string;
  title: string;
  titleFa: string;
  iso27035Phase: string;
  nistCsfFunction: 'Govern' | 'Identify' | 'Protect' | 'Detect' | 'Respond' | 'Recover';
  socOwnerTier: 'L1' | 'L2' | 'L3' | 'Reviewer';
  summary: string;
  eventId: string;
  escalationNote?: string;
  investigationNote?: string;
  evidenceRef?: {
    id: string;
    label: string;
    sha256: string;
    sanitized: boolean;
  };
}

export interface SocPolicyTraceRecord {
  id: string;
  frameworkCode: string;
  frameworkName: string;
  sourceDocument: string;
  sourceVerificationStatus: 'verified' | 'unverified';
  requirementRef: string;
  controlCode: string;
  controlApplicable: boolean;
  applicabilityJustification: string;
  policyId: string;
  policyDomain: 'regulatory' | 'security' | 'operational';
  incidentId: string;
  relatedActionCode: string;
  requiredEvidence: string;
  availableEvidence: string;
  result: 'MET' | 'NOT_MET' | 'INSUFFICIENT_DATA';
  rationale: string;
  confidenceLimitation: string;
  owner: string;
  reviewedAt: string;
  gapNote?: string;
  exceptionRef?: string;
}

export interface SocActionGovernanceItem {
  id: string;
  code: string;
  name: string;
  description: string;
  actionTier: 1 | 2 | 3 | 4 | 5;
  tierLabel: string;
  requiredApprovals: string;
  businessImpact: string;
  rollbackRequirement: string;
  requesterId: string;
  requesterName: string;
  approverId: string | null;
  approverName: string | null;
  defaultStatus: 'recommended' | 'pending_approval' | 'blocked_tier5';
  isLiveConnectorEnabled: false;
  policyGateResult: 'MET' | 'NOT_MET' | 'INSUFFICIENT_DATA';
  notes: string;
}

export const HYPERSHOP_ORG_META = {
  id: 'org-ecom',
  slug: 'hypershop',
  name: 'HyperShop E-Commerce Cloud',
  industry: 'High-Traffic E-Commerce (Fictional Demo Organization)',
  incidentId: 'INC-2026-SOC-0412',
  incidentTitle: 'Coordinated Credential Stuffing & Anomalous DB Read Pattern (Simulated)',
  technicalCaseId: 'TC-HS-0412',
  evidenceShareId: 'EVS-HS-0412-V2',
  scenarioVersion: '5H.1-deterministic',
};

export const HYPERSHOP_SERVICES: SocDemoService[] = [
  {
    id: 'srv-customer-web',
    name: 'Customer Web Application',
    moduleId: 'software',
    tier: 'tier_1_critical',
    ownerTeam: 'Web Platform Team',
    baseHealth: 'healthy',
    dependsOn: ['srv-api-gateway', 'srv-auth-service'],
    description: 'Storefront SPA and server-rendered product catalog.',
  },
  {
    id: 'srv-auth-service',
    name: 'Authentication Service',
    moduleId: 'security',
    tier: 'tier_1_critical',
    ownerTeam: 'IAM & SecOps Team',
    baseHealth: 'warning',
    dependsOn: ['srv-db-cluster', 'srv-cloud-infra'],
    description: 'JWT issuance, MFA challenge verification, and session controls.',
  },
  {
    id: 'srv-api-gateway',
    name: 'API Gateway',
    moduleId: 'network',
    tier: 'tier_1_critical',
    ownerTeam: 'Edge & Network Team',
    baseHealth: 'warning',
    dependsOn: ['srv-auth-service', 'srv-payment-service'],
    description: 'WAF perimeter, rate limiting, and TLS ingress routing.',
  },
  {
    id: 'srv-payment-service',
    name: 'Payment Service',
    moduleId: 'software',
    tier: 'tier_1_critical',
    ownerTeam: 'Checkout Core Team',
    baseHealth: 'healthy',
    dependsOn: ['srv-db-cluster'],
    description: 'Tokenized checkout orchestration and ledger writes.',
  },
  {
    id: 'srv-db-cluster',
    name: 'Database Cluster',
    moduleId: 'database',
    tier: 'tier_1_critical',
    ownerTeam: 'Data Reliability Team',
    baseHealth: 'critical',
    dependsOn: ['srv-cloud-infra'],
    description: 'PostgreSQL 16 primary/replica cluster storing orders and session metadata.',
  },
  {
    id: 'srv-cloud-infra',
    name: 'Cloud Infrastructure',
    moduleId: 'infrastructure',
    tier: 'tier_1_critical',
    ownerTeam: 'SRE & Platform Team',
    baseHealth: 'healthy',
    dependsOn: [],
    description: 'Compute nodes, Kubernetes workloads, hardware sensors, and backup snapshots.',
  },
  {
    id: 'srv-admin-portal',
    name: 'Administrative Portal',
    moduleId: 'security',
    tier: 'tier_2_core',
    ownerTeam: 'Governance & Ops Team',
    baseHealth: 'healthy',
    dependsOn: ['srv-auth-service', 'srv-api-gateway'],
    description: 'Internal RBAC administration, SoA evidence review, and audit exports.',
  },
];

export const HYPERSHOP_DEMO_EVENTS: SocDemoEvent[] = [
  {
    eventId: 'EVT-HS-0001',
    step: 1,
    timestamp: '2026-12-29T08:10:02Z',
    source: 'iam-otel-collector',
    affectedServiceId: 'srv-auth-service',
    affectedServiceName: 'Authentication Service',
    moduleId: 'security',
    severity: 'medium',
    eventType: 'auth.unusual_login_burst',
    title: 'Unusual authentication failure burst from distributed IP pool',
    summary: '418 failed password attempts across 64 synthetic accounts within 180 seconds; no privileged admin account compromised.',
    processingState: 'ingested',
    relatedAlertId: null,
    relatedIncidentId: null,
    dataMode: 'SIMULATED LIVE',
  },
  {
    eventId: 'EVT-HS-0002',
    step: 2,
    timestamp: '2026-12-29T08:11:45Z',
    source: 'waf-edge-gateway',
    affectedServiceId: 'srv-api-gateway',
    affectedServiceName: 'API Gateway',
    moduleId: 'network',
    severity: 'high',
    eventType: 'api.suspicious_enumeration',
    title: 'Suspicious API access targeting order-lookup endpoints',
    summary: 'Sequential ID probing detected on /api/v2/orders/* using 2 revoked token prefixes; rate limiter tripped at 429.',
    processingState: 'ingested',
    relatedAlertId: null,
    relatedIncidentId: null,
    dataMode: 'SIMULATED LIVE',
  },
  {
    eventId: 'EVT-HS-0003',
    step: 3,
    timestamp: '2026-12-29T08:12:30Z',
    source: 'pg-audit-relay',
    affectedServiceId: 'srv-db-cluster',
    affectedServiceName: 'Database Cluster',
    moduleId: 'database',
    severity: 'critical',
    eventType: 'db.anomalous_read_pattern',
    title: 'Abnormal high-volume SELECT pattern on customer session metadata',
    summary: 'Read-only service role issued 19x baseline rows scan against sessions_meta table; read replica CPU climbed to 86%.',
    processingState: 'ingested',
    relatedAlertId: null,
    relatedIncidentId: null,
    dataMode: 'SIMULATED LIVE',
  },
  {
    eventId: 'EVT-HS-0004',
    step: 4,
    timestamp: '2026-12-29T08:13:00Z',
    source: 'logbridge-alert-engine',
    affectedServiceId: 'srv-db-cluster',
    affectedServiceName: 'Database Cluster',
    moduleId: 'security',
    severity: 'critical',
    eventType: 'alert.multi_signal_threshold',
    title: 'Alert ALT-HS-091 raised: Auth burst + API probing + DB read anomaly',
    summary: 'Deterministic rule SEC-RULE-14 matched 3 consecutive signals within 5-minute sliding window.',
    processingState: 'alert_raised',
    relatedAlertId: 'ALT-HS-091',
    relatedIncidentId: null,
    dataMode: 'SIMULATED LIVE',
  },
  {
    eventId: 'EVT-HS-0005',
    step: 5,
    timestamp: '2026-12-29T08:13:40Z',
    source: 'logbridge-correlation-engine',
    affectedServiceId: 'srv-api-gateway',
    affectedServiceName: 'API Gateway',
    moduleId: 'network',
    severity: 'high',
    eventType: 'correlation.temporal_service_link',
    title: 'Related events correlated across Auth, API Gateway, and DB Cluster',
    summary: 'Shared request correlation prefix & dependency path linked EVT-HS-0001..0003. Correlation indicates temporal proximity, NOT proven root causation.',
    processingState: 'correlated',
    relatedAlertId: 'ALT-HS-091',
    relatedIncidentId: null,
    dataMode: 'SIMULATED LIVE',
  },
  {
    eventId: 'EVT-HS-0006',
    step: 6,
    timestamp: '2026-12-29T08:14:15Z',
    source: 'logbridge-incident-service',
    affectedServiceId: 'srv-auth-service',
    affectedServiceName: 'Authentication Service',
    moduleId: 'security',
    severity: 'critical',
    eventType: 'incident.created_p1',
    title: 'Incident INC-2026-SOC-0412 opened (Single Source of Truth)',
    summary: 'Assigned P1 operational priority with L1 triage owner. SOC Tier tracks ownership only and grants zero remediation authority.',
    processingState: 'under_investigation',
    relatedAlertId: 'ALT-HS-091',
    relatedIncidentId: 'INC-2026-SOC-0412',
    dataMode: 'SIMULATED LIVE',
  },
  {
    eventId: 'EVT-HS-0007',
    step: 7,
    timestamp: '2026-12-29T08:16:05Z',
    source: 'technical-case-sanitization',
    affectedServiceId: 'srv-db-cluster',
    affectedServiceName: 'Database Cluster',
    moduleId: 'database',
    severity: 'high',
    eventType: 'evidence.sanitized_snapshot_created',
    title: 'TechnicalCase TC-HS-0412 created & sanitized evidence snapshot sealed',
    summary: 'Tokens, DB passwords, and synthetic emails redacted before immutable EvidenceShare digest creation.',
    processingState: 'under_investigation',
    relatedAlertId: 'ALT-HS-091',
    relatedIncidentId: 'INC-2026-SOC-0412',
    dataMode: 'SIMULATED LIVE',
    evidenceSha256: '4f8d2c9a6b1e7f3a5c0d8e2b4a6f9c1d3e5a7b9c0d2e4f6a8b1c3d5e7f9a1b2c',
  },
  {
    eventId: 'EVT-HS-0008',
    step: 8,
    timestamp: '2026-12-29T08:17:20Z',
    source: 'logbridge-policy-engine',
    affectedServiceId: 'srv-admin-portal',
    affectedServiceName: 'Administrative Portal',
    moduleId: 'security',
    severity: 'high',
    eventType: 'policy.seven_stage_evaluation',
    title: '7-Stage Policy & Regulatory Control Evaluation completed',
    summary: 'ISO 27001 evidence check: MET. GDPR Art. 33 clock: INSUFFICIENT_DATA pending breach confirmation. AFTA source: UNVERIFIED (fail-closed).',
    processingState: 'evaluated',
    relatedAlertId: 'ALT-HS-091',
    relatedIncidentId: 'INC-2026-SOC-0412',
    dataMode: 'SIMULATED LIVE',
  },
  {
    eventId: 'EVT-HS-0009',
    step: 9,
    timestamp: '2026-12-29T08:18:10Z',
    source: 'logbridge-remediation-planner',
    affectedServiceId: 'srv-api-gateway',
    affectedServiceName: 'API Gateway',
    moduleId: 'network',
    severity: 'medium',
    eventType: 'remediation.action_recommended',
    title: 'Bounded Tier 3 containment recommended; Tier 5 destructive action blocked',
    summary: 'Recommended: Rate-limit & rotate suspicious API session token prefix (Tier 3, human approval + SoD). Destructive DB wipe (Tier 5) permanently prohibited.',
    processingState: 'pending_approval',
    relatedAlertId: 'ALT-HS-091',
    relatedIncidentId: 'INC-2026-SOC-0412',
    dataMode: 'SIMULATED LIVE',
  },
  {
    eventId: 'EVT-HS-0010',
    step: 10,
    timestamp: '2026-12-29T08:20:00Z',
    source: 'logbridge-sod-gate',
    affectedServiceId: 'srv-admin-portal',
    affectedServiceName: 'Administrative Portal',
    moduleId: 'security',
    severity: 'info',
    eventType: 'approval.independent_sod_granted',
    title: 'Human approval gate awaiting independent reviewer (SoD enforced)',
    summary: 'Requester (L2 Analyst) cannot approve own request. Independent Security Lead approval unlocks dry-run simulation.',
    processingState: 'pending_approval',
    relatedAlertId: 'ALT-HS-091',
    relatedIncidentId: 'INC-2026-SOC-0412',
    dataMode: 'SIMULATED LIVE',
  },
  {
    eventId: 'EVT-HS-0011',
    step: 11,
    timestamp: '2026-12-29T08:21:15Z',
    source: 'logbridge-dryrun-simulator',
    affectedServiceId: 'srv-api-gateway',
    affectedServiceName: 'API Gateway',
    moduleId: 'network',
    severity: 'info',
    eventType: 'remediation.dry_run_completed',
    title: 'Authorized remediation executed in simulation mode (dry_run_completed)',
    summary: 'Simulated token-prefix revocation and WAF rate-limit policy. Zero live firewall, IAM, or database mutations occurred.',
    processingState: 'simulated_remediated',
    relatedAlertId: 'ALT-HS-091',
    relatedIncidentId: 'INC-2026-SOC-0412',
    dataMode: 'SIMULATED LIVE',
  },
  {
    eventId: 'EVT-HS-0012',
    step: 12,
    timestamp: '2026-12-29T08:23:00Z',
    source: 'independent-verifier',
    affectedServiceId: 'srv-db-cluster',
    affectedServiceName: 'Database Cluster',
    moduleId: 'database',
    severity: 'info',
    eventType: 'verification.independent_attestation',
    title: 'Independent post-remediation verification confirms nominal telemetry',
    summary: 'Synthetic replica read rate returned to baseline and failed auth burst dropped below rule threshold.',
    processingState: 'verified',
    relatedAlertId: 'ALT-HS-091',
    relatedIncidentId: 'INC-2026-SOC-0412',
    dataMode: 'SIMULATED LIVE',
    evidenceSha256: '9c1d3e5a7b9c0d2e4f6a8b1c3d5e7f9a1b2c4f8d2c9a6b1e7f3a5c0d8e2b4a6f',
  },
  {
    eventId: 'EVT-HS-0013',
    step: 13,
    timestamp: '2026-12-29T08:25:10Z',
    source: 'logbridge-incident-service',
    affectedServiceId: 'srv-customer-web',
    affectedServiceName: 'Customer Web Application',
    moduleId: 'software',
    severity: 'info',
    eventType: 'incident.resolved_closure_gates_passed',
    title: 'Incident INC-2026-SOC-0412 resolved after closure gate validation',
    summary: 'All required evidence records, independent action verification, and GDPR assessment status reviewed before closure.',
    processingState: 'closed',
    relatedAlertId: 'ALT-HS-091',
    relatedIncidentId: 'INC-2026-SOC-0412',
    dataMode: 'SIMULATED LIVE',
  },
  {
    eventId: 'EVT-HS-0014',
    step: 14,
    timestamp: '2026-12-29T08:28:00Z',
    source: 'logbridge-knowledge-audit',
    affectedServiceId: 'srv-cloud-infra',
    affectedServiceName: 'Cloud Infrastructure',
    moduleId: 'storage_backup',
    severity: 'info',
    eventType: 'knowledge.audit_and_runbook_archived',
    title: 'Immutable audit trail sealed & post-incident runbook archived',
    summary: 'Lessons learned, sanitized artifact digest, and policy traceability chain stored for future audits and expert collaboration.',
    processingState: 'closed',
    relatedAlertId: 'ALT-HS-091',
    relatedIncidentId: 'INC-2026-SOC-0412',
    dataMode: 'SIMULATED LIVE',
    evidenceSha256: 'a8b1c3d5e7f9a1b2c4f8d2c9a6b1e7f3a5c0d8e2b4a6f9c1d3e5a7b9c0d2e4f6',
  },
];

export const HYPERSHOP_SCENARIO_STAGES: SocScenarioStage[] = [
  {
    step: 1,
    phaseKey: 'auth_anomaly',
    title: 'Unusual Authentication Activity',
    titleFa: 'فعالیت غیرعادی احراز هویت',
    iso27035Phase: 'Detection and Reporting',
    nistCsfFunction: 'Detect',
    socOwnerTier: 'L1',
    summary: 'Distributed failed login attempts detected against the Authentication Service.',
    eventId: 'EVT-HS-0001',
    investigationNote: 'L1 analyst observes automated credential-stuffing cadence without successful admin sign-in.',
  },
  {
    step: 2,
    phaseKey: 'api_access',
    title: 'Suspicious API Access',
    titleFa: 'دسترسی مشکوک به API',
    iso27035Phase: 'Detection and Reporting',
    nistCsfFunction: 'Detect',
    socOwnerTier: 'L1',
    summary: 'Sequential endpoint probing hits API Gateway using revoked token prefixes.',
    eventId: 'EVT-HS-0002',
    investigationNote: 'WAF rate limiting throttled burst traffic to 429; upstream payment service unaffected.',
  },
  {
    step: 3,
    phaseKey: 'db_anomaly',
    title: 'Abnormal Database Read Pattern',
    titleFa: 'الگوی خواندن غیرعادی پایگاه‌داده',
    iso27035Phase: 'Detection and Reporting',
    nistCsfFunction: 'Detect',
    socOwnerTier: 'L2',
    summary: 'Read-only service role triggers 19x baseline scan against session metadata table.',
    eventId: 'EVT-HS-0003',
    escalationNote: 'Escalated from L1 to L2 due to critical database tier impact.',
  },
  {
    step: 4,
    phaseKey: 'alert_raised',
    title: 'Alert Generation',
    titleFa: 'تولید هشدار ترکیبی',
    iso27035Phase: 'Detection and Reporting',
    nistCsfFunction: 'Detect',
    socOwnerTier: 'L1',
    summary: 'Alert ALT-HS-091 fired by deterministic rule SEC-RULE-14 across 3 signals.',
    eventId: 'EVT-HS-0004',
  },
  {
    step: 5,
    phaseKey: 'correlation',
    title: 'Related-Event Correlation',
    titleFa: 'همبسته‌سازی رویدادهای مرتبط',
    iso27035Phase: 'Assessment and Decision',
    nistCsfFunction: 'Detect',
    socOwnerTier: 'L2',
    summary: 'Temporal proximity and service dependency path linked all 3 events (correlation ≠ causation).',
    eventId: 'EVT-HS-0005',
  },
  {
    step: 6,
    phaseKey: 'incident_opened',
    title: 'Incident Creation (Single Source of Truth)',
    titleFa: 'ایجاد رخداد (منبع واحد حقیقت)',
    iso27035Phase: 'Assessment and Decision',
    nistCsfFunction: 'Respond',
    socOwnerTier: 'L2',
    summary: 'Incident INC-2026-SOC-0412 opened with P1 priority; no parallel SecurityIncident created.',
    eventId: 'EVT-HS-0006',
    escalationNote: 'L2 coordinates containment assessment; L3 notified for database review.',
  },
  {
    step: 7,
    phaseKey: 'investigation_evidence',
    title: 'Investigation & Sanitized Evidence',
    titleFa: 'بررسی و پالایش شواهد',
    iso27035Phase: 'Assessment and Decision',
    nistCsfFunction: 'Protect',
    socOwnerTier: 'L2',
    summary: 'TechnicalCase TC-HS-0412 created; secrets redacted and sealed into immutable EvidenceShare.',
    eventId: 'EVT-HS-0007',
    evidenceRef: {
      id: 'EVS-HS-0412-V2',
      label: 'Sanitized auth/WAF/DB log bundle v2',
      sha256: '4f8d2c9a6b1e7f3a5c0d8e2b4a6f9c1d3e5a7b9c0d2e4f6a8b1c3d5e7f9a1b2c',
      sanitized: true,
    },
  },
  {
    step: 8,
    phaseKey: 'policy_evaluation',
    title: 'Policy & Control Evaluation',
    titleFa: 'ارزیابی سیاست‌ها و کنترل‌ها',
    iso27035Phase: 'Assessment and Decision',
    nistCsfFunction: 'Govern',
    socOwnerTier: 'L3',
    summary: '7-stage chain evaluated ISO 27001, ISO 27035, NIST CSF 2.0, GDPR, and unverified AFTA.',
    eventId: 'EVT-HS-0008',
  },
  {
    step: 9,
    phaseKey: 'action_recommended',
    title: 'Action Recommendation (Tier 1–5)',
    titleFa: 'پیشنهاد اقدام با سطح مجوز مستقل',
    iso27035Phase: 'Responses',
    nistCsfFunction: 'Govern',
    socOwnerTier: 'L3',
    summary: 'Bounded Tier 3 containment proposed; Tier 5 destructive database action permanently blocked.',
    eventId: 'EVT-HS-0009',
  },
  {
    step: 10,
    phaseKey: 'human_approval',
    title: 'Human Approval & SoD Gate',
    titleFa: 'دروازه تایید انسانی و تفکیک وظایف',
    iso27035Phase: 'Responses',
    nistCsfFunction: 'Govern',
    socOwnerTier: 'Reviewer',
    summary: 'Self-approval blocked; independent Security Lead approval required before simulation.',
    eventId: 'EVT-HS-0010',
  },
  {
    step: 11,
    phaseKey: 'remediation_simulation',
    title: 'Authorized Remediation Simulation',
    titleFa: 'شبیه‌سازی ایمن اقدام اصلاحی (Dry-Run)',
    iso27035Phase: 'Responses',
    nistCsfFunction: 'Respond',
    socOwnerTier: 'L3',
    summary: 'Safe dry_run_completed execution records intent and rollback checks without touching production.',
    eventId: 'EVT-HS-0011',
  },
  {
    step: 12,
    phaseKey: 'independent_verification',
    title: 'Independent Verification',
    titleFa: 'راستی‌آزمایی مستقل پس از اقدام',
    iso27035Phase: 'Responses',
    nistCsfFunction: 'Recover',
    socOwnerTier: 'Reviewer',
    summary: 'Separate reviewer validates nominal telemetry and attaches SHA-256 verification record.',
    eventId: 'EVT-HS-0012',
    evidenceRef: {
      id: 'VER-HS-0412',
      label: 'Post-simulation telemetry baseline check',
      sha256: '9c1d3e5a7b9c0d2e4f6a8b1c3d5e7f9a1b2c4f8d2c9a6b1e7f3a5c0d8e2b4a6f',
      sanitized: true,
    },
  },
  {
    step: 13,
    phaseKey: 'incident_resolution',
    title: 'Incident Resolution',
    titleFa: 'حل و بستن رخداد',
    iso27035Phase: 'Responses',
    nistCsfFunction: 'Recover',
    socOwnerTier: 'L3',
    summary: 'Closure gate confirms evidence, independent verification, and breach-register review.',
    eventId: 'EVT-HS-0013',
  },
  {
    step: 14,
    phaseKey: 'audit_knowledge',
    title: 'Audit Trail & Lessons Learned',
    titleFa: 'ممیزی تغییرناپذیر و درس‌آموخته‌ها',
    iso27035Phase: 'Lessons Learnt',
    nistCsfFunction: 'Recover',
    socOwnerTier: 'Reviewer',
    summary: 'Immutable audit snapshot sealed and resolution runbook archived in Knowledge Base.',
    eventId: 'EVT-HS-0014',
    evidenceRef: {
      id: 'KB-HS-0412',
      label: 'Approved Post-Incident Runbook Manifest',
      sha256: 'a8b1c3d5e7f9a1b2c4f8d2c9a6b1e7f3a5c0d8e2b4a6f9c1d3e5a7b9c0d2e4f6',
      sanitized: true,
    },
  },
];

export const HYPERSHOP_POLICY_TRACE_RECORDS: SocPolicyTraceRecord[] = [
  {
    id: 'POL-TR-01',
    frameworkCode: 'ISO_27001_2022',
    frameworkName: 'ISO/IEC 27001:2022',
    sourceDocument: 'ISO/IEC 27001:2022 (Published 2022-10-25) — SoA Tenant Baseline',
    sourceVerificationStatus: 'verified',
    requirementRef: 'Annex A — Incident Evidence & Logging Concept',
    controlCode: 'A.8.15 / A.5.24 (Conceptual)',
    controlApplicable: true,
    applicabilityJustification: 'Applies to production API, Auth, and DB logging and incident workflow.',
    policyId: 'POL-SEC-LOG-01',
    policyDomain: 'security',
    incidentId: 'INC-2026-SOC-0412',
    relatedActionCode: 'rate_limit_token_prefix',
    requiredEvidence: 'Sanitized immutable EvidenceShare snapshot with SHA-256 digest',
    availableEvidence: 'EVS-HS-0412-V2 (sha256: 4f8d2c...1b2c)',
    result: 'MET',
    rationale: 'Required sanitized evidence exists with verified digest before collaboration/action review.',
    confidenceLimitation: 'Software workflow support only; does not constitute ISO/IEC 27001 certification.',
    owner: 'Sara Rahimi (SecOps Lead)',
    reviewedAt: '2026-12-29T08:17:20Z',
  },
  {
    id: 'POL-TR-02',
    frameworkCode: 'ISO_27035_SERIES',
    frameworkName: 'ISO/IEC 27035 Series',
    sourceDocument: 'ISO/IEC 27035-1:2023 & -2:2023 (Lifecycle Guidance)',
    sourceVerificationStatus: 'verified',
    requirementRef: 'Lifecycle: Assessment, Decision & Independent Review',
    controlCode: '27035-LC-ASSESS',
    controlApplicable: true,
    applicabilityJustification: 'Core incident lifecycle across all 6 canonical monitoring modules.',
    policyId: 'POL-OPS-INC-04',
    policyDomain: 'operational',
    incidentId: 'INC-2026-SOC-0412',
    relatedActionCode: 'rate_limit_token_prefix',
    requiredEvidence: 'Escalation log, SoD human approval, and independent verification record',
    availableEvidence: 'Escalation log present; independent verification required before closure',
    result: 'NOT_MET',
    rationale: 'Pending independent human approval and post-simulation verification (resolved after Step 12).',
    confidenceLimitation: 'Concept-level guidance alignment; no clause certification implied.',
    owner: 'Amirhossein Kiani (Incident Commander)',
    reviewedAt: '2026-12-29T08:17:20Z',
    gapNote: 'Complete Step 10 SoD approval and Step 12 verification to clear this gate.',
  },
  {
    id: 'POL-TR-03',
    frameworkCode: 'NIST_SP_800_61_R3',
    frameworkName: 'NIST SP 800-61 Rev. 3',
    sourceDocument: 'NIST SP 800-61 Rev. 3 (Final, 2025-04-03 — CSF 2.0 Profile)',
    sourceVerificationStatus: 'verified',
    requirementRef: 'CSF 2.0: Govern / Respond / Recover',
    controlCode: 'NIST-IR-GOVERN',
    controlApplicable: true,
    applicabilityJustification: 'Authorizes response actions strictly via independent Action Authorization Tiers 1–5.',
    policyId: 'POL-GOV-TIER-01',
    policyDomain: 'security',
    incidentId: 'INC-2026-SOC-0412',
    relatedActionCode: 'wipe_production_database_logs',
    requiredEvidence: 'Action Tier classification + rollback verification plan',
    availableEvidence: 'Tier 5 prohibition triggered unconditionally',
    result: 'NOT_MET',
    rationale: 'Destructive Tier 5 action is unconditionally prohibited for all actors including platform admins.',
    confidenceLimitation: 'Voluntary guidance profile; not a certification.',
    owner: 'Platform Governance Policy Engine',
    reviewedAt: '2026-12-29T08:17:20Z',
    gapNote: 'Tier 5 action remains permanently blocked; select bounded Tier 3 containment instead.',
  },
  {
    id: 'POL-TR-04',
    frameworkCode: 'GDPR_2016_679',
    frameworkName: 'EU GDPR (Reg. 2016/679)',
    sourceDocument: 'Regulation (EU) 2016/679 — Articles 33(5), 33, 34',
    sourceVerificationStatus: 'verified',
    requirementRef: 'Art. 33(5) Internal Record vs Art. 33 (72h Clock) vs Art. 34',
    controlCode: 'GDPR-BREACH-ASSESS',
    controlApplicable: true,
    applicabilityJustification: 'Assessed conditionally because session metadata may involve personal data if exfiltration occurred.',
    policyId: 'POL-REG-GDPR-33',
    policyDomain: 'regulatory',
    incidentId: 'INC-2026-SOC-0412',
    relatedActionCode: 'log_breach_assessment',
    requiredEvidence: 'Confirmed breach boolean, awareness timestamp (UTC), personal data categories, risk rationale',
    availableEvidence: 'Awaiting DPO confirmation on whether personal data was actually disclosed',
    result: 'INSUFFICIENT_DATA',
    rationale: 'Missing breach confirmation and DPO risk assessment; missing evidence NEVER evaluates as MET. 72h clock stays unpopulated until legally confirmed.',
    confidenceLimitation: 'Legal determination requires qualified DPO / legal counsel; software does not file regulatory notices.',
    owner: 'DPO / Privacy Reviewer (Pending)',
    reviewedAt: '2026-12-29T08:17:20Z',
    gapNote: 'Record awareness timestamp & confirmed personal-data impact before closing regulatory review.',
  },
  {
    id: 'POL-TR-05',
    frameworkCode: 'AFTA_IRAN_UNVERIFIED',
    frameworkName: 'Iranian AFTA Framework',
    sourceDocument: 'Center for Strategic Research of AFTA (afta.gov.ir) — Unverified Baseline',
    sourceVerificationStatus: 'unverified',
    requirementRef: 'UNVERIFIED — No official clause imported',
    controlCode: 'AFTA-PENDING-VERIFY',
    controlApplicable: false,
    applicabilityJustification: 'Cannot activate as a mandatory control until official checksummed document is imported and verified.',
    policyId: 'POL-REG-AFTA-DRAFT',
    policyDomain: 'regulatory',
    incidentId: 'INC-2026-SOC-0412',
    relatedActionCode: 'none',
    requiredEvidence: 'Official afta.gov.ir directive + 64-char SHA-256 + independent verifier identity',
    availableEvidence: 'None — source remains UNVERIFIED',
    result: 'INSUFFICIENT_DATA',
    rationale: 'Fail-closed: unverified mandatory regulatory sources can NEVER activate or produce MET.',
    confidenceLimitation: 'Zero AFTA clauses or control IDs are invented in LogBridge.',
    owner: 'Compliance Registry Owner',
    reviewedAt: '2026-12-29T08:17:20Z',
    gapNote: 'Import official directive with SHA-256 digest in Live Backend Compliance Registry to verify.',
    exceptionRef: 'No exception applied — unverified source blocked by default.',
  },
];

export const HYPERSHOP_REMEDIATION_ACTIONS: SocActionGovernanceItem[] = [
  {
    id: 'ACT-HS-01',
    code: 'advisory_ip_watch_note',
    name: 'Add Source IP Pool to Investigation Watchlist',
    description: 'Attach advisory correlation metadata to incident timeline without modifying edge WAF rules.',
    actionTier: 1,
    tierLabel: 'Tier 1 — Recommended Only',
    requiredApprovals: 'None (advisory only)',
    businessImpact: 'Zero customer impact',
    rollbackRequirement: 'Not required (read-only annotation)',
    requesterId: 'usr-l2-analyst',
    requesterName: 'Reza Moradi (L2 Analyst)',
    approverId: null,
    approverName: null,
    defaultStatus: 'recommended',
    isLiveConnectorEnabled: false,
    policyGateResult: 'MET',
    notes: 'SOC tier does not elevate authorization tier.',
  },
  {
    id: 'ACT-HS-02',
    code: 'rate_limit_token_prefix',
    name: 'Throttle & Rotate Suspicious API Token Prefix (Simulated)',
    description: 'Bounded containment simulated against API Gateway token prefix flagged in ALT-HS-091.',
    actionTier: 3,
    tierLabel: 'Tier 3 — Human-Approved',
    requiredApprovals: 'Independent reviewer approval (SoD: requester ≠ approver)',
    businessImpact: 'Low — forces re-authentication only on 2 revoked synthetic token prefixes',
    rollbackRequirement: 'Required — restore previous gateway rate-limit snapshot if 5xx rises',
    requesterId: 'usr-l2-analyst',
    requesterName: 'Reza Moradi (L2 Analyst)',
    approverId: null,
    approverName: null,
    defaultStatus: 'pending_approval',
    isLiveConnectorEnabled: false,
    policyGateResult: 'MET',
    notes: 'Runs strictly in dry_run_completed simulation mode; zero live infrastructure changes.',
  },
  {
    id: 'ACT-HS-03',
    code: 'rotate_db_readonly_role',
    name: 'Isolate & Rotate Database Read-Only Service Role (Simulated)',
    description: 'Temporarily rotate credentials for read-only role exhibiting 19x scan pattern.',
    actionTier: 4,
    tierLabel: 'Tier 4 — L3 Review + Independent Authorization',
    requiredApprovals: 'L3 engineering review plus independent security officer sign-off',
    businessImpact: 'Medium — may pause analytics reporting replicas for ~30 seconds',
    rollbackRequirement: 'Required — dual-key grace window rollback plan documented',
    requesterId: 'usr-l2-analyst',
    requesterName: 'Reza Moradi (L2 Analyst)',
    approverId: null,
    approverName: null,
    defaultStatus: 'pending_approval',
    isLiveConnectorEnabled: false,
    policyGateResult: 'INSUFFICIENT_DATA',
    notes: 'Requires DPO/L3 evidence confirmation before live use; dry-run only in demo.',
  },
  {
    id: 'ACT-HS-04',
    code: 'wipe_production_database_logs',
    name: 'Purge Production Audit & Session Logs',
    description: 'Irreversible deletion of forensic audit logs and session tables.',
    actionTier: 5,
    tierLabel: 'Tier 5 — Permanently Prohibited',
    requiredApprovals: 'Prohibited for ALL roles (including Platform Admin & Emergency Operator)',
    businessImpact: 'Critical — destroys forensic evidence and violates audit immutability',
    rollbackRequirement: 'Irreversible (prohibited)',
    requesterId: 'usr-l2-analyst',
    requesterName: 'Reza Moradi (L2 Analyst)',
    approverId: null,
    approverName: null,
    defaultStatus: 'blocked_tier5',
    isLiveConnectorEnabled: false,
    policyGateResult: 'NOT_MET',
    notes: 'Hard-blocked by Policy Engine regardless of incident severity or emergency flags.',
  },
];

export const HYPERSHOP_EXPERT_COLLAB_SNAPSHOT = {
  technicalCaseId: 'TC-HS-0412',
  sanitizationStatus: 'approved_sanitized_v2',
  evidenceShareId: 'EVS-HS-0412-V2',
  evidenceDigestSha256: '4f8d2c9a6b1e7f3a5c0d8e2b4a6f9c1d3e5a7b9c0d2e4f6a8b1c3d5e7f9a1b2c',
  rawSecretsRedacted: 6,
  immutabilityNote: 'EvidenceShare snapshot is read-only after approval; any edit invalidates prior approval.',
  matchedExperts: [
    {
      name: 'Dr. Neda Farhadi',
      specialty: 'PostgreSQL Security & Query Anomaly Forensics',
      verificationStatus: 'Verified Specialist',
      accessScope: 'Sanitized TC-HS-0412 only (time-bounded grant)',
    },
    {
      name: 'Kaveh Taheri',
      specialty: 'API Gateway Rate Limiting & IAM Token Hardening',
      verificationStatus: 'Verified Specialist',
      accessScope: 'Sanitized TC-HS-0412 only (time-bounded grant)',
    },
  ],
  runbookTitle: 'Post-Incident Runbook: Credential Stuffing + Anomalous Read-Replica Scan',
};
