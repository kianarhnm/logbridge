/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

export type Language = 'fa' | 'en';
export type Theme = 'light' | 'dark';
export type AppEnvironment = 'public' | 'organization' | 'expert' | 'admin';

export interface BilingualText {
  fa: string;
  en: string;
}

// Strict 6 Canonical Monitoring Modules (Hardware lives inside Infrastructure)
export type MonitoringModuleId =
  | 'software'
  | 'infrastructure'
  | 'database'
  | 'network'
  | 'security'
  | 'storage_backup';

// Legacy/sub-source support for documentation & telemetry payload tagging
export type MonitoringSourceCategory =
  | MonitoringModuleId
  | 'frontend'
  | 'backend'
  | 'server'
  | 'disk'
  | 'cloud'
  | 'hardware'
  | 'storage'
  | 'api';

export type TechnicalCategory =
  | MonitoringModuleId
  | 'linux'
  | 'backend'
  | 'frontend'
  | 'apis'
  | 'devops'
  | 'cloud'
  | 'architecture'
  | 'performance'
  | 'hardware'
  | 'storage'
  | 'other';

// Backward-compatible alias used in older helpers/tests
export type MainMonitoringDomain = MonitoringModuleId | 'application' | 'database_storage' | 'hardware_security';

export type UserRole =
  | 'org_owner'
  | 'org_admin'
  | 'it_operator'
  | 'software_operator'
  | 'infra_operator'
  | 'database_operator'
  | 'network_operator'
  | 'security_operator'
  | 'storage_operator'
  | 'privacy_reviewer'
  | 'viewer'
  | 'expert'
  | 'platform_admin';

export type CategoryHealthStatus = 'healthy' | 'warning' | 'critical' | 'unknown' | 'no_data';

export type IncidentSeverity = 'low' | 'medium' | 'high' | 'critical';
export type IncidentPriority = 'P1' | 'P2' | 'P3' | 'P4';

// Controlled Lifecycle States
export type IncidentLifecycleStatus =
  | 'OPEN'
  | 'ACKNOWLEDGED'
  | 'INVESTIGATING'
  | 'AWAITING_APPROVAL'
  | 'AWAITING_EXTERNAL'
  | 'RESOLVED'
  | 'CLOSED'
  | 'REOPENED';

// Backward-compatible alias
export type IncidentStatus = IncidentLifecycleStatus;

export const INCIDENT_TRANSITIONS: Record<IncidentLifecycleStatus, IncidentLifecycleStatus[]> = {
  OPEN: ['ACKNOWLEDGED', 'INVESTIGATING', 'RESOLVED'],
  ACKNOWLEDGED: ['INVESTIGATING', 'AWAITING_APPROVAL', 'RESOLVED'],
  INVESTIGATING: ['AWAITING_APPROVAL', 'AWAITING_EXTERNAL', 'RESOLVED', 'CLOSED'],
  AWAITING_APPROVAL: ['AWAITING_EXTERNAL', 'INVESTIGATING', 'RESOLVED'],
  AWAITING_EXTERNAL: ['INVESTIGATING', 'RESOLVED'],
  RESOLVED: ['CLOSED', 'REOPENED'],
  CLOSED: ['REOPENED'],
  REOPENED: ['ACKNOWLEDGED', 'INVESTIGATING', 'AWAITING_APPROVAL', 'RESOLVED'],
};

export interface IncidentTimelineEvent {
  id?: string;
  time: string;
  actor: string;
  title: BilingualText;
  detail?: BilingualText;
  type:
    | 'ingest'
    | 'policy_tripped'
    | 'alert_generated'
    | 'incident_created'
    | 'status_changed'
    | 'assigned'
    | 'sanitized'
    | 'approved'
    | 'expert_dispatched'
    | 'remediation_applied'
    | 'resolved';
}

export interface Incident {
  id: string;
  ticketNumber: string;
  title: string;
  organizationId: string;
  serviceId: string;
  serviceName: string;
  environment: 'production' | 'staging' | 'development' | 'qa';
  moduleId: MonitoringModuleId;
  category: TechnicalCategory;
  severity: IncidentSeverity;
  priority: IncidentPriority;
  status: IncidentLifecycleStatus;
  assigneeId?: string;
  assigneeName?: string;
  teamId?: string;
  affectedSystem: string;
  description: string;
  stepsTaken?: string;
  rawLogs?: string;
  sanitizedLogs?: string;
  createdAt: string;
  updatedAt: string;
  isSample?: boolean;
  expertRequestId?: string;
  correlatedEventIds?: string[];
  timeline: IncidentTimelineEvent[];
}

