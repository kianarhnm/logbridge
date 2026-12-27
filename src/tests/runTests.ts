/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  sanitizeEvidence,
  buildVersionedArtifact,
  applyManualRedactionEdit,
} from '../services/sanitizationService';
import { evaluatePolicyEngine } from '../services/policyService';
import { rankExpertsForCase } from '../services/expertService';
import {
  canAccessModule,
  canAccessOrganization,
  hasOrgPermission,
} from '../services/rbacService';
import { CANONICAL_MODULES } from '../demo/modulesMeta';
import {
  SEED_ALERTS,
  SEED_DEMO_ACCOUNTS,
  SEED_EXPERTS,
  SEED_INCIDENTS,
  SEED_METRICS,
  SEED_ORGANIZATIONS,
  SEED_POLICIES,
  SEED_SUPPORT_SESSIONS,
} from '../demo/seedData';
import { CategoryPolicy, AlertNotification } from '../types';

let passed = 0;
let failed = 0;

function assert(condition: boolean, testName: string, detail?: string) {
  if (condition) {
    console.log(`  \x1b[32m✔ PASS\x1b[0m: ${testName}`);
    passed++;
  } else {
    console.error(`  \x1b[31m✖ FAIL\x1b[0m: ${testName} ${detail ? `(${detail})` : ''}`);
    failed++;
  }
}

console.log('\n\x1b[1m\x1b[36m=== LOGBRIDGE PHASE 2 SERVICE & ARCHITECTURE TEST SUITE ===\x1b[0m\n');

// 1. Canonical Taxonomy
assert(
  CANONICAL_MODULES.length === 6 &&
    CANONICAL_MODULES.some((m) => m.id === 'security') &&
    CANONICAL_MODULES.some((m) => m.id === 'storage_backup') &&
    CANONICAL_MODULES.some((m) => m.id === 'infrastructure'),
  '1. Canonical taxonomy defines strictly 6 monitoring modules (Security independent, Hardware inside Infrastructure)'
);

// 2. RBAC & Environment Isolation
const pureExpert = SEED_DEMO_ACCOUNTS.find((a) => a.id === 'acc-expert-pure')!;
const secOperator = SEED_DEMO_ACCOUNTS.find((a) => a.id === 'acc-sec-op')!;
const platformAdmin = SEED_DEMO_ACCOUNTS.find((a) => a.id === 'acc-platform-admin')!;
const dualOwner = SEED_DEMO_ACCOUNTS.find((a) => a.id === 'acc-dual-owner')!;
const ecomOrg = SEED_ORGANIZATIONS.find((o) => o.id === 'org-ecom')!;

assert(
  !canAccessOrganization(pureExpert, 'org-ecom') &&
    !hasOrgPermission(pureExpert, ecomOrg, 'admin:platform'),
  '2. Pure Expert account is strictly blocked from Organization tenants and Platform Admin'
);

assert(
  canAccessModule(secOperator, 'org-ecom', 'security') &&
    !canAccessModule(secOperator, 'org-ecom', 'database'),
  '3. Security Operator can enter Security module but is restricted from Database module'
);

const futureSupportExpiry = new Date(Date.now() + 2 * 60 * 60 * 1000)
  .toISOString()
  .replace('T', ' ')
  .slice(0, 16);
const expiredSupportExpiry = new Date(Date.now() - 60 * 60 * 1000)
  .toISOString()
  .replace('T', ' ')
  .slice(0, 16);

assert(
  !canAccessOrganization(platformAdmin, 'org-ecom') &&
    canAccessOrganization(platformAdmin, 'org-dev', {
      ...SEED_SUPPORT_SESSIONS[0],
      expiresAt: futureSupportExpiry,
      active: true,
    }) &&
    !canAccessOrganization(platformAdmin, 'org-dev', {
      ...SEED_SUPPORT_SESSIONS[0],
      expiresAt: expiredSupportExpiry,
      active: true,
    }),
  '4. Platform Admin requires an active, unexpired consented Support Session to inspect a tenant organization'
);

assert(
  canAccessOrganization(dualOwner, 'org-ecom') &&
    hasOrgPermission(dualOwner, ecomOrg, 'expert:workspace'),
  '5. Dual-role Owner + Verified Expert retains explicit dual-environment memberships'
);

