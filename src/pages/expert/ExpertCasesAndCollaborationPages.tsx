/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useResolvedExpert } from '../../hooks/useResolvedWorkspace';
import { CANONICAL_MODULES, getModuleMeta } from '../../demo/modulesMeta';
import { calculateExpertMatch } from '../../services/expertService';
import {
  CollaborationApiError,
  getExpertOpportunityDetail,
  submitExpertOpportunityProposal,
  type EvidenceShareDetailDto,
  type ExpertProposalOwnDto,
  type MarketplaceOpportunityDto,
} from '../../services/collaborationApiService';
import { isUuid } from '../../services/incidentApiService';
import { MonitoringModuleId } from '../../types';
import { PageHeader } from '../../components/ui/PageHeader';
import { FilterBar } from '../../components/ui/FilterBar';
import { StatusBadge, toneFromSeverity } from '../../components/ui/StatusBadge';
import { EmptyState } from '../../components/ui/EmptyState';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { DataTable } from '../../components/ui/DataTable';
import { ConfirmDialog } from '../../components/ui/ConfirmDialog';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  DollarSign,
  FileCheck2,
  FolderKanban,
  Lock,
  MessageSquare,
  RefreshCw,
  Send,
  ShieldCheck,
  Star,
} from 'lucide-react';
import { LiveExpertWorkspacePanel } from '../../components/collaboration/LiveExpertWorkspacePanel';
import { DataModeToggle, LiveBackendErrorGate } from '../../components/common/LiveBackendControls';