export interface TelemetryEvent {
  id: string;
  timestamp: string;
  severity: 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL' | 'DEBUG';
  organizationId: string;
  serviceId: string;
  environment: 'production' | 'staging' | 'development' | 'qa';
  moduleId: MonitoringModuleId;
  subComponent: string;
  host: string;
  sourceTool: string;
  message: string;
  eventId: string;
  correlationId: string;
  relatedIncidentId?: string;
  processingStatus: 'parsed' | 'evaluated' | 'redacted' | 'alert_generated';
  payload?: Record<string, unknown>;
}

export type StructuredLog = TelemetryEvent;
export type LiveLog = TelemetryEvent;

export interface CategoryMetric {
  id: string;
  moduleId: MonitoringModuleId;
  label: BilingualText;
  value: string | number;
  unit?: string;
  change?: string;
  isWarning?: boolean;
  isCritical?: boolean;
  sparkline?: number[];
  note?: BilingualText;
}

export interface PolicyExecutionRecord {
  id: string;
  timestamp: string;
  status: 'passed' | 'tripped' | 'suppressed' | 'disabled' | 'insufficient_data';
  metricValue: string;
  actionResult: string;
}

export interface CategoryPolicy {
  id: string;
  organizationId: string;
  serviceId?: string;
  moduleId: MonitoringModuleId;
  name: BilingualText;
  description: BilingualText;
  targetComponent: string;
  triggerCondition: string;
  configuredThreshold: string;
  evaluationInterval: string;
  action: BilingualText;
  notificationDestination: string;
  severity: IncidentSeverity;
  enabled: boolean;
  lastExecutionTime?: string;
  lastExecutionResult?: 'success' | 'failed' | 'tripped' | 'passed' | 'suppressed' | 'insufficient_data';
  executionHistory?: PolicyExecutionRecord[];
  executionCount: number;
  whyExists: BilingualText;
  whatItMonitors: BilingualText;
}

export type PolicyRule = CategoryPolicy;

export type AlertStatus = 'new' | 'acknowledged' | 'in_progress' | 'resolved' | 'dismissed';

export interface AlertNotification {
  id: string;
  timestamp: string;
  title: BilingualText;
  message: BilingualText;
  severity: IncidentSeverity;
  organizationId: string;
  serviceId: string;
  environment: 'production' | 'staging' | 'development' | 'qa';
  moduleId: MonitoringModuleId;
  service: string;
  incidentId?: string;
  policyId?: string;
  acknowledged: boolean;
  status: AlertStatus;
  suggestedAction: BilingualText;
}

export interface Department {
  id: string;
  organizationId: string;
  name: BilingualText;
  leadName: string;
  description: BilingualText;
}

export interface Team {
  id: string;
  organizationId: string;
  departmentId: string;
  name: BilingualText;
  allowedModules: MonitoringModuleId[];
  memberIds: string[];
  onCallSchedule: string;
}

export interface ServiceEntity {
  id: string;
  organizationId: string;
  name: string;
  slug: string;
  ownerTeamId: string;
  description: BilingualText;
  environments: ('production' | 'staging' | 'development' | 'qa')[];
  enabledModules: MonitoringModuleId[];
  health: CategoryHealthStatus;
  tier: 'tier_1_critical' | 'tier_2_core' | 'tier_3_supporting';
}

export interface Organization {
  id: string;
  slug: string;
  name: BilingualText;
  industry: BilingualText;
  planTier: 'starter' | 'growth' | 'enterprise';
  health: CategoryHealthStatus;
  onboardingCompleted: boolean;
  onboardingStep: number;
  retentionDays: number;
  defaultSanitizationMode: 'strict_redaction' | 'balanced_masking';
  requireDualApprovalForSharing: boolean;
  status: 'active' | 'suspended';
  createdAt: string;
}