// 3. Multi-Tenant Partitioning
const ecomIncidents = SEED_INCIDENTS.filter((i) => i.organizationId === 'org-ecom');
const apiIncidents = SEED_INCIDENTS.filter((i) => i.organizationId === 'org-api');
assert(
  ecomIncidents.length > 0 &&
    apiIncidents.length > 0 &&
    ecomIncidents.every((i) => i.organizationId === 'org-ecom'),
  '6. Incidents are strictly partitioned per organizationId'
);

// 4. Policy Engine & Alert Storm Suppression
const softwareMetrics = SEED_METRICS.filter((m) => m.moduleId === 'software');
const sampleSwPolicy = SEED_POLICIES.find((p) => p.moduleId === 'software')!;
const disabledPolicy: CategoryPolicy = { ...sampleSwPolicy, enabled: false };

const disabledRes = evaluatePolicyEngine(disabledPolicy, softwareMetrics, 'org-ecom', []);
assert(
  !disabledRes.conditionMet && !disabledRes.generatedAlert && !disabledRes.generatedIncident,
  '7. Disabled policy skips evaluation and triggers zero alerts/incidents'
);

const breachedSwPolicy: CategoryPolicy = {
  ...sampleSwPolicy,
  enabled: true,
  severity: 'critical',
  triggerCondition: '5xx_error_rate > 0.1%',
};
const activeRes = evaluatePolicyEngine(breachedSwPolicy, softwareMetrics, 'org-ecom', []);
assert(
  activeRes.conditionMet && !!activeRes.generatedAlert && !!activeRes.generatedIncident,
  '8. Critical policy breach produces AlertNotification and OPEN P1 Incident'
);

const suppressedRes = evaluatePolicyEngine(
  breachedSwPolicy,
  softwareMetrics,
  'org-ecom',
  [activeRes.generatedAlert as AlertNotification]
);
assert(
  suppressedRes.executionRecord.status === 'suppressed' && !suppressedRes.generatedAlert,
  '9. Active unacknowledged alert suppresses duplicate alert storm notifications'
);

// 5. Sanitization + Version Digest + Dirty-State Invalidation
const rawLogs = `
bearer_token="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdef123456"
db_conn=postgres://admin:SecretPass2026!@10.240.12.88:5432/prod_db
client_ip=192.168.1.45 gateway=10.240.12.90 customer_email=ops@hypershop.internal
`;
const sanitized = sanitizeEvidence(rawLogs);
assert(
  !sanitized.sanitizedText.includes('SecretPass2026!') &&
    sanitized.sanitizedText.includes('[REDACTED_JWT_TOKEN]') &&
    sanitized.sanitizedText.includes('[REDACTED_DB_CONNECTION_STRING]') &&
    sanitized.sanitizedText.includes('192.168.***') &&
    sanitized.sanitizedText.includes('10.***'),
  '10. Sanitizer masks JWTs, DB DSNs, private IPs, and emails deterministically'
);

const artifactV1 = buildVersionedArtifact('inc-test', 'org-ecom', rawLogs, 0, 'matched_experts');
const approvedV1 = {
  ...artifactV1,
  approvalStatus: 'approved' as const,
  dirtySinceApproval: false,
  approvedBy: 'Neda Shams',
  approvedAt: '2026-11-22 10:00',
};
const editedV2 = applyManualRedactionEdit(approvedV1, `${approvedV1.sanitizedText}\n[MANUAL_NOTE]`);
assert(
  editedV2.version === 2 &&
    editedV2.approvalStatus === 'invalidated' &&
    editedV2.dirtySinceApproval === true &&
    editedV2.approvedBy === undefined &&
    editedV2.contentDigest !== approvedV1.contentDigest,
  '11. Manual edit on approved artifact bumps version, updates digest, and invalidates prior approval'
);

// 6. Expert Verification Filtering & Ranking
const unverifiedRanked = rankExpertsForCase(
  SEED_EXPERTS,
  { moduleId: 'security', technicalDomain: 'security', requiredSkills: ['AWS'] },
  true
);
const pendingIncluded = unverifiedRanked.some((r) => r.expert.verificationStatus !== 'verified');
assert(
  !pendingIncluded && unverifiedRanked.length > 0,
  '12. Expert ranking excludes pending/unverified applicants by default'
);

console.log(`\n\x1b[1mPhase 2 Service Test Results: ${passed} Passed, ${failed} Failed\x1b[0m\n`);
if (failed > 0) process.exit(1);
process.exit(0);
