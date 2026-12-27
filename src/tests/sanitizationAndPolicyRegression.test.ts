/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it } from 'vitest';
import {
  applyManualRedactionEdit,
  buildVersionedArtifact,
  computeArtifactDigest,
  formatDigestForDisplay,
  sanitizeEvidence,
} from '../services/sanitizationService';
import { evaluateCondition, evaluatePolicyEngine } from '../services/policyService';
import {
  checkPublishEligibility,
  evaluateIncidentTransition,
  validateIncidentInput,
} from '../services/workflowService';
import {
  canAccessModule,
  canAccessOrganization,
  hasOrgPermission,
  isSupportSessionActive,
} from '../services/rbacService';
import type {
  CategoryMetric,
  CategoryPolicy,
  DemoAccount,
  Organization,
  SupportAccessSession,
} from '../types';

const BASE_POLICY: CategoryPolicy = {
  id: 'pol-reg-01',
  organizationId: 'org-ecom',
  moduleId: 'database',
  name: { fa: 'سیاست تست رگرسیون', en: 'Regression Test Policy' },
  description: { fa: 'تست عدم ایجاد هشدار کاذب', en: 'Regression guard against false breaches.' },
  targetComponent: 'postgres-primary',
  triggerCondition: 'db_pool_usage > 85%',
  configuredThreshold: '85%',
  evaluationInterval: '1m',
  action: { fa: 'ایجاد هشدار و رخداد', en: 'Emit alert and incident' },
  notificationDestination: 'secops-slack',
  severity: 'critical',
  enabled: true,
  executionCount: 0,
  whyExists: { fa: 'جلوگیری از اشباع دیتابیس', en: 'Prevent DB pool saturation.' },
  whatItMonitors: { fa: 'مصرف استخر اتصال', en: 'Connection pool usage.' },
};

