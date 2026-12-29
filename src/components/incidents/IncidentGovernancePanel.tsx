/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  Lock,
  Plus,
  Save,
  Server,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  type AssetDto,
  attachIncidentAsset,
  detachIncidentAsset,
  type IncidentAssetLinkDto,
  listAssets,
  listIncidentAssetLinks,
} from '../../services/assetsApiService';
import { EnterpriseApiError } from '../../services/enterpriseApiClient';
import {
  createIncidentEscalation,
  getIncidentGovernance,
  getIncidentSocAssessment,
  type IncidentBreachAssessmentStatus,
  type IncidentCategory,
  type IncidentEscalationHistoryDto,
  type IncidentGovernanceDto,
  type IncidentGovernanceUpdatePayload,
  type IncidentImpactLevel,
  listIncidentEscalations,
  type SocAssessmentDto,
  type ThreeStatePolicyOutcome,
  updateIncidentGovernance,
  verifyIncidentClosure,
} from '../../services/incidentGovernanceApiService';
import { StatusBadge } from '../ui/StatusBadge';
import { IncidentOperationalIntelligencePanel } from './IncidentOperationalIntelligencePanel';

interface IncidentGovernancePanelProps {
  orgSlug: string;
  incidentId: string;
  isLiveMode: boolean;
}

const IMPACT_OPTIONS: IncidentImpactLevel[] = ['', 'none', 'low', 'medium', 'high', 'critical'];

const CATEGORY_OPTIONS: IncidentCategory[] = [
  'operational',
  'security',
  'privacy',
  'policy_violation',
  'compliance',
  'hybrid',
];

const BREACH_STATUS_OPTIONS: IncidentBreachAssessmentStatus[] = [
  'not_applicable',
  'pending_assessment',
  'non_notifiable',
  'notifiable',
];

function formatApiError(err: unknown, fallback: string): string {
  if (err instanceof EnterpriseApiError) {
    if (err.status === 401) {
      return `401 Unauthorized: ${err.message}`;
    }
    if (err.status === 403) {
      return `403 Forbidden: ${err.message}`;
    }
    if (err.status >= 500) {
      return `${err.status} Server Error: ${err.message}`;
    }
    return err.message;
  }
  return err instanceof Error ? err.message : fallback;
}

function threeStateTone(state: ThreeStatePolicyOutcome): 'success' | 'critical' | 'warning' {
  if (state === 'MET') return 'success';
  if (state === 'NOT_MET') return 'critical';
  return 'warning';
}

function controlledActionStatusLabel(action: SocAssessmentDto['controlled_actions'][number]): string {
  if (action.is_executed) return 'Executed (Live)';
  if (action.is_simulated) return 'Dry-Run Completed (Simulated)';
  if (action.action_tier === 5) return 'Prohibited (Blocked)';
  if (action.action_tier === 1) return 'Recommended Only (Not Executed)';
  if (action.status === 'pending_approval') return 'Pending Approval (Not Executed)';
  if (action.status === 'blocked') return 'Blocked (Not Executed)';
  if (action.status === 'rejected') return 'Rejected (Not Executed)';
  if (action.status === 'approved') return 'Approved (Not Yet Executed)';
  return `${action.status} (Not Executed)`;
}