export interface OrgAccessMember {
  id: string;
  organizationId: string;
  name: string;
  email: string;
  role: UserRole;
  departmentId?: string;
  teamIds: string[];
  allowedModules: MonitoringModuleId[];
  allowedServiceIds: string[];
  status: 'active' | 'invited' | 'suspended';
  lastActive: string;
  avatar: string;
}

export interface OrgInvitation {
  id: string;
  organizationId: string;
  email: string;
  role: UserRole;
  teamId?: string;
  invitedBy: string;
  invitedAt: string;
  status: 'pending' | 'accepted' | 'revoked';
}

export interface IntegrationConnector {
  id: string;
  organizationId: string;
  name: string;
  provider: 'Sentry' | 'Prometheus' | 'Zabbix' | 'Datadog' | 'Slack' | 'Webhook' | 'PagerDuty' | 'Kubernetes' | 'PostgreSQL';
  moduleId: MonitoringModuleId;
  category: 'Telemetry Ingestion' | 'Alerting' | 'Incident Sync';
  status: 'connected_demo' | 'degraded_demo' | 'disconnected';
  eventsPerMin: number;
  lastSync: string;
  endpointMasked: string;
  notes: BilingualText;
}

export interface DetectedSensitiveEntity {
  id?: string;
  type: string;
  matchedText: string;
  maskedWith: string;
  reason: BilingualText;
}

export interface SanitizedArtifact {
  id: string;
  incidentId: string;
  organizationId: string;
  version: number;
  contentDigest: string;
  rawSnapshot: string;
  sanitizedText: string;
  detectedEntities: DetectedSensitiveEntity[];
  approvalStatus: 'draft' | 'approved' | 'invalidated';
  dirtySinceApproval: boolean;
  approvedBy?: string;
  approvedAt?: string;
  sharingScope: 'matched_experts' | 'single_expert' | 'internal_only';
  expiresAt: string;
  updatedAt: string;
}

export type ExpertRequestSharingStatus =
  | 'draft'
  | 'pending_sanitization_approval'
  | 'approved_for_sharing'
  | 'proposals_received'
  | 'in_collaboration'
  | 'resolved'
  | 'closed';

export interface ExpertRequest {
  id: string;
  requestId: string;
  incidentId: string;
  incidentTicket: string;
  incidentTitle: string;
  organizationId: string;
  organizationName: string;
  organizationIndustry: string;
  moduleId: MonitoringModuleId;
  technicalDomain: TechnicalCategory;
  requiredSkills: string[];
  severity: IncidentSeverity;
  priority: IncidentPriority;
  problemDescription: string;
  sanitizedArtifactId: string;
  sanitizedEvidence: string;
  sanitizedVersion: number;
  actionsTaken: string;
  expectedOutcome: string;
  budgetPreference: string;
  status: ExpertRequestSharingStatus;
  createdAt: string;
  proposalsCount: number;
  selectedProposalId?: string;
  sanitizationApproved: boolean;
  approvedBy?: string;
  approvedAt?: string;
  expiresAt: string;
}

export interface ExpertProposal {
  id: string;
  requestId: string;
  incidentTicket: string;
  caseTitle: string;
  expertId: string;
  expertName: string;
  expertAvatar: string;
  expertTitle: BilingualText;
  proposedRate: string;
  estimatedHours: string;
  coverNote: BilingualText;
  proposedApproach: BilingualText;
  status: 'submitted' | 'accepted' | 'declined' | 'withdrawn';
  submittedAt: string;
}

export interface CollaborationMessage {
  id: string;
  projectId: string;
  senderRole: 'organization' | 'expert' | 'system';
  senderId: string;
  senderName: string;
  timestamp: string;
  text: string;
  codeSnippet?: string;
  attachmentName?: string;
  isSanitized: boolean;
}

export interface ResolutionReport {
  id: string;
  projectId: string;
  incidentId: string;
  submittedByExpertId: string;
  submittedByExpertName: string;
  submittedAt: string;
  rootCauseSummary: string;
  remediationSteps: string;
  verificationEvidence: string;
  preventionRecommendations: string;
  status: 'submitted' | 'approved' | 'changes_requested';
  reviewedBy?: string;
  reviewedAt?: string;
  reviewComment?: string;
  knowledgeArticleId?: string;
}