export const ExpertOpportunitiesPage: React.FC = () => {
  const { lang, t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { expertRequests } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();
  const navigate = useNavigate();

  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !isDemoExpert || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const [query, setQuery] = useState('');
  const [moduleFilter, setModuleFilter] = useState<'all' | MonitoringModuleId>('all');

  // Strict privacy invariant: Experts ONLY see sanitizationApproved === true & unassigned open requests
  const visibleRequests = expertRequests
    .filter(
      (r) =>
        r.sanitizationApproved &&
        !r.selectedProposalId &&
        (r.status === 'approved_for_sharing' || r.status === 'proposals_received')
    )
    .filter((r) => (moduleFilter === 'all' ? true : r.moduleId === moduleFilter))
    .filter(
      (r) =>
        !query ||
        r.incidentTitle.toLowerCase().includes(query.toLowerCase()) ||
        r.requiredSkills.some((s) => s.toLowerCase().includes(query.toLowerCase())) ||
        r.requestId.toLowerCase().includes(query.toLowerCase())
    )
    .map((req) => ({
      req,
      match: calculateExpertMatch(currentExpert, {
        moduleId: req.moduleId,
        technicalDomain: req.technicalDomain,
        requiredSkills: req.requiredSkills,
      }),
    }))
    .sort((a, b) => b.match.overallScore - a.match.overallScore);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('تخته فرصت‌های پالایش‌شده', 'Sanitized Opportunity Board')}
        title={t('فرصت‌های باز تاییدشده (فقط شواهد پالایش‌شده)', 'Approved Sanitized Opportunities')}
        subtitle={t(
          'تمامی درخواست‌های این فهرست پیش از انتشار توسط سازمان پالایش و امضای انسانی شده‌اند.',
          'Every request displayed here passed organizational sanitization and explicit human sharing approval. Drafts and raw tenant telemetry are strictly hidden.'
        )}
      />

      <div className="inline-flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
        <button
          type="button"
          onClick={() => setDataSourceMode('api')}
          className={`px-3 py-1 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer ${
            dataSourceMode === 'api'
              ? 'bg-emerald-600 text-white'
              : 'text-[var(--text-secondary)]'
          }`}
        >
          {t('API زنده بکند', 'Live Backend API')}
        </button>
        <button
          type="button"
          onClick={() => setDataSourceMode('demo')}
          className={`px-3 py-1 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer ${
            dataSourceMode === 'demo'
              ? 'bg-emerald-600 text-white'
              : 'text-[var(--text-secondary)]'
          }`}
        >
          {t('دموی تعاملی', 'Demo Sandbox')}
        </button>
      </div>

      {dataSourceMode === 'api' ? (
        <LiveExpertWorkspacePanel defaultFocus="opportunities" />
      ) : (
        <>
      {currentExpert.verificationStatus !== 'verified' && (
        <div className="p-4 rounded-2xl border border-amber-500/40 bg-amber-500/10 flex items-center gap-3 text-xs font-bold text-amber-800 dark:text-amber-200">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>
            {t(
              'وضعیت احراز صلاحیت شما تایید شده نیست؛ می‌توانید جزئیات پالایش‌شده را مشاهده کنید اما ارسال پروپوزال مسدود است.',
              'Your account is not yet Verified — proposal submission is blocked until Platform Admin verifies your credentials.'
            )}
          </span>
        </div>
      )}

      <FilterBar
        searchValue={query}
        onSearchChange={setQuery}
        searchPlaceholder={t('جستجو بر اساس عنوان، مهارت یا شناسه REQ...', 'Search title, required skill, or REQ ID...')}
      >
        <select
          value={moduleFilter}
          onChange={(e) => setModuleFilter(e.target.value as 'all' | MonitoringModuleId)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="all">{t('همه ۶ ماژول', 'All 6 Modules')}</option>
          {CANONICAL_MODULES.map((m) => (
            <option key={m.id} value={m.id}>
              {m.shortTitle[lang]}
            </option>
          ))}
        </select>
      </FilterBar>

      {visibleRequests.length === 0 ? (
        <EmptyState
          title={t('فرصت مطابقی یافت نشد', 'No Matching Sanitized Requests')}
          description={t('فیلترهای جستجو را تغییر دهید یا منتظر تایید درخواست جدید سازمان‌ها بمانید.', 'Adjust filters or wait for organizations to approve new sanitized requests.')}
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {visibleRequests.map(({ req, match }) => {
            const mod = getModuleMeta(req.moduleId);
            return (
              <div
                key={req.id}
                onClick={() => navigate(`/expert/requests/${req.id}`)}
                className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition cursor-pointer space-y-3"
              >
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                      {req.requestId}
                    </span>
                    <StatusBadge label={mod.shortTitle[lang]} tone="info" />
                    <StatusBadge label={req.priority} tone={toneFromSeverity(req.severity)} />
                  </div>
                  <span className="px-2.5 py-0.5 rounded-lg bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-mono text-xs font-extrabold">
                    {match.overallScore}% Match
                  </span>
                </div>

                <h3 className="text-sm font-extrabold">{req.incidentTitle}</h3>
                <p className="text-xs text-[var(--text-secondary)] line-clamp-2">{req.problemDescription}</p>

                <div className="flex flex-wrap gap-1.5">
                  {req.requiredSkills.map((sk) => (
                    <span key={sk} className="px-2 py-0.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[10px] font-mono">
                      {sk}
                    </span>
                  ))}
                </div>

                <div className="pt-2 border-t border-[var(--border-subtle)] flex items-center justify-between text-[11px] text-[var(--text-muted)]">
                  <span>{req.organizationIndustry} • {req.budgetPreference}</span>
                  <span className="inline-flex items-center gap-1 font-mono text-emerald-600 dark:text-emerald-400">
                    <Lock className="w-3 h-3" /> Sanitized v{req.sanitizedVersion}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}
        </>
      )}
    </div>
  );
};

const LiveExpertRequestDetailView: React.FC<{
  collabId: string;
  onSwitchToDemo: () => void;
}> = ({ collabId, onSwitchToDemo }) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const navigate = useNavigate();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [detail, setDetail] = useState<{
    opportunity: MarketplaceOpportunityDto;
    evidence_share: EvidenceShareDetailDto;
    own_proposal: ExpertProposalOwnDto | null;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [proposedRate, setProposedRate] = useState('$120/hr');
  const [estimatedHours, setEstimatedHours] = useState('4–6 hrs');
  const [coverNote, setCoverNote] = useState('');
  const [proposedApproach, setProposedApproach] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const fetchDetail = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const res = await getExpertOpportunityDetail(collabId, clientOptions);
      setDetail(res);
    } catch (err) {
      if (err instanceof CollaborationApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [collabId, clientOptions]);

  useEffect(() => {
    void fetchDetail();
  }, [fetchDetail]);

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchDetail}
        onRetry={fetchDetail}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  if (loading || !detail) {
    return (
      <div className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)]">
        {t('در حال دریافت جزئیات پرونده پالایش‌شده...', 'Loading sanitized opportunity details...')}
      </div>
    );
  }

  const { opportunity, evidence_share, own_proposal } = detail;

  const handleSubmitLiveProposal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!coverNote.trim() || !proposedApproach.trim()) return;
    setSubmitting(true);
    try {
      const created = await submitExpertOpportunityProposal(
        opportunity.id,
        {
          proposed_rate: proposedRate.trim(),
          estimated_hours: estimatedHours.trim(),
          cover_note: coverNote.trim(),
          proposed_approach: proposedApproach.trim(),
        },
        clientOptions
      );
      setDetail((prev) => (prev ? { ...prev, own_proposal: created } : prev));
      pushToast(t('پروپوزال شما در بکند ثبت شد.', 'Proposal submitted to organization.'), 'success');
      navigate('/expert/proposals');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div>
          <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
            {opportunity.organization_name} · {opportunity.monitoring_module} · {opportunity.service_name}
          </span>
          <h2 className="text-lg font-extrabold mt-0.5">{opportunity.title}</h2>
        </div>
        <button
          type="button"
          onClick={() => void fetchDetail()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] text-xs font-bold cursor-pointer"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>{t('بروزرسانی', 'Refresh')}</span>
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-7 space-y-4">
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="flex items-center gap-2">
                <StatusBadge label={opportunity.incident_severity.toUpperCase()} tone={toneFromSeverity(opportunity.incident_severity)} />
                <StatusBadge label={`Sanitized v${evidence_share.version}`} tone="success" mono />
              </div>
              {opportunity.budget_summary && (
                <span className="text-xs font-mono text-[var(--text-muted)]">{opportunity.budget_summary}</span>
              )}
            </div>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{opportunity.problem_description}</p>
            {opportunity.required_skills.length > 0 && (
              <p className="font-mono text-[11px] text-[var(--text-muted)]">
                Required skills: {opportunity.required_skills.map((s) => s.name).join(', ')}
              </p>
            )}
          </div>

          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-emerald-500/35 space-y-3">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <h3 className="text-xs font-extrabold flex items-center gap-2">
                <Lock className="w-4 h-4 text-emerald-500" />
                <span>{t('شواهد پالایش‌شده تاییدشده توسط سازمان', 'Approved Sanitized Evidence Snapshot')}</span>
              </h3>
              <span className="text-[11px] font-mono text-emerald-600 dark:text-emerald-400">
                Digest: {evidence_share.content_digest.slice(0, 14)}
              </span>
            </div>
            {evidence_share.redaction_summary && (
              <p className="text-[11px] font-mono text-[var(--text-secondary)]">
                Redacted keys: {evidence_share.redaction_summary.redacted_key_count ?? 0}
              </p>
            )}
            <pre className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] whitespace-pre-wrap overflow-x-auto max-h-96">
              {JSON.stringify(evidence_share.shared_payload, null, 2)}
            </pre>
          </div>
        </div>

        <div className="lg:col-span-5">
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <h3 className="text-sm font-extrabold">{t('ارسال پروپوزال حل مسئله', 'Submit Remediation Proposal')}</h3>

            {own_proposal ? (
              <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 space-y-2 text-xs">
                <p className="font-bold text-emerald-700 dark:text-emerald-300">
                  {t('پروپوزال شما برای این فرصت ثبت شده است.', 'You have already submitted a proposal for this opportunity.')}
                </p>
                <StatusBadge label={own_proposal.status.toUpperCase()} tone={toneFromSeverity(own_proposal.status)} />
                <p className="text-[var(--text-secondary)]">{own_proposal.proposed_approach}</p>
              </div>
            ) : (
              <form onSubmit={handleSubmitLiveProposal} className="space-y-3 text-xs">
                <div className="grid grid-cols-2 gap-2">
                  <label className="space-y-1 block">
                    <span className="font-bold">{t('نرخ پیشنهادی', 'Proposed Rate')}</span>
                    <input value={proposedRate} onChange={(e) => setProposedRate(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
                  </label>
                  <label className="space-y-1 block">
                    <span className="font-bold">{t('زمان تخمینی', 'Est. Effort')}</span>
                    <input value={estimatedHours} onChange={(e) => setEstimatedHours(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
                  </label>
                </div>
                <label className="space-y-1 block">
                  <span className="font-bold">{t('یادداشت تخصصی *', 'Cover Note *')}</span>
                  <textarea required rows={3} value={coverNote} onChange={(e) => setCoverNote(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
                </label>
                <label className="space-y-1 block">
                  <span className="font-bold">{t('رویکرد پیشنهادی گام‌به‌گام *', 'Proposed Diagnostic Approach *')}</span>
                  <textarea required rows={3} value={proposedApproach} onChange={(e) => setProposedApproach(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
                </label>
                <button type="submit" disabled={submitting} className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50">
                  <Send className="w-4 h-4" />
                  <span>{submitting ? t('در حال ارسال...', 'Submitting...') : t('ثبت و ارسال پروپوزال', 'Submit Proposal')}</span>
                </button>
              </form>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export const ExpertRequestDetailPage: React.FC = () => {
  const { requestId } = useParams<{ requestId: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { expertRequests, proposals, submitExpertProposal } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();
  const navigate = useNavigate();

  const matchesDemoRequest = Boolean(requestId && expertRequests.some((r) => r.id === requestId));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !isDemoExpert || apiBearerToken.trim() || (!matchesDemoRequest && isUuid(requestId)) ? 'api' : 'demo'
  );

  const req = expertRequests.find((r) => r.id === requestId);
  const existingProposal = proposals.find((p) => p.requestId === requestId && p.expertId === currentExpert.id);

  const [proposedRate, setProposedRate] = useState(currentExpert.hourlyRate);
  const [estimatedHours, setEstimatedHours] = useState('4–6 hrs');
  const [coverNote, setCoverNote] = useState('');
  const [proposedApproach, setProposedApproach] = useState('');

  if (dataSourceMode === 'api' && requestId) {
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow={t('جزئیات درخواست پالایش‌شده', 'Sanitized Request Detail')}
          title={t('پرونده فرصت همکاری متخصص', 'Marketplace Collaboration Opportunity')}
          breadcrumbs={[
            { label: t('فرصت‌ها', 'Opportunities'), onClick: () => navigate('/expert/opportunities') },
            { label: requestId.slice(0, 8) },
          ]}
          actions={<DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />}
        />
        <LiveExpertRequestDetailView
          collabId={requestId}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      </div>
    );
  }

  if (!req || !req.sanitizationApproved) {
    return (
      <div className="space-y-4">
        <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />
        <EmptyState
          title={t('درخواست در دسترس نیست', 'Request Unavailable or Pending Sanitization')}
          description={t(
            'این پرونده یا وجود ندارد یا هنوز مجوز انتشار شواهد پالایش‌شده توسط سازمان صادر نشده است.',
            'This request does not exist or has not cleared organization sanitization approval.'
          )}
          action={
            <Link to="/expert/opportunities" className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold">
              {t('بازگشت به فرصت‌ها', 'Back to Opportunities')}
            </Link>
          }
        />
      </div>
    );
  }

  const mod = getModuleMeta(req.moduleId);
  const match = calculateExpertMatch(currentExpert, {
    moduleId: req.moduleId,
    technicalDomain: req.technicalDomain,
    requiredSkills: req.requiredSkills,
  });

  const canBid = currentExpert.verificationStatus === 'verified' && !existingProposal && !req.selectedProposalId;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canBid || !coverNote.trim() || !proposedApproach.trim()) return;
    const created = submitExpertProposal({
      requestId: req.id,
      expertId: currentExpert.id,
      proposedRate,
      estimatedHours,
      coverNote,
      proposedApproach,
    });
    if (created) {
      pushToast(t('پروپوزال شما با موفقیت برای سازمان ارسال شد.', 'Proposal submitted to organization.'), 'success');
      navigate('/expert/proposals');
    } else {
      pushToast(t('ارسال پروپوزال مجاز نشد.', 'Proposal blocked by verification or sanitization policy.'), 'error');
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={`${req.requestId} · ${t('جزئیات درخواست پالایش‌شده', 'Sanitized Request Detail')}`}
        title={req.incidentTitle}
        subtitle={`${req.organizationIndustry} · ${mod.title[lang]} · ${req.budgetPreference}`}
        breadcrumbs={[
          { label: t('فرصت‌ها', 'Opportunities'), onClick: () => navigate('/expert/opportunities') },
          { label: req.requestId },
        ]}
        actions={<DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />}
      />

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-7 space-y-4">
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="flex items-center gap-2">
                <StatusBadge label={req.priority} tone={toneFromSeverity(req.severity)} />
                <StatusBadge label={`Sanitized v${req.sanitizedVersion}`} tone="success" mono />
              </div>
              <span className="text-[11px] font-mono text-[var(--text-muted)]">
                Expires: {req.expiresAt.slice(0, 16)}
              </span>
            </div>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{req.problemDescription}</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs pt-2 border-t border-[var(--border-subtle)]">
              <div>
                <span className="font-bold block text-[var(--text-muted)]">{t('اقدامات داخلی انجام‌شده', 'Internal Actions Taken')}</span>
                <span>{req.actionsTaken}</span>
              </div>
              <div>
                <span className="font-bold block text-[var(--text-muted)]">{t('خروجی مورد انتظار', 'Expected Outcome')}</span>
                <span>{req.expectedOutcome}</span>
              </div>
            </div>
          </div>

          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-emerald-500/35 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-extrabold flex items-center gap-2">
                <Lock className="w-4 h-4 text-emerald-500" />
                <span>{t('شواهد فنی پالایش‌شده (تایید سازمان)', 'Approved Sanitized Evidence Artifact')}</span>
              </h3>
              <span className="text-[11px] font-mono text-emerald-600 dark:text-emerald-400">
                Approved by: {req.approvedBy || 'Org Privacy Reviewer'}
              </span>
            </div>
            <pre className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] whitespace-pre-wrap overflow-x-auto leading-relaxed">
              {req.sanitizedEvidence}
            </pre>
          </div>
        </div>

        <div className="lg:col-span-5 space-y-4">
          {/* Match Score Breakdown */}
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-extrabold">{t('تحلیل تطابق شما با پرونده', 'Your Match Breakdown')}</h3>
              <span className="font-mono text-lg font-extrabold text-emerald-600 dark:text-emerald-400">
                {match.overallScore}%
              </span>
            </div>
            <div className="grid grid-cols-2 gap-2 text-[11px] font-mono">
              <div className="p-2 rounded-xl bg-[var(--bg-surface)]">Module: {match.domainScore}/40</div>
              <div className="p-2 rounded-xl bg-[var(--bg-surface)]">Skills: {match.skillsScore}/30</div>
              <div className="p-2 rounded-xl bg-[var(--bg-surface)]">Track: {match.ratingScore}/15</div>
              <div className="p-2 rounded-xl bg-[var(--bg-surface)]">Avail: {match.availabilityScore}/15</div>
            </div>
            <ul className="space-y-1 text-[11px] text-[var(--text-secondary)]">
              {match.reasons.map((r, i) => (
                <li key={i}>• {r[lang]}</li>
              ))}
            </ul>
          </div>

          {/* Proposal Form */}
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <h3 className="text-sm font-extrabold">{t('ارسال پروپوزال حل مسئله', 'Submit Remediation Proposal')}</h3>

            {existingProposal ? (
              <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 space-y-2 text-xs">
                <p className="font-bold text-emerald-700 dark:text-emerald-300">
                  {t('پروپوزال شما قبلاً برای این پرونده ثبت شده است.', 'You already submitted a proposal for this request.')}
                </p>
                <StatusBadge label={existingProposal.status.toUpperCase()} tone={toneFromSeverity(existingProposal.status)} />
              </div>
            ) : req.selectedProposalId ? (
              <div className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)] space-y-2">
                <p className="font-bold text-[var(--text-primary)]">
                  {t('متخصص دیگری برای این پرونده انتخاب شده است.', 'Another expert proposal has already been selected for this request.')}
                </p>
                <p>{t('امکان ارسال پروپوزال جدید برای درخواست‌های بسته‌شده وجود ندارد.', 'Proposal submission is closed once a single expert is selected.')}</p>
              </div>
            ) : currentExpert.verificationStatus !== 'verified' ? (
              <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/35 text-xs text-amber-800 dark:text-amber-200 space-y-2">
                <p className="font-bold">
                  {t('ارسال پروپوزال نیازمند تایید صلاحیت توسط مدیر پلتفرم است.', 'Proposal submission requires Verified Expert status.')}
                </p>
                <Link to="/expert/credentials" className="inline-block font-bold underline">
                  {t('بررسی وضعیت مدارک →', 'Check Credentials →')}
                </Link>
              </div>
            ) : (
              <form onSubmit={handleSubmit} className="space-y-3 text-xs">
                <div className="grid grid-cols-2 gap-2">
                  <label className="space-y-1 block">
                    <span className="font-bold">{t('نرخ پیشنهادی (دمو)', 'Proposed Rate')}</span>
                    <input value={proposedRate} onChange={(e) => setProposedRate(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
                  </label>
                  <label className="space-y-1 block">
                    <span className="font-bold">{t('زمان تخمینی', 'Est. Effort')}</span>
                    <input value={estimatedHours} onChange={(e) => setEstimatedHours(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
                  </label>
                </div>
                <label className="space-y-1 block">
                  <span className="font-bold">{t('یادداشت تخصصی', 'Cover Note *')}</span>
                  <textarea required rows={3} value={coverNote} onChange={(e) => setCoverNote(e.target.value)} placeholder={t('تجربه مشابه خود را توضیح دهید...', 'Explain relevant remediation experience...')} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
                </label>
                <label className="space-y-1 block">
                  <span className="font-bold">{t('رویکرد پیشنهادی گام‌به‌گام', 'Proposed Diagnostic Approach *')}</span>
                  <textarea required rows={3} value={proposedApproach} onChange={(e) => setProposedApproach(e.target.value)} placeholder={t('گام‌های بررسی و تست در استیجینگ...', 'Outline root-cause validation & staging rollback guardrails...')} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
                </label>
                <button type="submit" className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold flex items-center justify-center gap-2 cursor-pointer">
                  <Send className="w-4 h-4" />
                  <span>{t('ثبت و ارسال پروپوزال', 'Submit Proposal')}</span>
                </button>
              </form>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export const ExpertProposalsPage: React.FC = () => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { proposals, projects } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();
  const navigate = useNavigate();

  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !isDemoExpert || apiBearerToken.trim() ? 'api' : 'demo'
  );

  const myProposals = proposals.filter((p) => p.expertId === currentExpert.id);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="MY PROPOSALS"
        title={t('پروپوزال‌های ارسالی من', 'My Submitted Proposals')}
        subtitle={t('پروپوزال‌ها منحصراً متعلق به حساب فعلی شما هستند و وضعیت پذیرش یا رد خودکار سازمان را نشان می‌دهند.', 'Scoped strictly to your Expert profile. Accepted proposals unlock dedicated Collaboration Rooms.')}
      />
      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveExpertWorkspacePanel defaultFocus="proposals" />
      ) : (
        <>
          {!isDemoExpert && (
            <DemoNotice
              text={t(
                'در حال نمایش داده‌های دمو هستید. برای مدیریت پروپوزال‌های واقعی به حالت API زنده بکند بروید.',
                'Viewing browser demo sandbox. Switch to Live Backend API for persisted proposals.'
              )}
            />
          )}

          {myProposals.length === 0 ? (
            <EmptyState
              title={t('هنوز پروپوزالی ارسال نکرده‌اید', 'No Proposals Submitted Yet')}
              description={t('برای ارسال پروپوزال، وارد بخش فرصت‌های باز پالایش‌شده شوید.', 'Browse approved sanitized opportunities to submit your first proposal.')}
              action={
                <Link to="/expert/opportunities" className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold">
                  {t('مشاهده فرصت‌ها', 'Browse Opportunities')}
                </Link>
              }
            />
          ) : (
            <div className="space-y-3">
              {myProposals.map((p) => {
                const linkedProj = projects.find((pj) => pj.requestId === p.requestId && pj.expertId === currentExpert.id);
                return (
                  <div key={p.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col md:flex-row md:items-center justify-between gap-4">
                    <div className="space-y-1.5">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">{p.incidentTicket}</span>
                        <StatusBadge label={p.status.toUpperCase()} tone={toneFromSeverity(p.status)} />
                        <span className="text-[11px] font-mono text-[var(--text-muted)]">{p.submittedAt}</span>
                      </div>
                      <h3 className="text-sm font-extrabold">{p.caseTitle}</h3>
                      <p className="text-xs text-[var(--text-secondary)]">{p.proposedRate} • {p.estimatedHours}</p>
                    </div>

                    {linkedProj && (
                      <button
                        onClick={() => navigate(`/expert/collaboration/${linkedProj.id}`)}
                        className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold shrink-0 cursor-pointer"
                      >
                        {t('ورود به اتاق همکاری →', 'Open Collaboration Room →')}
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
};

export const ExpertProjectsPage: React.FC = () => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { projects } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();
  const navigate = useNavigate();

  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !isDemoExpert || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const myProjects = projects.filter((p) => p.expertId === currentExpert.id);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="SELECTED PROJECTS"
        title={t('پروژه‌های منتخب من', 'My Selected Collaboration Projects')}
        subtitle={t('فقط پروژه‌هایی که سازمان پروپوزال شما را در آن انتخاب کرده است اینجا نمایش داده می‌شوند.', 'Isolated list of engagements where your proposal was selected by the organization.')}
      />
      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveExpertWorkspacePanel defaultFocus="room" />
      ) : (
        <>
      {!isDemoExpert && (
        <DemoNotice
          text={t(
            'اطلاعات زیر برای فضای دمو است؛ برای مدیریت پروژه‌های واقعی به حالت API زنده بکند بروید.',
            'Entries below reflect the Demo Sandbox. Switch to Live Backend API mode above for persisted engagements.'
          )}
        />
      )}

      {myProjects.length === 0 ? (
        <EmptyState
          title={t('پروژه فعالی ندارید', 'No Selected Projects')}
          description={t('پس از تایید پروپوزال توسط سازمان، پروژه در این فهرست ظاهر می‌شود.', 'Projects appear here once an organization accepts your proposal.')}
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {myProjects.map((proj) => {
            const done = proj.milestones.filter((m) => m.completed).length;
            return (
              <div
                key={proj.id}
                onClick={() => navigate(`/expert/collaboration/${proj.id}`)}
                className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition cursor-pointer space-y-3"
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                    {proj.incidentTicket}
                  </span>
                  <StatusBadge label={proj.status.toUpperCase()} tone={toneFromSeverity(proj.status)} />
                </div>
                <h3 className="text-sm font-extrabold">{proj.title}</h3>
                <p className="text-xs text-[var(--text-secondary)]">
                  {proj.organizationName} ({proj.organizationIndustry}) • {proj.agreedRate}
                </p>
                <div className="flex items-center justify-between text-[11px] font-mono text-[var(--text-muted)] pt-2 border-t border-[var(--border-subtle)]">
                  <span>Milestones: {done}/{proj.milestones.length}</span>
                  <span>Messages: {proj.messages.length}</span>
                </div>
              </div>
            );
          })}
        </div>
      )}
        </>
      )}
    </div>
  );
};

export const ExpertCollaborationPage: React.FC = () => {
  const { projectId } = useParams<{ projectId: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { projects, expertRequests, sendCollaborationMessage, toggleMilestone } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();
  const navigate = useNavigate();

  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !isDemoExpert || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const myProjects = projects.filter((p) => p.expertId === currentExpert.id);
  const project = myProjects.find((p) => p.id === projectId) || myProjects[0];

  const [msgText, setMsgText] = useState('');
  const [snippet, setSnippet] = useState('');
  const [attachment, setAttachment] = useState('');

  if (dataSourceMode === 'api') {
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow={t('اتاق همکاری متخصص', 'Expert Collaboration')}
          title={t('اتاق همکاری امن متخصص (API زنده)', 'Scoped Expert Collaboration Room (Live API)')}
        />
        <div className="inline-flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <button
            type="button"
            onClick={() => setDataSourceMode('api')}
            className="px-3 py-1 rounded-md text-xs font-bold bg-emerald-600 text-white whitespace-nowrap shrink-0 cursor-pointer"
          >
            {t('API زنده بکند', 'Live Backend API')}
          </button>
          <button
            type="button"
            onClick={() => setDataSourceMode('demo')}
            className="px-3 py-1 rounded-md text-xs font-bold text-[var(--text-secondary)] whitespace-nowrap shrink-0 cursor-pointer"
          >
            {t('دموی تعاملی', 'Demo Sandbox')}
          </button>
        </div>
        <LiveExpertWorkspacePanel defaultFocus="room" initialCollabId={projectId} />
      </div>
    );
  }

  if (!project) {
    return (
      <EmptyState
        title={t('اتاق همکاری فعالی یافت نشد', 'No Active Collaboration Room')}
        description={t('در حال حاضر هیچ پروژه منتخبی برای پروفایل شما ثبت نشده است.', 'No selected collaboration project is assigned to your expert profile.')}
      />
    );
  }

  const linkedReq = expertRequests.find((r) => r.id === project.requestId);

  const handleSend = (e: React.FormEvent) => {
    e.preventDefault();
    if (!msgText.trim()) return;
    sendCollaborationMessage(
      project.id,
      'expert',
      currentExpert.id,
      currentExpert.name,
      msgText,
      snippet.trim() || undefined,
      attachment.trim() || undefined
    );
    setMsgText('');
    setSnippet('');
    setAttachment('');
    pushToast(t('پیام در اتاق همکاری ثبت شد.', 'Message posted to collaboration room.'), 'success');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={`${t('اتاق همکاری متخصص', 'Expert Collaboration')} · ${project.incidentTicket}`}
        title={project.title}
        subtitle={`${project.organizationName} · ${project.agreedRate}`}
        actions={
          <div className="flex items-center gap-2 flex-wrap">
            {myProjects.length > 1 && (
              <select
                value={project.id}
                onChange={(e) => navigate(`/expert/collaboration/${e.target.value}`)}
                className="px-3 py-2 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs font-bold"
              >
                {myProjects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.incidentTicket} — {p.organizationName}
                  </option>
                ))}
              </select>
            )}
            <Link
              to="/expert/reports"
              className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold inline-flex items-center gap-1.5"
            >
              <FileCheck2 className="w-4 h-4" />
              <span>{t('ارسال گزارش حل نهایی', 'Submit Resolution Report')}</span>
            </Link>
          </div>
        }
      />

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-4 space-y-4">
          <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <h3 className="text-xs font-extrabold">{t('مایلستون‌های پروژه', 'Project Milestones')}</h3>
            <div className="space-y-2">
              {project.milestones.map((ms) => (
                <button
                  key={ms.id}
                  type="button"
                  onClick={() => toggleMilestone(project.id, ms.id)}
                  className="w-full text-start p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-start gap-2.5 text-xs cursor-pointer"
                >
                  <CheckCircle2 className={`w-4 h-4 shrink-0 mt-0.5 ${ms.completed ? 'text-emerald-500' : 'text-[var(--text-muted)]'}`} />
                  <span className={ms.completed ? 'line-through text-[var(--text-muted)]' : 'font-semibold'}>
                    {ms.title[lang]}
                  </span>
                </button>
              ))}
            </div>
          </div>

          {linkedReq && (
            <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-emerald-500/35 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-extrabold flex items-center gap-1.5">
                  <Lock className="w-3.5 h-3.5 text-emerald-500" />
                  <span>{t('شواهد پالایش‌شده پرونده', 'Bound Sanitized Artifact')}</span>
                </span>
                <span className="font-mono text-[10px]">v{linkedReq.sanitizedVersion}</span>
              </div>
              <pre className="p-3 rounded-xl bg-[var(--bg-surface)] font-mono text-[10px] whitespace-pre-wrap overflow-x-auto">
                {linkedReq.sanitizedEvidence}
              </pre>
            </div>
          )}
        </div>

        <div className="lg:col-span-8 p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col gap-4">
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-3 gap-2 flex-wrap">
            <h3 className="text-sm font-extrabold flex items-center gap-2">
              <MessageSquare className="w-4 h-4 text-emerald-500" />
              <span>{t('گفتگوی فنی امن با تیم سازمان', 'Scoped Technical Thread')}</span>
            </h3>
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-mono text-emerald-600 dark:text-emerald-400 flex items-center gap-1">
                <Lock className="w-3 h-3" /> Sanitized Evidence Bound
              </span>
              <StatusBadge label={project.status.toUpperCase()} tone={toneFromSeverity(project.status)} />
            </div>
          </div>

          <div className="space-y-3 max-h-[420px] overflow-y-auto pe-1">
            {project.messages.map((m) => (
              <div
                key={m.id}
                className={`p-3.5 rounded-2xl border text-xs space-y-2 ${
                  m.senderRole === 'system'
                    ? 'bg-emerald-500/8 border-emerald-500/25'
                    : m.senderRole === 'expert'
                    ? 'bg-sky-500/8 border-sky-500/25'
                    : 'bg-[var(--bg-surface)] border-[var(--border-subtle)]'
                }`}
              >
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-extrabold">{m.senderName}</span>
                  <span className="font-mono text-[var(--text-muted)]">{m.timestamp}</span>
                </div>
                <p className="leading-relaxed">{m.text}</p>
                {m.codeSnippet && (
                  <pre className="p-2.5 rounded-xl bg-neutral-950 text-emerald-300 font-mono text-[10px] overflow-x-auto">
                    {m.codeSnippet}
                  </pre>
                )}
                {m.attachmentName && (
                  <span className="inline-block px-2 py-0.5 rounded-md bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono text-[10px]">
                    📎 {m.attachmentName}
                  </span>
                )}
              </div>
            ))}
          </div>

          <form onSubmit={handleSend} className="space-y-2 pt-2 border-t border-[var(--border-subtle)] text-xs">
            <textarea
              rows={2}
              value={msgText}
              onChange={(e) => setMsgText(e.target.value)}
              placeholder={t('پاسخ فنی یا پچ پیشنهادی را بنویسید...', 'Write technical guidance or diagnostic response...')}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <input
                value={snippet}
                onChange={(e) => setSnippet(e.target.value)}
                placeholder={t('قطعه کد / کانفیگ (اختیاری)', 'Optional patch / SQL snippet')}
                className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
              <input
                value={attachment}
                onChange={(e) => setAttachment(e.target.value)}
                placeholder={t('نام فایل پیوست (دمو، اختیاری)', 'Attachment filename (demo)')}
                className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </div>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold inline-flex items-center gap-1.5 cursor-pointer">
              <Send className="w-3.5 h-3.5" />
              <span>{t('ارسال پیام', 'Send Message')}</span>
            </button>
          </form>
        </div>
      </div>
    </div>
  );
};

export const ExpertMessagesPage: React.FC = () => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { projects } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();
  const navigate = useNavigate();

  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !isDemoExpert || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const myProjects = projects.filter((p) => p.expertId === currentExpert.id);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="SCOPED INBOX"
        title={t('پیام‌ها و پیوست‌های پالایش‌شده', 'Messages & Sanitized Attachments')}
        subtitle={t('تمامی گفتگوهای شما در چارچوب پروژه‌های منتخب و کاملاً ایزوله از داده‌های خام سازمان انجام می‌شود.', 'All conversations remain strictly bound to active selected projects.')}
      />
      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveExpertWorkspacePanel defaultFocus="room" />
      ) : (
        <>
      {!isDemoExpert && (
        <DemoNotice
          text={t(
            'رشته‌پیام‌های این بخش متعلق به فضای دمو هستند؛ برای گفتگوهای واقعی به حالت API زنده بکند بروید.',
            'Threads below reflect the Demo Sandbox. Switch to Live Backend API mode above for persisted collaboration messages.'
          )}
        />
      )}

      {myProjects.length === 0 ? (
        <EmptyState
          title={t('رشته گفتگویی وجود ندارد', 'No Message Threads')}
          description={t('پس از انتخاب پروپوزال توسط سازمان، رشته گفتگو اینجا فعال می‌شود.', 'Threads unlock once an organization accepts your proposal.')}
        />
      ) : (
        <div className="space-y-4">
          {myProjects.map((proj) => {
            const lastMsg = proj.messages[proj.messages.length - 1];
            return (
              <div
                key={proj.id}
                onClick={() => navigate(`/expert/collaboration/${proj.id}`)}
                className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 cursor-pointer space-y-2"
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                    {proj.incidentTicket} — {proj.organizationName}
                  </span>
                  <span className="text-[11px] font-mono text-[var(--text-muted)]">
                    {proj.messages.length} msgs • {proj.attachments.length} files
                  </span>
                </div>
                <h3 className="text-sm font-extrabold">{proj.title}</h3>
                {lastMsg && (
                  <p className="text-xs text-[var(--text-secondary)]">
                    <span className="font-bold">{lastMsg.senderName}:</span> {lastMsg.text}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}
        </>
      )}
    </div>
  );
};

export const ExpertResolutionReportsPage: React.FC = () => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { projects, resolutionReports, submitResolutionReport } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();

  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !isDemoExpert || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const myProjects = projects.filter((p) => p.expertId === currentExpert.id);
  const submittableProjects = myProjects.filter((p) => p.status === 'in_collaboration');
  const myReports = resolutionReports.filter((r) => r.submittedByExpertId === currentExpert.id);

  const [selectedProjectId, setSelectedProjectId] = useState(submittableProjects[0]?.id || myProjects[0]?.id || '');
  const [rootCauseSummary, setRootCauseSummary] = useState('');
  const [remediationSteps, setRemediationSteps] = useState('');
  const [verificationEvidence, setVerificationEvidence] = useState('');
  const [preventionRecommendations, setPreventionRecommendations] = useState('');
  const [confirmSubmitReport, setConfirmSubmitReport] = useState(false);

  const executeSubmit = () => {
    if (!selectedProjectId || !rootCauseSummary.trim() || !remediationSteps.trim()) return;
    const rep = submitResolutionReport({
      projectId: selectedProjectId,
      expertId: currentExpert.id,
      expertName: currentExpert.name,
      rootCauseSummary,
      remediationSteps,
      verificationEvidence: verificationEvidence || 'Verified cleanly in staging environment.',
      preventionRecommendations: preventionRecommendations || 'Add policy threshold alert & CI canary check.',
    });
    if (rep) {
      setRootCauseSummary('');
      setRemediationSteps('');
      setVerificationEvidence('');
      setPreventionRecommendations('');
      pushToast(
        t('گزارش حل نهایی برای تایید مدیر سازمان ارسال شد.', 'Resolution Report submitted for Organization Admin approval.'),
        'success'
      );
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProjectId || !rootCauseSummary.trim() || !remediationSteps.trim()) return;
    setConfirmSubmitReport(true);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('بستن پرونده و گزارش حل', 'Resolution & Reporting')}
        title={t('ارسال و پیگیری گزارش حل نهایی', 'Resolution Reports')}
        subtitle={t(
          'پس از تایید گزارش حل توسط سازمان، رخداد بسته شده و خروجی آن به مقاله پایگاه دانش سازمانی تبدیل می‌شود.',
          'Submitting a structured Resolution Report sends it for Org Admin review. Upon approval, the incident closes and publishes an organizational Knowledge Base runbook.'
        )}
      />

      <div className="inline-flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
        <button
          type="button"
          onClick={() => setDataSourceMode('api')}
          className={`px-3 py-1 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer ${
            dataSourceMode === 'api'
              ? 'bg-emerald-600 text-white'
              : 'text-[var(--text-secondary)]'
          }`}
        >
          {t('API زنده بکند', 'Live Backend API')}
        </button>
        <button
          type="button"
          onClick={() => setDataSourceMode('demo')}
          className={`px-3 py-1 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer ${
            dataSourceMode === 'demo'
              ? 'bg-emerald-600 text-white'
              : 'text-[var(--text-secondary)]'
          }`}
        >
          {t('دموی تعاملی', 'Demo Sandbox')}
        </button>
      </div>

      {dataSourceMode === 'api' ? (
        <LiveExpertWorkspacePanel defaultFocus="resolution" />
      ) : (
        <>
      {submittableProjects.length > 0 && (
        <form onSubmit={handleSubmit} className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 text-xs">
          <h3 className="text-sm font-extrabold">{t('ثبت گزارش حل نهایی جدید', 'Submit New Resolution Report')}</h3>
          <label className="space-y-1 block">
            <span className="font-bold">{t('پروژه مرتبط', 'Target Project')}</span>
            <select
              value={selectedProjectId}
              onChange={(e) => setSelectedProjectId(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold"
            >
              {submittableProjects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.incidentTicket} — {p.title}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('خلاصه علت ریشه‌ای (Root Cause) *', 'Root Cause Summary *')}</span>
            <textarea required rows={3} value={rootCauseSummary} onChange={(e) => setRootCauseSummary(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('گام‌های دقیق رفع خطا (Playbook) *', 'Remediation Steps *')}</span>
            <textarea required rows={3} value={remediationSteps} onChange={(e) => setRemediationSteps(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="space-y-1 block">
              <span className="font-bold">{t('شواهد راستی‌آزمایی', 'Verification Evidence')}</span>
              <textarea rows={2} value={verificationEvidence} onChange={(e) => setVerificationEvidence(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('توصیه‌های پیشگیری', 'Prevention Checklist')}</span>
              <textarea rows={2} value={preventionRecommendations} onChange={(e) => setPreventionRecommendations(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
            </label>
          </div>
          <button type="submit" className="px-5 py-2.5 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">
            {t('ارسال گزارش برای تایید سازمان', 'Submit Report for Org Review')}
          </button>
        </form>
      )}

      <div className="space-y-3">
        <h3 className="text-sm font-extrabold">{t('گزارش‌های ثبت‌شده من', 'Submitted Reports History')}</h3>
        {myReports.length === 0 ? (
          <EmptyState
            title={t('گزارشی ثبت نشده است', 'No Reports Submitted Yet')}
            description={t('گزارش‌های حل نهایی شما و نتیجه بازبینی سازمان اینجا نمایش داده می‌شوند.', 'Reports submitted from active collaboration projects appear here.')}
          />
        ) : (
          myReports.map((r) => (
            <div key={r.id} className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs font-bold">{r.id} · {r.submittedAt}</span>
                <StatusBadge label={r.status.toUpperCase()} tone={toneFromSeverity(r.status)} />
              </div>
              <p className="text-xs font-bold">{r.rootCauseSummary}</p>
              <p className="text-xs text-[var(--text-secondary)]">{r.remediationSteps}</p>
              {r.reviewComment && (
                <p className="text-[11px] text-amber-700 dark:text-amber-300">
                  Reviewer Note ({r.reviewedBy}): {r.reviewComment}
                </p>
              )}
            </div>
          ))
        )}
      </div>

      <ConfirmDialog
        open={confirmSubmitReport}
        onClose={() => setConfirmSubmitReport(false)}
        onConfirm={() => {
          setConfirmSubmitReport(false);
          executeSubmit();
        }}
        title={t('تایید ارسال گزارش حل نهایی', 'Confirm Resolution Report Submission')}
        description={t(
          'پس از ارسال، این گزارش برای بررسی و تایید نهایی مدیر سازمان ارسال می‌شود تا در صورت تایید، رخداد بسته شده و به پایگاه دانش سازمان اضافه گردد.',
          'Submitting sends your root-cause summary and remediation playbook to the Organization Admin for final approval and Knowledge Base archiving.'
        )}
        confirmLabel={t('ارسال نهایی گزارش', 'Submit Resolution Report')}
        cancelLabel={t('بازگشت', 'Cancel')}
      />
        </>
      )}
    </div>
  );
};

export const ExpertReviewsPage: React.FC = () => {
  const { lang, t } = useUiPreferences();
  const { expertReviews } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();

  const myReviews = expertReviews.filter((r) => r.expertId === currentExpert.id);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="REVIEWS & ACTIVITY"
        title={t('بازخورد سازمان‌ها و سابقه عملکرد', 'Activity & Organization Reviews')}
        subtitle={`${t('میانگین امتیاز:', 'Average Rating:')} ${currentExpert.rating}/5 • ${currentExpert.completedCases} ${t('پرونده تکمیل‌شده', 'Completed Cases')}`}
      />
      {!isDemoExpert && (
        <DemoNotice
          text={t(
            'نظرات و امتیازهای این صفحه مربوط به پرونده‌های فضای دمو هستند.',
            'Reviews shown here reflect isolated browser sandbox cases.'
          )}
        />
      )}

      {myReviews.length === 0 ? (
        <EmptyState
          title={t('هنوز بازخوردی ثبت نشده', 'No Reviews Yet')}
          description={t('پس از تکمیل پروژه‌های همکاری، بازخورد سازمان‌ها اینجا درج می‌شود.', 'Organization reviews appear after project completion.')}
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {myReviews.map((rev) => (
            <div key={rev.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                  {rev.incidentTicket} • {rev.organizationName}
                </span>
                <span className="inline-flex items-center gap-1 text-xs font-bold text-amber-500">
                  <Star className="w-3.5 h-3.5 fill-amber-400" /> {rev.rating.toFixed(1)}
                </span>
              </div>
              <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{rev.comment[lang]}</p>
              <span className="text-[10px] font-mono text-[var(--text-muted)] block">{rev.createdAt}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export const ExpertEarningsPage: React.FC = () => {
  const { t } = useUiPreferences();
  const { expertEarnings } = usePlatformStore();
  const { expert: currentExpert } = useResolvedExpert();

  const myEarnings = expertEarnings.filter((e) => e.expertId === currentExpert.id);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('سوابق مالی · قابلیت دمو', 'Financial Ledger · Demo')}
        title={t('سوابق مالی و تسویه پروژه‌ها (دمو)', 'Earnings & Financial Records (Demo)')}
        subtitle={t('فقط جهت نمایش جریان مالی توافق‌نامه‌های نمونه؛ بدون اتصال واقعی به درگاه بانکی یا امانی.', 'Demonstrative billing ledger reflecting approved project records only — no live payment gateway.')}
        actions={<StatusBadge label={t('قابلیت دمو / آینده', 'Demo / Planned Capability')} tone="neutral" />}
      />

      <DemoNotice
        text={t(
          'تمامی مبالغ و وضعیت‌های «تسویه دمو» شبیه‌سازی‌شده هستند و تراکنش مالی واقعی پردازش نمی‌شود.',
          'Simulated Financial Records: all amounts and escrow/settlement badges are strictly demonstrative.'
        )}
      />

      <DataTable
        rows={myEarnings}
        keyExtractor={(r) => r.id}
        emptyState={
          <EmptyState
            title={t('رکورد مالی دمو وجود ندارد', 'No Demo Earning Records')}
            description={t('با تایید گزارش حل نهایی در پروژه‌های منتخب، رکورد دمو ثبت می‌شود.', 'Demo settlement records are generated when a Resolution Report is approved.')}
          />
        }
        columns={[
          { key: 'ticket', header: t('پرونده', 'Ticket'), render: (r) => <span className="font-mono font-bold">{r.incidentTicket}</span> },
          { key: 'org', header: t('سازمان', 'Organization'), render: (r) => r.organizationName },
          { key: 'hours', header: t('ساعت ثبت‌شده', 'Hours'), render: (r) => <span className="font-mono">{r.hoursLogged}h</span> },
          { key: 'amount', header: t('مبلغ (دمو)', 'Amount (Demo)'), render: (r) => <span className="font-mono font-bold">{r.amountLabel}</span> },
          { key: 'status', header: t('وضعیت', 'Status'), render: (r) => <StatusBadge label={r.status.toUpperCase()} tone={r.status === 'settled_demo' ? 'success' : 'warning'} /> },
          { key: 'date', header: t('تاریخ', 'Date'), render: (r) => <span className="font-mono text-[11px] text-[var(--text-muted)]">{r.date}</span> },
        ]}
      />
    </div>
  );
};