function toDatetimeLocalInput(iso: string | null): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`;
}

function fromDatetimeLocalInput(val: string): string | null {
  const trimmed = val.trim();
  if (!trimmed) return null;
  const date = new Date(trimmed);
  if (Number.isNaN(date.getTime())) return null;
  return date.toISOString();
}

/**
 * Cohesive SOC & Enterprise Governance bridge embedded in OrgIncidentDetailPage.
 *
 * Explicitly separates:
 * - SOC Responsibility Tiers (L1 / L2 / L3 ownership & escalation)
 * - Action Authorization Tiers (1..5; L3 NEVER auto-grants Tier 4 execution; Tier 5 prohibited)
 *
 * Connects directly to live Stage 2/Stage 4 REST endpoints in Live Backend API mode:
 * - GET/PATCH  /api/v1/organizations/<slug>/incidents/<id>/governance/
 * - GET/POST   /api/v1/organizations/<slug>/incidents/<id>/escalations/
 * - POST       /api/v1/organizations/<slug>/incidents/<id>/verify-closure/
 * - GET/POST/DELETE IncidentAssetLink endpoints
 */
export const IncidentGovernancePanel: React.FC<IncidentGovernancePanelProps> = ({
  orgSlug,
  incidentId,
  isLiveMode,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  // Linked assets state
  const [links, setLinks] = useState<IncidentAssetLinkDto[]>([]);
  const [availableAssets, setAvailableAssets] = useState<AssetDto[]>([]);
  const [selectedAssetId, setSelectedAssetId] = useState('');
  const [impactRole, setImpactRole] = useState('affected');
  const [assetsLoading, setAssetsLoading] = useState(false);
  const [assetsError, setAssetsError] = useState<string | null>(null);

  // P1 governance & escalation state
  const [governance, setGovernance] = useState<IncidentGovernanceDto | null>(null);
  const [escalations, setEscalations] = useState<IncidentEscalationHistoryDto[]>([]);
  const [govLoading, setGovLoading] = useState(false);
  const [govError, setGovError] = useState<string | null>(null);
  const [govSaving, setGovSaving] = useState(false);
  const [govMutationError, setGovMutationError] = useState<string | null>(null);

  // SOC traceability & controls assessment state
  const [socAssessment, setSocAssessment] = useState<SocAssessmentDto | null>(null);
  const [socLoading, setSocLoading] = useState(false);
  const [socError, setSocError] = useState<string | null>(null);

  // Editable governance metadata form (excludes soc_tier and closure verification)
  const [category, setCategory] = useState<IncidentCategory>('operational');
  const [assignedTeam, setAssignedTeam] = useState('');
  const [confImpact, setConfImpact] = useState<IncidentImpactLevel>('');
  const [integImpact, setIntegImpact] = useState<IncidentImpactLevel>('');
  const [availImpact, setAvailImpact] = useState<IncidentImpactLevel>('');
  const [likelihoodScore, setLikelihoodScore] = useState('');
  const [riskScore, setRiskScore] = useState('');
  const [businessImpactSummary, setBusinessImpactSummary] = useState('');
  const [breachStatus, setBreachStatus] =
    useState<IncidentBreachAssessmentStatus>('not_applicable');
  const [regulatoryRegime, setRegulatoryRegime] = useState('');
  const [breachAwarenessAt, setBreachAwarenessAt] = useState('');
  const [statutoryDeadlineAt, setStatutoryDeadlineAt] = useState('');
  const [governanceReason, setGovernanceReason] = useState('');

  // SOC escalation form
  const [targetSocTier, setTargetSocTier] = useState<'l1' | 'l2' | 'l3'>('l2');
  const [escalationReason, setEscalationReason] = useState('');
  const [escalating, setEscalating] = useState(false);
  const [escalationError, setEscalationError] = useState<string | null>(null);

  // Closure verification form (SoD)
  const [verifyRationale, setVerifyRationale] = useState('');
  const [verifying, setVerifying] = useState(false);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  const hydrateGovernanceForm = useCallback((dto: IncidentGovernanceDto) => {
    setCategory(dto.incident_category);
    setAssignedTeam(dto.assigned_team_name || '');
    setConfImpact(dto.confidentiality_impact || '');
    setIntegImpact(dto.integrity_impact || '');
    setAvailImpact(dto.availability_impact || '');
    setLikelihoodScore(dto.likelihood_score !== null ? String(dto.likelihood_score) : '');
    setRiskScore(dto.risk_score !== null ? String(dto.risk_score) : '');
    setBusinessImpactSummary(dto.business_impact_summary || '');
    setBreachStatus(dto.breach_assessment_status);
    setRegulatoryRegime(dto.applicable_regulatory_regime || '');
    setBreachAwarenessAt(toDatetimeLocalInput(dto.breach_awareness_at));
    setStatutoryDeadlineAt(toDatetimeLocalInput(dto.statutory_deadline_at));
    setGovernanceReason('');
    if (dto.soc_tier === 'unassigned' || dto.soc_tier === 'l1') {
      setTargetSocTier('l2');
    } else if (dto.soc_tier === 'l2') {
      setTargetSocTier('l3');
    } else {
      setTargetSocTier('l2');
    }
  }, []);

  const loadLinks = useCallback(async () => {
    if (!isLiveMode) return;
    setAssetsLoading(true);
    setAssetsError(null);
    try {
      const [linksRes, assetsRes] = await Promise.all([
        listIncidentAssetLinks(orgSlug, incidentId, clientOptions),
        listAssets(orgSlug, { page_size: 50 }, clientOptions),
      ]);
      setLinks(linksRes.results || []);
      setAvailableAssets(assetsRes.results || []);
    } catch (err) {
      setAssetsError(formatApiError(err, 'Unable to load linked assets from backend.'));
    } finally {
      setAssetsLoading(false);
    }
  }, [clientOptions, incidentId, isLiveMode, orgSlug]);

  const loadGovernance = useCallback(async () => {
    if (!isLiveMode) return;
    setGovLoading(true);
    setGovError(null);
    try {
      const [govRes, escRes] = await Promise.all([
        getIncidentGovernance(orgSlug, incidentId, clientOptions),
        listIncidentEscalations(orgSlug, incidentId, clientOptions),
      ]);
      if (govRes && typeof govRes.soc_tier === 'string' && typeof govRes.incident_category === 'string') {
        setGovernance(govRes);
        hydrateGovernanceForm(govRes);
      } else {
        setGovernance(null);
      }
      setEscalations(escRes.results || []);
    } catch (err) {
      setGovernance(null);
      setEscalations([]);
      setGovError(formatApiError(err, 'Unable to load incident governance metadata from backend.'));
    } finally {
      setGovLoading(false);
    }
  }, [clientOptions, hydrateGovernanceForm, incidentId, isLiveMode, orgSlug]);

  const loadSocAssessment = useCallback(async () => {
    if (!isLiveMode) return;
    setSocLoading(true);
    setSocError(null);
    try {
      const res = await getIncidentSocAssessment(orgSlug, incidentId, clientOptions);
      if (
        res &&
        Array.isArray(res.soc_responsibility_matrix) &&
        Array.isArray(res.policy_evaluations) &&
        Array.isArray(res.controlled_actions)
      ) {
        setSocAssessment(res);
      } else {
        setSocAssessment(null);
      }
    } catch (err) {
      setSocAssessment(null);
      setSocError(formatApiError(err, 'Unable to load SOC assessment from backend.'));
    } finally {
      setSocLoading(false);
    }
  }, [clientOptions, incidentId, isLiveMode, orgSlug]);

  useEffect(() => {
    void loadLinks();
    void loadGovernance();
    void loadSocAssessment();
  }, [loadGovernance, loadLinks, loadSocAssessment]);

  const handleAttach = async () => {
    if (!selectedAssetId) return;
    try {
      await attachIncidentAsset(
        orgSlug,
        incidentId,
        { asset_id: selectedAssetId, impact_role: impactRole },
        clientOptions
      );
      setSelectedAssetId('');
      pushToast(t('دارایی به رخداد متصل شد.', 'Asset linked to incident.'), 'success');
      await loadLinks();
    } catch (err) {
      const msg = formatApiError(err, 'Failed to attach asset.');
      setAssetsError(msg);
      pushToast(msg, 'error');
    }
  };

  const handleDetach = async (assetId: string) => {
    try {
      await detachIncidentAsset(orgSlug, incidentId, assetId, clientOptions);
      pushToast(t('اتصال دارایی حذف شد.', 'Asset detached from incident.'), 'info');
      await loadLinks();
    } catch (err) {
      const msg = formatApiError(err, 'Failed to detach asset.');
      setAssetsError(msg);
      pushToast(msg, 'error');
    }
  };

  const handleSaveGovernance = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!governance) return;
    setGovSaving(true);
    setGovMutationError(null);
    try {
      const payload: IncidentGovernanceUpdatePayload = {
        incident_category: category,
        assigned_team_name: assignedTeam.trim(),
        confidentiality_impact: confImpact,
        integrity_impact: integImpact,
        availability_impact: availImpact,
        business_impact_summary: businessImpactSummary.trim(),
        likelihood_score: likelihoodScore.trim() ? Number(likelihoodScore) : null,
        risk_score: riskScore.trim() ? Number(riskScore) : null,
        breach_assessment_status: breachStatus,
        applicable_regulatory_regime: regulatoryRegime.trim(),
        breach_awareness_at: fromDatetimeLocalInput(breachAwarenessAt),
      };
      if (breachStatus === 'notifiable') {
        payload.statutory_deadline_at = fromDatetimeLocalInput(statutoryDeadlineAt);
      }
      if (governanceReason.trim()) {
        payload.reason = governanceReason.trim();
      }
      const updated = await updateIncidentGovernance(orgSlug, incidentId, payload, clientOptions);
      setGovernance(updated);
      hydrateGovernanceForm(updated);
      pushToast(
        t('اطلاعات حاکمیت رخداد ذخیره شد.', 'Incident governance metadata updated.'),
        'success'
      );
    } catch (err) {
      const msg = formatApiError(err, 'Failed to update governance metadata.');
      setGovMutationError(msg);
      pushToast(msg, 'error');
    } finally {
      setGovSaving(false);
    }
  };

  const handleEscalate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (escalationReason.trim().length < 3) {
      setEscalationError(
        t('دلیل ارجاع باید حداقل ۳ کاراکتر باشد.', 'Escalation reason must be at least 3 characters.')
      );
      return;
    }
    setEscalating(true);
    setEscalationError(null);
    try {
      const res = await createIncidentEscalation(
        orgSlug,
        incidentId,
        { to_soc_tier: targetSocTier, reason: escalationReason.trim() },
        clientOptions
      );
      setGovernance(res.incident_governance);
      hydrateGovernanceForm(res.incident_governance);
      setEscalations((prev) => [res.escalation, ...prev]);
      setEscalationReason('');
      pushToast(
        t(
          `سطح SOC به ${res.escalation.to_soc_tier.toUpperCase()} ارجاع داده شد.`,
          `Escalated SOC tier to ${res.escalation.to_soc_tier.toUpperCase()}.`
        ),
        'success'
      );
    } catch (err) {
      const msg = formatApiError(err, 'Failed to escalate SOC tier.');
      setEscalationError(msg);
      pushToast(msg, 'error');
    } finally {
      setEscalating(false);
    }
  };

  const handleVerifyClosure = async (e: React.FormEvent) => {
    e.preventDefault();
    if (verifyRationale.trim().length < 5) {
      setVerifyError(
        t(
          'توضیح تایید مستقل بستن باید حداقل ۵ کاراکتر باشد.',
          'Closure verification rationale must be at least 5 characters.'
        )
      );
      return;
    }
    setVerifying(true);
    setVerifyError(null);
    try {
      const updated = await verifyIncidentClosure(
        orgSlug,
        incidentId,
        verifyRationale.trim(),
        clientOptions
      );
      setGovernance(updated);
      hydrateGovernanceForm(updated);
      setVerifyRationale('');
      pushToast(
        t('بستن رخداد به صورت مستقل تایید شد.', 'Incident closure independently verified.'),
        'success'
      );
    } catch (err) {
      const msg = formatApiError(err, 'Failed to verify incident closure.');
      setVerifyError(msg);
      pushToast(msg, 'error');
    } finally {
      setVerifying(false);
    }
  };

  const base = `/org/${orgSlug}`;
  const isClosed = governance?.status === 'closed';
  const canVerifyClosure =
    governance && (governance.status === 'resolved' || governance.status === 'closed');
  const leavingNotifiable =
    governance?.breach_assessment_status === 'notifiable' && breachStatus !== 'notifiable';

  return (
    <section
      aria-label={t('حاکمیت SOC و دارایی‌های متصل', 'SOC Governance & Linked Assets')}
      className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-5 space-y-5"
    >
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-3">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-emerald-600" />
          <h2 className="text-sm font-extrabold">
            {t(
              'حاکمیت SOC، دارایی‌ها و گردش کار سازمانی',
              'SOC Governance, Assets & Enterprise Workflows'
            )}
          </h2>
        </div>
        <div className="flex items-center gap-1.5 flex-wrap">
          {governance && (
            <StatusBadge
              label={`SOC ${governance.soc_tier.toUpperCase()}`}
              tone={governance.soc_tier === 'l3' ? 'warning' : 'info'}
              mono
            />
          )}
          <StatusBadge label="SOC L1/L2/L3 ≠ Action Tier 1–5" tone="purple" mono />
          <StatusBadge label="Tier 5 Blocked" tone="critical" mono />
        </div>
      </div>

      {/* Explicit SOC vs Action Tier invariant */}
      <div className="rounded-xl border border-violet-500/25 bg-violet-500/10 p-3.5 text-xs text-violet-900 dark:text-violet-200 flex items-start gap-2.5">
        <Lock className="w-4 h-4 shrink-0 mt-0.5 text-violet-600 dark:text-violet-300" />
        <p className="leading-relaxed">
          {t(
            'سطح مسئولیت SOC (L1/L2/L3) صرفاً مالکیت عملیاتی و ارجاع را نشان می‌دهد و هرگز به صورت خودکار مجوز اجرای اقدامات پرریسک (Tier 4) را نمی‌دهد. اقدامات Tier 5 برای همه نقش‌ها مسدود است.',
            'SOC responsibility tier (L1/L2/L3) represents operational ownership and escalation only. Holding L3 NEVER auto-grants Tier 4 execution permission, and Tier 5 actions remain unconditionally prohibited for all roles.'
          )}
        </p>
      </div>

      {/* P1 Incident Governance API Section */}
      <div className="space-y-4 border-b border-[var(--border-subtle)] pb-5">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-xs font-extrabold">
            {t('حاکمیت P1، ریسک، نشت داده و ارجاع SOC', 'P1 Governance, Risk, Breach Assessment & SOC Escalation')}
          </h3>
          {governance && (
            <span className="text-[11px] font-mono text-[var(--text-muted)]">
              {governance.requires_independent_closure_verification
                ? 'SoD verification required'
                : 'Standard verification'}
            </span>
          )}
        </div>

        {!isLiveMode ? (
          <p className="text-[11px] text-[var(--text-muted)]">
            {t(
              'در حالت محیط دمو، فراخوانی API زنده حاکمیت رخداد غیرفعال است. هیچ داده ساختگی برای فیلدهای P1 ذخیره نمی‌شود.',
              'Live P1 governance, SOC escalations, and closure verification require Live Backend API mode. Demo Sandbox does not fabricate governance records.'
            )}
          </p>
        ) : govLoading ? (
          <p className="text-[11px] text-[var(--text-muted)] font-mono">
            Loading incident governance metadata...
          </p>
        ) : govError ? (
          <div
            role="alert"
            className="p-3 rounded-xl border border-rose-500/30 bg-rose-500/10 text-[11px] text-rose-800 dark:text-rose-200 flex items-center gap-2"
          >
            <ShieldAlert className="w-4 h-4 shrink-0" />
            <span>{govError}</span>
          </div>
        ) : governance ? (
          <div className="space-y-5">
            {/* Metadata Update Form */}
            <form onSubmit={(e) => void handleSaveGovernance(e)} className="space-y-3">
              {govMutationError && (
                <div
                  role="alert"
                  className="p-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 text-[11px] text-rose-800 dark:text-rose-200 flex items-center gap-2"
                >
                  <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
                  <span>{govMutationError}</span>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
                <label className="space-y-1 text-[11px]">
                  <span className="font-bold text-[var(--text-muted)]">
                    {t('دسته‌بندی رخداد', 'Incident Category')}
                  </span>
                  <select
                    aria-label="Incident Category"
                    value={category}
                    disabled={isClosed}
                    onChange={(e) => setCategory(e.target.value as IncidentCategory)}
                    className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                  >
                    {CATEGORY_OPTIONS.map((opt) => (
                      <option key={opt} value={opt}>
                        {opt}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-1 text-[11px]">
                  <span className="font-bold text-[var(--text-muted)]">
                    {t('تیم مسئول', 'Assigned Team')}
                  </span>
                  <input
                    type="text"
                    aria-label="Assigned Team"
                    value={assignedTeam}
                    disabled={isClosed}
                    onChange={(e) => setAssignedTeam(e.target.value)}
                    placeholder="e.g. Core SOC / Infra"
                    className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                  />
                </label>

                <label className="space-y-1 text-[11px]">
                  <span className="font-bold text-[var(--text-muted)]">
                    {t('احتمال (۱ تا ۵)', 'Likelihood (1–5)')}
                  </span>
                  <input
                    type="number"
                    aria-label="Likelihood Score"
                    min={1}
                    max={5}
                    value={likelihoodScore}
                    disabled={isClosed}
                    onChange={(e) => setLikelihoodScore(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                  />
                </label>

                <label className="space-y-1 text-[11px]">
                  <span className="font-bold text-[var(--text-muted)]">
                    {t('امتیاز ریسک (۱ تا ۲۵)', 'Risk Score (1–25)')}
                  </span>
                  <input
                    type="number"
                    aria-label="Risk Score"
                    min={1}
                    max={25}
                    value={riskScore}
                    disabled={isClosed}
                    onChange={(e) => setRiskScore(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                  />
                </label>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                <label className="space-y-1 text-[11px]">
                  <span className="font-bold text-[var(--text-muted)]">
                    {t('اثر بر محرمانگی (C)', 'Confidentiality Impact')}
                  </span>
                  <select
                    aria-label="Confidentiality Impact"
                    value={confImpact}
                    disabled={isClosed}
                    onChange={(e) => setConfImpact(e.target.value as IncidentImpactLevel)}
                    className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                  >
                    {IMPACT_OPTIONS.map((opt) => (
                      <option key={opt || 'unset'} value={opt}>
                        {opt || 'unset'}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1 text-[11px]">
                  <span className="font-bold text-[var(--text-muted)]">
                    {t('اثر بر یکپارچگی (I)', 'Integrity Impact')}
                  </span>
                  <select
                    aria-label="Integrity Impact"
                    value={integImpact}
                    disabled={isClosed}
                    onChange={(e) => setIntegImpact(e.target.value as IncidentImpactLevel)}
                    className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                  >
                    {IMPACT_OPTIONS.map((opt) => (
                      <option key={opt || 'unset'} value={opt}>
                        {opt || 'unset'}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1 text-[11px]">
                  <span className="font-bold text-[var(--text-muted)]">
                    {t('اثر بر دسترس‌پذیری (A)', 'Availability Impact')}
                  </span>
                  <select
                    aria-label="Availability Impact"
                    value={availImpact}
                    disabled={isClosed}
                    onChange={(e) => setAvailImpact(e.target.value as IncidentImpactLevel)}
                    className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                  >
                    {IMPACT_OPTIONS.map((opt) => (
                      <option key={opt || 'unset'} value={opt}>
                        {opt || 'unset'}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="block space-y-1 text-[11px]">
                <span className="font-bold text-[var(--text-muted)]">
                  {t('خلاصه اثر کسب‌وکاری', 'Business Impact Summary')}
                </span>
                <textarea
                  aria-label="Business Impact Summary"
                  rows={2}
                  value={businessImpactSummary}
                  disabled={isClosed}
                  onChange={(e) => setBusinessImpactSummary(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                />
              </label>

              {/* Conditional Breach Assessment (never auto-starts 72h clock) */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 pt-1">
                <label className="space-y-1 text-[11px]">
                  <span className="font-bold text-[var(--text-muted)]">
                    {t('وضعیت ارزیابی نشت', 'Breach Assessment Status')}
                  </span>
                  <select
                    aria-label="Breach Assessment Status"
                    value={breachStatus}
                    disabled={isClosed}
                    onChange={(e) =>
                      setBreachStatus(e.target.value as IncidentBreachAssessmentStatus)
                    }
                    className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                  >
                    {BREACH_STATUS_OPTIONS.map((opt) => (
                      <option key={opt} value={opt}>
                        {opt}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-1 text-[11px]">
                  <span className="font-bold text-[var(--text-muted)]">
                    {t('چارچوب قانونی مرتبط', 'Regulatory Regime')}
                  </span>
                  <input
                    type="text"
                    aria-label="Regulatory Regime"
                    value={regulatoryRegime}
                    disabled={isClosed}
                    onChange={(e) => setRegulatoryRegime(e.target.value)}
                    placeholder="e.g. GDPR Art. 33"
                    className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                  />
                </label>

                <label className="space-y-1 text-[11px]">
                  <span className="font-bold text-[var(--text-muted)]">
                    {t('زمان آگاهی از نشت', 'Breach Awareness Time')}
                  </span>
                  <input
                    type="datetime-local"
                    aria-label="Breach Awareness Time"
                    value={breachAwarenessAt}
                    disabled={isClosed}
                    onChange={(e) => setBreachAwarenessAt(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                  />
                </label>
              </div>

              {(breachStatus === 'notifiable' || governance.statutory_deadline_at) && (
                <div className="p-3 rounded-xl border border-amber-500/30 bg-amber-500/10 space-y-2">
                  <div className="flex items-center gap-1.5 text-[11px] font-bold text-amber-900 dark:text-amber-200">
                    <Clock className="w-3.5 h-3.5" />
                    <span>
                      {t(
                        'مهلت قانونی فقط برای نشت‌های مشمول اعلان ثبت می‌شود (ساعت ۷۲ ساعته خودکار برای رخدادهای عملیاتی فعال نمی‌شود).',
                        'Conditional Statutory Deadline — applies only when breach_assessment_status is notifiable.'
                      )}
                    </span>
                  </div>
                  <input
                    type="datetime-local"
                    aria-label="Statutory Deadline"
                    value={statutoryDeadlineAt}
                    disabled={isClosed || breachStatus !== 'notifiable'}
                    onChange={(e) => setStatutoryDeadlineAt(e.target.value)}
                    className="w-full sm:w-auto px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs disabled:opacity-50"
                  />
                </div>
              )}

              {leavingNotifiable && (
                <label className="block space-y-1 text-[11px]">
                  <span className="font-bold text-amber-700 dark:text-amber-300">
                    {t(
                      'دلیل تغییر از وضعیت مشمول اعلان (حداقل ۵ کاراکتر)',
                      'Reason for changing away from notifiable (min 5 chars)'
                    )}
                  </span>
                  <input
                    type="text"
                    aria-label="Governance Change Reason"
                    value={governanceReason}
                    onChange={(e) => setGovernanceReason(e.target.value)}
                    required
                    minLength={5}
                    className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-amber-500/40 text-xs"
                  />
                </label>
              )}

              <div className="flex items-center justify-between gap-2 pt-1">
                <p className="text-[11px] text-[var(--text-muted)]">
                  {t(
                    'تغییر سطح SOC و تایید بستن از طریق کنترل‌های اختصاصی زیر انجام می‌شود.',
                    'SOC tier and closure verification are protected and updated only via dedicated controls below.'
                  )}
                </p>
                <button
                  type="submit"
                  disabled={govSaving || isClosed}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-bold disabled:opacity-40 cursor-pointer shrink-0"
                >
                  <Save className="w-3.5 h-3.5" />
                  {govSaving ? t('در حال ذخیره...', 'Saving...') : t('ذخیره حاکمیت', 'Save Governance')}
                </button>
              </div>
            </form>

            {/* SOC Escalation History & Escalation Form */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 pt-2 border-t border-[var(--border-subtle)]">
              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <h4 className="text-xs font-bold">
                    {t('ارجاع سطح SOC (تاریخچه تغییرناپذیر)', 'SOC Escalation History')}
                  </h4>
                  <StatusBadge
                    label={`Current: ${governance.soc_tier.toUpperCase()}`}
                    tone="info"
                    mono
                  />
                </div>
                {escalations.length === 0 ? (
                  <p className="text-[11px] text-[var(--text-muted)]">
                    {t('هنوز ارجاع سطح SOC ثبت نشده است.', 'No SOC escalations recorded yet.')}
                  </p>
                ) : (
                  <ul className="space-y-1.5 max-h-48 overflow-y-auto pe-1">
                    {escalations.map((esc) => (
                      <li
                        key={esc.id}
                        className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] space-y-1"
                      >
                        <div className="flex items-center justify-between gap-2 font-mono">
                          <span className="font-bold">
                            {esc.from_soc_tier.toUpperCase()} → {esc.to_soc_tier.toUpperCase()}
                          </span>
                          <span className="text-[var(--text-muted)]">
                            {esc.escalated_by_email}
                          </span>
                        </div>
                        <p className="text-[var(--text-secondary)]">{esc.reason}</p>
                      </li>
                    ))}
                  </ul>
                )}

                {!isClosed && (
                  <form onSubmit={(e) => void handleEscalate(e)} className="space-y-2 pt-1">
                    {escalationError && (
                      <div
                        role="alert"
                        className="p-2 rounded-lg border border-rose-500/30 bg-rose-500/10 text-[11px] text-rose-800 dark:text-rose-200"
                      >
                        {escalationError}
                      </div>
                    )}
                    <div className="flex flex-wrap gap-2">
                      <select
                        aria-label="Target SOC Tier"
                        value={targetSocTier}
                        onChange={(e) => setTargetSocTier(e.target.value as 'l1' | 'l2' | 'l3')}
                        className="px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono"
                      >
                        <option value="l1">L1</option>
                        <option value="l2">L2</option>
                        <option value="l3">L3</option>
                      </select>
                      <input
                        type="text"
                        aria-label="Escalation Reason"
                        value={escalationReason}
                        onChange={(e) => setEscalationReason(e.target.value)}
                        placeholder={t('دلیل ارجاع (حداقل ۳ کاراکتر)', 'Escalation reason (min 3 chars)')}
                        className="flex-1 min-w-[160px] px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
                      />
                      <button
                        type="submit"
                        disabled={escalating || targetSocTier === governance.soc_tier}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-violet-600 text-white text-xs font-bold disabled:opacity-40 cursor-pointer"
                      >
                        <ArrowUpRight className="w-3.5 h-3.5" />
                        {escalating ? '...' : t('ارجاع SOC', 'Escalate SOC')}
                      </button>
                    </div>
                  </form>
                )}
              </div>

              {/* Independent Closure Verification (SoD) */}
              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <h4 className="text-xs font-bold">
                    {t('تایید مستقل بستن رخداد (SoD)', 'Independent Closure Verification (SoD)')}
                  </h4>
                  {governance.closure_verified_at ? (
                    <StatusBadge label="Verified" tone="success" mono />
                  ) : (
                    <StatusBadge label="Pending" tone="warning" mono />
                  )}
                </div>

                {governance.closure_verified_at ? (
                  <div className="p-3 rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-[11px] space-y-1">
                    <div className="flex items-center gap-1.5 font-bold text-emerald-800 dark:text-emerald-200">
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <span>
                        {t('تایید شده توسط:', 'Verified by:')}{' '}
                        <span className="font-mono">
                          {governance.closure_verified_by_email || governance.closure_verified_by}
                        </span>
                      </span>
                    </div>
                    <p className="text-emerald-900 dark:text-emerald-100">
                      {governance.closure_verification_rationale}
                    </p>
                  </div>
                ) : canVerifyClosure ? (
                  <form onSubmit={(e) => void handleVerifyClosure(e)} className="space-y-2">
                    <p className="text-[11px] text-[var(--text-muted)]">
                      {governance.requires_independent_closure_verification
                        ? t(
                            'برای رخدادهای P1 و امنیتی/حریم‌خصوصی/انطباق، حل‌کننده نمی‌تواند خودش بستن را تایید کند.',
                            'Separation of duties enforced: the resolver cannot independently verify closure for P1 or security/privacy/compliance/hybrid incidents.'
                          )
                        : t(
                            'ثبت تاییدیه بستن رخداد با دلیل مکتوب.',
                            'Record closure verification with written rationale.'
                          )}
                    </p>
                    {verifyError && (
                      <div
                        role="alert"
                        className="p-2 rounded-lg border border-rose-500/30 bg-rose-500/10 text-[11px] text-rose-800 dark:text-rose-200"
                      >
                        {verifyError}
                      </div>
                    )}
                    <textarea
                      aria-label="Closure Verification Rationale"
                      rows={2}
                      value={verifyRationale}
                      onChange={(e) => setVerifyRationale(e.target.value)}
                      placeholder={t(
                        'توضیح تایید مستقل بستن (حداقل ۵ کاراکتر)',
                        'Independent verification rationale (min 5 chars)'
                      )}
                      className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
                    />
                    <button
                      type="submit"
                      disabled={verifying}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-bold disabled:opacity-40 cursor-pointer"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      {verifying ? '...' : t('تایید مستقل بستن', 'Verify Closure')}
                    </button>
                  </form>
                ) : (
                  <p className="text-[11px] text-[var(--text-muted)]">
                    {t(
                      'تایید مستقل بستن تنها پس از رسیدن رخداد به وضعیت RESOLVED یا CLOSED فعال می‌شود.',
                      'Closure verification is available once the incident reaches RESOLVED or CLOSED status.'
                    )}
                  </p>
                )}
              </div>
            </div>
          </div>
        ) : null}
      </div>

      {/* Stage 5C — SOC Traceability, 3-State Policy Controls & Sanitized Evidence Summary */}
      {isLiveMode && (socLoading || socError || socAssessment) && (
        <div
          aria-label="SOC Traceability & Controls"
          className="space-y-4 border-b border-[var(--border-subtle)] pb-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-xs font-extrabold">
              {t(
                'ردیابی SOC، ارزیابی سیاست‌های سه‌وضعیتی و شواهد پالایش‌شده',
                'SOC Traceability, 3-State Policy Controls & Sanitized Evidence'
              )}
            </h3>
            {socAssessment && (
              <div className="flex items-center gap-1.5 flex-wrap">
                <StatusBadge
                  label={`Actor SOC: ${socAssessment.actor_context.soc_tier.toUpperCase()}`}
                  tone="info"
                  mono
                />
                <StatusBadge
                  label={`Executed: ${socAssessment.executed_action_count}`}
                  tone={socAssessment.executed_action_count > 0 ? 'warning' : 'success'}
                  mono
                />
              </div>
            )}
          </div>

          {socLoading ? (
            <p className="text-[11px] text-[var(--text-muted)] font-mono">
              Loading SOC traceability assessment...
            </p>
          ) : socError ? (
            <div
              role="alert"
              className="p-3 rounded-xl border border-rose-500/30 bg-rose-500/10 text-[11px] text-rose-800 dark:text-rose-200 flex items-center gap-2"
            >
              <ShieldAlert className="w-4 h-4 shrink-0" />
              <span>{socError}</span>
            </div>
          ) : socAssessment ? (
            <div className="space-y-4">
              {/* L1/L2/L3 Responsibility Matrix */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                {socAssessment.soc_responsibility_matrix.map((row) => (
                  <div
                    key={row.tier}
                    className={`p-3 rounded-xl border text-[11px] space-y-1 ${
                      socAssessment.incident.soc_tier === row.tier
                        ? 'border-violet-500/50 bg-violet-500/10'
                        : 'border-[var(--border-subtle)] bg-[var(--bg-surface)]'
                    }`}
                  >
                    <div className="font-bold flex items-center justify-between gap-1">
                      <span>{row.label}</span>
                      {socAssessment.incident.soc_tier === row.tier && (
                        <StatusBadge label="Current" tone="purple" mono />
                      )}
                    </div>
                    <p className="text-[var(--text-secondary)]">{row.operational_responsibility}</p>
                    <p className="text-[10px] text-violet-800 dark:text-violet-200 font-medium">
                      {row.never_grants}
                    </p>
                  </div>
                ))}
              </div>

              {/* 3-State Policy Evaluations & Policy Exceptions */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="space-y-2">
                  <h4 className="text-xs font-bold">
                    {t('ارزیابی سیاست‌ها (MET / NOT_MET / INSUFFICIENT_DATA)', 'Policy Evaluations (3-State)')}
                  </h4>
                  {socAssessment.policy_evaluations.length === 0 ? (
                    <p className="text-[11px] text-[var(--text-muted)]">
                      No scoped policy evaluations recorded for this incident service/environment.
                    </p>
                  ) : (
                    <ul className="space-y-1.5">
                      {socAssessment.policy_evaluations.map((ev) => (
                        <li
                          key={ev.id}
                          className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] flex items-center justify-between gap-2"
                        >
                          <div className="min-w-0">
                            <span className="font-bold">{ev.policy_name}</span>
                            <span className="ms-2 font-mono text-[10px] text-[var(--text-muted)]">
                              {ev.policy_domain}
                              {ev.is_mandatory ? ' · mandatory' : ''}
                            </span>
                          </div>
                          <StatusBadge label={ev.three_state} tone={threeStateTone(ev.three_state)} mono />
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="space-y-2">
                  <h4 className="text-xs font-bold">
                    {t('استثناهای سیاست', 'Policy Exceptions (Org-Scoped)')}
                  </h4>
                  {socAssessment.policy_exceptions.length === 0 ? (
                    <p className="text-[11px] text-[var(--text-muted)]">
                      No policy exceptions recorded for this organization.
                    </p>
                  ) : (
                    <ul className="space-y-1.5">
                      {socAssessment.policy_exceptions.map((exc) => (
                        <li
                          key={exc.id}
                          className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] space-y-1"
                        >
                          <div className="flex items-center justify-between gap-2 flex-wrap">
                            <span className="font-bold">{exc.policy_name}</span>
                            <div className="flex items-center gap-1">
                              {exc.is_expired && (
                                <StatusBadge label="Expired" tone="warning" mono />
                              )}
                              {exc.mandatory_override_blocked && (
                                <StatusBadge label="Mandatory Non-Waivable" tone="critical" mono />
                              )}
                              <StatusBadge label={exc.status} tone="info" mono />
                            </div>
                          </div>
                          <p className="text-[10px] text-[var(--text-muted)]">
                            Controls: {exc.compensating_controls}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>

              {/* Controlled Actions (Tier 1-5 explicit non-executed status) */}
              <div className="space-y-2">
                <h4 className="text-xs font-bold">
                  {t('اقدامات کنترل‌شده (تفکیک توصیه از اجرا)', 'Controlled Actions (Tier 1–5)')}
                </h4>
                {socAssessment.controlled_actions.length === 0 ? (
                  <p className="text-[11px] text-[var(--text-muted)]">
                    No controlled remediation actions recorded for this incident.
                  </p>
                ) : (
                  <ul className="space-y-1.5">
                    {socAssessment.controlled_actions.map((action) => (
                      <li
                        key={action.id}
                        className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] flex flex-wrap items-center justify-between gap-2"
                      >
                        <div className="min-w-0">
                          <span className="font-bold">{action.action_name}</span>
                          <span className="ms-2 font-mono text-[10px] text-[var(--text-muted)]">
                            {action.action_code} · Tier {action.action_tier} ({action.action_tier_label})
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <StatusBadge
                            label={`Tier ${action.action_tier}`}
                            tone={action.action_tier === 5 ? 'critical' : action.action_tier >= 3 ? 'warning' : 'info'}
                            mono
                          />
                          <StatusBadge
                            label={controlledActionStatusLabel(action)}
                            tone={action.action_tier === 5 ? 'critical' : action.is_executed ? 'warning' : 'info'}
                            mono
                          />
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              {/* Sanitized Collaboration & Evidence Summary (no raw payloads) */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[11px]">
                <div className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between">
                  <span className="font-bold">Technical Cases</span>
                  <StatusBadge
                    label={`${socAssessment.collaboration_evidence.technical_case_count}`}
                    tone="info"
                    mono
                  />
                </div>
                <div className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between">
                  <span className="font-bold">Sanitized Evidence Shares</span>
                  <StatusBadge
                    label={`${socAssessment.collaboration_evidence.evidence_share_count}`}
                    tone="success"
                    mono
                  />
                </div>
              </div>
            </div>
          ) : null}
        </div>
      )}

      {/* Linked Assets (Live API backed) */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-xs font-bold">
            <Server className="w-3.5 h-3.5 text-emerald-600" />
            <span>{t('دارایی‌های تحت تاثیر (CMDB)', 'Affected Assets (CMDB)')}</span>
          </div>
          <Link
            to={`${base}/assets`}
            className="text-[11px] font-bold text-emerald-700 dark:text-emerald-400 hover:underline inline-flex items-center gap-1"
          >
            {t('مدیریت دارایی‌ها', 'Manage Assets')}
            <ArrowRight className="w-3 h-3" />
          </Link>
        </div>

        {!isLiveMode ? (
          <p className="text-[11px] text-[var(--text-muted)]">
            {t(
              'در حالت محیط دمو، اتصال زنده دارایی‌ها غیرفعال است. برای اتصال واقعی دارایی به رخداد، وارد بکند زنده شوید.',
              'Live asset linking is available in Live Backend API mode. Demo Sandbox does not fabricate backend link records.'
            )}
          </p>
        ) : assetsError ? (
          <div className="p-3 rounded-xl border border-amber-500/30 bg-amber-500/10 text-[11px] text-amber-800 dark:text-amber-200 flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 shrink-0" />
            <span>{assetsError}</span>
          </div>
        ) : (
          <>
            {assetsLoading ? (
              <p className="text-[11px] text-[var(--text-muted)] font-mono">Loading linked assets...</p>
            ) : links.length === 0 ? (
              <p className="text-[11px] text-[var(--text-muted)]">
                {t('هنوز دارایی به این رخداد متصل نشده است.', 'No assets linked to this incident yet.')}
              </p>
            ) : (
              <ul className="space-y-1.5">
                {links.map((lk) => (
                  <li
                    key={lk.id}
                    className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2 text-xs"
                  >
                    <div className="min-w-0">
                      <span className="font-bold">{lk.asset_name}</span>
                      <span className="ms-2 font-mono text-[10px] text-[var(--text-muted)]">
                        {lk.canonical_module} / {lk.asset_type}
                      </span>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <StatusBadge label={lk.impact_role} tone="info" mono />
                      <button
                        type="button"
                        onClick={() => void handleDetach(lk.asset)}
                        className="p-1 rounded-lg text-rose-600 hover:bg-rose-500/10 cursor-pointer"
                        aria-label={t('قطع اتصال دارایی', 'Detach asset')}
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}

            <div className="flex flex-wrap gap-2 pt-1">
              <select
                aria-label={t('انتخاب دارایی', 'Select asset to link')}
                value={selectedAssetId}
                onChange={(e) => setSelectedAssetId(e.target.value)}
                className="flex-1 min-w-[180px] px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
              >
                <option value="">{t('اتصال دارایی جدید...', 'Link an asset...')}</option>
                {availableAssets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} ({a.canonical_module})
                  </option>
                ))}
              </select>
              <select
                aria-label={t('نقش اثرگذاری', 'Impact role')}
                value={impactRole}
                onChange={(e) => setImpactRole(e.target.value)}
                className="px-2.5 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
              >
                <option value="affected">affected</option>
                <option value="root_cause">root_cause</option>
                <option value="compromised">compromised</option>
                <option value="containment_target">containment_target</option>
              </select>
              <button
                type="button"
                disabled={!selectedAssetId}
                onClick={() => void handleAttach()}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-bold disabled:opacity-40 cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                {t('اتصال', 'Attach')}
              </button>
            </div>
          </>
        )}
      </div>

      {/* Stage 5D — SOC Operational Workflow, 7-Gate Closure Readiness & Operational Intelligence */}
      <IncidentOperationalIntelligencePanel
        orgSlug={orgSlug}
        incidentId={incidentId}
        isLiveMode={isLiveMode}
      />

      {/* Connected Stage 3 Workflows */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 pt-1">
        <Link
          to={`${base}/technical-cases?incidentId=${encodeURIComponent(incidentId)}`}
          className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500 transition text-xs font-bold flex items-center justify-between"
        >
          <span>{t('پرونده فنی و پالایش', 'Technical Case')}</span>
          <ArrowRight className="w-3.5 h-3.5 text-emerald-600" />
        </Link>
        <Link
          to={`${base}/policies?tab=exceptions`}
          className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500 transition text-xs font-bold flex items-center justify-between"
        >
          <span>{t('استثنائات سیاست', 'Policy Exceptions')}</span>
          <ArrowRight className="w-3.5 h-3.5 text-emerald-600" />
        </Link>
        <Link
          to={`${base}/compliance?tab=breaches&incidentId=${encodeURIComponent(incidentId)}`}
          className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500 transition text-xs font-bold flex items-center justify-between"
        >
          <span>{t('ارزیابی نشت (GDPR)', 'Breach Register')}</span>
          <ArrowRight className="w-3.5 h-3.5 text-emerald-600" />
        </Link>
        <Link
          to={`${base}/remediation?incidentId=${encodeURIComponent(incidentId)}`}
          className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500 transition text-xs font-bold flex items-center justify-between"
        >
          <span>{t('اصلاح کنترل‌شده (Dry-Run)', 'Controlled Remediation')}</span>
          <ArrowRight className="w-3.5 h-3.5 text-emerald-600" />
        </Link>
      </div>
    </section>
  );
};