export interface CollaborationProject {
  id: string;
  requestId: string;
  incidentId: string;
  incidentTicket: string;
  title: string;
  organizationId: string;
  organizationName: string;
  organizationIndustry: string;
  expertId: string;
  expertName: string;
  expertAvatar: string;
  status: 'in_collaboration' | 'report_submitted' | 'pending_verification' | 'resolved';
  agreedRate: string;
  milestones: { id: string; title: BilingualText; completed: boolean }[];
  messages: CollaborationMessage[];
  attachments: { id: string; name: string; uploadedBy: string; size: string; sanitizedVerified: boolean; uploadedAt: string }[];
  startedAt: string;
  resolvedAt?: string;
  resolutionReportId?: string;
}

export interface KnowledgeArticle {
  id: string;
  organizationId: string;
  incidentId?: string;
  incidentTicket?: string;
  moduleId: MonitoringModuleId;
  title: BilingualText;
  summary: BilingualText;
  rootCause: string;
  resolutionPlaybook: string;
  preventionChecklist: string[];
  tags: string[];
  authorName: string;
  sourceType: 'expert_resolution' | 'internal_postmortem';
  createdAt: string;
  updatedAt: string;
  visibility: 'organization' | 'team';
}

export type ExpertVerificationStatus = 'pending' | 'verified' | 'rejected' | 'suspended';

export interface ExpertSkillEntry {
  id: string;
  name: string;
  moduleId: MonitoringModuleId;
  years: number;
  level: 'advanced' | 'principal' | 'architect';
}

export interface ExpertEmploymentEntry {
  id: string;
  company: string;
  role: string;
  period: string;
  highlights: string;
}

export interface ExpertCredential {
  id: string;
  title: string;
  issuer: string;
  year: string;
  credentialCode: string;
  status: ExpertVerificationStatus;
}

export interface Expert {
  id: string;
  accountId: string;
  name: string;
  title: BilingualText;
  avatar: string;
  rating: number;
  reviewCount: number;
  hourlyRate: string;
  modules: MonitoringModuleId[];
  domains: TechnicalCategory[];
  skills: string[];
  skillEntries: ExpertSkillEntry[];
  employmentHistory: ExpertEmploymentEntry[];
  credentialEntries: ExpertCredential[];
  bio: BilingualText;
  certifications: string[];
  completedCases: number;
  availability: BilingualText;
  availableNow: boolean;
  verificationStatus: ExpertVerificationStatus;
  verified: boolean;
  ndaAccepted: boolean;
  joinedAt: string;
}

export interface ExpertReview {
  id: string;
  expertId: string;
  organizationName: string;
  incidentTicket: string;
  rating: number;
  comment: BilingualText;
  createdAt: string;
}

export interface ExpertEarningRecord {
  id: string;
  expertId: string;
  projectId: string;
  incidentTicket: string;
  organizationName: string;
  amountLabel: string;
  hoursLogged: number;
  status: 'settled_demo' | 'pending_approval_demo' | 'in_escrow_demo';
  date: string;
}

export interface NotificationItem {
  id: string;
  recipientScope: 'organization' | 'expert' | 'admin';
  organizationId?: string;
  expertId?: string;
  title: BilingualText;
  body: BilingualText;
  severity: 'info' | 'warning' | 'critical' | 'success';
  linkTo: string;
  read: boolean;
  createdAt: string;
}

export interface PlatformDispute {
  id: string;
  projectId: string;
  incidentTicket: string;
  organizationId: string;
  organizationName: string;
  expertId: string;
  expertName: string;
  reason: BilingualText;
  status: 'open' | 'under_investigation' | 'resolved';
  openedBy: 'organization' | 'expert';
  openedAt: string;
  resolutionDecision?: string;
}

export interface PlatformAuditEvent {
  id: string;
  timestamp: string;
  actorName: string;
  actorRole: string;
  environment: AppEnvironment;
  organizationId?: string;
  action: string;
  target: string;
  severity: 'info' | 'warning' | 'security';
  detail: string;
}

export interface SupportAccessSession {
  id: string;
  adminName: string;
  targetOrganizationId: string;
  targetOrganizationName: string;
  reason: string;
  consentedByOrgAdmin: string;
  grantedAt: string;
  expiresAt: string;
  active: boolean;
}

