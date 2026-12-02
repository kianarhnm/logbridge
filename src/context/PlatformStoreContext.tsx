/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { createContext, useContext, useEffect, useState } from 'react';
import {
  AlertNotification,
  AlertStatus,
  CategoryMetric,
  CategoryPolicy,
  CollaborationProject,
  DemoAccount,
  Department,
  Expert,
  ExpertEarningRecord,
  ExpertProposal,
  ExpertRequest,
  ExpertReview,
  ExpertVerificationStatus,
  Incident,
  IncidentLifecycleStatus,
  IncidentPriority,
  IncidentSeverity,
  INCIDENT_TRANSITIONS,
  IntegrationConnector,
  KnowledgeArticle,
  MonitoringModuleId,
  NotificationItem,
  OrgAccessMember,
  Organization,
  OrgInvitation,
  PlatformAuditEvent,
  PlatformConfig,
  PlatformDispute,
  ResolutionReport,
  SanitizedArtifact,
  ServiceEntity,
  SubscriptionInvoice,
  SupportAccessSession,
  Team,
  TelemetryEvent,
  UserRole,
} from '../types';
import {
  SEED_ALERTS,
  SEED_ARTIFACTS,
  SEED_AUDIT_EVENTS,
  SEED_COLLABORATION_PROJECTS,
  SEED_DEMO_ACCOUNTS,
  SEED_DEPARTMENTS,
  SEED_DISPUTES,
  SEED_EXPERT_EARNINGS,
  SEED_EXPERT_REQUESTS,
  SEED_EXPERT_REVIEWS,
  SEED_EXPERTS,
  SEED_INCIDENTS,
  SEED_INTEGRATIONS,
  SEED_INVOICES,
  SEED_KNOWLEDGE_ARTICLES,
  SEED_LOGS,
  SEED_MEMBERS,
  SEED_METRICS,
  SEED_NOTIFICATIONS,
  SEED_ORGANIZATIONS,
  SEED_PLATFORM_CONFIG,
  SEED_POLICIES,
  SEED_PROPOSALS,
  SEED_RESOLUTION_REPORTS,
  SEED_SERVICES,
  SEED_SUPPORT_SESSIONS,
  SEED_TEAMS,
  SEED_INVITATIONS,
} from '../demo/seedData';
import { loadFromStorage, saveToStorage, STORAGE_KEYS } from '../services/storageService';
import { evaluatePolicyEngine, PolicyEvaluationResult } from '../services/policyService';
import {
  applyManualRedactionEdit,
  buildVersionedArtifact,
} from '../services/sanitizationService';
import { getDefaultModulesForRole } from '../services/rbacService';

export interface StoreSnapshot {
  organizations: Organization[];
  departments: Department[];
  teams: Team[];
  services: ServiceEntity[];
  metrics: CategoryMetric[];
  policies: CategoryPolicy[];
  alerts: AlertNotification[];
  logs: TelemetryEvent[];
  artifacts: SanitizedArtifact[];
  incidents: Incident[];
  experts: Expert[];
  expertRequests: ExpertRequest[];
  proposals: ExpertProposal[];
  projects: CollaborationProject[];
  resolutionReports: ResolutionReport[];
  knowledgeArticles: KnowledgeArticle[];
  members: OrgAccessMember[];
  invitations: OrgInvitation[];
  integrations: IntegrationConnector[];
  expertReviews: ExpertReview[];
  expertEarnings: ExpertEarningRecord[];
  notifications: NotificationItem[];
  disputes: PlatformDispute[];
  auditEvents: PlatformAuditEvent[];
  supportSessions: SupportAccessSession[];
  platformConfig: PlatformConfig;
  invoices: SubscriptionInvoice[];
  demoAccounts: DemoAccount[];
}

function createInitialSnapshot(): StoreSnapshot {
  return {
    organizations: SEED_ORGANIZATIONS,
    departments: SEED_DEPARTMENTS,
    teams: SEED_TEAMS,
    services: SEED_SERVICES,
    metrics: SEED_METRICS,
    policies: SEED_POLICIES,
    alerts: SEED_ALERTS,
    logs: SEED_LOGS,
    artifacts: SEED_ARTIFACTS,
    incidents: SEED_INCIDENTS,
    experts: SEED_EXPERTS,
    expertRequests: SEED_EXPERT_REQUESTS,
    proposals: SEED_PROPOSALS,
    projects: SEED_COLLABORATION_PROJECTS,
    resolutionReports: SEED_RESOLUTION_REPORTS,
    knowledgeArticles: SEED_KNOWLEDGE_ARTICLES,
    members: SEED_MEMBERS,
    invitations: SEED_INVITATIONS,
    integrations: SEED_INTEGRATIONS,
    expertReviews: SEED_EXPERT_REVIEWS,
    expertEarnings: SEED_EXPERT_EARNINGS,
    notifications: SEED_NOTIFICATIONS,
    disputes: SEED_DISPUTES,
    auditEvents: SEED_AUDIT_EVENTS,
    supportSessions: SEED_SUPPORT_SESSIONS,
    platformConfig: SEED_PLATFORM_CONFIG,
    invoices: SEED_INVOICES,
    demoAccounts: SEED_DEMO_ACCOUNTS,
  };
}

interface PlatformStoreContextValue extends StoreSnapshot {
  isStreamPaused: boolean;
  setIsStreamPaused: (paused: boolean) => void;
  resetDemoSnapshot: () => void;

  // Onboarding & Org Setup
  updateOnboardingProgress: (orgId: string, step: number, completed?: boolean) => void;
  updateOrganizationSettings: (orgId: string, patch: Partial<Organization>) => void;
  createService: (input: Omit<ServiceEntity, 'id' | 'slug' | 'health'>) => ServiceEntity;
  toggleServiceModule: (serviceId: string, moduleId: MonitoringModuleId) => void;
  createDepartment: (input: Omit<Department, 'id'>) => void;
  createTeam: (input: Omit<Team, 'id'>) => void;
  inviteMember: (orgId: string, email: string, role: UserRole, teamId?: string, actor?: string) => void;
  updateMemberRole: (memberId: string, role: UserRole) => void;
  toggleIntegrationStatus: (integrationId: string) => void;

  // Telemetry, Policy Engine, Alerts, Incidents
  evaluatePolicy: (policyId: string, orgId: string) => PolicyEvaluationResult | null;
  togglePolicy: (policyId: string) => void;
  createPolicy: (input: Omit<CategoryPolicy, 'id' | 'executionCount'>) => CategoryPolicy;
  updateAlertStatus: (alertId: string, status: AlertStatus) => void;
  createIncident: (input: {
    organizationId: string;
    serviceId: string;
    environment: Incident['environment'];
    moduleId: MonitoringModuleId;
    title: string;
    severity: IncidentSeverity;
    priority: IncidentPriority;
    affectedSystem: string;
    description: string;
    stepsTaken?: string;
    rawLogs?: string;
    correlatedEventIds?: string[];
    actorName: string;
  }) => Incident;
  transitionIncidentStatus: (
    incidentId: string,
    nextStatus: IncidentLifecycleStatus,
    actorName: string,
    note?: string
  ) => { ok: boolean; reason?: string };
  assignIncident: (incidentId: string, assigneeId: string, assigneeName: string, actorName: string) => void;