describe('Sanitization, Policy & Workflow Regression Suite (Batch 1 & 2)', () => {
  it('computes standard FIPS 180-4 SHA-256 artifact digests synchronously including multi-block inputs', () => {
    expect(computeArtifactDigest('')).toBe(
      'sha256-e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
    );
    expect(computeArtifactDigest('abc')).toBe(
      'sha256-ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
    );
    // 56-byte NIST vector forces two-block padding
    expect(
      computeArtifactDigest('abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq')
    ).toBe('sha256-248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1');

    const unicodeDigest = computeArtifactDigest('پالایش داده حساس');
    expect(unicodeDigest).toMatch(/^sha256-[0-9a-f]{64}$/);
    expect(computeArtifactDigest('a')).not.toBe(computeArtifactDigest('b'));

    // UI truncation helper leaves full digest untouched in data and preserves legacy fnv1a strings
    expect(formatDigestForDisplay(unicodeDigest, 12)).toBe(`${unicodeDigest.slice(0, 19)}…`);
    expect(formatDigestForDisplay('fnv1a-deadbeef-12')).toBe('fnv1a-deadbeef-12');
  });

  it('hashes sanitizedText (not raw input) and preserves original parameter key names', () => {
    const raw =
      'secret=TopSecretValue99 pwd=AnotherPass!42 national_id=0012345678 customer_id=550e8400-e29b-41d4-a716-446655440000';
    const res = sanitizeEvidence(raw);

    expect(res.contentDigest).toBe(computeArtifactDigest(res.sanitizedText));
    expect(res.contentDigest).not.toBe(computeArtifactDigest(raw));
    expect(res.sanitizedText).toContain('secret=[REDACTED_PASSWORD]');
    expect(res.sanitizedText).toContain('pwd=[REDACTED_PASSWORD]');
    expect(res.sanitizedText).toContain('national_id=[REDACTED_USER_ID]');
    expect(res.sanitizedText).toContain('customer_id=[REDACTED_USER_ID]');
    expect(res.sanitizedText).not.toContain('TopSecretValue99');
    expect(res.sanitizedText).not.toContain('AnotherPass!42');
    expect(res.sanitizedText).not.toContain('0012345678');
    expect(res.sanitizedText).not.toContain('550e8400-e29b-41d4-a716-446655440000');
  });

  it('does not leak raw secret characters inside detectedEntities.matchedText', () => {
    const secretPass = 'SuperLongPasswordValue_987654321';
    const jwt =
      'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1c2VyXzQ5MiIsInJvbGUiOiJvcmdfb3duZXIifQ.signatureXYZ999';
    const dsn = 'postgres://admin:PlaintextDbSecret!@10.24.18.92:5432/prod';
    const res = sanitizeEvidence(`password=${secretPass} Bearer ${jwt} ${dsn}`);

    expect(res.detectedEntities.length).toBeGreaterThanOrEqual(3);
    for (const ent of res.detectedEntities) {
      expect(ent.matchedText).not.toContain(secretPass);
      expect(ent.matchedText).not.toContain('PlaintextDbSecret!');
      expect(ent.matchedText).not.toContain('signatureXYZ999');
      expect(ent.matchedText).not.toContain('eyJhbGci');
    }
  });

  it('masks all repeated secrets accurately and invalidates approval on manual edit with new SHA-256 digest', () => {
    const raw = 'password=AlphaOne!1 password=AlphaOne!1';
    const res = sanitizeEvidence(raw);
    expect(res.sanitizedText).toBe('password=[REDACTED_PASSWORD] password=[REDACTED_PASSWORD]');
    expect(res.detectedEntities.filter((e) => e.type === 'password')).toHaveLength(2);

    const art = {
      ...buildVersionedArtifact('inc-1', 'org-ecom', raw, 0, 'matched_experts'),
      approvalStatus: 'approved' as const,
    };
    const edited = applyManualRedactionEdit(art, `${art.sanitizedText}\n# analyst note`);
    expect(edited.version).toBe(art.version + 1);
    expect(edited.contentDigest).toMatch(/^sha256-[0-9a-f]{64}$/);
    expect(edited.contentDigest).not.toBe(art.contentDigest);
    expect(edited.approvalStatus).toBe('invalidated');
    expect(edited.dirtySinceApproval).toBe(true);
  });

  it('returns explicit three-state policy evaluation (MET, NOT_MET, INSUFFICIENT_DATA)', () => {
    // 1. INSUFFICIENT_DATA (empty metrics)
    const emptyEval = evaluateCondition(BASE_POLICY, []);
    expect(emptyEval.evaluationState).toBe('INSUFFICIENT_DATA');
    expect(emptyEval.conditionMet).toBe(false);
    expect(emptyEval.currentValStr).toBe('Insufficient Data');

    const emptyResult = evaluatePolicyEngine(BASE_POLICY, [], 'org-ecom', []);
    expect(emptyResult.evaluationState).toBe('INSUFFICIENT_DATA');
    expect(emptyResult.conditionMet).toBe(false);
    expect(emptyResult.executionRecord.status).toBe('insufficient_data');
    expect(emptyResult.message.en).not.toMatch(/within safe limits/i);
    expect(emptyResult.generatedAlert).toBeUndefined();
    expect(emptyResult.generatedIncident).toBeUndefined();

    // 2. INSUFFICIENT_DATA (cross-module unrelated metric)
    const unrelatedMetric: CategoryMetric[] = [
      {
        id: 'err_rate',
        moduleId: 'software',
        label: { fa: 'خطا', en: '5xx Error Rate' },
        value: 99,
        unit: '%',
        isCritical: true,
      },
    ];
    const crossModuleEval = evaluateCondition(BASE_POLICY, unrelatedMetric);
    expect(crossModuleEval.evaluationState).toBe('INSUFFICIENT_DATA');
    expect(crossModuleEval.conditionMet).toBe(false);

    // 3. NOT_MET (healthy database metric below threshold)
    const healthyDbMetric: CategoryMetric[] = [
      {
        id: 'db_pool',
        moduleId: 'database',
        label: { fa: 'مصرف استخر', en: 'DB Pool Usage' },
        value: 42,
        unit: '%',
      },
    ];
    const notMetResult = evaluatePolicyEngine(BASE_POLICY, healthyDbMetric, 'org-ecom', []);
    expect(notMetResult.evaluationState).toBe('NOT_MET');
    expect(notMetResult.conditionMet).toBe(false);
    expect(notMetResult.executionRecord.status).toBe('passed');
    expect(notMetResult.generatedAlert).toBeUndefined();

    // 4. MET (breached database metric above threshold)
    const breachedDbMetric: CategoryMetric[] = [
      {
        id: 'db_pool',
        moduleId: 'database',
        label: { fa: 'مصرف استخر', en: 'DB Pool Usage' },
        value: 96,
        unit: '%',
        isCritical: true,
      },
    ];
    const metResult = evaluatePolicyEngine(BASE_POLICY, breachedDbMetric, 'org-ecom', []);
    expect(metResult.evaluationState).toBe('MET');
    expect(metResult.conditionMet).toBe(true);
    expect(metResult.executionRecord.status).toBe('tripped');
    expect(metResult.generatedAlert).toBeDefined();
    expect(metResult.generatedIncident?.priority).toBe('P1');
  });

  it('enforces fail-closed publish gate, input validation, and incident transition guards', () => {
    expect(checkPublishEligibility(undefined).ok).toBe(false);

    const draftArt = buildVersionedArtifact('inc-pub', 'org-ecom', 'password=Secret123!', 0, 'matched_experts');
    expect(checkPublishEligibility(draftArt).ok).toBe(false);

    const approvedArt = { ...draftArt, approvalStatus: 'approved' as const, dirtySinceApproval: false };
    expect(checkPublishEligibility(approvedArt).ok).toBe(true);

    const invalidatedArt = applyManualRedactionEdit(approvedArt, `${approvedArt.sanitizedText}\n# edited`);
    expect(checkPublishEligibility(invalidatedArt).ok).toBe(false);

    expect(validateIncidentInput({ organizationId: 'org-ecom', serviceId: 'svc-1', title: '  ', description: 'Valid description text.' }).ok).toBe(false);
    expect(validateIncidentInput({ organizationId: 'org-ecom', serviceId: 'svc-1', title: 'Valid title', description: 'Valid description text.' }).ok).toBe(true);

    expect(evaluateIncidentTransition('OPEN', 'CLOSED').ok).toBe(false);
    expect(evaluateIncidentTransition('OPEN', 'AWAITING_EXTERNAL').ok).toBe(false);
    expect(evaluateIncidentTransition('OPEN', 'INVESTIGATING').ok).toBe(true);
    expect(evaluateIncidentTransition('INVESTIGATING', 'RESOLVED').ok).toBe(true);
    expect(evaluateIncidentTransition('RESOLVED', 'REOPENED').ok).toBe(true);
  });

  it('enforces expiresAt on client-side support sessions even when active is true', () => {
    const admin: DemoAccount = {
      id: 'acc-admin-test',
      name: 'Platform Admin',
      email: 'admin@test.demo',
      avatar: 'PA',
      tagline: { fa: 'ادمین', en: 'Admin' },
      environments: ['public', 'admin'],
      orgMemberships: [],
      isPlatformAdmin: true,
    };
    const org: Organization = {
      id: 'org-ecom',
      slug: 'hypershop',
      name: { fa: 'هایپرشاپ', en: 'HyperShop' },
      industry: { fa: 'تجارت الکترونیک', en: 'E-Commerce' },
      planTier: 'enterprise',
      health: 'healthy',
      onboardingCompleted: true,
      onboardingStep: 6,
      retentionDays: 30,
      defaultSanitizationMode: 'strict_redaction',
      requireDualApprovalForSharing: true,
      status: 'active',
      createdAt: '2026-01-01',
    };
    const now = Date.parse('2026-12-27T12:00:00Z');
    const validSession: SupportAccessSession = {
      id: 'sup-valid',
      adminName: admin.name,
      targetOrganizationId: org.id,
      targetOrganizationName: org.name.en,
      reason: 'Diagnostic inspection',
      consentedByOrgAdmin: 'Org Owner',
      grantedAt: '2026-12-27 11:00',
      expiresAt: '2026-12-27 13:00',
      active: true,
    };
    const expiredSession: SupportAccessSession = {
      ...validSession,
      id: 'sup-expired',
      expiresAt: '2026-12-27 11:59',
      active: true,
    };
    const exactNowSession: SupportAccessSession = {
      ...validSession,
      id: 'sup-boundary',
      expiresAt: '2026-12-27T12:00:00Z',
      active: true,
    };
    const malformedSession: SupportAccessSession = {
      ...validSession,
      id: 'sup-bad',
      expiresAt: 'not-a-date',
      active: true,
    };
    const missingExpirySession: SupportAccessSession = {
      ...validSession,
      id: 'sup-empty',
      expiresAt: '',
      active: true,
    };

    expect(isSupportSessionActive(validSession, org.id, now)).toBe(true);
    expect(isSupportSessionActive(validSession, 'org-other', now)).toBe(false);
    expect(isSupportSessionActive({ ...validSession, active: false }, org.id, now)).toBe(false);
    expect(isSupportSessionActive(expiredSession, org.id, now)).toBe(false);
    expect(isSupportSessionActive(exactNowSession, org.id, now)).toBe(false);
    expect(isSupportSessionActive(malformedSession, org.id, now)).toBe(false);
    expect(isSupportSessionActive(missingExpirySession, org.id, now)).toBe(false);

    // RBAC integration checks against live clock
    const liveValid: SupportAccessSession = {
      ...validSession,
      expiresAt: new Date(Date.now() + 60 * 60 * 1000).toISOString(),
    };
    const liveExpired: SupportAccessSession = {
      ...validSession,
      expiresAt: new Date(Date.now() - 60 * 1000).toISOString(),
    };

    expect(canAccessOrganization(admin, org.id, liveValid)).toBe(true);
    expect(canAccessModule(admin, org.id, 'security', liveValid)).toBe(true);
    expect(hasOrgPermission(admin, org, 'org:view', liveValid)).toBe(true);
    expect(hasOrgPermission(admin, org, 'org:triage_incidents', liveValid)).toBe(true);
    expect(hasOrgPermission(admin, org, 'org:approve_sanitization', liveValid)).toBe(false);
    expect(hasOrgPermission(admin, org, 'org:manage_billing', liveValid)).toBe(false);

    expect(canAccessOrganization(admin, org.id, liveExpired)).toBe(false);
    expect(canAccessModule(admin, org.id, 'security', liveExpired)).toBe(false);
    expect(hasOrgPermission(admin, org, 'org:view', liveExpired)).toBe(false);
    expect(hasOrgPermission(admin, org, 'org:triage_incidents', liveExpired)).toBe(false);
  });
});
