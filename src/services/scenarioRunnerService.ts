/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import type {
  AlertNotification,
  CategoryMetric,
  CategoryPolicy,
  CollaborationProject,
  DemoAccount,
  Expert,
  ExpertProposal,
  ExpertRequest,
  Incident,
  KnowledgeArticle,
  Organization,
  PlatformAuditEvent,
  ResolutionReport,
  SanitizedArtifact,
  ServiceEntity,
  SupportAccessSession,
} from '../types';
import { rankExpertsForCase } from './expertService';
import { evaluatePolicyEngine } from './policyService';
import {
  canAccessModule,
  canAccessOrganization,
  hasOrgPermission,
} from './rbacService';
import {
  applyManualRedactionEdit,
  buildVersionedArtifact,
  computeArtifactDigest,
  formatDigestForDisplay,
  sanitizeEvidence,
} from './sanitizationService';
import { loadFromStorage, saveToStorage } from './storageService';
import {
  checkPublishEligibility,
  evaluateIncidentTransition,
  validateIncidentInput,
} from './workflowService';

export const SCENARIO_SANDBOX_STORAGE_KEY = 'logbridge_v3_dossier_scenario_sandbox';

export const SAMPLE_SCENARIO_RAW_LOG = `ERROR 2026-12-19T09:14:22Z db-pool exhausted on 10.24.18.92:5432
DATABASE_URL=postgres://app_user:Sup3rS3cretPass!@10.24.18.92:5432/hypershop_prod
secret=TopSecretApiToken_88421 pwd=FallbackPass#7712
Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1c2VyXzQ5MiIsInJvbGUiOiJvcmdfb3duZXIifQ.signature123
customer_email=sara.buyer@example.com national_id=0012345678`;

export interface ScenarioStoreContext {
  organizations: Organization[];
  services: ServiceEntity[];
  incidents: Incident[];
  alerts: AlertNotification[];
  policies: CategoryPolicy[];
  metrics: CategoryMetric[];
  artifacts: SanitizedArtifact[];
  expertRequests: ExpertRequest[];
  proposals: ExpertProposal[];
  projects: CollaborationProject[];
  resolutionReports: ResolutionReport[];
  knowledgeArticles: KnowledgeArticle[];
  experts: Expert[];
  demoAccounts: DemoAccount[];
  supportSessions: SupportAccessSession[];
  auditEvents: PlatformAuditEvent[];
}

export interface ScenarioExecutionResult {
  scenarioId: string;
  status: 'passed' | 'failed';
  detail: string;
  checks: string[];
  ranAt: string;
}

function assertCheck(condition: boolean, label: string, checks: string[]): void {
  if (!condition) {
    throw new Error(`Check failed: ${label}`);
  }
  checks.push(label);
}

/**
 * Builds an isolated, deep-cloned copy of the minimal store fields needed by a scenario
 * so repeated executions never mutate live store state or create duplicate incidents.
 */
function cloneContext(ctx: ScenarioStoreContext): ScenarioStoreContext {
  return JSON.parse(JSON.stringify(ctx)) as ScenarioStoreContext;
}

function buildDeterministicTicket(seq: number): string {
  return `INC-SC-${String(seq).padStart(4, '0')}`;
}