  // Privacy & Sanitization Workflow (D)
  createOrUpdateArtifactFromIncident: (
    incidentId: string,
    rawInput: string,
    sharingScope?: SanitizedArtifact['sharingScope']
  ) => SanitizedArtifact | null;
  editSanitizedArtifactText: (artifactId: string, editedText: string, actorName: string) => SanitizedArtifact | null;
  approveSanitizedArtifact: (artifactId: string, approverName: string, sharingScope?: SanitizedArtifact['sharingScope']) => void;

  // Expert Requests, Proposals & Scoped Collaboration (E)
  createExpertRequest: (input: {
    incidentId: string;
    artifactId: string;
    requiredSkills: string[];
    expectedOutcome: string;
    budgetPreference: string;
    actorName: string;
  }) => { ok: boolean; request?: ExpertRequest; error?: string };
  publishApprovedExpertRequest: (requestId: string, approverName: string) => { ok: boolean; error?: string };
  submitExpertProposal: (input: {
    requestId: string;
    expertId: string;
    proposedRate: string;
    estimatedHours: string;
    coverNote: string;
    proposedApproach: string;
  }) => ExpertProposal | null;
  acceptExpertProposal: (proposalId: string, actorName: string) => CollaborationProject | null;
  sendCollaborationMessage: (
    projectId: string,
    senderRole: 'organization' | 'expert',
    senderId: string,
    senderName: string,
    text: string,
    codeSnippet?: string,
    attachmentName?: string
  ) => void;
  toggleMilestone: (projectId: string, milestoneId: string) => void;

  // Resolution Reports & Knowledge Base (F)
  submitResolutionReport: (input: {
    projectId: string;
    expertId: string;
    expertName: string;
    rootCauseSummary: string;
    remediationSteps: string;
    verificationEvidence: string;
    preventionRecommendations: string;
  }) => ResolutionReport | null;
  reviewResolutionReport: (
    reportId: string,
    decision: 'approved' | 'changes_requested',
    reviewerName: string,
    comment?: string
  ) => KnowledgeArticle | null;
  createKnowledgeArticle: (input: Omit<KnowledgeArticle, 'id' | 'createdAt' | 'updatedAt'>) => KnowledgeArticle;

  // Expert Profile Management
  updateExpertProfile: (expertId: string, patch: Partial<Expert>) => void;

  // Notifications
  markNotificationRead: (id: string) => void;

  // Platform Admin Operations
  verifyExpertStatus: (expertId: string, status: ExpertVerificationStatus, adminName: string) => void;
  updateDisputeStatus: (disputeId: string, status: PlatformDispute['status'], decision: string, adminName: string) => void;
  toggleSupportSession: (sessionId: string, active: boolean, adminName: string) => void;
  requestSupportSession: (orgId: string, reason: string, adminName: string) => SupportAccessSession | null;
  updatePlatformConfig: (patch: Partial<PlatformConfig>, adminName: string) => void;
  toggleOrganizationStatus: (orgId: string, adminName: string) => void;

  // Account creation helpers
  registerNewOrganization: (input: {
    orgNameEn: string;
    orgNameFa: string;
    industryEn: string;
    ownerName: string;
    ownerEmail: string;
    planTier: Organization['planTier'];
  }) => { account: DemoAccount; organization: Organization };
  registerNewExpertApplicant: (input: {
    name: string;
    email: string;
    titleEn: string;
    hourlyRate: string;
    modules: MonitoringModuleId[];
    skills: string[];
    credentialTitle: string;
    credentialCode: string;
  }) => { account: DemoAccount; expert: Expert };
}

const PlatformStoreContext = createContext<PlatformStoreContextValue | undefined>(undefined);

