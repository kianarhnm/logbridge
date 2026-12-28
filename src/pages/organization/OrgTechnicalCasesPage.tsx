/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FileLock2,
  Handshake,
  Plus,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import { useParams, useSearchParams } from 'react-router-dom';
import { DataModeToggle, LiveBackendErrorGate } from '../../components/common/LiveBackendControls';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { EmptyState } from '../../components/ui/EmptyState';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge, type BadgeTone } from '../../components/ui/StatusBadge';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';
import { EnterpriseApiError, isValidSha256Hex } from '../../services/enterpriseApiClient';
import {
  approveTechnicalCaseSanitization,
  attachTechnicalCaseEvidenceShare,
  createCollaborationFromTechnicalCase,
  createTechnicalCase,
  listTechnicalCases,
  resolveTechnicalCase,
  type TechnicalCaseDto,
  type TechnicalCaseStatus,
} from '../../services/technicalCaseApiService';

const STATUS_TONE: Record<TechnicalCaseStatus, BadgeTone> = {
  draft: 'neutral',
  sanitizing: 'warning',
  sanitization_approved: 'info',
  ready_for_matching: 'info',
  active_collaboration: 'purple',
  resolved: 'success',
  closed: 'neutral',
};

const WORKFLOW_STEPS = [
  { key: 'incident', fa: 'رخداد', en: 'Incident' },
  { key: 'case', fa: 'پرونده فنی', en: 'TechnicalCase' },
  { key: 'sanitize', fa: 'پالایش داده', en: 'Sanitization' },
  { key: 'match', fa: 'انتخاب متخصص', en: 'Expert Match' },
  { key: 'collab', fa: 'همکاری', en: 'Collaboration' },
  { key: 'resolve', fa: 'حل و ثبت در تایم‌لاین', en: 'Resolution' },
] as const;