export interface PlatformConfig {
  requireManualExpertVerification: boolean;
  maxArtifactExpiryHours: number;
  defaultCommissionPercent: number;
  maintenanceBannerEnabled: boolean;
  maintenanceBannerText: BilingualText;
  strictSanitizationMandatory: boolean;
}

export interface SubscriptionInvoice {
  id: string;
  organizationId: string;
  period: string;
  planName: string;
  amount: string;
  status: 'paid_demo' | 'upcoming_demo';
  issuedAt: string;
}

export interface OrgMembership {
  organizationId: string;
  organizationSlug: string;
  organizationName: BilingualText;
  role: UserRole;
  allowedModules: MonitoringModuleId[];
  allowedServiceIds: string[];
}

export interface DemoAccount {
  id: string;
  name: string;
  email: string;
  avatar: string;
  tagline: BilingualText;
  environments: AppEnvironment[];
  orgMemberships: OrgMembership[];
  expertProfileId?: string;
  isPlatformAdmin?: boolean;
}

// Public Documentation Interfaces (preserved cleanly from Phase 1 / Phase 2 docs)
export interface QuestionEvaluation {
  id: number;
  question: BilingualText;
  shortAnswer: BilingualText;
  detailedExplanation: BilingualText;
  reasoning: BilingualText;
  currentAssumptions: BilingualText;
  neededEvidence: BilingualText;
  statusLabel: 'hypothesis' | 'requires_validation' | 'proposed' | 'evidence_needed';
}

export interface ArchitectureComponent {
  id: string;
  number: number;
  name: BilingualText;
  role: BilingualText;
  responsibilities: { fa: string[]; en: string[] };
  inputs: { fa: string[]; en: string[] };
  outputs: { fa: string[]; en: string[] };
  relationships: BilingualText;
  failureBehavior?: BilingualText;
  status: 'implemented_phase1' | 'conceptual_phase1' | 'future_phase';
}

export interface DetailedDocumentationItem {
  id: string;
  title: BilingualText;
  subtitle?: BilingualText;
  badge?: { fa: string; en: string; type: 'implemented' | 'conceptual' | 'validation' | 'hypothesis' | 'deferred' };
  definition: BilingualText;
  purpose: BilingualText;
  problemAddressed: BilingualText;
  components: { fa: string[]; en: string[] };
  workflow: { fa: string[]; en: string[] };
  inputs: { fa: string[]; en: string[] };
  processing: { fa: string[]; en: string[] };
  outputs: { fa: string[]; en: string[] };
  implementationApproach: BilingualText;
  executionProcess: BilingualText;
  relationships: BilingualText;
  requirements: { fa: string[]; en: string[] };
  validation: BilingualText;
  currentStatus: BilingualText;
}

export interface WorkflowNode {
  id: string;
  order: number;
  name: BilingualText;
  shortRole: BilingualText;
  detailedDesc: BilingualText;
  privacyLevel: 'private' | 'sanitized_sharable' | 'internal_system';
  privateItems?: { fa: string[]; en: string[] };
  sharableItems?: { fa: string[]; en: string[] };
}

export interface DocumentationDetailItem {
  id: string;
  groupId: 'A' | 'B' | 'C' | 'D' | 'E' | 'F' | 'G' | 'H' | 'I' | 'J';
  itemNumber: number;
  title: BilingualText;
  summary: BilingualText;
  available: boolean;
  introduction: BilingualText;
  definition: BilingualText;
  whyExists: BilingualText;
  problemAddressed: BilingualText;
  mainComponents: { fa: string[]; en: string[] };
  howItWorks: BilingualText;
  stepByStepProcess: { fa: string[]; en: string[] };
  inputs: { fa: string[]; en: string[] };
  processingLogic: { fa: string[]; en: string[] };
  outputs: { fa: string[]; en: string[] };
  relationships: BilingualText;
  realisticExample: BilingualText;
  implementationApproach: BilingualText;
  evaluationMethod: BilingualText;
  whatHappensBefore?: BilingualText;
  whatHappensAfter?: BilingualText;
}

export interface PageHelpContent {
  pageKey: string;
  title: BilingualText;
  purpose: BilingualText;
  targetUsers: BilingualText;
  displayedInformation: { fa: string[]; en: string[] };
  allowedActions: { fa: string[]; en: string[] };
  relationshipToLogBridge: BilingualText;
}