export const PlatformStoreProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [snapshot, setSnapshot] = useState<StoreSnapshot>(() =>
    loadFromStorage<StoreSnapshot>(STORAGE_KEYS.STORE_SNAPSHOT, createInitialSnapshot())
  );
  const [isStreamPaused, setIsStreamPaused] = useState(false);

  useEffect(() => {
    saveToStorage(STORAGE_KEYS.STORE_SNAPSHOT, snapshot);
  }, [snapshot]);

  // Subtle background live event stream (strictly respects isStreamPaused & uses 6 modules)
  useEffect(() => {
    if (isStreamPaused) return;
    const interval = setInterval(() => {
      const sampleTemplates: Array<{
        moduleId: MonitoringModuleId;
        serviceId: string;
        orgId: string;
        subComponent: string;
        host: string;
        sourceTool: string;
        severity: TelemetryEvent['severity'];
        message: string;
      }> = [
        {
          moduleId: 'software',
          serviceId: 'srv-checkout-api',
          orgId: 'org-ecom',
          subComponent: 'order-api',
          host: 'app-node-04.internal',
          sourceTool: 'Sentry Agent',
          severity: 'INFO',
          message: 'POST /v1/checkout/price-check 200 OK latency=44ms',
        },
        {
          moduleId: 'infrastructure',
          serviceId: 'srv-edge-cluster',
          orgId: 'org-ecom',
          subComponent: 'ipmi-sensor',
          host: 'k8s-worker-02.internal',
          sourceTool: 'Zabbix IPMI',
          severity: 'INFO',
          message: 'Chassis fan_rpm=5800 cpu_temp=72C cgroups_mem=64%',
        },
        {
          moduleId: 'database',
          serviceId: 'srv-checkout-api',
          orgId: 'org-ecom',
          subComponent: 'pgbouncer',
          host: 'db-pg16-prod-01.internal',
          sourceTool: 'Prometheus',
          severity: 'WARNING',
          message: 'Active pool connections 184/200 waiting_clients=6',
        },
        {
          moduleId: 'network',
          serviceId: 'srv-edge-cluster',
          orgId: 'org-ecom',
          subComponent: 'edge-lb',
          host: 'lb-edge-01.internal',
          sourceTool: 'Envoy',
          severity: 'INFO',
          message: 'TLS 1.3 handshake RTT=22ms loss=0.05%',
        },
        {
          moduleId: 'security',
          serviceId: 'srv-iam-waf',
          orgId: 'org-ecom',
          subComponent: 'waf-edge',
          host: 'iam-edge-01.corp',
          sourceTool: 'WAF Audit',
          severity: 'INFO',
          message: 'Token introspection verified session=sess_ok',
        },
        {
          moduleId: 'storage_backup',
          serviceId: 'srv-edge-cluster',
          orgId: 'org-ecom',
          subComponent: 'wal-archiver',
          host: 'storage-nvme-01.internal',
          sourceTool: 'WAL-G',
          severity: 'INFO',
          message: 'WAL segment archived clean write_latency=3.1ms',
        },
      ];

      const pick = sampleTemplates[Math.floor(Math.random() * sampleTemplates.length)];
      const nowStr = new Date().toISOString().replace('T', ' ').slice(0, 19);
      const evt: TelemetryEvent = {
        id: `log-live-${Date.now()}`,
        timestamp: nowStr,
        severity: pick.severity,
        organizationId: pick.orgId,
        serviceId: pick.serviceId,
        environment: 'production',
        moduleId: pick.moduleId,
        subComponent: pick.subComponent,
        host: pick.host,
        sourceTool: pick.sourceTool,
        message: pick.message,
        eventId: `EVT-${pick.moduleId.slice(0, 3).toUpperCase()}-${Math.floor(1000 + Math.random() * 9000)}`,
        correlationId: `corr-stream-${Math.floor(100 + Math.random() * 900)}`,
        processingStatus: 'evaluated',
      };

      setSnapshot((prev) => ({
        ...prev,
        logs: [evt, ...prev.logs.slice(0, 79)],
      }));
    }, 5500);
    return () => clearInterval(interval);
  }, [isStreamPaused]);

  const appendAudit = (
    prev: StoreSnapshot,
    event: Omit<PlatformAuditEvent, 'id' | 'timestamp'>
  ): PlatformAuditEvent[] => [
    {
      ...event,
      id: `aud-${Date.now()}`,
      timestamp: new Date().toISOString().replace('T', ' ').slice(0, 19),
    },
    ...prev.auditEvents.slice(0, 99),
  ];

  const resetDemoSnapshot = () => {
    const fresh = createInitialSnapshot();
    setSnapshot(fresh);
  };

  const updateOnboardingProgress = (orgId: string, step: number, completed?: boolean) => {
    setSnapshot((prev) => ({
      ...prev,
      organizations: prev.organizations.map((org) =>
        org.id === orgId
          ? {
              ...org,
              onboardingStep: step,
              onboardingCompleted: completed !== undefined ? completed : org.onboardingCompleted,
            }
          : org
      ),
    }));
  };

  const updateOrganizationSettings = (orgId: string, patch: Partial<Organization>) => {
    setSnapshot((prev) => ({
      ...prev,
      organizations: prev.organizations.map((o) => (o.id === orgId ? { ...o, ...patch } : o)),
    }));
  };

  const createService = (input: Omit<ServiceEntity, 'id' | 'slug' | 'health'>): ServiceEntity => {
    const slug = input.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || `srv-${Date.now()}`;
    const newSvc: ServiceEntity = {
      ...input,
      id: `srv-${Date.now()}`,
      slug,
      health: 'healthy',
    };
    setSnapshot((prev) => ({
      ...prev,
      services: [newSvc, ...prev.services],
    }));
    return newSvc;
  };

  const toggleServiceModule = (serviceId: string, moduleId: MonitoringModuleId) => {
    setSnapshot((prev) => ({
      ...prev,
      services: prev.services.map((s) => {
        if (s.id !== serviceId) return s;
        const exists = s.enabledModules.includes(moduleId);
        return {
          ...s,
          enabledModules: exists
            ? s.enabledModules.filter((m) => m !== moduleId)
            : [...s.enabledModules, moduleId],
        };
      }),
    }));
  };

  const createDepartment = (input: Omit<Department, 'id'>) => {
    setSnapshot((prev) => ({
      ...prev,
      departments: [{ ...input, id: `dept-${Date.now()}` }, ...prev.departments],
    }));
  };

  const createTeam = (input: Omit<Team, 'id'>) => {
    setSnapshot((prev) => ({
      ...prev,
      teams: [{ ...input, id: `team-${Date.now()}` }, ...prev.teams],
    }));
  };

  const inviteMember = (
    orgId: string,
    email: string,
    role: UserRole,
    teamId?: string,
    actor = 'Organization Admin'
  ) => {
    const newInv: OrgInvitation = {
      id: `inv-${Date.now()}`,
      organizationId: orgId,
      email,
      role,
      teamId,
      invitedBy: actor,
      invitedAt: new Date().toISOString().slice(0, 10),
      status: 'pending',
    };
    const newMember: OrgAccessMember = {
      id: `mem-${Date.now()}`,
      organizationId: orgId,
      name: email.split('@')[0],
      email,
      role,
      teamIds: teamId ? [teamId] : [],
      allowedModules: getDefaultModulesForRole(role),
      allowedServiceIds: snapshot.services.filter((s) => s.organizationId === orgId).map((s) => s.id),
      status: 'invited',
      lastActive: 'Pending invite',
      avatar: email.slice(0, 2).toUpperCase(),
    };
    setSnapshot((prev) => ({
      ...prev,
      invitations: [newInv, ...prev.invitations],
      members: [newMember, ...prev.members],
      auditEvents: appendAudit(prev, {
        actorName: actor,
        actorRole: 'org_admin',
        environment: 'organization',
        organizationId: orgId,
        action: 'INVITE_MEMBER',
        target: `${email} (${role})`,
        severity: 'info',
        detail: 'Invitation queued in organization directory.',
      }),
    }));
  };

  const updateMemberRole = (memberId: string, role: UserRole) => {
    setSnapshot((prev) => ({
      ...prev,
      members: prev.members.map((m) =>
        m.id === memberId
          ? {
              ...m,
              role,
              allowedModules: getDefaultModulesForRole(role),
            }
          : m
      ),
    }));
  };

  const toggleIntegrationStatus = (integrationId: string) => {
    setSnapshot((prev) => ({
      ...prev,
      integrations: prev.integrations.map((it) =>
        it.id === integrationId
          ? {
              ...it,
              status: it.status === 'connected_demo' ? 'disconnected' : 'connected_demo',
              lastSync: 'Simulated just now',
            }
          : it
      ),
    }));
  };

  const evaluatePolicy = (policyId: string, orgId: string): PolicyEvaluationResult | null => {
    const policy = snapshot.policies.find((p) => p.id === policyId);
    if (!policy) return null;

    const moduleMetrics = snapshot.metrics.filter((m) => m.moduleId === policy.moduleId);
    const result = evaluatePolicyEngine(policy, moduleMetrics, orgId, snapshot.alerts);

    setSnapshot((prev) => {
      const nextPolicies = prev.policies.map((p) =>
        p.id === policyId
          ? {
              ...p,
              executionCount: p.executionCount + 1,
              lastExecutionTime: result.executionRecord.timestamp,
              lastExecutionResult: result.executionRecord.status === 'disabled' ? p.lastExecutionResult : result.executionRecord.status,
              executionHistory: [result.executionRecord, ...(p.executionHistory || []).slice(0, 9)],
            }
          : p
      );

      const nextAlerts = result.generatedAlert ? [result.generatedAlert, ...prev.alerts] : prev.alerts;
      const nextIncidents = result.generatedIncident ? [result.generatedIncident, ...prev.incidents] : prev.incidents;

      return {
        ...prev,
        policies: nextPolicies,
        alerts: nextAlerts,
        incidents: nextIncidents,
      };
    });

    return result;
  };

  const togglePolicy = (policyId: string) => {
    setSnapshot((prev) => ({
      ...prev,
      policies: prev.policies.map((p) => (p.id === policyId ? { ...p, enabled: !p.enabled } : p)),
    }));
  };

  const createPolicy = (input: Omit<CategoryPolicy, 'id' | 'executionCount'>): CategoryPolicy => {
    const newPol: CategoryPolicy = {
      ...input,
      id: `POL-${input.moduleId.slice(0, 3).toUpperCase()}-${Math.floor(100 + Math.random() * 900)}`,
      executionCount: 0,
    };
    setSnapshot((prev) => ({
      ...prev,
      policies: [newPol, ...prev.policies],
    }));
    return newPol;
  };

  const updateAlertStatus = (alertId: string, status: AlertStatus) => {
    setSnapshot((prev) => ({
      ...prev,
      alerts: prev.alerts.map((a) =>
        a.id === alertId
          ? { ...a, status, acknowledged: status !== 'new' }
          : a
      ),
    }));
  };

  const createIncident: PlatformStoreContextValue['createIncident'] = (input) => {
    const nowStr = new Date().toISOString().replace('T', ' ').slice(0, 16);
    const svc = snapshot.services.find((s) => s.id === input.serviceId);
    const newInc: Incident = {
      id: `inc-${Date.now()}`,
      ticketNumber: `INC-2026-${Math.floor(1000 + Math.random() * 9000)}`,
      title: input.title,
      organizationId: input.organizationId,
      serviceId: input.serviceId,
      serviceName: svc?.name || input.affectedSystem,
      environment: input.environment,
      moduleId: input.moduleId,
      category: input.moduleId,
      severity: input.severity,
      priority: input.priority,
      status: 'OPEN',
      affectedSystem: input.affectedSystem,
      description: input.description,
      stepsTaken: input.stepsTaken,
      rawLogs: input.rawLogs,
      createdAt: nowStr,
      updatedAt: nowStr,
      isSample: false,
      correlatedEventIds: input.correlatedEventIds,
      timeline: [
        {
          id: `tl-${Date.now()}`,
          time: nowStr,
          actor: input.actorName,
          title: { fa: 'ثبت رخداد جدید', en: 'Incident Opened' },
          detail: {
            fa: `شدت ${input.severity} / اولویت ${input.priority}`,
            en: `Severity ${input.severity} / Priority ${input.priority}`,
          },
          type: 'incident_created',
        },
      ],
    };

    setSnapshot((prev) => ({
      ...prev,
      incidents: [newInc, ...prev.incidents],
      auditEvents: appendAudit(prev, {
        actorName: input.actorName,
        actorRole: 'operator',
        environment: 'organization',
        organizationId: input.organizationId,
        action: 'CREATE_INCIDENT',
        target: newInc.ticketNumber,
        severity: 'info',
        detail: `${newInc.title} (${newInc.priority})`,
      }),
    }));

    return newInc;
  };

  const transitionIncidentStatus = (
    incidentId: string,
    nextStatus: IncidentLifecycleStatus,
    actorName: string,
    note?: string
  ): { ok: boolean; reason?: string } => {
    const inc = snapshot.incidents.find((i) => i.id === incidentId);
    if (!inc) return { ok: false, reason: 'Incident not found' };

    const allowed = INCIDENT_TRANSITIONS[inc.status] || [];
    if (!allowed.includes(nextStatus)) {
      return {
        ok: false,
        reason: `Transition ${inc.status} -> ${nextStatus} is not permitted by lifecycle policy.`,
      };
    }

    const nowStr = new Date().toISOString().replace('T', ' ').slice(0, 16);
    setSnapshot((prev) => ({
      ...prev,
      incidents: prev.incidents.map((item) =>
        item.id === incidentId
          ? {
              ...item,
              status: nextStatus,
              updatedAt: nowStr,
              timeline: [
                ...item.timeline,
                {
                  id: `tl-${Date.now()}`,
                  time: nowStr,
                  actor: actorName,
                  title: {
                    fa: `تغییر وضعیت به ${nextStatus}`,
                    en: `Status -> ${nextStatus}`,
                  },
                  detail: note ? { fa: note, en: note } : undefined,
                  type: 'status_changed',
                },
              ],
            }
          : item
      ),
    }));

    return { ok: true };
  };

  const assignIncident = (incidentId: string, assigneeId: string, assigneeName: string, actorName: string) => {
    const nowStr = new Date().toISOString().replace('T', ' ').slice(0, 16);
    setSnapshot((prev) => ({
      ...prev,
      incidents: prev.incidents.map((item) =>
        item.id === incidentId
          ? {
              ...item,
              assigneeId,
              assigneeName,
              updatedAt: nowStr,
              timeline: [
                ...item.timeline,
                {
                  id: `tl-${Date.now()}`,
                  time: nowStr,
                  actor: actorName,
                  title: { fa: `انتساب به ${assigneeName}`, en: `Assigned to ${assigneeName}` },
                  type: 'assigned',
                },
              ],
            }
          : item
      ),
    }));
  };

  const createOrUpdateArtifactFromIncident = (
    incidentId: string,
    rawInput: string,
    sharingScope: SanitizedArtifact['sharingScope'] = 'matched_experts'
  ): SanitizedArtifact | null => {
    const inc = snapshot.incidents.find((i) => i.id === incidentId);
    if (!inc) return null;

    const existingVersions = snapshot.artifacts.filter((a) => a.incidentId === incidentId);
    const maxVersion = existingVersions.reduce((max, a) => Math.max(max, a.version), 0);
    const art = buildVersionedArtifact(incidentId, inc.organizationId, rawInput, maxVersion, sharingScope);

    setSnapshot((prev) => ({
      ...prev,
      artifacts: [art, ...prev.artifacts],
      incidents: prev.incidents.map((item) =>
        item.id === incidentId
          ? { ...item, rawLogs: rawInput, sanitizedLogs: art.sanitizedText, updatedAt: art.updatedAt.slice(0, 16) }
          : item
      ),
    }));

    return art;
  };

  const editSanitizedArtifactText = (
    artifactId: string,
    editedText: string,
    actorName: string
  ): SanitizedArtifact | null => {
    const existing = snapshot.artifacts.find((a) => a.id === artifactId);
    if (!existing) return null;

    const updatedArt = applyManualRedactionEdit(existing, editedText);

    setSnapshot((prev) => ({
      ...prev,
      artifacts: prev.artifacts.map((a) => (a.id === artifactId ? updatedArt : a)),
      // Invalidate any linked pending/open request until re-approved!
      expertRequests: prev.expertRequests.map((req) =>
        req.sanitizedArtifactId === artifactId
          ? {
              ...req,
              sanitizedEvidence: updatedArt.sanitizedText,
              sanitizedVersion: updatedArt.version,
              sanitizationApproved: false,
              approvedBy: undefined,
              approvedAt: undefined,
              status: req.status === 'in_collaboration' || req.status === 'resolved'
                ? req.status
                : 'pending_sanitization_approval',
            }
          : req
      ),
      auditEvents: appendAudit(prev, {
        actorName,
        actorRole: 'operator',
        environment: 'organization',
        organizationId: existing.organizationId,
        action: 'EDIT_SANITIZED_ARTIFACT_INVALIDATED_APPROVAL',
        target: `${updatedArt.id} (v${updatedArt.version})`,
        severity: 'security',
        detail: 'Manual artifact edit automatically cleared previous sharing approval and bumped version.',
      }),
    }));

    return updatedArt;
  };

  const approveSanitizedArtifact = (
    artifactId: string,
    approverName: string,
    sharingScope?: SanitizedArtifact['sharingScope']
  ) => {
    const target = snapshot.artifacts.find((a) => a.id === artifactId);
    if (!target) return;
    const nowStr = new Date().toISOString().replace('T', ' ').slice(0, 16);

    setSnapshot((prev) => ({
      ...prev,
      artifacts: prev.artifacts.map((a) =>
        a.id === artifactId
          ? {
              ...a,
              approvalStatus: 'approved',
              dirtySinceApproval: false,
              approvedBy: approverName,
              approvedAt: nowStr,
              sharingScope: sharingScope || a.sharingScope,
            }
          : a
      ),
      auditEvents: appendAudit(prev, {
        actorName: approverName,
        actorRole: 'privacy_reviewer',
        environment: 'organization',
        organizationId: target.organizationId,
        action: 'APPROVE_SANITIZED_ARTIFACT',
        target: `${target.id} (v${target.version}, digest=${target.contentDigest})`,
        severity: 'security',
        detail: 'Human sign-off completed for sanitized evidence artifact.',
      }),
    }));
  };

  const createExpertRequest: PlatformStoreContextValue['createExpertRequest'] = (input) => {
    const inc = snapshot.incidents.find((i) => i.id === input.incidentId);
    const art = snapshot.artifacts.find((a) => a.id === input.artifactId);
    const org = snapshot.organizations.find((o) => o.id === inc?.organizationId);
    if (!inc || !art || !org) {
      return { ok: false, error: 'Incident, sanitized artifact, or organization not found.' };
    }

    const isApproved = art.approvalStatus === 'approved' && !art.dirtySinceApproval;
    const nowStr = new Date().toISOString().replace('T', ' ').slice(0, 16);
    const newReq: ExpertRequest = {
      id: `req-${Date.now()}`,
      requestId: `REQ-${Math.floor(1000 + Math.random() * 9000)}`,
      incidentId: inc.id,
      incidentTicket: inc.ticketNumber,
      incidentTitle: inc.title,
      organizationId: org.id,
      organizationName: org.name.en,
      organizationIndustry: org.industry.en,
      moduleId: inc.moduleId,
      technicalDomain: inc.moduleId,
      requiredSkills: input.requiredSkills,
      severity: inc.severity,
      priority: inc.priority,
      problemDescription: inc.description,
      sanitizedArtifactId: art.id,
      sanitizedEvidence: art.sanitizedText,
      sanitizedVersion: art.version,
      actionsTaken: inc.stepsTaken || 'Initial triage logged.',
      expectedOutcome: input.expectedOutcome,
      budgetPreference: input.budgetPreference,
      status: isApproved ? 'approved_for_sharing' : 'pending_sanitization_approval',
      createdAt: nowStr,
      proposalsCount: 0,
      sanitizationApproved: isApproved,
      approvedBy: isApproved ? art.approvedBy : undefined,
      approvedAt: isApproved ? art.approvedAt : undefined,
      expiresAt: art.expiresAt,
    };

    const nextIncStatus: IncidentLifecycleStatus = isApproved ? 'AWAITING_EXTERNAL' : 'AWAITING_APPROVAL';

    setSnapshot((prev) => ({
      ...prev,
      expertRequests: [newReq, ...prev.expertRequests],
      incidents: prev.incidents.map((item) =>
        item.id === inc.id
          ? {
              ...item,
              expertRequestId: newReq.id,
              status: nextIncStatus,
              updatedAt: nowStr,
              timeline: [
                ...item.timeline,
                {
                  id: `tl-${Date.now()}`,
                  time: nowStr,
                  actor: input.actorName,
                  title: {
                    fa: isApproved ? 'انتشار درخواست متخصص (شواهد تاییدشده)' : 'ایجاد درخواست متخصص (در انتظار تایید پالایش)',
                    en: isApproved ? 'Expert Request Published (Approved Artifact)' : 'Expert Request Drafted (Pending Sanitization Sign-off)',
                  },
                  type: 'expert_dispatched',
                },
              ],
            }
          : item
      ),
    }));

    return { ok: true, request: newReq };
  };

  const publishApprovedExpertRequest = (requestId: string, approverName: string): { ok: boolean; error?: string } => {
    const req = snapshot.expertRequests.find((r) => r.id === requestId);
    if (!req) return { ok: false, error: 'Request not found.' };

    const art = snapshot.artifacts.find((a) => a.id === req.sanitizedArtifactId);
    if (!art) return { ok: false, error: 'Linked sanitized artifact missing.' };
    if (art.dirtySinceApproval) {
      return { ok: false, error: 'Artifact edited after last approval — re-approve sanitization first.' };
    }

    const nowStr = new Date().toISOString().replace('T', ' ').slice(0, 16);
    setSnapshot((prev) => ({
      ...prev,
      artifacts: prev.artifacts.map((a) =>
        a.id === art.id
          ? { ...a, approvalStatus: 'approved', dirtySinceApproval: false, approvedBy: approverName, approvedAt: nowStr }
          : a
      ),
      expertRequests: prev.expertRequests.map((r) =>
        r.id === requestId
          ? {
              ...r,
              status: 'approved_for_sharing',
              sanitizationApproved: true,
              approvedBy: approverName,
              approvedAt: nowStr,
              sanitizedEvidence: art.sanitizedText,
              sanitizedVersion: art.version,
            }
          : r
      ),
      incidents: prev.incidents.map((inc) =>
        inc.id === req.incidentId
          ? { ...inc, status: 'AWAITING_EXTERNAL', updatedAt: nowStr }
          : inc
      ),
      auditEvents: appendAudit(prev, {
        actorName: approverName,
        actorRole: 'org_admin',
        environment: 'organization',
        organizationId: req.organizationId,
        action: 'PUBLISH_SANITIZED_EXPERT_REQUEST',
        target: `${req.requestId} (v${art.version})`,
        severity: 'security',
        detail: 'Organization sign-off unlocked request for verified experts.',
      }),
    }));

    return { ok: true };
  };

  const submitExpertProposal: PlatformStoreContextValue['submitExpertProposal'] = (input) => {
    const req = snapshot.expertRequests.find((r) => r.id === input.requestId);
    const exp = snapshot.experts.find((e) => e.id === input.expertId);
    if (!req || !exp) return null;
    if (!req.sanitizationApproved || exp.verificationStatus !== 'verified') return null;

    const newProp: ExpertProposal = {
      id: `prop-${Date.now()}`,
      requestId: req.id,
      incidentTicket: req.incidentTicket,
      caseTitle: req.incidentTitle,
      expertId: exp.id,
      expertName: exp.name,
      expertAvatar: exp.avatar,
      expertTitle: exp.title,
      proposedRate: input.proposedRate,
      estimatedHours: input.estimatedHours,
      coverNote: { fa: input.coverNote, en: input.coverNote },
      proposedApproach: { fa: input.proposedApproach, en: input.proposedApproach },
      status: 'submitted',
      submittedAt: new Date().toISOString().replace('T', ' ').slice(0, 16),
    };

    setSnapshot((prev) => ({
      ...prev,
      proposals: [newProp, ...prev.proposals],
      expertRequests: prev.expertRequests.map((r) =>
        r.id === req.id
          ? {
              ...r,
              proposalsCount: r.proposalsCount + 1,
              status: r.status === 'approved_for_sharing' ? 'proposals_received' : r.status,
            }
          : r
      ),
      notifications: [
        {
          id: `notif-${Date.now()}`,
          recipientScope: 'organization',
          organizationId: req.organizationId,
          title: {
            fa: `پروپوزال جدید از ${exp.name}`,
            en: `New Proposal from ${exp.name}`,
          },
          body: {
            fa: `برای پرونده ${req.incidentTicket} پیشنهادی با نرخ ${input.proposedRate} ثبت شد.`,
            en: `Submitted for ${req.incidentTicket} (${input.proposedRate}).`,
          },
          severity: 'info',
          linkTo: `/org/${prev.organizations.find((o) => o.id === req.organizationId)?.slug || 'hypershop'}/expert-requests`,
          read: false,
          createdAt: newProp.submittedAt,
        },
        ...prev.notifications,
      ],
    }));

    return newProp;
  };

  const acceptExpertProposal = (proposalId: string, actorName: string): CollaborationProject | null => {
    const prop = snapshot.proposals.find((p) => p.id === proposalId);
    if (!prop) return null;
    const req = snapshot.expertRequests.find((r) => r.id === prop.requestId);
    if (!req) return null;

    const existingProject = snapshot.projects.find((pj) => pj.requestId === req.id);
    if (existingProject) return existingProject;

    const nowStr = new Date().toISOString().replace('T', ' ').slice(0, 16);
    const projectId = `proj-${Date.now()}`;
    const newProj: CollaborationProject = {
      id: projectId,
      requestId: req.id,
      incidentId: req.incidentId,
      incidentTicket: req.incidentTicket,
      title: req.incidentTitle,
      organizationId: req.organizationId,
      organizationName: req.organizationName,
      organizationIndustry: req.organizationIndustry,
      expertId: prop.expertId,
      expertName: prop.expertName,
      expertAvatar: prop.expertAvatar,
      status: 'in_collaboration',
      agreedRate: prop.proposedRate,
      milestones: [
        { id: 'ms-1', title: { fa: 'تحلیل شواهد پالایش‌شده و تایید علت ریشه‌ای', en: 'Verify sanitized trace & root-cause hypothesis' }, completed: true },
        { id: 'ms-2', title: { fa: 'ارائه پچ پیکربندی یا اسکریپت اصلاحی', en: 'Deliver configuration/code remediation patch' }, completed: false },
        { id: 'ms-3', title: { fa: 'آزمون استیجینگ و ارسال گزارش حل نهایی', en: 'Staging validation & submit Resolution Report' }, completed: false },
      ],
      messages: [
        {
          id: `cmsg-${Date.now()}`,
          projectId,
          senderRole: 'system',
          senderId: 'system',
          senderName: 'LogBridge Privacy Guard',
          timestamp: nowStr,
          text: `Proposal ${prop.id} accepted by ${actorName}. Scoped room bound to Sanitized Artifact v${req.sanitizedVersion}.`,
          isSanitized: true,
        },
      ],
      attachments: [],
      startedAt: nowStr,
    };

    setSnapshot((prev) => ({
      ...prev,
      proposals: prev.proposals.map((p) =>
        p.id === proposalId
          ? { ...p, status: 'accepted' }
          : p.requestId === req.id
          ? { ...p, status: 'declined' }
          : p
      ),
      expertRequests: prev.expertRequests.map((r) =>
        r.id === req.id
          ? { ...r, status: 'in_collaboration', selectedProposalId: proposalId }
          : r
      ),
      projects: [newProj, ...prev.projects],
      auditEvents: appendAudit(prev, {
        actorName,
        actorRole: 'org_admin',
        environment: 'organization',
        organizationId: req.organizationId,
        action: 'ACCEPT_EXPERT_PROPOSAL',
        target: `${proposalId} -> ${prop.expertName}`,
        severity: 'info',
        detail: 'Single-selection acceptance auto-declined competing proposals.',
      }),
    }));

    return newProj;
  };

  const sendCollaborationMessage: PlatformStoreContextValue['sendCollaborationMessage'] = (
    projectId,
    senderRole,
    senderId,
    senderName,
    text,
    codeSnippet,
    attachmentName
  ) => {
    const nowStr = new Date().toISOString().replace('T', ' ').slice(0, 16);
    setSnapshot((prev) => ({
      ...prev,
      projects: prev.projects.map((p) =>
        p.id === projectId
          ? {
              ...p,
              messages: [
                ...p.messages,
                {
                  id: `cmsg-${Date.now()}`,
                  projectId,
                  senderRole,
                  senderId,
                  senderName,
                  timestamp: nowStr,
                  text,
                  codeSnippet,
                  attachmentName,
                  isSanitized: true,
                },
              ],
              attachments: attachmentName
                ? [
                    ...p.attachments,
                    {
                      id: `att-${Date.now()}`,
                      name: attachmentName,
                      uploadedBy: senderName,
                      size: '12.4 KB',
                      sanitizedVerified: true,
                      uploadedAt: nowStr,
                    },
                  ]
                : p.attachments,
            }
          : p
      ),
    }));
  };

  const toggleMilestone = (projectId: string, milestoneId: string) => {
    setSnapshot((prev) => ({
      ...prev,
      projects: prev.projects.map((p) =>
        p.id === projectId
          ? {
              ...p,
              milestones: p.milestones.map((m) =>
                m.id === milestoneId ? { ...m, completed: !m.completed } : m
              ),
            }
          : p
      ),
    }));
  };

  const submitResolutionReport: PlatformStoreContextValue['submitResolutionReport'] = (input) => {
    const proj = snapshot.projects.find((p) => p.id === input.projectId);
    if (!proj) return null;
    const nowStr = new Date().toISOString().replace('T', ' ').slice(0, 16);

    const report: ResolutionReport = {
      id: `rep-${Date.now()}`,
      projectId: proj.id,
      incidentId: proj.incidentId,
      submittedByExpertId: input.expertId,
      submittedByExpertName: input.expertName,
      submittedAt: nowStr,
      rootCauseSummary: input.rootCauseSummary,
      remediationSteps: input.remediationSteps,
      verificationEvidence: input.verificationEvidence,
      preventionRecommendations: input.preventionRecommendations,
      status: 'submitted',
    };

    setSnapshot((prev) => ({
      ...prev,
      resolutionReports: [report, ...prev.resolutionReports],
      projects: prev.projects.map((p) =>
        p.id === proj.id ? { ...p, status: 'report_submitted', resolutionReportId: report.id } : p
      ),
      notifications: [
        {
          id: `notif-${Date.now()}`,
          recipientScope: 'organization',
          organizationId: proj.organizationId,
          title: {
            fa: `گزارش حل نهایی برای ${proj.incidentTicket} ارسال شد`,
            en: `Resolution Report Submitted for ${proj.incidentTicket}`,
          },
          body: {
            fa: 'تایید گزارش سبب بستن پروژه و انتشار مقاله پایگاه دانش می‌شود.',
            en: 'Review & approve in Collaboration Workspace to resolve incident and publish Knowledge Article.',
          },
          severity: 'success',
          linkTo: `/org/${prev.organizations.find((o) => o.id === proj.organizationId)?.slug || 'hypershop'}/collaboration/${proj.id}`,
          read: false,
          createdAt: nowStr,
        },
        ...prev.notifications,
      ],
    }));

    return report;
  };

  const reviewResolutionReport = (
    reportId: string,
    decision: 'approved' | 'changes_requested',
    reviewerName: string,
    comment?: string
  ): KnowledgeArticle | null => {
    const report = snapshot.resolutionReports.find((r) => r.id === reportId);
    const proj = snapshot.projects.find((p) => p.id === report?.projectId);
    const inc = snapshot.incidents.find((i) => i.id === report?.incidentId);
    if (!report || !proj || !inc) return null;

    const nowStr = new Date().toISOString().replace('T', ' ').slice(0, 16);
    let createdArticle: KnowledgeArticle | null = null;

    if (decision === 'approved') {
      createdArticle = {
        id: `kb-${Date.now()}`,
        organizationId: proj.organizationId,
        incidentId: inc.id,
        incidentTicket: inc.ticketNumber,
        moduleId: inc.moduleId,
        title: {
          fa: `راه‌حل تاییدشده: ${inc.title}`,
          en: `Approved Resolution Runbook: ${inc.title}`,
        },
        summary: {
          fa: report.rootCauseSummary,
          en: report.rootCauseSummary,
        },
        rootCause: report.rootCauseSummary,
        resolutionPlaybook: report.remediationSteps,
        preventionChecklist: report.preventionRecommendations
          .split('\n')
          .map((s) => s.trim())
          .filter(Boolean),
        tags: [inc.moduleId, inc.serviceName, 'expert-verified'],
        authorName: `${report.submittedByExpertName} (Approved by ${reviewerName})`,
        sourceType: 'expert_resolution',
        createdAt: nowStr.slice(0, 10),
        updatedAt: nowStr.slice(0, 10),
        visibility: 'organization',
      };
    }

    setSnapshot((prev) => ({
      ...prev,
      resolutionReports: prev.resolutionReports.map((r) =>
        r.id === reportId
          ? {
              ...r,
              status: decision,
              reviewedBy: reviewerName,
              reviewedAt: nowStr,
              reviewComment: comment,
              knowledgeArticleId: createdArticle?.id,
            }
          : r
      ),
      projects: prev.projects.map((p) =>
        p.id === proj.id
          ? {
              ...p,
              status: decision === 'approved' ? 'resolved' : 'in_collaboration',
              resolvedAt: decision === 'approved' ? nowStr : undefined,
              milestones:
                decision === 'approved' ? p.milestones.map((m) => ({ ...m, completed: true })) : p.milestones,
            }
          : p
      ),
      expertRequests: prev.expertRequests.map((req) =>
        req.id === proj.requestId && decision === 'approved' ? { ...req, status: 'resolved' } : req
      ),
      incidents: prev.incidents.map((item) =>
        item.id === inc.id && decision === 'approved'
          ? {
              ...item,
              status: 'RESOLVED',
              updatedAt: nowStr,
              timeline: [
                ...item.timeline,
                {
                  id: `tl-${Date.now()}`,
                  time: nowStr,
                  actor: reviewerName,
                  title: {
                    fa: 'تایید گزارش نهایی و ثبت در پایگاه دانش',
                    en: 'Resolution Approved & Runbook Archived',
                  },
                  type: 'resolved',
                },
              ],
            }
          : item
      ),
      knowledgeArticles: createdArticle ? [createdArticle, ...prev.knowledgeArticles] : prev.knowledgeArticles,
      expertEarnings:
        decision === 'approved'
          ? [
              {
                id: `earn-${Date.now()}`,
                expertId: proj.expertId,
                projectId: proj.id,
                incidentTicket: inc.ticketNumber,
                organizationName: proj.organizationName,
                amountLabel: `${proj.agreedRate} (Demo Approved)`,
                hoursLogged: 4,
                status: 'settled_demo',
                date: nowStr.slice(0, 10),
              },
              ...prev.expertEarnings,
            ]
          : prev.expertEarnings,
      auditEvents: appendAudit(prev, {
        actorName: reviewerName,
        actorRole: 'org_admin',
        environment: 'organization',
        organizationId: proj.organizationId,
        action: decision === 'approved' ? 'APPROVE_RESOLUTION_AND_ARCHIVE_KB' : 'REQUEST_REPORT_CHANGES',
        target: `${inc.ticketNumber} / ${report.id}`,
        severity: 'info',
        detail: decision === 'approved' ? 'Published approved runbook to Knowledge Base.' : comment || 'Requested revision.',
      }),
    }));

    return createdArticle;
  };

  const createKnowledgeArticle = (input: Omit<KnowledgeArticle, 'id' | 'createdAt' | 'updatedAt'>): KnowledgeArticle => {
    const today = new Date().toISOString().slice(0, 10);
    const article: KnowledgeArticle = {
      ...input,
      id: `kb-${Date.now()}`,
      createdAt: today,
      updatedAt: today,
    };
    setSnapshot((prev) => ({
      ...prev,
      knowledgeArticles: [article, ...prev.knowledgeArticles],
    }));
    return article;
  };

  const updateExpertProfile = (expertId: string, patch: Partial<Expert>) => {
    setSnapshot((prev) => ({
      ...prev,
      experts: prev.experts.map((e) => (e.id === expertId ? { ...e, ...patch } : e)),
    }));
  };

  const markNotificationRead = (id: string) => {
    setSnapshot((prev) => ({
      ...prev,
      notifications: prev.notifications.map((n) => (n.id === id ? { ...n, read: true } : n)),
    }));
  };

  const verifyExpertStatus = (expertId: string, status: ExpertVerificationStatus, adminName: string) => {
    setSnapshot((prev) => ({
      ...prev,
      experts: prev.experts.map((e) =>
        e.id === expertId
          ? {
              ...e,
              verificationStatus: status,
              verified: status === 'verified',
              availableNow: status === 'verified' ? true : false,
              credentialEntries: e.credentialEntries.map((c) => ({ ...c, status })),
            }
          : e
      ),
      auditEvents: appendAudit(prev, {
        actorName: adminName,
        actorRole: 'platform_admin',
        environment: 'admin',
        action: `EXPERT_VERIFICATION_${status.toUpperCase()}`,
        target: expertId,
        severity: 'security',
        detail: `Expert verification transitioned to ${status}.`,
      }),
    }));
  };

  const updateDisputeStatus = (
    disputeId: string,
    status: PlatformDispute['status'],
    decision: string,
    adminName: string
  ) => {
    setSnapshot((prev) => ({
      ...prev,
      disputes: prev.disputes.map((d) =>
        d.id === disputeId ? { ...d, status, resolutionDecision: decision } : d
      ),
      auditEvents: appendAudit(prev, {
        actorName: adminName,
        actorRole: 'platform_admin',
        environment: 'admin',
        action: 'UPDATE_DISPUTE_STATUS',
        target: disputeId,
        severity: 'info',
        detail: `${status}: ${decision}`,
      }),
    }));
  };

  const toggleSupportSession = (sessionId: string, active: boolean, adminName: string) => {
    setSnapshot((prev) => {
      const target = prev.supportSessions.find((s) => s.id === sessionId);
      return {
        ...prev,
        supportSessions: prev.supportSessions.map((s) => (s.id === sessionId ? { ...s, active } : s)),
        auditEvents: appendAudit(prev, {
          actorName: adminName,
          actorRole: 'platform_admin',
          environment: 'admin',
          organizationId: target?.targetOrganizationId,
          action: active ? 'SUPPORT_ACCESS_ACTIVATED' : 'SUPPORT_ACCESS_REVOKED',
          target: target?.targetOrganizationName || sessionId,
          severity: 'security',
          detail: active
            ? 'Time-bound read-only support session started with organization consent.'
            : 'Support access session closed.',
        }),
      };
    });
  };

  const requestSupportSession = (orgId: string, reason: string, adminName: string): SupportAccessSession | null => {
    const org = snapshot.organizations.find((o) => o.id === orgId);
    if (!org) return null;
    const now = new Date();
    const session: SupportAccessSession = {
      id: `sup-${Date.now()}`,
      adminName,
      targetOrganizationId: org.id,
      targetOrganizationName: org.name.en,
      reason,
      consentedByOrgAdmin: 'Demo Tenant Consent Granted',
      grantedAt: now.toISOString().replace('T', ' ').slice(0, 16),
      expiresAt: new Date(now.getTime() + 2 * 60 * 60 * 1000).toISOString().replace('T', ' ').slice(0, 16),
      active: true,
    };
    setSnapshot((prev) => ({
      ...prev,
      supportSessions: [session, ...prev.supportSessions],
      auditEvents: appendAudit(prev, {
        actorName: adminName,
        actorRole: 'platform_admin',
        environment: 'admin',
        organizationId: org.id,
        action: 'SUPPORT_ACCESS_GRANTED',
        target: org.name.en,
        severity: 'security',
        detail: reason,
      }),
    }));
    return session;
  };

  const updatePlatformConfig = (patch: Partial<PlatformConfig>, adminName: string) => {
    setSnapshot((prev) => ({
      ...prev,
      platformConfig: { ...prev.platformConfig, ...patch },
      auditEvents: appendAudit(prev, {
        actorName: adminName,
        actorRole: 'platform_admin',
        environment: 'admin',
        action: 'UPDATE_PLATFORM_CONFIG',
        target: 'global_settings',
        severity: 'security',
        detail: Object.keys(patch).join(', '),
      }),
    }));
  };

  const toggleOrganizationStatus = (orgId: string, adminName: string) => {
    setSnapshot((prev) => ({
      ...prev,
      organizations: prev.organizations.map((o) =>
        o.id === orgId ? { ...o, status: o.status === 'active' ? 'suspended' : 'active' } : o
      ),
      auditEvents: appendAudit(prev, {
        actorName: adminName,
        actorRole: 'platform_admin',
        environment: 'admin',
        organizationId: orgId,
        action: 'TOGGLE_ORG_STATUS',
        target: orgId,
        severity: 'security',
        detail: 'Organization administrative status updated.',
      }),
    }));
  };

  const registerNewOrganization: PlatformStoreContextValue['registerNewOrganization'] = (input) => {
    const slug =
      input.orgNameEn.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') ||
      `org-${Date.now()}`;
    const orgId = `org-${Date.now()}`;
    const newOrg: Organization = {
      id: orgId,
      slug,
      name: { fa: input.orgNameFa || input.orgNameEn, en: input.orgNameEn },
      industry: { fa: input.industryEn, en: input.industryEn },
      planTier: input.planTier,
      health: 'healthy',
      onboardingCompleted: false,
      onboardingStep: 1,
      retentionDays: 30,
      defaultSanitizationMode: 'strict_redaction',
      requireDualApprovalForSharing: input.planTier === 'enterprise',
      status: 'active',
      createdAt: new Date().toISOString().slice(0, 10),
    };
    const newAccount: DemoAccount = {
      id: `acc-${Date.now()}`,
      name: input.ownerName,
      email: input.ownerEmail,
      avatar: input.ownerName.slice(0, 2).toUpperCase(),
      tagline: { fa: `مالک سازمان ${input.orgNameEn}`, en: `Organization Owner (${input.orgNameEn})` },
      environments: ['public', 'organization'],
      orgMemberships: [
        {
          organizationId: orgId,
          organizationSlug: slug,
          organizationName: newOrg.name,
          role: 'org_owner',
          allowedModules: ['software', 'infrastructure', 'database', 'network', 'security', 'storage_backup'],
          allowedServiceIds: [],
        },
      ],
    };
    const ownerMember: OrgAccessMember = {
      id: `mem-${Date.now()}`,
      organizationId: orgId,
      name: input.ownerName,
      email: input.ownerEmail,
      role: 'org_owner',
      teamIds: [],
      allowedModules: ['software', 'infrastructure', 'database', 'network', 'security', 'storage_backup'],
      allowedServiceIds: [],
      status: 'active',
      lastActive: 'Just joined',
      avatar: newAccount.avatar,
    };

    setSnapshot((prev) => ({
      ...prev,
      organizations: [newOrg, ...prev.organizations],
      demoAccounts: [newAccount, ...prev.demoAccounts],
      members: [ownerMember, ...prev.members],
    }));

    return { account: newAccount, organization: newOrg };
  };

  const registerNewExpertApplicant: PlatformStoreContextValue['registerNewExpertApplicant'] = (input) => {
    const expertId = `exp-${Date.now()}`;
    const accountId = `acc-${Date.now()}`;
    const newExpert: Expert = {
      id: expertId,
      accountId,
      name: input.name,
      title: { fa: input.titleEn, en: input.titleEn },
      avatar: input.name.slice(0, 2).toUpperCase(),
      rating: 5.0,
      reviewCount: 0,
      hourlyRate: input.hourlyRate,
      modules: input.modules,
      domains: input.modules,
      skills: input.skills,
      skillEntries: input.skills.map((s, idx) => ({
        id: `sk-${Date.now()}-${idx}`,
        name: s,
        moduleId: input.modules[0] || 'software',
        years: 4,
        level: 'advanced',
      })),
      employmentHistory: [],
      credentialEntries: [
        {
          id: `cred-${Date.now()}`,
          title: input.credentialTitle,
          issuer: 'Submitted Applicant Credential',
          year: '2026',
          credentialCode: input.credentialCode,
          status: 'pending',
        },
      ],
      bio: { fa: input.titleEn, en: input.titleEn },
      certifications: [input.credentialTitle],
      completedCases: 0,
      availability: { fa: 'در انتظار تایید هویت', en: 'Pending Verification' },
      availableNow: false,
      verificationStatus: 'pending',
      verified: false,
      ndaAccepted: true,
      joinedAt: new Date().toISOString().slice(0, 10),
    };
    const newAccount: DemoAccount = {
      id: accountId,
      name: input.name,
      email: input.email,
      avatar: newExpert.avatar,
      tagline: { fa: 'متقاضی متخصص (در انتظار تایید)', en: 'Expert Applicant (Pending Admin Review)' },
      environments: ['public', 'expert'],
      orgMemberships: [],
      expertProfileId: expertId,
    };

    setSnapshot((prev) => ({
      ...prev,
      experts: [newExpert, ...prev.experts],
      demoAccounts: [newAccount, ...prev.demoAccounts],
      auditEvents: appendAudit(prev, {
        actorName: input.name,
        actorRole: 'expert',
        environment: 'expert',
        action: 'EXPERT_APPLICATION_SUBMITTED',
        target: `${expertId} (${input.credentialCode})`,
        severity: 'info',
        detail: 'New expert application submitted to Platform Admin verification queue.',
      }),
    }));

    return { account: newAccount, expert: newExpert };
  };

  return (
    <PlatformStoreContext.Provider
      value={{
        ...snapshot,
        isStreamPaused,
        setIsStreamPaused,
        resetDemoSnapshot,
        updateOnboardingProgress,
        updateOrganizationSettings,
        createService,
        toggleServiceModule,
        createDepartment,
        createTeam,
        inviteMember,
        updateMemberRole,
        toggleIntegrationStatus,
        evaluatePolicy,
        togglePolicy,
        createPolicy,
        updateAlertStatus,
        createIncident,
        transitionIncidentStatus,
        assignIncident,
        createOrUpdateArtifactFromIncident,
        editSanitizedArtifactText,
        approveSanitizedArtifact,
        createExpertRequest,
        publishApprovedExpertRequest,
        submitExpertProposal,
        acceptExpertProposal,
        sendCollaborationMessage,
        toggleMilestone,
        submitResolutionReport,
        reviewResolutionReport,
        createKnowledgeArticle,
        updateExpertProfile,
        markNotificationRead,
        verifyExpertStatus,
        updateDisputeStatus,
        toggleSupportSession,
        requestSupportSession,
        updatePlatformConfig,
        toggleOrganizationStatus,
        registerNewOrganization,
        registerNewExpertApplicant,
      }}
    >
      {children}
    </PlatformStoreContext.Provider>
  );
};

export function usePlatformStore() {
  const ctx = useContext(PlatformStoreContext);
  if (!ctx) throw new Error('usePlatformStore must be used within PlatformStoreProvider');
  return ctx;
}