export const OrgTechnicalCasesPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const [searchParams] = useSearchParams();
  const initialIncidentId = searchParams.get('incidentId') || '';

  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { organizations } = usePlatformStore();
  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const activeOrgSlug = orgSlug || org.slug;

  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const seqRef = useRef(0);
  const [cases, setCases] = useState<TechnicalCaseDto[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [page, setPage] = useState(1);
  const [statusFilter, setStatusFilter] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [selected, setSelected] = useState<TechnicalCaseDto | null>(null);

  // Create modal
  const [createOpen, setCreateOpen] = useState(Boolean(initialIncidentId));
  const [incidentId, setIncidentId] = useState(initialIncidentId);
  const [title, setTitle] = useState('');
  const [diagSummary, setDiagSummary] = useState('');
  const [scope, setScope] = useState('');
  const [skillsInput, setSkillsInput] = useState('');
  const [ndaRequired, setNdaRequired] = useState(true);
  const [createError, setCreateError] = useState<string | null>(null);

  // Approve sanitization modal
  const [approveOpen, setApproveOpen] = useState(false);
  const [sanitizedHash, setSanitizedHash] = useState('');
  const [originalHash, setOriginalHash] = useState('');
  const [methodVer, setMethodVer] = useState('v1');
  const [approveError, setApproveError] = useState<string | null>(null);

  // Attach share modal
  const [shareOpen, setShareOpen] = useState(false);
  const [shareId, setShareId] = useState('');

  // Create collaboration modal
  const [collabOpen, setCollabOpen] = useState(false);
  const [collabTitle, setCollabTitle] = useState('');
  const [collabDesc, setCollabDesc] = useState('');
  const [openMarketplace, setOpenMarketplace] = useState(false);

  // Resolve modal
  const [resolveOpen, setResolveOpen] = useState(false);
  const [resolutionSummary, setResolutionSummary] = useState('');

  const loadCases = useCallback(async () => {
    if (dataSourceMode !== 'api') return;
    const seq = ++seqRef.current;
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const res = await listTechnicalCases(
        activeOrgSlug,
        {
          page,
          page_size: 20,
          status: statusFilter || undefined,
          incident_id: initialIncidentId || undefined,
        },
        clientOptions
      );
      if (seq !== seqRef.current) return;
      setCases(res.results || []);
      setTotalCount(res.count ?? (res.results?.length || 0));
    } catch (err) {
      if (seq !== seqRef.current) return;
      if (err instanceof EnterpriseApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorStatus(0);
        setErrorMessage(err instanceof Error ? err.message : 'Failed to load technical cases.');
      }
      setCases([]);
      setTotalCount(0);
    } finally {
      if (seq === seqRef.current) setLoading(false);
    }
  }, [clientOptions, dataSourceMode, initialIncidentId, activeOrgSlug, page, statusFilter]);

  useEffect(() => {
    void loadCases();
  }, [loadCases]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incidentId.trim() || !title.trim()) {
      setCreateError(t('شناسه رخداد و عنوان الزامی است.', 'Incident ID and title are required.'));
      return;
    }
    setCreateError(null);
    try {
      const created = await createTechnicalCase(
        activeOrgSlug,
        {
          incident_id: incidentId.trim(),
          title: title.trim(),
          diagnostic_summary: diagSummary.trim(),
          technical_scope: scope.trim(),
          required_skill_slugs: skillsInput
            .split(',')
            .map((s) => s.trim())
            .filter(Boolean),
          nda_required: ndaRequired,
        },
        clientOptions
      );
      pushToast(t('پرونده فنی ایجاد شد.', 'Technical case created.'), 'success');
      setCreateOpen(false);
      setTitle('');
      setDiagSummary('');
      setScope('');
      setSkillsInput('');
      setSelected(created);
      await loadCases();
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : 'Failed to create technical case.');
    }
  };

  const handleApproveSanitization = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected) return;
    if (!isValidSha256Hex(sanitizedHash)) {
      setApproveError(
        t(
          'هش SHA-256 نسخه پالایش‌شده باید دقیقاً ۶۴ کاراکتر هگزادسیمال باشد.',
          'Sanitized artifact SHA-256 must be exactly 64 hexadecimal characters.'
        )
      );
      return;
    }
    setApproveError(null);
    try {
      const updated = await approveTechnicalCaseSanitization(
        activeOrgSlug,
        selected.id,
        {
          sanitization_method_version: methodVer.trim() || 'v1',
          original_artifact_sha256: originalHash.trim(),
          sanitized_artifact_sha256: sanitizedHash.trim().toLowerCase(),
        },
        clientOptions
      );
      setSelected(updated);
      setApproveOpen(false);
      setSanitizedHash('');
      setOriginalHash('');
      pushToast(t('پالایش داده با تایید مستقل ثبت شد.', 'Sanitization approved independently.'), 'success');
      await loadCases();
    } catch (err) {
      setApproveError(err instanceof Error ? err.message : 'Sanitization approval failed.');
    }
  };

  const handleAttachShare = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected || !shareId.trim()) return;
    try {
      const updated = await attachTechnicalCaseEvidenceShare(
        activeOrgSlug,
        selected.id,
        shareId.trim(),
        clientOptions
      );
      setSelected(updated);
      setShareOpen(false);
      setShareId('');
      pushToast(t('نسخه ثابت EvidenceShare متصل شد.', 'Immutable EvidenceShare attached.'), 'success');
      await loadCases();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to attach EvidenceShare.', 'error');
    }
  };

  const handleCreateCollab = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected) return;
    try {
      const res = await createCollaborationFromTechnicalCase(
        activeOrgSlug,
        selected.id,
        {
          title: collabTitle.trim(),
          problem_description: collabDesc.trim(),
          is_open_marketplace: openMarketplace,
        },
        clientOptions
      );
      pushToast(
        t(
          `درخواست همکاری ${res.collaboration_request_id} ایجاد شد.`,
          `Collaboration request ${res.collaboration_request_id} created.`
        ),
        'success'
      );
      setCollabOpen(false);
      await loadCases();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to create collaboration.', 'error');
    }
  };

  const handleResolve = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected || resolutionSummary.trim().length < 5) return;
    try {
      const updated = await resolveTechnicalCase(
        activeOrgSlug,
        selected.id,
        resolutionSummary.trim(),
        clientOptions
      );
      setSelected(updated);
      setResolveOpen(false);
      setResolutionSummary('');
      pushToast(
        t(
          'پرونده فنی حل شد و خلاصه به تایم‌لاین رخداد والد اضافه گردید.',
          'Technical case resolved and fed back to the parent incident timeline.'
        ),
        'success'
      );
      await loadCases();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to resolve technical case.', 'error');
    }
  };

  const totalPages = Math.max(1, Math.ceil(totalCount / 20));

  return (
    <div className="space-y-6 animate-fadeIn">
      <PageHeader
        eyebrow={t('پل امن بین رخداد و همکاری متخصصان', 'Sanitized Bridge to Expert Collaboration')}
        title={t('پرونده‌های فنی (TechnicalCase)', 'Technical Cases')}
        subtitle={t(
          'متخصص خارجی هرگز داده خام، لاگ پالایش‌نشده یا اسرار را نمی‌بیند؛ فقط اسنپ‌شات ثابت و تاییدشده EvidenceShare به اشتراک گذاشته می‌شود.',
          'External experts never receive raw telemetry or secrets—only independently approved, immutable EvidenceShare snapshots.'
        )}
        actions={
          <>
            <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />
            {dataSourceMode === 'api' && (
              <>
                <button
                  type="button"
                  onClick={() => void loadCases()}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  {t('بروزرسانی', 'Refresh')}
                </button>
                <button
                  type="button"
                  onClick={() => setCreateOpen(true)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" />
                  {t('ایجاد پرونده فنی', 'New TechnicalCase')}
                </button>
              </>
            )}
          </>
        }
      />

      {/* Workflow Stepper */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 overflow-x-auto">
        <div className="flex items-center justify-between gap-2 min-w-[600px]">
          {WORKFLOW_STEPS.map((st, idx) => (
            <React.Fragment key={st.key}>
              <div className="flex items-center gap-2 text-xs font-bold">
                <span className="w-6 h-6 rounded-full bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-mono text-[11px] flex items-center justify-center">
                  {idx + 1}
                </span>
                <span className="whitespace-nowrap">{t(st.fa, st.en)}</span>
              </div>
              {idx < WORKFLOW_STEPS.length - 1 && (
                <div className="h-px flex-1 bg-[var(--border-subtle)]" />
              )}
            </React.Fragment>
          ))}
        </div>
      </div>

      {dataSourceMode === 'demo' && (
        <DemoNotice
          text={t(
            'حالت محیط دمو فعال است. برای تایید مستقل پالایش و ایجاد درخواست همکاری واقعی، به API زنده بکند بروید.',
            'Demo Sandbox active. Switch to Live Backend API to create TechnicalCases, approve sanitization independently, and attach EvidenceShare records.'
          )}
        />
      )}

      {dataSourceMode === 'api' && (
        <>
          <div className="flex items-center gap-3">
            <select
              aria-label="Filter status"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              className="px-3 py-2 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs"
            >
              <option value="">{t('همه وضعیت‌ها', 'All Statuses')}</option>
              {(Object.keys(STATUS_TONE) as TechnicalCaseStatus[]).map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          </div>

          {errorMessage ? (
            <LiveBackendErrorGate
              errorStatus={errorStatus}
              errorMessage={errorMessage}
              onAuthenticated={() => void loadCases()}
              onRetry={() => void loadCases()}
              onSwitchToDemo={() => setDataSourceMode('demo')}
            />
          ) : loading ? (
            <div className="p-10 text-center text-xs font-mono text-[var(--text-muted)]">
              {t('در حال بارگذاری پرونده‌ها...', 'Loading technical cases...')}
            </div>
          ) : cases.length === 0 ? (
            <EmptyState
              icon={FileLock2}
              title={t('پرونده فنی ثبت نشده است', 'No TechnicalCases yet')}
              description={t(
                'یک پرونده فنی از روی رخداد بسازید تا فرآیند پالایش داده و همکاری متخصص با تفکیک وظایف آغاز شود.',
                'Create a TechnicalCase from an Incident to begin sanitized expert collaboration with independent approval.'
              )}
            />
          ) : (
            <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
              <div className="xl:col-span-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead className="bg-[var(--bg-surface)] border-b border-[var(--border-subtle)] text-[var(--text-muted)] text-[11px] uppercase">
                      <tr>
                        <th className="text-start px-4 py-3">{t('عنوان پرونده', 'Case')}</th>
                        <th className="text-start px-4 py-3">{t('رخداد والد', 'Incident')}</th>
                        <th className="text-start px-4 py-3">{t('وضعیت', 'Status')}</th>
                        <th className="text-start px-4 py-3">{t('پالایش', 'Sanitization')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)]">
                      {cases.map((tc) => (
                        <tr
                          key={tc.id}
                          onClick={() => setSelected(tc)}
                          className={`cursor-pointer ${
                            selected?.id === tc.id
                              ? 'bg-emerald-500/10'
                              : 'hover:bg-[var(--bg-surface)]/70'
                          }`}
                        >
                          <td className="px-4 py-3 font-bold">{tc.title}</td>
                          <td className="px-4 py-3 text-[var(--text-secondary)]">{tc.incident_title}</td>
                          <td className="px-4 py-3">
                            <StatusBadge label={tc.status} tone={STATUS_TONE[tc.status]} mono />
                          </td>
                          <td className="px-4 py-3">
                            {tc.sanitization_approved_at ? (
                              <StatusBadge label="Approved" tone="success" dot />
                            ) : (
                              <StatusBadge label="Pending" tone="warning" dot />
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="px-4 py-3 border-t border-[var(--border-subtle)] flex items-center justify-between text-xs">
                  <span className="font-mono">
                    {t('مجموع:', 'Total:')} {totalCount} · {page}/{totalPages}
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={page <= 1}
                      onClick={() => setPage((p) => p - 1)}
                      className="p-1.5 rounded-lg border border-[var(--border-subtle)] disabled:opacity-40 cursor-pointer"
                    >
                      <ChevronLeft className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      disabled={page >= totalPages}
                      onClick={() => setPage((p) => p + 1)}
                      className="p-1.5 rounded-lg border border-[var(--border-subtle)] disabled:opacity-40 cursor-pointer"
                    >
                      <ChevronRight className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              </div>

              <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-5 space-y-4">
                {!selected ? (
                  <p className="text-xs text-[var(--text-muted)]">
                    {t('یک پرونده فنی را انتخاب کنید.', 'Select a TechnicalCase to manage sanitization and expert collaboration.')}
                  </p>
                ) : (
                  <>
                    <div className="space-y-1">
                      <h3 className="text-sm font-extrabold">{selected.title}</h3>
                      <p className="text-[11px] text-[var(--text-muted)] font-mono">
                        {selected.incident_title}
                      </p>
                    </div>
                    <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
                      {selected.diagnostic_summary || t('خلاصه تشخیصی ثبت نشده است.', 'No diagnostic summary provided.')}
                    </p>
                    <div className="text-[11px] space-y-1 bg-[var(--bg-surface)] p-3 rounded-xl font-mono">
                      <div>
                        NDA: <strong>{selected.nda_required ? 'Required' : 'Optional'}</strong>
                      </div>
                      <div>
                        EvidenceShare:{' '}
                        <strong>{selected.approved_evidence_share || 'Not attached'}</strong>
                      </div>
                      <div>
                        SHA-256:{' '}
                        <strong className="break-all">
                          {selected.sanitized_artifact_sha256 || 'Pending approval'}
                        </strong>
                      </div>
                      {selected.sanitization_approved_by_email && (
                        <div>Approved by: {selected.sanitization_approved_by_email}</div>
                      )}
                    </div>

                    <div className="space-y-2 pt-2">
                      {!selected.sanitization_approved_at && (
                        <button
                          type="button"
                          onClick={() => setApproveOpen(true)}
                          className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-amber-600 text-white text-xs font-bold cursor-pointer"
                        >
                          <ShieldCheck className="w-4 h-4" />
                          {t('تایید مستقل پالایش (SoD)', 'Approve Sanitization (SoD)')}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => setShareOpen(true)}
                        className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold cursor-pointer"
                      >
                        <FileLock2 className="w-4 h-4 text-emerald-600" />
                        {t('اتصال EvidenceShare ثابت', 'Attach Immutable EvidenceShare')}
                      </button>
                      <button
                        type="button"
                        disabled={!selected.sanitization_approved_at}
                        onClick={() => setCollabOpen(true)}
                        className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold disabled:opacity-40 cursor-pointer"
                      >
                        <Handshake className="w-4 h-4" />
                        {t('ایجاد درخواست همکاری', 'Create CollaborationRequest')}
                      </button>
                      {selected.status !== 'resolved' && (
                        <button
                          type="button"
                          onClick={() => setResolveOpen(true)}
                          className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl border border-emerald-500/40 text-emerald-700 dark:text-emerald-300 text-xs font-bold cursor-pointer"
                        >
                          <CheckCircle2 className="w-4 h-4" />
                          {t('ثبت حل پرونده و بازخورد به رخداد', 'Resolve & Update Incident Timeline')}
                        </button>
                      )}
                    </div>
                  </>
                )}
              </div>
            </div>
          )}
        </>
      )}

      {/* Modals */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={t('ایجاد پرونده فنی جدید', 'Create TechnicalCase')}
      >
        <form onSubmit={handleCreate} className="space-y-3">
          {createError && (
            <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-700 text-xs">
              {createError}
            </div>
          )}
          <div>
            <label className="block font-bold mb-1">Incident UUID *</label>
            <input
              type="text"
              value={incidentId}
              onChange={(e) => setIncidentId(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              required
            />
          </div>
          <div>
            <label className="block font-bold mb-1">{t('عنوان پرونده *', 'Title *')}</label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              required
            />
          </div>
          <div>
            <label className="block font-bold mb-1">{t('خلاصه تشخیصی (بدون اسرار)', 'Diagnostic Summary (No Secrets)')}</label>
            <textarea
              value={diagSummary}
              onChange={(e) => setDiagSummary(e.target.value)}
              rows={3}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </div>
          <div>
            <label className="block font-bold mb-1">{t('محدوده فنی', 'Technical Scope')}</label>
            <input
              type="text"
              value={scope}
              onChange={(e) => setScope(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </div>
          <div>
            <label className="block font-bold mb-1">{t('مهارت‌های موردنیاز (slug با کاما)', 'Required Skill Slugs (comma-separated)')}</label>
            <input
              type="text"
              value={skillsInput}
              onChange={(e) => setSkillsInput(e.target.value)}
              placeholder="postgresql, incident-response"
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </div>
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={ndaRequired}
              onChange={(e) => setNdaRequired(e.target.checked)}
              className="accent-emerald-600"
            />
            <span>{t('الزام امضای NDA قبل از همکاری', 'Require NDA acceptance')}</span>
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setCreateOpen(false)} className="px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] font-bold cursor-pointer">
              {t('انصراف', 'Cancel')}
            </button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">
              {t('ایجاد', 'Create')}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={approveOpen}
        onClose={() => setApproveOpen(false)}
        title={t('تایید مستقل پالایش داده', 'Approve Sanitization (SoD Enforced)')}
        subtitle={t('سازنده پرونده نمی‌تواند پالایش خودش را تایید کند.', 'Case creator cannot self-approve sanitization.')}
      >
        <form onSubmit={handleApproveSanitization} className="space-y-3">
          {approveError && (
            <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-700 text-xs">
              {approveError}
            </div>
          )}
          <div>
            <label className="block font-bold mb-1">Sanitization Method Version</label>
            <input
              type="text"
              value={methodVer}
              onChange={(e) => setMethodVer(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </div>
          <div>
            <label className="block font-bold mb-1">Original Artifact SHA-256 (optional)</label>
            <input
              type="text"
              value={originalHash}
              onChange={(e) => setOriginalHash(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </div>
          <div>
            <label className="block font-bold mb-1">Sanitized Artifact SHA-256 (64 hex) *</label>
            <input
              type="text"
              value={sanitizedHash}
              onChange={(e) => setSanitizedHash(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              required
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setApproveOpen(false)} className="px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] font-bold cursor-pointer">
              {t('انصراف', 'Cancel')}
            </button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-amber-600 text-white font-bold cursor-pointer">
              {t('تایید مستقل', 'Approve')}
            </button>
          </div>
        </form>
      </Modal>

      <Modal open={shareOpen} onClose={() => setShareOpen(false)} title={t('اتصال EvidenceShare ثابت', 'Attach EvidenceShare')}>
        <form onSubmit={handleAttachShare} className="space-y-3">
          <input
            type="text"
            value={shareId}
            onChange={(e) => setShareId(e.target.value)}
            placeholder="EvidenceShare UUID"
            className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            required
          />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShareOpen(false)} className="px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">
              {t('انصراف', 'Cancel')}
            </button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">
              {t('اتصال', 'Attach')}
            </button>
          </div>
        </form>
      </Modal>

      <Modal open={collabOpen} onClose={() => setCollabOpen(false)} title={t('ایجاد درخواست همکاری', 'Create CollaborationRequest')}>
        <form onSubmit={handleCreateCollab} className="space-y-3">
          <input
            type="text"
            value={collabTitle}
            onChange={(e) => setCollabTitle(e.target.value)}
            placeholder={t('عنوان اختیاری (پیش‌فرض: عنوان پرونده)', 'Optional title')}
            className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
          <textarea
            value={collabDesc}
            onChange={(e) => setCollabDesc(e.target.value)}
            rows={3}
            placeholder={t('شرح مسئله پالایش‌شده', 'Sanitized problem description')}
            className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={openMarketplace}
              onChange={(e) => setOpenMarketplace(e.target.checked)}
              className="accent-emerald-600"
            />
            <span>{t('انتشار در بازارچه متخصصان', 'Open to verified expert marketplace')}</span>
          </label>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setCollabOpen(false)} className="px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">
              {t('انصراف', 'Cancel')}
            </button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">
              {t('ایجاد درخواست', 'Create Request')}
            </button>
          </div>
        </form>
      </Modal>

      <Modal open={resolveOpen} onClose={() => setResolveOpen(false)} title={t('ثبت حل پرونده فنی', 'Resolve TechnicalCase')}>
        <form onSubmit={handleResolve} className="space-y-3">
          <textarea
            value={resolutionSummary}
            onChange={(e) => setResolutionSummary(e.target.value)}
            rows={4}
            minLength={5}
            placeholder={t('خلاصه نتیجه فنی (به تایم‌لاین رخداد والد اضافه می‌شود)', 'Resolution summary (appended to parent incident timeline)')}
            className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            required
          />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setResolveOpen(false)} className="px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">
              {t('انصراف', 'Cancel')}
            </button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">
              {t('ثبت نهایی', 'Resolve Case')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
