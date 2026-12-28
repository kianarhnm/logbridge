/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Ban,
  CheckCircle2,
  FlaskConical,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { useParams, useSearchParams } from 'react-router-dom';
import { DataModeToggle, LiveBackendErrorGate } from '../../components/common/LiveBackendControls';
import { ConfirmDialog } from '../../components/ui/ConfirmDialog';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { EmptyState } from '../../components/ui/EmptyState';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge, type BadgeTone } from '../../components/ui/StatusBadge';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';
import { EnterpriseApiError } from '../../services/enterpriseApiClient';
import {
  ACTION_TIER_META,
  approveRemediationExecution,
  listRemediationActions,
  listRemediationExecutions,
  type RemediationActionDefinitionDto,
  type RemediationExecutionDto,
  type RemediationExecutionStatus,
  requestRemediationExecution,
  runRemediationDryRun,
} from '../../services/remediationApiService';

const EXEC_TONE: Record<RemediationExecutionStatus, BadgeTone> = {
  proposed: 'info',
  pending_approval: 'warning',
  approved: 'success',
  blocked: 'critical',
  dry_run_completed: 'info',
  executed_live: 'success',
  failed: 'critical',
  rolled_back: 'warning',
  rejected: 'critical',
};

export const OrgRemediationPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const [searchParams] = useSearchParams();
  const initialIncidentId = searchParams.get('incidentId') || '';

  const { lang, t, pushToast } = useUiPreferences();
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

  const [actions, setActions] = useState<RemediationActionDefinitionDto[]>([]);
  const [executions, setExecutions] = useState<RemediationExecutionDto[]>([]);
  const [statusFilter, setStatusFilter] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [requestTarget, setRequestTarget] = useState<RemediationActionDefinitionDto | null>(null);
  const [incidentId, setIncidentId] = useState(initialIncidentId);
  const [targetAssetId, setTargetAssetId] = useState('');
  const [idempKey, setIdempKey] = useState('');
  const [reqErr, setReqErr] = useState<string | null>(null);

  const [approveTarget, setApproveTarget] = useState<RemediationExecutionDto | null>(null);
  const [approveRationale, setApproveRationale] = useState('');
  const [dryRunTarget, setDryRunTarget] = useState<RemediationExecutionDto | null>(null);

  const loadData = useCallback(async () => {
    if (dataSourceMode !== 'api') return;
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [actRes, execRes] = await Promise.all([
        listRemediationActions(activeOrgSlug, clientOptions),
        listRemediationExecutions(activeOrgSlug, { status: statusFilter || undefined }, clientOptions),
      ]);
      setActions(actRes.results || []);
      setExecutions(execRes.results || []);
    } catch (err) {
      if (err instanceof EnterpriseApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorStatus(0);
        setErrorMessage(err instanceof Error ? err.message : 'Failed to load remediation data.');
      }
    } finally {
      setLoading(false);
    }
  }, [clientOptions, dataSourceMode, activeOrgSlug, statusFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleRequestSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!requestTarget || !incidentId.trim() || idempKey.trim().length < 4) {
      setReqErr(
        t(
          'شناسه رخداد و کلید Idempotency (حداقل ۴ کاراکتر) الزامی است.',
          'Incident UUID and idempotency key (min 4 chars) are required.'
        )
      );
      return;
    }
    setReqErr(null);
    try {
      await requestRemediationExecution(
        activeOrgSlug,
        {
          incident_id: incidentId.trim(),
          action_definition_id: requestTarget.id,
          target_asset_id: targetAssetId.trim() || null,
          idempotency_key: idempKey.trim(),
          dry_run: true,
        },
        clientOptions
      );
      setRequestTarget(null);
      setIdempKey('');
      setTargetAssetId('');
      pushToast(
        t(
          'درخواست اصلاح (در حالت شبیه‌سازی Dry-Run) ثبت شد.',
          'Remediation request submitted (dry-run simulation mode).'
        ),
        'success'
      );
      await loadData();
    } catch (err) {
      setReqErr(err instanceof Error ? err.message : 'Request rejected by authorization engine.');
    }
  };

  const handleApproveSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!approveTarget || approveRationale.trim().length < 5) return;
    try {
      await approveRemediationExecution(
        activeOrgSlug,
        approveTarget.id,
        approveRationale.trim(),
        clientOptions
      );
      setApproveTarget(null);
      setApproveRationale('');
      pushToast(t('درخواست با تایید مستقل (SoD) تایید شد.', 'Remediation approved independently.'), 'success');
      await loadData();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Approval denied by backend.', 'error');
    }
  };

  const handleConfirmDryRun = async () => {
    if (!dryRunTarget) return;
    try {
      const res = await runRemediationDryRun(activeOrgSlug, dryRunTarget.id, clientOptions);
      pushToast(
        t(
          `شبیه‌سازی Dry-Run تکمیل شد (${res.status}) — هیچ تغییر واقعی در زیرساخت اعمال نشد.`,
          `Dry-run simulation finished (${res.status}) — NO live infrastructure changes were executed.`
        ),
        'info'
      );
      await loadData();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Dry-run denied by backend.', 'error');
    } finally {
      setDryRunTarget(null);
    }
  };

  return (
    <div className="space-y-6 animate-fadeIn">
      <PageHeader
        eyebrow={t('حاکمیت سطح مجوز اقدام (Tier 1–5)', 'Action Authorization Tier Governance')}
        title={t('اصلاح کنترل‌شده (Dry-Run)', 'Controlled Remediation')}
        subtitle={t(
          'اتصال‌دهنده‌های واقعی فایروال، EDR، IAM و شبکه به صورت پیش‌فرض غیرفعال هستند. تمام اجراها فقط شبیه‌سازی ایمن (dry_run_completed) بوده و هرگز به عنوان اجرای زنده نمایش داده نمی‌شوند.',
          'Live firewall/EDR/IAM/network connectors remain disabled. Executions run in safe simulation mode only (dry_run_completed) and are NEVER reported as live enforcement.'
        )}
        actions={
          <>
            <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />
            {dataSourceMode === 'api' && (
              <button
                type="button"
                onClick={() => void loadData()}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                {t('بروزرسانی', 'Refresh')}
              </button>
            )}
          </>
        }
      />

      {/* Tier Matrix Banner */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
        {([1, 2, 3, 4, 5] as const).map((tier) => {
          const meta = ACTION_TIER_META[tier];
          return (
            <div key={tier} className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-3 space-y-1.5">
              <StatusBadge label={meta.code} tone={meta.tone} mono />
              <div className="text-xs font-extrabold">{lang === 'fa' ? meta.labelFa : meta.labelEn}</div>
              <p className="text-[11px] text-[var(--text-muted)] leading-snug">
                {lang === 'fa' ? meta.noteFa : meta.noteEn}
              </p>
            </div>
          );
        })}
      </div>

      {/* Simulation safety notice */}
      <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 text-xs text-amber-900 dark:text-amber-200 flex items-start gap-2.5">
        <FlaskConical className="w-4 h-4 shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
        <span>
          {t(
            'حالت ایمنی فعال است: هیچ دستور شل، SQL یا SSH اجرا نمی‌شود. نتایج شبیه‌سازی با برچسب dry_run_completed ثبت می‌شوند.',
            'Safety gate active: No arbitrary shell, SQL, or SSH execution exists. All simulated actions are labeled DRY-RUN SIMULATION (dry_run_completed).'
          )}
        </span>
      </div>

      {dataSourceMode === 'demo' && (
        <DemoNotice
          text={t(
            'حالت محیط دمو فعال است. برای مشاهده کاتالوگ واقعی اقدامات و تست موتور مجوز، به API زنده بکند بروید.',
            'Demo Sandbox active. Switch to Live Backend API to inspect registered actions, submit SoD approvals, and run simulations.'
          )}
        />
      )}

      {dataSourceMode === 'api' && errorMessage && (
        <LiveBackendErrorGate
          errorStatus={errorStatus}
          errorMessage={errorMessage}
          onAuthenticated={() => void loadData()}
          onRetry={() => void loadData()}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      )}

      {dataSourceMode === 'api' && !errorMessage && (
        <>
          {loading ? (
            <div className="p-8 text-center text-xs font-mono text-[var(--text-muted)]">
              Loading remediation catalog & history...
            </div>
          ) : (
            <div className="space-y-6">
              {/* Action Catalog */}
              <section className="space-y-3">
                <h2 className="text-sm font-extrabold">{t('کاتالوگ اقدامات اصلاحی', 'Remediation Action Catalog')}</h2>
                {actions.length === 0 ? (
                  <EmptyState
                    icon={ShieldAlert}
                    title={t('اقدامی تعریف نشده است', 'No remediation actions registered')}
                    description={t(
                      'اقدامات مجاز محدود پس از ثبت در دیتابیس سازمان با سطح مجوز مشخص نمایش داده می‌شوند.',
                      'Bounded remediation action definitions will appear here once registered for this organization.'
                    )}
                  />
                ) : (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {actions.map((act) => {
                      const tier = ACTION_TIER_META[act.action_tier] || ACTION_TIER_META[5];
                      const isProhibited = act.action_tier === 5;
                      return (
                        <div
                          key={act.id}
                          className={`rounded-2xl border p-4 space-y-2.5 ${
                            isProhibited
                              ? 'border-rose-500/40 bg-rose-500/5'
                              : 'border-[var(--border-subtle)] bg-[var(--bg-card)]'
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <div className="text-sm font-extrabold">{act.name}</div>
                              <div className="font-mono text-[11px] text-[var(--text-muted)]">{act.code}</div>
                            </div>
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <StatusBadge label={tier.code} tone={tier.tone} mono />
                              <StatusBadge
                                label={act.live_connector_enabled ? 'Live Enabled' : 'Live Disabled'}
                                tone={act.live_connector_enabled ? 'warning' : 'neutral'}
                                mono
                              />
                            </div>
                          </div>
                          <p className="text-xs text-[var(--text-secondary)]">{act.description}</p>
                          <div className="flex items-center justify-between pt-1">
                            <span className="font-mono text-[11px] text-[var(--text-muted)]">
                              adapter: {act.adapter_name}
                            </span>
                            {isProhibited ? (
                              <button
                                type="button"
                                disabled
                                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-rose-500/15 text-rose-700 dark:text-rose-300 text-xs font-bold cursor-not-allowed"
                              >
                                <Ban className="w-3.5 h-3.5" />
                                {t('مسدود (Tier 5)', 'Prohibited (Tier 5)')}
                              </button>
                            ) : (
                              <button
                                type="button"
                                onClick={() => {
                                  setRequestTarget(act);
                                  setIdempKey(`${act.code}-${Date.now()}`);
                                  setReqErr(null);
                                }}
                                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                              >
                                <ShieldCheck className="w-3.5 h-3.5" />
                                {t('ثبت درخواست (Dry-Run)', 'Request (Dry-Run)')}
                              </button>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </section>

              {/* Execution History */}
              <section className="space-y-3">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <h2 className="text-sm font-extrabold">{t('تاریخچه درخواست‌ها و شبیه‌سازی‌ها', 'Execution & Audit History')}</h2>
                  <select
                    aria-label="Filter execution status"
                    value={statusFilter}
                    onChange={(e) => setStatusFilter(e.target.value)}
                    className="px-3 py-1.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs"
                  >
                    <option value="">{t('همه وضعیت‌ها', 'All Statuses')}</option>
                    {(Object.keys(EXEC_TONE) as RemediationExecutionStatus[]).map((st) => (
                      <option key={st} value={st}>{st}</option>
                    ))}
                  </select>
                </div>

                {executions.length === 0 ? (
                  <p className="text-xs text-[var(--text-muted)]">
                    {t('هنوز درخواستی ثبت نشده است.', 'No remediation executions recorded yet.')}
                  </p>
                ) : (
                  <div className="space-y-3">
                    {executions.map((ex) => (
                      <div key={ex.id} className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 space-y-2 text-xs">
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div>
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="font-extrabold">{ex.action_name}</span>
                              <StatusBadge label={`TIER ${ex.action_tier_snapshot}`} tone="info" mono />
                              <StatusBadge
                                label={ex.is_dry_run ? 'DRY-RUN SIMULATION' : 'LIVE'}
                                tone={ex.is_dry_run ? 'warning' : 'success'}
                                mono
                              />
                              <StatusBadge label={ex.status} tone={EXEC_TONE[ex.status]} mono />
                            </div>
                            <p className="font-mono text-[11px] text-[var(--text-muted)] mt-0.5">
                              Incident: {ex.incident_title} · Requested by: {ex.requested_by_email} · SOC: {ex.actor_soc_tier_snapshot || 'unassigned'}
                            </p>
                          </div>
                          <div className="flex items-center gap-2">
                            {ex.status === 'pending_approval' && (
                              <button
                                type="button"
                                onClick={() => setApproveTarget(ex)}
                                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-amber-600 text-white font-bold cursor-pointer"
                              >
                                <CheckCircle2 className="w-3.5 h-3.5" />
                                {t('تایید مستقل', 'Approve (SoD)')}
                              </button>
                            )}
                            {['proposed', 'approved', 'pending_approval'].includes(ex.status) &&
                              ex.action_tier_snapshot !== 5 && (
                                <button
                                  type="button"
                                  onClick={() => setDryRunTarget(ex)}
                                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer"
                                >
                                  <Play className="w-3.5 h-3.5" />
                                  {t('اجرای شبیه‌سازی', 'Run Dry-Run')}
                                </button>
                              )}
                          </div>
                        </div>
                        {ex.outcome_summary && (
                          <p className="p-2.5 rounded-xl bg-[var(--bg-surface)] font-mono text-[11px]">
                            {ex.outcome_summary}
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
          )}
        </>
      )}

      {/* Request Modal */}
      <Modal
        open={Boolean(requestTarget)}
        onClose={() => setRequestTarget(null)}
        title={t('ثبت درخواست اصلاح (Dry-Run)', 'Request Simulated Remediation')}
        subtitle={requestTarget ? `${requestTarget.name} (TIER ${requestTarget.action_tier})` : undefined}
      >
        <form onSubmit={handleRequestSubmit} className="space-y-3">
          {reqErr && <div className="p-2 rounded-lg bg-rose-500/10 text-rose-700 text-xs">{reqErr}</div>}
          <input type="text" value={incidentId} onChange={(e) => setIncidentId(e.target.value)} placeholder="Incident UUID *" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" required />
          <input type="text" value={targetAssetId} onChange={(e) => setTargetAssetId(e.target.value)} placeholder="Target Asset UUID (optional)" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
          <input type="text" value={idempKey} onChange={(e) => setIdempKey(e.target.value)} placeholder="Idempotency Key *" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" required />
          <p className="text-[11px] text-amber-700 dark:text-amber-300 font-bold">
            {t('حالت اجرا روی dry_run=true قفل است.', 'Locked to dry_run=true simulation mode.')}
          </p>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setRequestTarget(null)} className="px-3 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">{t('انصراف', 'Cancel')}</button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">{t('ثبت', 'Submit')}</button>
          </div>
        </form>
      </Modal>

      {/* Approve Modal */}
      <Modal
        open={Boolean(approveTarget)}
        onClose={() => setApproveTarget(null)}
        title={t('تایید مستقل درخواست اصلاح', 'Approve Remediation (SoD Required)')}
      >
        <form onSubmit={handleApproveSubmit} className="space-y-3">
          <textarea value={approveRationale} onChange={(e) => setApproveRationale(e.target.value)} rows={3} minLength={5} placeholder="Approval rationale *" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" required />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setApproveTarget(null)} className="px-3 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">Cancel</button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-amber-600 text-white font-bold cursor-pointer">Approve</button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(dryRunTarget)}
        onClose={() => setDryRunTarget(null)}
        onConfirm={() => void handleConfirmDryRun()}
        tone="amber"
        title={t('اجرای شبیه‌سازی ایمن (Dry-Run)', 'Confirm Simulated Dry-Run')}
        description={t(
          'این عملیات صرفاً موتور مجوز را ارزیابی و خروجی شبیه‌سازی‌شده (dry_run_completed) تولید می‌کند؛ هیچ تغییر واقعی در شبکه یا فایروال انجام نمی‌شود.',
          'This evaluates authorization tiers and records a simulated result (dry_run_completed). NO live firewall, EDR, IAM, or network changes will occur.'
        )}
        confirmLabel={t('اجرای شبیه‌سازی', 'Run Simulation')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
    </div>
  );
};
