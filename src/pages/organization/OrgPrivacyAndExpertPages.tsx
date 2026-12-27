/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';
import { rankExpertsForCase } from '../../services/expertService';
import { formatDigestForDisplay } from '../../services/sanitizationService';
import { SanitizedArtifact } from '../../types';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge, toneFromSeverity } from '../../components/ui/StatusBadge';
import { EmptyState } from '../../components/ui/EmptyState';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { ConfirmDialog } from '../../components/ui/ConfirmDialog';
import { DataModeToggle, LiveBackendErrorGate } from '../../components/common/LiveBackendControls';
import {
  approveCollaborationEvidenceShare,
  CollaborationApiError,
  listCollaborationEvidenceShares,
  listOrganizationCollaborations,
  previewCollaborationEvidence,
  type CollaborationRequestOrgDto,
  type EvidenceCategory,
  type EvidencePreviewDto,
  type EvidenceShareSummaryDto,
} from '../../services/collaborationApiService';
import { getAuthorizationMe, type AuthorizationMeDto } from '../../services/incidentApiService';
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  Edit3,
  FileCheck2,
  Lock,
  MessageSquare,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  UserCheck,
} from 'lucide-react';
import { LiveOrgCollaborationWorkspace } from '../../components/collaboration/LiveOrgCollaborationWorkspace';

const CollaborationSubNav: React.FC<{ orgSlug: string; active: 'sanitization' | 'requests' | 'room' }> = ({
  orgSlug,
  active,
}) => {
  const { t } = useUiPreferences();
  const base = `/org/${orgSlug}`;
  const items = [
    { id: 'sanitization', label: t('۱. پالایش و تایید شواهد', '1. Privacy & Sanitization'), to: `${base}/sanitization` },
    { id: 'requests', label: t('۲. درخواست و انتخاب متخصص', '2. Expert Requests & Proposals'), to: `${base}/expert-requests` },
    { id: 'room', label: t('۳. اتاق همکاری و نتیجه', '3. Collaboration Room'), to: `${base}/collaboration` },
  ] as const;

  return (
    <div className="flex flex-wrap gap-1.5 border-b border-[var(--border-subtle)] pb-3">
      {items.map((item) => (
        <Link
          key={item.id}
          to={item.to}
          className={`px-3.5 py-1.5 rounded-xl text-xs font-bold transition whitespace-nowrap ${
            active === item.id
              ? 'bg-emerald-600 text-white'
              : 'bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
          }`}
        >
          {item.label}
        </Link>
      ))}
    </div>
  );
};

const EVIDENCE_CATEGORY_OPTIONS: Array<{ id: EvidenceCategory; labelEn: string; labelFa: string }> = [
  { id: 'incident_summary', labelEn: 'Incident Summary', labelFa: 'خلاصه رخداد' },
  { id: 'timeline_events', labelEn: 'Timeline Events', labelFa: 'خط زمانی رخداد' },
  { id: 'alerts', labelEn: 'Correlated Alerts', labelFa: 'هشدارهای همبسته' },
  { id: 'log_events', labelEn: 'Telemetry Logs', labelFa: 'لاگ‌های تله‌متری' },
  { id: 'metric_series', labelEn: 'Metric Series', labelFa: 'سری‌های متریک' },
  { id: 'service_health', labelEn: 'Service Health', labelFa: 'سلامت سرویس و وابستگی‌ها' },
];