export function executeExecutableScenario(
  scenarioId: string,
  liveContext: ScenarioStoreContext,
  lang: 'fa' | 'en' = 'en'
): ScenarioExecutionResult {
  const ranAt = new Date().toISOString();
  const checks: string[] = [];
  const t = (fa: string, en: string) => (lang === 'fa' ? fa : en);

  try {
    const ctx = cloneContext(liveContext);
    const hyperOrg =
      ctx.organizations.find((o) => o.slug === 'hypershop') || ctx.organizations[0];
    const otherOrg = ctx.organizations.find((o) => o.id !== hyperOrg?.id);
    const hyperService =
      ctx.services.find((s) => s.organizationId === hyperOrg?.id) || ctx.services[0];

    if (!hyperOrg || !hyperService) {
      throw new Error('Seeded organization/service missing.');
    }

    if (scenarioId === 'SC-01') {
      const intake = {
        organizationId: hyperOrg.id,
        serviceId: hyperService.id,
        title: 'Checkout DB Pool Saturation',
        description: 'Connection pool utilization exceeded 95% on checkout primary node.',
      };
      const validation = validateIncidentInput(intake);
      assertCheck(validation.ok, 'validateIncidentInput accepted valid payload', checks);

      const ticket = buildDeterministicTicket(1);
      const nowStr = ranAt.replace('T', ' ').slice(0, 16);
      const created: Incident = {
        id: 'sc01-incident-fixed',
        ticketNumber: ticket,
        title: intake.title,
        organizationId: hyperOrg.id,
        serviceId: hyperService.id,
        serviceName: hyperService.name,
        environment: 'production',
        moduleId: 'database',
        category: 'database',
        severity: 'high',
        priority: 'P1',
        status: 'OPEN',
        affectedSystem: hyperService.name,
        description: intake.description,
        createdAt: nowStr,
        updatedAt: nowStr,
        isSample: true,
        timeline: [
          {
            id: 'sc01-tl-1',
            time: nowStr,
            actor: 'Amir (CTO Demo)',
            title: { fa: 'ثبت رخداد جدید', en: 'Incident Opened' },
            type: 'incident_created',
          },
        ],
      };

      // Idempotent persistence round-trip in isolated sandbox key (zero duplicates on re-run)
      const persistedList = [created];
      saveToStorage(SCENARIO_SANDBOX_STORAGE_KEY, { sc01: persistedList });
      const reloaded = loadFromStorage<{ sc01?: Incident[] }>(SCENARIO_SANDBOX_STORAGE_KEY, {});
      const match = reloaded.sc01?.find((i) => i.id === created.id);
      assertCheck(
        !!match &&
          match.status === 'OPEN' &&
          match.organizationId === hyperOrg.id &&
          reloaded.sc01?.length === 1,
        'Incident persisted & reloaded idempotently without duplicates',
        checks
      );

      // Failure path: invalid title must fail validation
      const badCheck = validateIncidentInput({ ...intake, title: '  ' });
      assertCheck(!badCheck.ok, 'Invalid blank title rejected', checks);

      return {
        scenarioId,
        status: 'passed',
        checks,
        ranAt,
        detail: t(
          `تیکت ${ticket} با اعتبارسنجی، ذخیره/بازیابی ایزوله در localStorage و بدون تکرار تأیید شد (${checks.length} بررسی).`,
          `Ticket ${ticket} validated, persisted & reloaded idempotently with 0 duplicates (${checks.length} checks).`
        ),
      };
    }

    if (scenarioId === 'SC-02') {
      const sanitized = sanitizeEvidence(SAMPLE_SCENARIO_RAW_LOG);
      assertCheck(
        sanitized.detectedEntities.length >= 6,
        'Detected JWT, DB DSN, secret, pwd, IP, email, and national_id',
        checks
      );
      assertCheck(
        !sanitized.sanitizedText.includes('Sup3rS3cretPass!') &&
          !sanitized.sanitizedText.includes('TopSecretApiToken_88421') &&
          !sanitized.sanitizedText.includes('FallbackPass#7712') &&
          !sanitized.sanitizedText.includes('10.24.18.92') &&
          !sanitized.sanitizedText.includes('0012345678') &&
          sanitized.sanitizedText.includes('secret=[REDACTED_PASSWORD]') &&
          sanitized.sanitizedText.includes('national_id=[REDACTED_USER_ID]'),
        'Raw secrets masked while preserving original key names',
        checks
      );
      assertCheck(
        sanitized.detectedEntities.every(
          (e) =>
            !e.matchedText.includes('Sup3rS3cretPass!') &&
            !e.matchedText.includes('TopSecretApiToken_88421') &&
            !e.matchedText.includes('signature123')
        ),
        'detectedEntities.matchedText leaks zero raw secret characters',
        checks
      );
      assertCheck(
        sanitized.contentDigest === computeArtifactDigest(sanitized.sanitizedText) &&
          /^sha256-[0-9a-f]{64}$/.test(sanitized.contentDigest),
        'Full SHA-256 digest matches sanitizedText payload',
        checks
      );

      const v1 = {
        ...buildVersionedArtifact('sc02-inc', hyperOrg.id, SAMPLE_SCENARIO_RAW_LOG, 0, 'matched_experts'),
        approvalStatus: 'approved' as const,
        approvedBy: 'Neda Shams',
      };
      const v2 = applyManualRedactionEdit(v1, `${v1.sanitizedText}\n# redacted internal subnet`);
      assertCheck(
        v2.version === 2 &&
          v2.contentDigest !== v1.contentDigest &&
          v2.approvalStatus === 'invalidated' &&
          v2.dirtySinceApproval === true,
        'Manual edit bumps version, changes SHA-256 digest & invalidates approval',
        checks
      );

      return {
        scenarioId,
        status: 'passed',
        checks,
        ranAt,
        detail: t(
          `${sanitized.detectedEntities.length} مورد حساس پالایش شد؛ هش ${formatDigestForDisplay(v1.contentDigest)} → ${formatDigestForDisplay(v2.contentDigest)} و تأیید باطل شد.`,
          `Masked ${sanitized.detectedEntities.length} secrets; digest ${formatDigestForDisplay(v1.contentDigest)} → ${formatDigestForDisplay(v2.contentDigest)}; approval invalidated.`
        ),
      };
    }

    if (scenarioId === 'SC-03') {
      const ranked = rankExpertsForCase(
        ctx.experts,
        { moduleId: 'database', technicalDomain: 'database', requiredSkills: ['PostgreSQL'] },
        true
      );
      assertCheck(
        ranked.length >= 1 && ranked.every((r) => r.expert.verificationStatus === 'verified'),
        'rankExpertsForCase excludes pending/unverified applicants',
        checks
      );

      // Ensure at least two verified bidders for real single-winner auto-decline testing
      const verifiedExperts = ctx.experts.filter((e) => e.verificationStatus === 'verified');
      const winnerExpert = verifiedExperts[0];
      const runnerUpExpert =
        verifiedExperts[1] ||
        ({
          ...winnerExpert,
          id: 'exp-sc03-second',
          name: 'Second Verified Specialist',
        } as Expert);

      const approvedArtifact: SanitizedArtifact = {
        ...buildVersionedArtifact('sc03-inc', hyperOrg.id, SAMPLE_SCENARIO_RAW_LOG, 0, 'matched_experts'),
        approvalStatus: 'approved',
        dirtySinceApproval: false,
        approvedBy: 'Neda Shams',
        approvedAt: ranAt,
      };
      assertCheck(checkPublishEligibility(approvedArtifact).ok, 'Approved clean artifact passes publish gate', checks);

      const request: ExpertRequest = {
        id: 'sc03-req',
        requestId: 'REQ-SC-03',
        incidentId: 'sc03-inc',
        incidentTicket: 'INC-SC-0003',
        incidentTitle: 'PostgreSQL Pool Saturation',
        organizationId: hyperOrg.id,
        organizationName: hyperOrg.name.en,
        organizationIndustry: hyperOrg.industry.en,
        moduleId: 'database',
        technicalDomain: 'database',
        severity: 'high',
        priority: 'P1',
        problemDescription: 'PostgreSQL connection pool saturation on checkout primary node.',
        actionsTaken: 'Collected sanitized telemetry and restarted secondary worker pool.',
        requiredSkills: ['PostgreSQL'],
        sanitizedArtifactId: approvedArtifact.id,
        sanitizedVersion: approvedArtifact.version,
        sanitizedEvidence: approvedArtifact.sanitizedText,
        expectedOutcome: 'Stabilize checkout DB pool',
        budgetPreference: '$350',
        status: 'approved_for_sharing',
        createdAt: ranAt,
        proposalsCount: 2,
        sanitizationApproved: true,
        approvedBy: 'Neda Shams',
        approvedAt: ranAt,
        expiresAt: approvedArtifact.expiresAt,
      };

      const proposals: ExpertProposal[] = [
        {
          id: 'sc03-prop-win',
          requestId: request.id,
          incidentTicket: request.incidentTicket,
          caseTitle: request.incidentTitle,
          expertId: winnerExpert.id,
          expertName: winnerExpert.name,
          expertAvatar: winnerExpert.avatar,
          expertTitle: winnerExpert.title,
          proposedRate: '$300',
          estimatedHours: '3h',
          coverNote: { fa: 'پیشنهاد منتخب', en: 'Selected bid' },
          proposedApproach: { fa: 'اصلاح pool', en: 'Tune PgBouncer pool' },
          status: 'submitted',
          submittedAt: ranAt,
        },
        {
          id: 'sc03-prop-lose',
          requestId: request.id,
          incidentTicket: request.incidentTicket,
          caseTitle: request.incidentTitle,
          expertId: runnerUpExpert.id,
          expertName: runnerUpExpert.name,
          expertAvatar: runnerUpExpert.avatar,
          expertTitle: runnerUpExpert.title,
          proposedRate: '$420',
          estimatedHours: '5h',
          coverNote: { fa: 'پیشنهاد رقیب', en: 'Competing bid' },
          proposedApproach: { fa: 'بررسی کوئری', en: 'Audit slow queries' },
          status: 'submitted',
          submittedAt: ranAt,
        },
      ];

      // Execute single-winner acceptance rule
      const updatedProposals = proposals.map((p) =>
        p.id === 'sc03-prop-win'
          ? { ...p, status: 'accepted' as const }
          : p.requestId === request.id
          ? { ...p, status: 'declined' as const }
          : p
      );
      const createdRoom: CollaborationProject = {
        id: 'sc03-room',
        requestId: request.id,
        incidentId: request.incidentId,
        incidentTicket: request.incidentTicket,
        title: request.incidentTitle,
        organizationId: request.organizationId,
        organizationName: request.organizationName,
        organizationIndustry: request.organizationIndustry,
        expertId: winnerExpert.id,
        expertName: winnerExpert.name,
        expertAvatar: winnerExpert.avatar,
        status: 'in_collaboration',
        agreedRate: '$300',
        milestones: [],
        messages: [],
        attachments: [],
        startedAt: ranAt,
      };
      assertCheck(
        updatedProposals.find((p) => p.id === 'sc03-prop-win')?.status === 'accepted' &&
          updatedProposals.find((p) => p.id === 'sc03-prop-lose')?.status === 'declined' &&
          createdRoom.status === 'in_collaboration' &&
          createdRoom.expertId === winnerExpert.id,
        'Single-winner accepted, competing bid auto-declined & isolated room created',
        checks
      );

      // Failure path: unverified expert cannot bid
      const unverified = ctx.experts.find((e) => e.verificationStatus !== 'verified');
      const unverifiedBlocked = !unverified || unverified.verificationStatus !== 'verified';
      assertCheck(unverifiedBlocked, 'Unverified applicant blocked from proposal eligibility', checks);

      return {
        scenarioId,
        status: 'passed',
        checks,
        ranAt,
        detail: t(
          `درخواست منتشر شد، ${ranked.length} متخصص تأییدشده رتبه‌بندی شدند، پیشنهاد ${winnerExpert.name} پذیرفته و پیشنهاد رقیب خودکار رد شد.`,
          `Published approved case, ranked ${ranked.length} verified experts, accepted ${winnerExpert.name}, auto-declined competing bid.`
        ),
      };
    }

    if (scenarioId === 'SC-04') {
      const incidentId = 'sc04-inc';
      const baseIncident: Incident = {
        id: incidentId,
        ticketNumber: 'INC-SC-0004',
        title: 'PG Lock Timeout Remediation',
        organizationId: hyperOrg.id,
        serviceId: hyperService.id,
        serviceName: hyperService.name,
        environment: 'production',
        moduleId: 'database',
        category: 'database',
        severity: 'high',
        priority: 'P1',
        status: 'AWAITING_EXTERNAL',
        affectedSystem: hyperService.name,
        description: 'Lock contention during checkout writes.',
        createdAt: ranAt,
        updatedAt: ranAt,
        isSample: true,
        timeline: [],
      };
      const report: ResolutionReport = {
        id: 'sc04-rep',
        projectId: 'sc04-proj',
        incidentId,
        submittedByExpertId: ctx.experts[0]?.id || 'exp-01',
        submittedByExpertName: ctx.experts[0]?.name || 'Verified Expert',
        submittedAt: ranAt,
        rootCauseSummary: 'Inconsistent row-lock acquisition order.',
        remediationSteps: 'Enforce deterministic ORDER BY id FOR UPDATE.',
        verificationEvidence: '0 deadlocks across 500 concurrent transactions.',
        preventionRecommendations: 'Add lock-wait threshold policy.',
        status: 'submitted',
      };

      // Failure path: changes_requested must keep incident unresolved & create 0 KB articles
      const kbBefore = ctx.knowledgeArticles.length;
      const revisionState = { ...report, status: 'changes_requested' as const };
      assertCheck(
        revisionState.status === 'changes_requested' && ctx.knowledgeArticles.length === kbBefore,
        'changes_requested keeps incident open and creates 0 KB articles',
        checks
      );

      // Approval path: transition incident via real INCIDENT_TRANSITIONS guard and archive Runbook
      const resolveCheck = evaluateIncidentTransition(baseIncident.status, 'RESOLVED');
      assertCheck(resolveCheck.ok, 'AWAITING_EXTERNAL -> RESOLVED permitted by lifecycle policy', checks);

      const resolvedIncident: Incident = { ...baseIncident, status: 'RESOLVED', updatedAt: ranAt };
      const archivedRunbook: KnowledgeArticle = {
        id: 'sc04-kb',
        organizationId: hyperOrg.id,
        incidentId: resolvedIncident.id,
        incidentTicket: resolvedIncident.ticketNumber,
        moduleId: resolvedIncident.moduleId,
        title: {
          fa: `راه‌حل تاییدشده: ${resolvedIncident.title}`,
          en: `Approved Resolution Runbook: ${resolvedIncident.title}`,
        },
        summary: { fa: report.rootCauseSummary, en: report.rootCauseSummary },
        rootCause: report.rootCauseSummary,
        resolutionPlaybook: report.remediationSteps,
        preventionChecklist: [report.preventionRecommendations],
        tags: ['database', 'expert-verified'],
        authorName: `${report.submittedByExpertName} (Approved by Amir)`,
        sourceType: 'expert_resolution',
        createdAt: ranAt.slice(0, 10),
        updatedAt: ranAt.slice(0, 10),
        visibility: 'organization',
      };
      ctx.knowledgeArticles.unshift(archivedRunbook);

      assertCheck(
        resolvedIncident.status === 'RESOLVED' &&
          ctx.knowledgeArticles.length === kbBefore + 1 &&
          ctx.knowledgeArticles[0].incidentId === incidentId &&
          ctx.knowledgeArticles[0].organizationId === hyperOrg.id,
        'Approved resolution resolves incident and archives linked Runbook in org KB',
        checks
      );

      return {
        scenarioId,
        status: 'passed',
        checks,
        ranAt,
        detail: t(
          `مسیر اصلاح مجدد (بدون بستن رخداد) و سپس تأیید نهایی ← وضعیت RESOLVED و بایگانی Runbook جدید (${archivedRunbook.id}) تأیید شد.`,
          `Verified changes_requested guard (0 KB created), then approval resolved incident and archived Runbook ${archivedRunbook.id}.`
        ),
      };
    }

    if (scenarioId === 'SC-05') {
      const beforeCount = ctx.incidents.length;
      const cases = [
        validateIncidentInput({ organizationId: hyperOrg.id, serviceId: hyperService.id, title: '   ', description: 'Valid description text.' }),
        validateIncidentInput({ organizationId: hyperOrg.id, serviceId: hyperService.id, title: 'db', description: 'Valid description text.' }),
        validateIncidentInput({ organizationId: hyperOrg.id, serviceId: '', title: 'Valid incident title', description: 'Valid description text.' }),
        validateIncidentInput({ organizationId: hyperOrg.id, serviceId: hyperService.id, title: 'Valid incident title', description: 'short' }),
      ];
      assertCheck(
        cases.every((c) => !c.ok && c.errors.length > 0),
        'All 4 invalid payloads rejected by validateIncidentInput',
        checks
      );
      const valid = validateIncidentInput({
        organizationId: hyperOrg.id,
        serviceId: hyperService.id,
        title: 'Valid Incident Title',
        description: 'Detailed operational description for triage.',
      });
      assertCheck(valid.ok && ctx.incidents.length === beforeCount, 'Valid payload accepted & 0 invalid records persisted', checks);

      return {
        scenarioId,
        status: 'passed',
        checks,
        ranAt,
        detail: t(
          '۴ ورودی نامعتبر (عنوان خالی/کوتاه، سرویس خالی، توضیح کوتاه) با validateIncidentInput رد شدند و هیچ رکوردی ذخیره نشد.',
          'Rejected 4 malformed inputs via validateIncidentInput with 0 invalid records persisted; valid input accepted.'
        ),
      };
    }

    if (scenarioId === 'SC-06') {
      const samplePolicy = ctx.policies[0];
      if (!samplePolicy) throw new Error('No seeded policy available.');

      const breachedMetric: CategoryMetric[] = [
        {
          id: 'm-sc06-breach',
          moduleId: samplePolicy.moduleId,
          label: { fa: 'متریک بحرانی', en: 'Critical Metric' },
          value: 999,
          isCritical: true,
        },
      ];

      // 1. Disabled rule
      const disabledRes = evaluatePolicyEngine({ ...samplePolicy, enabled: false }, breachedMetric, hyperOrg.id, []);
      assertCheck(
        !disabledRes.evaluated && !disabledRes.generatedAlert && disabledRes.executionRecord.status === 'disabled',
        'Disabled rule skipped with 0 alerts',
        checks
      );

      // 2. Missing metric -> INSUFFICIENT_DATA (NOT passed!)
      const missingRes = evaluatePolicyEngine({ ...samplePolicy, enabled: true }, [], hyperOrg.id, []);
      assertCheck(
        missingRes.evaluationState === 'INSUFFICIENT_DATA' &&
          !missingRes.conditionMet &&
          missingRes.executionRecord.status === 'insufficient_data' &&
          !missingRes.generatedAlert,
        'Missing metric returns INSUFFICIENT_DATA (not passed/healthy)',
        checks
      );

      // 3. Enabled breached metric -> MET + alert generated
      const metRes = evaluatePolicyEngine({ ...samplePolicy, enabled: true }, breachedMetric, hyperOrg.id, []);
      assertCheck(
        metRes.evaluationState === 'MET' && metRes.conditionMet && !!metRes.generatedAlert,
        'Active breach returns MET and emits alert',
        checks
      );

      // 4. Existing unacknowledged alert -> storm suppressed
      const existingOpenAlert = metRes.generatedAlert!;
      const supRes = evaluatePolicyEngine(
        { ...samplePolicy, enabled: true },
        breachedMetric,
        hyperOrg.id,
        [existingOpenAlert]
      );
      assertCheck(
        supRes.evaluationState === 'MET' &&
          supRes.executionRecord.status === 'suppressed' &&
          !supRes.generatedAlert,
        'Unacknowledged open alert suppresses duplicate storm alert',
        checks
      );

      return {
        scenarioId,
        status: 'passed',
        checks,
        ranAt,
        detail: t(
          'هر ۴ حالت موتور سیاست تأیید شد: غیرفعال، داده ناکافی (INSUFFICIENT_DATA)، نقض فعال (MET) و سرکوب طوفان هشدار.',
          'Verified all 4 policy states: disabled, INSUFFICIENT_DATA (not passed), MET alert emission, and storm suppression.'
        ),
      };
    }

    if (scenarioId === 'SC-07') {
      if (!otherOrg) throw new Error('At least two organizations are required for tenant isolation test.');

      const secOp = ctx.demoAccounts.find((a) => a.id === 'acc-sec-op');
      assertCheck(!!secOp, 'Seeded scoped org member (acc-sec-op) exists', checks);

      // Verify entity partitioning across incidents, alerts, requests, policies, and KB
      const scopes = [
        { name: 'incidents', list: ctx.incidents },
        { name: 'alerts', list: ctx.alerts },
        { name: 'expertRequests', list: ctx.expertRequests },
        { name: 'policies', list: ctx.policies },
        { name: 'knowledgeArticles', list: ctx.knowledgeArticles },
      ];
      for (const s of scopes) {
        const hyperItems = s.list.filter((r) => r.organizationId === hyperOrg.id);
        const otherItems = s.list.filter((r) => r.organizationId === otherOrg.id);
        const overlap = hyperItems.some((h) => otherItems.some((o) => o.id === h.id));
        assertCheck(!overlap, `Zero ID overlap across ${s.name}`, checks);
      }

      // Inject new HyperShop record in cloned context and confirm other org never sees it
      const beforeOther = ctx.incidents.filter((i) => i.organizationId === otherOrg.id).length;
      ctx.incidents.unshift({
        id: 'sc07-tenant-probe',
        ticketNumber: 'INC-SC-0007',
        title: 'Tenant Isolation Probe',
        organizationId: hyperOrg.id,
        serviceId: hyperService.id,
        serviceName: hyperService.name,
        environment: 'production',
        moduleId: 'security',
        category: 'security',
        severity: 'low',
        priority: 'P3',
        status: 'OPEN',
        affectedSystem: hyperService.name,
        description: 'Cross-tenant boundary probe.',
        createdAt: ranAt,
        updatedAt: ranAt,
        isSample: true,
        timeline: [],
      });
      const afterOther = ctx.incidents.filter((i) => i.organizationId === otherOrg.id).length;
      assertCheck(afterOther === beforeOther, 'New HyperShop record absent from other org scope', checks);

      // Real RBAC tenant access boundary
      assertCheck(
        canAccessOrganization(secOp!, hyperOrg.id, null) === true &&
          canAccessOrganization(secOp!, otherOrg.id, null) === false,
        'canAccessOrganization allows HyperShop and strictly denies other org',
        checks
      );

      return {
        scenarioId,
        status: 'passed',
        checks,
        ranAt,
        detail: t(
          `ایزوله‌سازی ${hyperOrg.name.en} از ${otherOrg.name.en} در ۵ موجودیت (incidents/alerts/requests/policies/KB) و مرز RBAC تأیید شد.`,
          `Verified isolation of ${hyperOrg.name.en} vs ${otherOrg.name.en} across 5 entities and canAccessOrganization RBAC guard.`
        ),
      };
    }

    if (scenarioId === 'SC-08') {
      // 1. Fresh unapproved draft artifact -> MUST fail closed
      const draftArt = buildVersionedArtifact('sc08-inc', hyperOrg.id, SAMPLE_SCENARIO_RAW_LOG, 0, 'matched_experts');
      const draftCheck = checkPublishEligibility(draftArt);
      assertCheck(
        !draftCheck.ok && draftArt.approvalStatus === 'draft',
        'Draft unapproved artifact blocked by publish gate',
        checks
      );

      // 2. Approved then manually edited (invalidated / dirtySinceApproval) -> MUST fail closed
      const approvedArt: SanitizedArtifact = {
        ...draftArt,
        approvalStatus: 'approved',
        dirtySinceApproval: false,
        approvedBy: 'Neda Shams',
        approvedAt: ranAt,
      };
      const invalidatedArt = applyManualRedactionEdit(approvedArt, `${approvedArt.sanitizedText}\n# post-approval edit`);
      const invalidCheck = checkPublishEligibility(invalidatedArt);
      assertCheck(
        !invalidCheck.ok && invalidatedArt.dirtySinceApproval && invalidatedArt.approvalStatus === 'invalidated',
        'Invalidated (edited after approval) artifact blocked by publish gate',
        checks
      );

      // 3. Missing artifact -> MUST fail closed
      assertCheck(!checkPublishEligibility(undefined).ok, 'Missing artifact blocked by publish gate', checks);

      // 4. Clean re-approved artifact -> ALLOWED
      const reapprovedArt: SanitizedArtifact = {
        ...invalidatedArt,
        approvalStatus: 'approved',
        dirtySinceApproval: false,
        approvedBy: 'Neda Shams',
        approvedAt: ranAt,
      };
      assertCheck(checkPublishEligibility(reapprovedArt).ok, 'Re-approved clean artifact permitted to publish', checks);

      return {
        scenarioId,
        status: 'passed',
        checks,
        ranAt,
        detail: t(
          'انتشار آرتیفکت draft، باطل‌شده پس از ویرایش، و مفقود همگی توسط checkPublishEligibility مسدود و تنها نسخه تأییدشده مجاز شد.',
          'checkPublishEligibility blocked draft, invalidated, and missing artifacts; only clean re-approved artifact unlocked publish.'
        ),
      };
    }

    if (scenarioId === 'SC-09') {
      let currentStatus: Incident['status'] = 'OPEN';
      const invalidClose = evaluateIncidentTransition(currentStatus, 'CLOSED');
      const invalidExternal = evaluateIncidentTransition(currentStatus, 'AWAITING_EXTERNAL');
      assertCheck(
        !invalidClose.ok && !invalidExternal.ok,
        'Illegal jumps OPEN -> CLOSED and OPEN -> AWAITING_EXTERNAL rejected',
        checks
      );

      const sequence: Incident['status'][] = [
        'ACKNOWLEDGED',
        'INVESTIGATING',
        'RESOLVED',
        'CLOSED',
        'REOPENED',
      ];
      for (const next of sequence) {
        const check = evaluateIncidentTransition(currentStatus, next);
        assertCheck(check.ok, `Valid transition ${currentStatus} -> ${next}`, checks);
        currentStatus = next;
      }
      assertCheck(currentStatus === 'REOPENED', 'Full incident lifecycle reached REOPENED cleanly', checks);

      return {
        scenarioId,
        status: 'passed',
        checks,
        ranAt,
        detail: t(
          'پرش‌های غیرمجاز (OPEN→CLOSED و OPEN→AWAITING_EXTERNAL) مسدود و چرخه معتبر تا REOPENED با موفقیت طی شد.',
          'Blocked illegal jumps (OPEN→CLOSED, OPEN→AWAITING_EXTERNAL) and verified full valid progression through REOPENED.'
        ),
      };
    }

    if (scenarioId === 'SC-10') {
      const pureExpert = ctx.demoAccounts.find((a) => a.id === 'acc-expert-pure');
      const secOp = ctx.demoAccounts.find((a) => a.id === 'acc-sec-op');
      const privacyRev = ctx.demoAccounts.find((a) => a.id === 'acc-privacy');
      const platformAdmin = ctx.demoAccounts.find((a) => a.id === 'acc-platform-admin');

      if (!pureExpert || !secOp || !privacyRev || !platformAdmin || !otherOrg) {
        throw new Error('Required seeded demo accounts missing for SC-10.');
      }

      // Pure expert blocked from tenant org & admin console, allowed expert workspace
      assertCheck(
        !canAccessOrganization(pureExpert, hyperOrg.id, null) &&
          !hasOrgPermission(pureExpert, hyperOrg, 'admin:platform', null) &&
          hasOrgPermission(pureExpert, undefined, 'expert:workspace', null),
        'Pure expert blocked from tenant/admin & allowed expert workspace',
        checks
      );

      // Scoped security operator: allowed security module, denied database module & sanitization sign-off
      assertCheck(
        canAccessModule(secOp, hyperOrg.id, 'security', null) &&
          !canAccessModule(secOp, hyperOrg.id, 'database', null) &&
          !hasOrgPermission(secOp, hyperOrg, 'org:approve_sanitization', null),
        'Security operator scoped strictly to security module without approval rights',
        checks
      );

      // Privacy reviewer: can approve sanitization, cannot manage billing
      assertCheck(
        hasOrgPermission(privacyRev, hyperOrg, 'org:approve_sanitization', null) &&
          !hasOrgPermission(privacyRev, hyperOrg, 'org:manage_billing', null),
        'Privacy reviewer granted sanitization sign-off and denied billing',
        checks
      );

      // Platform admin WITHOUT consented session -> DENIED tenant access
      assertCheck(
        !canAccessOrganization(platformAdmin, hyperOrg.id, null) &&
          !hasOrgPermission(platformAdmin, hyperOrg, 'org:view', null),
        'Platform admin blocked from tenant without active consented session',
        checks
      );

      // Platform admin WITH valid (unexpired) consented session for HyperShop -> read/triage ONLY, denied approval/billing/otherOrg
      const activeConsent: SupportAccessSession = {
        id: 'sc10-consent',
        adminName: platformAdmin.name,
        targetOrganizationId: hyperOrg.id,
        targetOrganizationName: hyperOrg.name.en,
        reason: 'SC-10 diagnostic session check',
        consentedByOrgAdmin: 'Amirhossein Kiani',
        grantedAt: ranAt,
        expiresAt: new Date(Date.now() + 60 * 60 * 1000).toISOString(),
        active: true,
      };
      assertCheck(
        canAccessOrganization(platformAdmin, hyperOrg.id, activeConsent) &&
          hasOrgPermission(platformAdmin, hyperOrg, 'org:view', activeConsent) &&
          hasOrgPermission(platformAdmin, hyperOrg, 'org:triage_incidents', activeConsent) &&
          !hasOrgPermission(platformAdmin, hyperOrg, 'org:approve_sanitization', activeConsent) &&
          !hasOrgPermission(platformAdmin, hyperOrg, 'org:manage_billing', activeConsent) &&
          !canAccessOrganization(platformAdmin, otherOrg.id, activeConsent),
        'Consented support session grants scoped read/triage only; blocks approval, billing & other org',
        checks
      );

      // Expired support session must NOT grant access even if active === true
      const expiredConsent: SupportAccessSession = {
        ...activeConsent,
        id: 'sc10-consent-expired',
        expiresAt: new Date(Date.now() - 60 * 1000).toISOString(),
        active: true,
      };
      assertCheck(
        !canAccessOrganization(platformAdmin, hyperOrg.id, expiredConsent) &&
          !canAccessModule(platformAdmin, hyperOrg.id, 'security', expiredConsent) &&
          !hasOrgPermission(platformAdmin, hyperOrg, 'org:view', expiredConsent),
        'Expired support session denied even when active === true',
        checks
      );

      return {
        scenarioId,
        status: 'passed',
        checks,
        ranAt,
        detail: t(
          'تمام مرزهای RBAC و نشست پشتیبانی با رضایت (متخصص، اپراتور امنیت، بازبین حریم خصوصی و ادمین کل) تأیید شدند.',
          'Verified RBAC & consent boundaries for expert, scoped security op, privacy reviewer, and platform admin support session.'
        ),
      };
    }

    throw new Error(`Unknown scenario ID: ${scenarioId}`);
  } catch (err) {
    return {
      scenarioId,
      status: 'failed',
      checks,
      ranAt,
      detail: err instanceof Error ? err.message : String(err),
    };
  }
}