const LiveOrgSanitizationWorkbench: React.FC<{
  orgSlug: string;
  onSwitchToDemo: () => void;
}> = ({ orgSlug, onSwitchToDemo }) => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [collabs, setCollabs] = useState<CollaborationRequestOrgDto[]>([]);
  const [selectedCollabId, setSelectedCollabId] = useState('');
  const [categories, setCategories] = useState<EvidenceCategory[]>([
    'incident_summary',
    'alerts',
    'log_events',
    'service_health',
  ]);
  const [preview, setPreview] = useState<EvidencePreviewDto | null>(null);
  const [shares, setShares] = useState<EvidenceShareSummaryDto[]>([]);
  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);
  const [loading, setLoading] = useState(true);
  const [previewing, setPreviewing] = useState(false);
  const [approving, setApproving] = useState(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const loadCollaborations = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [list, meRes] = await Promise.all([
        listOrganizationCollaborations(orgSlug, {}, clientOptions),
        getAuthorizationMe(orgSlug, clientOptions).catch(() => null),
      ]);
      setCollabs(list);
      setAuthMe(meRes);
      if (list.length > 0) {
        setSelectedCollabId((prev) => (list.some((c) => c.id === prev) ? prev : list[0].id));
      }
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
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    void loadCollaborations();
  }, [loadCollaborations]);

  useEffect(() => {
    if (!selectedCollabId) {
      setShares([]);
      setPreview(null);
      return;
    }
    let cancelled = false;
    setPreview(null);
    listCollaborationEvidenceShares(orgSlug, selectedCollabId, clientOptions)
      .then((res) => {
        if (!cancelled) setShares(res);
      })
      .catch(() => {
        if (!cancelled) setShares([]);
      });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, selectedCollabId, clientOptions]);

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={loadCollaborations}
        onRetry={loadCollaborations}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  const canApproveEvidence = authMe
    ? authMe.is_owner ||
      Boolean(
        authMe.effective_permissions?.some((p) =>
          ['collaboration.evidence.approve', 'collaboration.evidence.share', 'collaboration.manage'].includes(p)
        )
      )
    : true;

  const toggleCategory = (cat: EvidenceCategory) => {
    setCategories((prev) =>
      prev.includes(cat) ? prev.filter((item) => item !== cat) : [...prev, cat]
    );
  };

  const handleRunPreview = async () => {
    if (!selectedCollabId || categories.length === 0) return;
    setPreviewing(true);
    try {
      const res = await previewCollaborationEvidence(
        orgSlug,
        selectedCollabId,
        categories,
        clientOptions
      );
      setPreview(res);
      pushToast(t('پیش‌نمایش پالایش از بکند دریافت شد.', 'Backend sanitization preview generated.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setPreviewing(false);
    }
  };

  const handleApproveAndShare = async () => {
    if (!selectedCollabId || categories.length === 0) return;
    setApproving(true);
    try {
      const created = await approveCollaborationEvidenceShare(
        orgSlug,
        selectedCollabId,
        categories,
        clientOptions
      );
      setShares((prev) => [created, ...prev]);
      pushToast(
        t(`اسنپ‌شات پالایش‌شده نسخه v${created.version} تایید و امضا شد.`, `Sanitized snapshot v${created.version} approved & persisted.`),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setApproving(false);
    }
  };

  if (loading) {
    return (
      <div className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)]">
        {t('در حال دریافت درخواست‌های همکاری برای پالایش...', 'Loading live collaborations for evidence sanitization...')}
      </div>
    );
  }

  if (collabs.length === 0) {
    return (
      <EmptyState
        icon={ShieldCheck}
        title={t('درخواست همکاری برای پالایش وجود ندارد', 'No Collaborations Ready for Sanitization')}
        description={t(
          'ابتدا یک درخواست همکاری از پرونده رخداد یا صفحه درخواست متخصصان بسازید تا پالایش شواهد بکند روی آن اجرا شود.',
          'Create a collaboration request from an incident or Expert Requests first to preview and approve sanitized evidence snapshots.'
        )}
        action={
          <Link
            to={`/org/${orgSlug}/expert-requests`}
            className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold"
          >
            {t('رفتن به درخواست متخصصان', 'Open Expert Requests')}
          </Link>
        }
      />
    );
  }

  const activeCollab = collabs.find((c) => c.id === selectedCollabId) || collabs[0];

  return (
    <div className="space-y-5">
      <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <label className="text-xs font-bold">{t('پرونده همکاری:', 'Collaboration:')}</label>
          <select
            value={selectedCollabId}
            onChange={(e) => setSelectedCollabId(e.target.value)}
            className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
          >
            {collabs.map((c) => (
              <option key={c.id} value={c.id}>
                {c.title} ({c.status})
              </option>
            ))}
          </select>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <StatusBadge label={activeCollab.incident_severity.toUpperCase()} tone={toneFromSeverity(activeCollab.incident_severity)} />
          <StatusBadge label={`${shares.length} ${t('نسخه تاییدشده', 'approved shares')}`} tone="info" mono />
          <button
            type="button"
            onClick={() => void loadCollaborations()}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] text-xs font-bold cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
        <h3 className="text-xs font-extrabold">
          {t('انتخاب دسته‌های شواهد برای پالایش خودکار بکند', 'Select Evidence Categories for Backend Redaction')}
        </h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 text-xs">
          {EVIDENCE_CATEGORY_OPTIONS.map((cat) => (
            <label
              key={cat.id}
              className="flex items-center gap-2 p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] cursor-pointer"
            >
              <input
                type="checkbox"
                checked={categories.includes(cat.id)}
                onChange={() => toggleCategory(cat.id)}
              />
              <span className="font-semibold">{lang === 'fa' ? cat.labelFa : cat.labelEn}</span>
            </label>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={previewing || categories.length === 0}
            onClick={() => void handleRunPreview()}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-neutral-900 dark:bg-emerald-600 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
          >
            <Sparkles className="w-4 h-4" />
            <span>{previewing ? t('در حال پالایش...', 'Redacting...') : t('پیش‌نمایش شواهد پالایش‌شده', 'Preview Sanitized Evidence')}</span>
          </button>
          {canApproveEvidence && (
            <button
              type="button"
              disabled={approving || categories.length === 0}
              onClick={() => void handleApproveAndShare()}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
            >
              <ShieldCheck className="w-4 h-4" />
              <span>{approving ? t('در حال تایید...', 'Approving...') : t('تایید و انتشار اسنپ‌شات', 'Approve & Share Evidence Snapshot')}</span>
            </button>
          )}
        </div>
      </div>

      {preview && (
        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-emerald-500/35 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-xs font-extrabold">{t('خروجی پالایش‌شده بکند', 'Backend Redacted Evidence Preview')}</h3>
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge label={`Redacted keys: ${preview.redaction_summary.redacted_key_count}`} tone="warning" mono />
              <StatusBadge label={`Digest: ${preview.content_digest.slice(0, 14)}`} tone="neutral" mono />
            </div>
          </div>
          {preview.redaction_summary.triggered_rules.length > 0 && (
            <p className="text-[11px] font-mono text-[var(--text-secondary)]">
              Triggered rules: {preview.redaction_summary.triggered_rules.join(', ')}
            </p>
          )}
          <pre className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] max-h-80 overflow-auto whitespace-pre-wrap">
            {JSON.stringify(preview.shared_payload, null, 2)}
          </pre>
        </div>
      )}

      <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <h3 className="text-sm font-extrabold">
          {t('تاریخچه نسخه‌های تاییدشده اشتراک', 'Approved Evidence Share History')} ({shares.length})
        </h3>
        {shares.length === 0 ? (
          <p className="text-xs text-[var(--text-muted)]">
            {t('هنوز اسنپ‌شات تاییدشده‌ای برای این همکاری ثبت نشده است.', 'No approved evidence snapshots recorded yet.')}
          </p>
        ) : (
          <div className="space-y-2 text-xs">
            {shares.map((sh) => (
              <div key={sh.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2">
                <div className="space-y-0.5">
                  <span className="font-mono font-bold text-emerald-600 dark:text-emerald-400">
                    v{sh.version} · {sh.content_digest.slice(0, 16)}
                  </span>
                  <p className="text-[11px] text-[var(--text-secondary)]">
                    Categories: {(sh.shared_scope?.categories || []).join(', ') || 'custom'} · Redacted keys: {sh.redaction_summary?.redacted_key_count ?? 0}
                  </p>
                </div>
                <span className="font-mono text-[11px] text-[var(--text-muted)]">
                  {sh.approved_by_email || 'Reviewer'} · {sh.approved_at}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export const OrgSanitizationPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const [searchParams] = useSearchParams();
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, can, apiBearerToken } = useAuthSession();
  const {
    organizations,
    incidents,
    artifacts,
    createOrUpdateArtifactFromIncident,
    editSanitizedArtifactText,
    approveSanitizedArtifact,
  } = usePlatformStore();
  const navigate = useNavigate();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const effectiveOrgSlug = orgSlug || org.slug;
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const orgIncidents = incidents.filter((i) => i.organizationId === org.id);
  const orgArtifacts = artifacts.filter((a) => a.organizationId === org.id);

  const initialIncId = searchParams.get('incidentId') || orgArtifacts[0]?.incidentId || orgIncidents[0]?.id || '';
  const [selectedIncidentId, setSelectedIncidentId] = useState(initialIncId);

  const activeArtifact =
    orgArtifacts.find((a) => a.incidentId === selectedIncidentId) || orgArtifacts[0] || null;

  const [rawDraft, setRawDraft] = useState('');
  const [sanitizedEditor, setSanitizedEditor] = useState('');
  const [scope, setScope] = useState<SanitizedArtifact['sharingScope']>('matched_experts');

  useEffect(() => {
    const inc = orgIncidents.find((i) => i.id === selectedIncidentId);
    const art = orgArtifacts.find((a) => a.incidentId === selectedIncidentId);
    setRawDraft(
      art?.rawSnapshot ||
        inc?.rawLogs ||
        `[${inc?.createdAt || '2026-11-22'}] ERROR ${inc?.serviceName || 'service'}\ndsn=postgres://admin:SecretPass!@10.10.5.4:5432/app\nemail=operator@company.internal`
    );
    setSanitizedEditor(art?.sanitizedText || '');
    if (art?.sharingScope) setScope(art.sharingScope);
  }, [selectedIncidentId, activeArtifact?.version, activeArtifact?.approvalStatus]);

  const canApprove = can('org:approve_sanitization', org);

  const handleRunSanitizer = () => {
    if (!selectedIncidentId) return;
    const art = createOrUpdateArtifactFromIncident(selectedIncidentId, rawDraft, scope);
    if (art) {
      setSanitizedEditor(art.sanitizedText);
      pushToast(
        t(`آرتیفکت نسخه v${art.version} ساخته شد و منتظر تایید مدیر است.`, `Sanitized Artifact v${art.version} built as Draft.`),
        'info'
      );
    }
  };

  const handleSaveManualEdit = () => {
    if (!activeArtifact) return;
    const updated = editSanitizedArtifactText(activeArtifact.id, sanitizedEditor, currentAccount?.name || 'Operator');
    if (updated) {
      pushToast(
        t(
          'متن پالایش‌شده ویرایش شد؛ تایید قبلی باطل گردید و تایید مجدد لازم است.',
          'Manual edit applied — prior sharing approval was invalidated and requires re-approval.'
        ),
        'warning'
      );
    }
  };

  const handleApprove = () => {
    if (!activeArtifact) return;
    approveSanitizedArtifact(activeArtifact.id, currentAccount?.name || 'Privacy Reviewer', scope);
    pushToast(
      t('آرتیفکت پالایش‌شده تایید و امضا شد.', 'Sanitized artifact approved for external sharing.'),
      'success'
    );
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('دروازه حریم خصوصی', 'Privacy & Sanitization Gate')}
        title={t('مرکز پالایش و تایید شواهد پیش از اشتراک', 'Privacy & Sanitization Approval Center')}
        subtitle={t(
          'نسخه‌گذاری دترمینستیک شواهد پالایش‌شده: هر ویرایش پس از تایید، مجوز اشتراک را خودکار باطل می‌کند.',
          'Deterministic evidence redaction with version digests, expiry, sharing scope, and automatic approval invalidation whenever sanitized text is edited.'
        )}
        actions={
          <Link
            to={`/org/${effectiveOrgSlug}/expert-requests`}
            className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold"
          >
            {t('ارسال به درخواست متخصص →', 'Go to Expert Requests →')}
          </Link>
        }
      />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <CollaborationSubNav orgSlug={effectiveOrgSlug} active="sanitization" />
        <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />
      </div>

      {dataSourceMode === 'api' ? (
        <LiveOrgSanitizationWorkbench
          orgSlug={effectiveOrgSlug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
      <DemoNotice
        text={
          !isDemoOrg
            ? t(
                'شبیه‌ساز Regex پالایش در مرورگر اجرا می‌شود. برای مدیریت آرتیفکت‌های پالایش‌شده واقعی به حالت API زنده بکند برگردید.',
                'This redaction workbench operates on browser sandbox evidence; switch to Live Backend API mode above to manage persisted sanitization artifacts.'
              )
            : t(
                'تشخیص الگوها بر پایه Regex دترمینستیک انجام می‌شود و جایگزین بازبینی انسانی سازمان پیش از تایید انتشار نیست.',
                'Automated detection uses deterministic pattern matching as an assistive layer — final sign-off by an authorized Privacy Reviewer or Org Admin is strictly enforced.'
              )
        }
      />

      {/* Incident & Artifact Selector */}
      <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div className="flex items-center gap-3 flex-wrap">
          <label className="text-xs font-bold">{t('انتخاب رخداد:', 'Select Incident:')}</label>
          <select
            value={selectedIncidentId}
            onChange={(e) => setSelectedIncidentId(e.target.value)}
            className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
          >
            {orgIncidents.map((inc) => (
              <option key={inc.id} value={inc.id}>
                {inc.ticketNumber} — {inc.title.slice(0, 48)}
              </option>
            ))}
          </select>
        </div>

        {activeArtifact && (
          <div className="flex items-center gap-2 flex-wrap">
            <StatusBadge label={`v${activeArtifact.version}`} tone="neutral" mono />
            <StatusBadge
              label={formatDigestForDisplay(activeArtifact.contentDigest)}
              title={activeArtifact.contentDigest}
              tone="neutral"
              mono
            />
            <StatusBadge
              label={
                activeArtifact.dirtySinceApproval
                  ? 'INVALIDATED (NEEDS RE-APPROVAL)'
                  : activeArtifact.approvalStatus.toUpperCase()
              }
              tone={
                activeArtifact.dirtySinceApproval
                  ? 'critical'
                  : toneFromSeverity(activeArtifact.approvalStatus)
              }
              dot
            />
          </div>
        )}
      </div>

      {/* Side-by-Side Raw vs Sanitized */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-extrabold">{t('۱. لاگ خام درون‌سازمانی (محرمانه)', '1. Private Raw Evidence (Never Shared)')}</h3>
            <StatusBadge label="INTERNAL ONLY" tone="critical" />
          </div>
          <textarea
            rows={8}
            value={rawDraft}
            onChange={(e) => setRawDraft(e.target.value)}
            className="w-full p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]"
          />
          <button
            type="button"
            onClick={handleRunSanitizer}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-neutral-900 dark:bg-emerald-600 text-white text-xs font-bold cursor-pointer"
          >
            <Sparkles className="w-4 h-4" />
            <span>{t('تولید نسخه پالایش‌شده جدید', 'Run Sanitizer & Create New Version')}</span>
          </button>
        </div>

        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-extrabold">{t('۲. خروجی قابل ویرایش پالایش‌شده', '2. Editable Sanitized Artifact Preview')}</h3>
            <StatusBadge
              label={activeArtifact?.approvalStatus === 'approved' ? 'APPROVED' : 'PENDING SIGN-OFF'}
              tone={activeArtifact?.approvalStatus === 'approved' ? 'success' : 'warning'}
            />
          </div>
          <textarea
            rows={8}
            value={sanitizedEditor}
            onChange={(e) => setSanitizedEditor(e.target.value)}
            className="w-full p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]"
          />

          <div className="flex flex-wrap items-center justify-between gap-2">
            <select
              value={scope}
              onChange={(e) => setScope(e.target.value as SanitizedArtifact['sharingScope'])}
              className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
            >
              <option value="matched_experts">{t('محدوده: متخصصان منطبق تاییدشده', 'Scope: Matched Verified Experts')}</option>
              <option value="single_expert">{t('محدوده: فقط متخصص منتخب', 'Scope: Selected Expert Only')}</option>
              <option value="internal_only">{t('محدوده: فقط بازبینی داخلی', 'Scope: Internal Review Only')}</option>
            </select>

            <div className="flex items-center gap-2">
              {activeArtifact && (
                <button
                  type="button"
                  onClick={handleSaveManualEdit}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300 text-xs font-bold cursor-pointer"
                >
                  <Edit3 className="w-3.5 h-3.5" />
                  <span>{t('ذخیره ویرایش (باطل‌کردن تایید)', 'Save Edit (Invalidates Approval)')}</span>
                </button>
              )}
              {activeArtifact && canApprove && (
                <button
                  type="button"
                  onClick={handleApprove}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
                >
                  <ShieldCheck className="w-4 h-4" />
                  <span>{t('تایید و امضای انتشار', 'Approve & Sign Artifact')}</span>
                </button>
              )}
            </div>
          </div>

          {!canApprove && (
            <p className="text-[11px] text-amber-700 dark:text-amber-300">
              {t('تایید نهایی انتشار منحصراً بر عهده Privacy Reviewer یا Org Admin است.', 'Final sharing approval requires Privacy Reviewer or Org Admin role.')}
            </p>
          )}
        </div>
      </div>

      {/* Detected Entities Table */}
      {activeArtifact && (
        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="text-sm font-extrabold">
            {t('موجودیت‌های حساس شناسایی و ماسک‌شده', 'Detected & Redacted Sensitive Entities')} ({activeArtifact.detectedEntities.length})
          </h3>
          {activeArtifact.detectedEntities.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)]">{t('الگوی حساسی در ورودی فعلی یافت نشد.', 'No sensitive entity patterns detected.')}</p>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              {activeArtifact.detectedEntities.map((ent, idx) => (
                <div key={idx} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-bold text-emerald-600 dark:text-emerald-400">{ent.type}</span>
                    <span className="font-mono text-[10px] text-[var(--text-muted)]">→ {ent.maskedWith}</span>
                  </div>
                  <p className="text-[11px] text-[var(--text-secondary)]">{ent.reason[lang]}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
        </>
      )}
    </div>
  );
};

export const OrgExpertRequestsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, can, apiBearerToken } = useAuthSession();
  const {
    organizations,
    incidents,
    artifacts,
    experts,
    expertRequests,
    proposals,
    createExpertRequest,
    publishApprovedExpertRequest,
    acceptExpertProposal,
  } = usePlatformStore();
  const navigate = useNavigate();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const orgIncidents = incidents.filter((i) => i.organizationId === org.id);
  const orgArtifacts = artifacts.filter((a) => a.organizationId === org.id);
  const orgRequests = expertRequests.filter((r) => r.organizationId === org.id);

  const [selectedIncId, setSelectedIncId] = useState(orgIncidents[0]?.id || '');
  const [skillsText, setSkillsText] = useState('PostgreSQL, Lock Contention, Kubernetes');
  const [expectedOutcome, setExpectedOutcome] = useState('Identify root cause from sanitized logs and provide safe remediation runbook.');
  const [budget, setBudget] = useState('$90 - $120 / hr (Demo)');
  const [confirmProposalId, setConfirmProposalId] = useState<string | null>(null);

  const selectedArtifact = orgArtifacts.find((a) => a.incidentId === selectedIncId);

  const handleCreateRequest = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedArtifact) {
      pushToast(
        t('ابتدا در صفحه پالایش شواهد، آرتیفکت این رخداد را تولید کنید.', 'Generate a sanitized artifact for this incident first.'),
        'warning'
      );
      return;
    }
    const res = createExpertRequest({
      incidentId: selectedIncId,
      artifactId: selectedArtifact.id,
      requiredSkills: skillsText.split(',').map((s) => s.trim()).filter(Boolean),
      expectedOutcome,
      budgetPreference: budget,
      actorName: currentAccount?.name || 'Operator',
    });
    if (!res.ok) {
      pushToast(res.error || 'Error', 'error');
      return;
    }
    pushToast(
      res.request?.sanitizationApproved
        ? t('درخواست متخصص منتشر شد!', 'Expert Request published to verified marketplace!')
        : t('پیش‌نویس درخواست ساخته شد (در انتظار تایید پالایش).', 'Request drafted (pending sanitization approval).'),
      'success'
    );
  };

  const handleAcceptProposal = () => {
    if (!confirmProposalId) return;
    const proj = acceptExpertProposal(confirmProposalId, currentAccount?.name || 'Org Admin');
    if (proj) {
      pushToast(
        t('پروپوزال تایید شد و اتاق همکاری سازمان ایجاد گردید.', 'Proposal accepted — Organization Collaboration Room ready!'),
        'success'
      );
      navigate(`/org/${org.slug}/collaboration/${proj.id}`);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('همکاری با متخصصان', 'Expert Collaboration')}
        title={t('مدیریت درخواست‌های متخصص و انتخاب پیشنهاد', 'Expert Requests & Proposal Selection')}
        subtitle={t(
          'درخواست‌ها فقط پس از تایید آرتیفکت پالایش‌شده برای متخصصان تاییدصلاحیت‌شده منتشر می‌شوند و انتخاب یک پیشنهاد، سایر پیشنهادها را به صورت خودکار رد می‌کند.',
          'Requests stay locked until their Sanitized Artifact is approved. Accepting one proposal automatically declines competing bids and opens the Org Collaboration Room.'
        )}
      />

      <CollaborationSubNav orgSlug={org.slug} active="requests" />

      <div className="flex flex-wrap items-center justify-between gap-2">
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
      </div>

      {dataSourceMode === 'api' ? (
        <LiveOrgCollaborationWorkspace orgSlug={orgSlug || org.slug} />
      ) : (
        <>
      {/* 7-Stage Expert Collaboration Progression */}
      <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <span className="text-xs font-extrabold">{t('چرخه ۷ مرحله‌ای همکاری امن با متخصص', '7-Stage Expert Collaboration Workflow')}</span>
          <span className="text-[11px] text-[var(--text-muted)]">{t('انتخاب تک‌متخصص و انزوای کامل شواهد', 'Single-expert selection & scoped evidence boundary')}</span>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-2 text-[11px]">
          {[
            { n: '1', label: t('ثبت درخواست', 'Prepare Request') },
            { n: '2', label: t('بررسی شواهد', 'Review Sanitized') },
            { n: '3', label: t('تایید انتشار', 'Approve Sharing') },
            { n: '4', label: t('بررسی پروپوزال', 'Review Proposals') },
            { n: '5', label: t('انتخاب متخصص', 'Select Expert') },
            { n: '6', label: t('همکاری فنی', 'Collaborate') },
            { n: '7', label: t('تایید راه‌حل', 'Approve Resolution') },
          ].map((st) => (
            <div key={st.n} className="px-2.5 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center gap-1.5">
              <span className="w-4 h-4 rounded-md bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-mono text-[10px] font-bold flex items-center justify-center shrink-0 tabular-nums">
                {st.n}
              </span>
              <span className="font-semibold leading-tight">{st.label}</span>
            </div>
          ))}
        </div>
      </div>

      {/* Create Request Form */}
      {can('org:request_expert', org) && (
        <form
          onSubmit={handleCreateRequest}
          className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 text-xs"
        >
          <h2 className="text-sm font-extrabold">{t('ایجاد درخواست متخصص جدید', 'Create Expert Request')}</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="space-y-1 block">
              <span className="font-bold">{t('رخداد مرتبط', 'Target Incident')}</span>
              <select
                value={selectedIncId}
                onChange={(e) => setSelectedIncId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {orgIncidents.map((i) => (
                  <option key={i.id} value={i.id}>{i.ticketNumber} — {i.title}</option>
                ))}
              </select>
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('بودجه نمایشی', 'Budget Preference (Demo)')}</span>
              <input
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('مهارت‌های مورد نیاز', 'Required Skills')}</span>
              <input
                value={skillsText}
                onChange={(e) => setSkillsText(e.target.value)}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              />
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('خروجی مورد انتظار', 'Expected Outcome')}</span>
              <input
                value={expectedOutcome}
                onChange={(e) => setExpectedOutcome(e.target.value)}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              />
            </label>
          </div>
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="text-[11px]">
              {selectedArtifact ? (
                <span className="font-mono">
                  Artifact v{selectedArtifact.version} · {selectedArtifact.approvalStatus.toUpperCase()}
                </span>
              ) : (
                <Link to={`/org/${org.slug}/sanitization?incidentId=${selectedIncId}`} className="text-amber-600 font-bold underline">
                  {t('ابتدا شواهد پالایش‌شده بسازید →', 'Prepare Sanitized Artifact first →')}
                </Link>
              )}
            </div>
            <button
              type="submit"
              className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer"
            >
              {t('ثبت درخواست متخصص', 'Create Expert Request')}
            </button>
          </div>
        </form>
      )}

      {/* Existing Requests + Ranked Verified Experts + Proposals */}
      <div className="space-y-5">
        {orgRequests.map((req) => {
          const reqProposals = proposals.filter((p) => p.requestId === req.id);
          const rankedMatches = rankExpertsForCase(experts, {
            moduleId: req.moduleId,
            technicalDomain: req.technicalDomain,
            requiredSkills: req.requiredSkills,
          });

          return (
            <div key={req.id} className="p-5 rounded-3xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-3">
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                      {req.requestId} · {req.incidentTicket}
                    </span>
                    <StatusBadge
                      label={req.sanitizationApproved ? `SANITIZED v${req.sanitizedVersion} APPROVED` : 'AWAITING SANITIZATION SIGN-OFF'}
                      tone={req.sanitizationApproved ? 'success' : 'warning'}
                      dot
                    />
                    <StatusBadge label={req.status} tone={toneFromSeverity(req.status)} />
                  </div>
                  <h3 className="text-base font-extrabold mt-1">{req.incidentTitle}</h3>
                </div>

                {!req.sanitizationApproved && can('org:approve_sanitization', org) && (
                  <button
                    type="button"
                    onClick={() => {
                      const res = publishApprovedExpertRequest(req.id, currentAccount?.name || 'Org Admin');
                      if (!res.ok) pushToast(res.error || 'Blocked', 'error');
                      else pushToast(t('درخواست منتشر و برای متخصصان تاییدشده باز شد.', 'Request approved & published!'), 'success');
                    }}
                    className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer shrink-0"
                  >
                    {t('انتشار درخواست تاییدشده', 'Publish Approved Request')}
                  </button>
                )}
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="space-y-2">
                  <h4 className="text-xs font-extrabold">{t('متخصصان تاییدشده پیشنهادی (تطبیق ۴ عاملی)', 'Top Verified Matches (4-Factor Ranking)')}</h4>
                  {rankedMatches.slice(0, 2).map((m) => (
                    <div key={m.expert.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs flex items-center justify-between gap-2">
                      <div>
                        <p className="font-bold">{m.expert.name} ({m.expert.hourlyRate})</p>
                        <p className="text-[11px] text-[var(--text-secondary)]">{m.reasons[0]?.[lang]}</p>
                      </div>
                      <StatusBadge label={`${m.overallScore}% MATCH`} tone="success" mono />
                    </div>
                  ))}
                </div>

                <div className="space-y-2">
                  <h4 className="text-xs font-extrabold">{t('پیشنهادهای دریافت‌شده', 'Received Proposals')} ({reqProposals.length})</h4>
                  {reqProposals.length === 0 ? (
                    <p className="text-xs text-[var(--text-muted)]">{t('هنوز پیشنهادی ثبت نشده است.', 'No proposals submitted yet.')}</p>
                  ) : (
                    reqProposals.map((p) => (
                      <div key={p.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="font-bold">{p.expertName} · {p.proposedRate}</span>
                          <StatusBadge label={p.status.toUpperCase()} tone={toneFromSeverity(p.status)} />
                        </div>
                        <p className="text-[11px] text-[var(--text-secondary)]">{p.coverNote[lang]}</p>
                        {p.status === 'submitted' && can('org:hire_expert', org) && !req.selectedProposalId && (
                          <button
                            type="button"
                            onClick={() => setConfirmProposalId(p.id)}
                            className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-[11px] font-bold cursor-pointer"
                          >
                            {t('پذیرش این پیشنهاد و گشایش اتاق همکاری', 'Accept Proposal & Open Room')}
                          </button>
                        )}
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <ConfirmDialog
        open={!!confirmProposalId}
        onClose={() => setConfirmProposalId(null)}
        onConfirm={handleAcceptProposal}
        title={t('تایید انتخاب تک‌متخصص', 'Confirm Single-Selection Proposal Acceptance')}
        description={t(
          'با پذیرش این پیشنهاد، سایر پیشنهادهای دریافتی این پرونده به صورت خودکار رد می‌شوند و اتاق همکاری سازمان با دسترسی محدود به شواهد پالایش‌شده ایجاد می‌گردد.',
          'Accepting this proposal automatically declines all competing bids for this request and opens a scoped Organization Collaboration Room.'
        )}
        confirmLabel={t('تایید و ایجاد اتاق همکاری', 'Accept & Start Collaboration')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
        </>
      )}
    </div>
  );
};

export const OrgCollaborationPage: React.FC = () => {
  const { orgSlug, projectId } = useParams<{ orgSlug: string; projectId?: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, can, apiBearerToken } = useAuthSession();
  const {
    organizations,
    projects,
    resolutionReports,
    sendCollaborationMessage,
    toggleMilestone,
    reviewResolutionReport,
  } = usePlatformStore();
  const navigate = useNavigate();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const orgProjects = projects.filter((p) => p.organizationId === org.id);
  const activeProj = orgProjects.find((p) => p.id === projectId) || orgProjects[0];

  const [msgText, setMsgText] = useState('');
  const [reviewComment, setReviewComment] = useState('');
  const [confirmApproveKb, setConfirmApproveKb] = useState(false);

  if (dataSourceMode === 'api') {
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow={t('همکاری با متخصصان', 'Expert Collaboration')}
          title={t('اتاق همکاری سازمان (API زنده)', 'Organization Collaboration Workspace (Live API)')}
        />
        <CollaborationSubNav orgSlug={org.slug} active="room" />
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
        <LiveOrgCollaborationWorkspace orgSlug={orgSlug || org.slug} />
      </div>
    );
  }

  if (!activeProj) {
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow={t('همکاری با متخصصان', 'Expert Collaboration')}
          title={t('اتاق همکاری سازمان', 'Organization Collaboration Workspace')}
        />
        <CollaborationSubNav orgSlug={org.slug} active="room" />
        <EmptyState
          icon={MessageSquare}
          title={t('پروژه همکاری فعالی وجود ندارد', 'No Active Collaboration Projects')}
          description={t(
            'پس از تایید پیشنهاد یک متخصص در بخش درخواست‌های متخصص، اتاق همکاری اختصاصی سازمان در اینجا باز می‌شود.',
            'Accept an expert proposal in Expert Requests to launch an isolated Organization Collaboration Room.'
          )}
          action={
            <Link to={`/org/${org.slug}/expert-requests`} className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold">
              {t('مشاهده درخواست‌های متخصص', 'Go to Expert Requests')}
            </Link>
          }
        />
      </div>
    );
  }

  const linkedReport = resolutionReports.find((r) => r.projectId === activeProj.id);

  const handleSend = (e: React.FormEvent) => {
    e.preventDefault();
    if (!msgText.trim()) return;
    sendCollaborationMessage(
      activeProj.id,
      'organization',
      currentAccount?.id || 'org-user',
      currentAccount?.name || 'Organization Member',
      msgText.trim()
    );
    setMsgText('');
  };

  const handleReviewReport = (decision: 'approved' | 'changes_requested') => {
    if (!linkedReport) return;
    const kb = reviewResolutionReport(
      linkedReport.id,
      decision,
      currentAccount?.name || 'Org Admin',
      reviewComment
    );
    if (decision === 'approved' && kb) {
      pushToast(
        t('گزارش تایید شد، رخداد بسته شد و پلی‌بوک به پایگاه دانش اضافه گردید!', 'Resolution approved, incident resolved, and Knowledge Base runbook published!'),
        'success'
      );
    } else {
      pushToast(t('درخواست بازبینی مجدد برای متخصص ارسال شد.', 'Requested revision from expert.'), 'warning');
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={`${t('اتاق همکاری سازمان', 'Organization Collaboration')} · ${activeProj.incidentTicket}`}
        title={activeProj.title}
        subtitle={`${t('همکاری با متخصص:', 'Collaborating with:')} ${activeProj.expertName} · ${activeProj.agreedRate}`}
        actions={
          <div className="flex items-center gap-2">
            {orgProjects.length > 1 && (
              <select
                value={activeProj.id}
                onChange={(e) => navigate(`/org/${org.slug}/collaboration/${e.target.value}`)}
                className="px-3 py-2 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs font-bold"
              >
                {orgProjects.map((pj) => (
                  <option key={pj.id} value={pj.id}>{pj.incidentTicket} — {pj.expertName}</option>
                ))}
              </select>
            )}
            <StatusBadge label={activeProj.status.toUpperCase()} tone={toneFromSeverity(activeProj.status)} dot />
          </div>
        }
      />

      <CollaborationSubNav orgSlug={org.slug} active="room" />

      <div className="inline-flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
        <button
          type="button"
          onClick={() => setDataSourceMode('api')}
          className="px-3 py-1 rounded-md text-xs font-bold text-[var(--text-secondary)] whitespace-nowrap shrink-0 cursor-pointer"
        >
          {t('API زنده بکند', 'Live Backend API')}
        </button>
        <button
          type="button"
          onClick={() => setDataSourceMode('demo')}
          className="px-3 py-1 rounded-md text-xs font-bold bg-emerald-600 text-white whitespace-nowrap shrink-0 cursor-pointer"
        >
          {t('دموی تعاملی', 'Demo Sandbox')}
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {/* Conversation */}
        <div className="lg:col-span-2 p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col gap-4">
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-2">
            <h3 className="text-xs font-extrabold">{t('گفتگوی فنی امن (درون محیط سازمان)', 'Scoped Technical Discussion (Organization View)')}</h3>
            <span className="text-[10px] font-mono text-emerald-600 dark:text-emerald-400 flex items-center gap-1">
              <Lock className="w-3 h-3" /> Sanitized Evidence Bound
            </span>
          </div>

          <div className="space-y-3 max-h-[420px] overflow-y-auto pe-1">
            {activeProj.messages.map((m) => (
              <div
                key={m.id}
                className={`p-3 rounded-xl border text-xs space-y-1.5 ${
                  m.senderRole === 'organization'
                    ? 'bg-emerald-500/10 border-emerald-500/30'
                    : m.senderRole === 'system'
                    ? 'bg-[var(--bg-panel)] border-[var(--border-subtle)]'
                    : 'bg-[var(--bg-surface)] border-[var(--border-subtle)]'
                }`}
              >
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-bold">{m.senderName} ({m.senderRole})</span>
                  <span className="font-mono text-[var(--text-muted)]">{m.timestamp}</span>
                </div>
                <p className="leading-relaxed">{m.text}</p>
                {m.codeSnippet && (
                  <pre className="p-2.5 rounded-lg bg-neutral-950 text-emerald-300 font-mono text-[11px] overflow-x-auto">
                    {m.codeSnippet}
                  </pre>
                )}
              </div>
            ))}
          </div>

          <form onSubmit={handleSend} className="flex gap-2 pt-2 border-t border-[var(--border-subtle)]">
            <input
              value={msgText}
              onChange={(e) => setMsgText(e.target.value)}
              placeholder={t('پیام فنی بدون افشای پسورد یا IP خام...', 'Send sanitized technical note to expert...')}
              className="flex-1 px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
            />
            <button
              type="submit"
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
            >
              <Send className="w-3.5 h-3.5" />
              <span>{t('ارسال', 'Send')}</span>
            </button>
          </form>
        </div>

        {/* Milestones + Resolution Report Approval */}
        <div className="space-y-4">
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <h3 className="text-xs font-extrabold">{t('گام‌های پیشرفت (Milestones)', 'Project Milestones')}</h3>
            {activeProj.milestones.map((ms) => (
              <label
                key={ms.id}
                className="flex items-start gap-2.5 p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs cursor-pointer"
              >
                <input
                  type="checkbox"
                  checked={ms.completed}
                  onChange={() => toggleMilestone(activeProj.id, ms.id)}
                  className="mt-0.5"
                />
                <span className={ms.completed ? 'line-through text-[var(--text-muted)]' : ''}>{ms.title[lang]}</span>
              </label>
            ))}
          </div>

          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <h3 className="text-xs font-extrabold flex items-center gap-1.5">
              <FileCheck2 className="w-4 h-4 text-emerald-500" />
              <span>{t('گزارش حل نهایی متخصص', 'Expert Resolution Report')}</span>
            </h3>
            {!linkedReport ? (
              <p className="text-xs text-[var(--text-muted)]">
                {t('متخصص هنوز گزارش رسمی حل نهایی را ارسال نکرده است.', 'Waiting for expert to submit structured Resolution Report.')}
              </p>
            ) : (
              <div className="space-y-3 text-xs">
                <StatusBadge label={linkedReport.status.toUpperCase()} tone={toneFromSeverity(linkedReport.status)} />
                <div>
                  <span className="font-bold block">{t('علت ریشه‌ای:', 'Root Cause:')}</span>
                  <p className="text-[var(--text-secondary)]">{linkedReport.rootCauseSummary}</p>
                </div>
                <div>
                  <span className="font-bold block">{t('مراحل اصلاح:', 'Remediation Steps:')}</span>
                  <pre className="p-2 rounded-lg bg-[var(--bg-surface)] font-mono text-[11px] whitespace-pre-wrap">{linkedReport.remediationSteps}</pre>
                </div>
                {linkedReport.status === 'submitted' && can('org:approve_resolution', org) && (
                  <div className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
                    <input
                      value={reviewComment}
                      onChange={(e) => setReviewComment(e.target.value)}
                      placeholder={t('یادداشت بررسی (اختیاری)', 'Review note (optional)')}
                      className="w-full px-3 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
                    />
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => setConfirmApproveKb(true)}
                        className="flex-1 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer whitespace-nowrap"
                      >
                        {t('تایید و ثبت در پایگاه دانش', 'Approve & Save KB')}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleReviewReport('changes_requested')}
                        className="px-3 py-2 rounded-xl border border-amber-500/40 text-amber-700 dark:text-amber-300 font-bold cursor-pointer whitespace-nowrap"
                      >
                        {t('نیاز به اصلاح', 'Revise')}
                      </button>
                    </div>
                  </div>
                )}
                {linkedReport.knowledgeArticleId && (
                  <Link
                    to={`/org/${org.slug}/knowledge-base`}
                    className="inline-flex items-center gap-1.5 text-emerald-600 dark:text-emerald-400 font-bold hover:underline"
                  >
                    <BookOpen className="w-3.5 h-3.5" />
                    <span>{t('مشاهده مقاله در پایگاه دانش →', 'View Knowledge Runbook →')}</span>
                  </Link>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={confirmApproveKb}
        onClose={() => setConfirmApproveKb(false)}
        onConfirm={() => {
          setConfirmApproveKb(false);
          handleReviewReport('approved');
        }}
        title={t('تایید گزارش حل نهایی و بستن رخداد', 'Approve Resolution & Archive Runbook')}
        description={t(
          'با تایید این گزارش، رخداد به وضعیت حل‌شده منتقل می‌شود و مراحل اصلاح به عنوان یک مقاله دائمی در پایگاه دانش سازمان ثبت می‌گردد.',
          'Approving this resolution report marks the linked incident as Resolved and publishes its remediation playbook to your Knowledge Base.'
        )}
        confirmLabel={t('تایید نهایی و ثبت دانش', 'Approve & Save Runbook')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
    </div>
  );
};
