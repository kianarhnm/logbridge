/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useState } from 'react';
import { Plus, RefreshCw, ShieldOff } from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { CANONICAL_MODULES } from '../../demo/modulesMeta';
import {
  AlertSuppressionRuleDto,
  ApiClientOptions,
  ApiSeverity,
  createAlertSuppression,
  listAlertSuppressions,
  OperationsApiError,
  revokeAlertSuppression,
} from '../../services/operationsApiService';
import { ApiServiceSummary, listServiceEnvironments, ApiEnvironmentSummary } from '../../services/otelApiService';
import { EmptyState } from '../ui/EmptyState';
import { Modal } from '../ui/Modal';

interface AlertSuppressionsPanelProps {
  orgSlug: string;
  services: ApiServiceSummary[];
  clientOptions: ApiClientOptions;
  canManageRules: boolean;
}

function toLocalDatetimeInputValue(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export const AlertSuppressionsPanel: React.FC<AlertSuppressionsPanelProps> = ({
  orgSlug,
  services,
  clientOptions,
  canManageRules,
}) => {
  const { lang, t, pushToast } = useUiPreferences();

  const [suppressions, setSuppressions] = useState<AlertSuppressionRuleDto[]>([]);
  const [includeExpired, setIncludeExpired] = useState(true);
  const [includeRevoked, setIncludeRevoked] = useState(false);
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [name, setName] = useState('');
  const [serviceId, setServiceId] = useState('');
  const [environments, setEnvironments] = useState<ApiEnvironmentSummary[]>([]);
  const [environmentId, setEnvironmentId] = useState('');
  const [moduleCode, setModuleCode] = useState('');
  const [maxSeverity, setMaxSeverity] = useState<ApiSeverity>('error');
  const [allowCriticalSuppression, setAllowCriticalSuppression] = useState(false);
  const [startsAtLocal, setStartsAtLocal] = useState(() => toLocalDatetimeInputValue(new Date()));
  const [endsAtLocal, setEndsAtLocal] = useState(() =>
    toLocalDatetimeInputValue(new Date(Date.now() + 2 * 60 * 60 * 1000))
  );
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const fetchSuppressions = useCallback(async () => {
    setLoading(true);
    setErrorMessage(null);
    try {
      const items = await listAlertSuppressions(
        orgSlug,
        {
          include_expired: includeExpired,
          include_revoked: includeRevoked,
        },
        clientOptions
      );
      setSuppressions(items);
    } catch (err) {
      setSuppressions([]);
      if (err instanceof OperationsApiError) {
        setErrorMessage(
          err.status === 403
            ? t(
                'دسترسی مشاهده پنجره‌های نگهداری توسط RBAC سازمان مسدود شده است (403).',
                'Access denied by organization RBAC (403): missing alert_rules.view permission.'
              )
            : err.message
        );
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, includeExpired, includeRevoked, clientOptions, t]);

  useEffect(() => {
    void fetchSuppressions();
  }, [fetchSuppressions]);

  useEffect(() => {
    if (!serviceId) {
      setEnvironments([]);
      setEnvironmentId('');
      return;
    }
    let cancelled = false;
    listServiceEnvironments(orgSlug, serviceId, clientOptions)
      .then((envs) => {
        if (!cancelled) setEnvironments(envs);
      })
      .catch(() => {
        if (!cancelled) setEnvironments([]);
      });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, serviceId, clientOptions]);

  const handleRevoke = async (suppressionId: string) => {
    setBusyId(suppressionId);
    try {
      const updated = await revokeAlertSuppression(orgSlug, suppressionId, clientOptions);
      setSuppressions((prev) =>
        includeRevoked
          ? prev.map((s) => (s.id === updated.id ? updated : s))
          : prev.filter((s) => s.id !== suppressionId)
      );
      pushToast(t('پنجره نگهداری لغو شد.', 'Suppression window revoked.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    const startIso = new Date(startsAtLocal).toISOString();
    const endIso = new Date(endsAtLocal).toISOString();
    setSubmitting(true);
    try {
      const created = await createAlertSuppression(
        orgSlug,
        {
          name: name.trim(),
          service_id: serviceId || null,
          environment_id: environmentId || null,
          monitoring_module: moduleCode || '',
          max_severity: maxSeverity,
          allow_critical_suppression: allowCriticalSuppression,
          starts_at: startIso,
          ends_at: endIso,
          reason: reason.trim(),
        },
        clientOptions
      );
      setSuppressions((prev) => [created, ...prev]);
      setCreateOpen(false);
      setName('');
      setReason('');
      setAllowCriticalSuppression(false);
      pushToast(t('پنجره نگهداری جدید ثبت شد.', 'Maintenance window created.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const renderWindowState = (s: AlertSuppressionRuleDto): { label: string; cls: string } => {
    if (s.is_revoked) {
      return { label: t('لغوشده', 'Revoked'), cls: 'text-[var(--text-muted)]' };
    }
    if (s.is_active_now) {
      return { label: t('فعال اکنون', 'Active Now'), cls: 'text-amber-600 dark:text-amber-400 font-bold' };
    }
    if (new Date(s.ends_at).getTime() <= Date.now()) {
      return { label: t('منقضی‌شده', 'Expired'), cls: 'text-[var(--text-muted)]' };
    }
    return { label: t('زمان‌بندی‌شده', 'Scheduled'), cls: 'text-emerald-600 dark:text-emerald-400 font-semibold' };
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void fetchSuppressions()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی پنجره‌ها', 'Refresh Windows')}</span>
          </button>

          <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-semibold cursor-pointer">
            <input
              type="checkbox"
              checked={includeExpired}
              onChange={(e) => setIncludeExpired(e.target.checked)}
            />
            <span>{t('نمایش منقضی‌شده‌ها', 'Show Expired')}</span>
          </label>

          <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-semibold cursor-pointer">
            <input
              type="checkbox"
              checked={includeRevoked}
              onChange={(e) => setIncludeRevoked(e.target.checked)}
            />
            <span>{t('نمایش لغوشده‌ها', 'Show Revoked')}</span>
          </label>
        </div>

        {canManageRules && (
          <button
            type="button"
            onClick={() => setCreateOpen(true)}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>{t('پنجره نگهداری جدید', 'New Maintenance Window')}</span>
          </button>
        )}
      </div>

      {errorMessage ? (
        <div className="p-4 rounded-xl border border-rose-500/35 bg-[var(--bg-card)] text-xs text-rose-600 dark:text-rose-400">
          {errorMessage}
        </div>
      ) : loading ? (
        <div className="space-y-2.5">
          {[1, 2].map((idx) => (
            <div
              key={idx}
              className="h-20 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
            />
          ))}
        </div>
      ) : suppressions.length === 0 ? (
        <EmptyState
          icon={ShieldOff}
          title={t('پنجره نگهداری یا سرکوب فعالی ثبت نشده است', 'No Maintenance Windows Found')}
          description={t(
            'برای جلوگیری از هشدارهای تکراری هنگام استقرار یا نگهداری برنامه‌ریزی‌شده، یک پنجره سرکوب زمان‌دار تعریف کنید.',
            'Define a time-bounded suppression window to silence non-critical alerts during planned maintenance.'
          )}
        />
      ) : (
        <div className="space-y-2.5">
          {suppressions.map((s) => {
            const st = renderWindowState(s);
            return (
              <div
                key={s.id}
                className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-4"
              >
                <div className="space-y-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className={st.cls}>{st.label}</span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono text-[var(--text-primary)]">
                      {s.service_slug ? s.service_slug : t('سراسری سازمان', 'Org-wide')}
                      {s.environment_slug ? ` / ${s.environment_slug}` : ''}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono text-[var(--text-muted)]">
                      {s.monitoring_module || t('همه ماژول‌ها', 'all modules')}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono text-[var(--text-secondary)]">
                      max: {s.max_severity}
                      {s.allow_critical_suppression ? ' (critical allowed)' : ''}
                    </span>
                  </div>
                  <h3 className="text-sm font-extrabold truncate">{s.name}</h3>
                  {s.reason && (
                    <p className="text-xs text-[var(--text-secondary)]">{s.reason}</p>
                  )}
                  <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                    {s.starts_at} → {s.ends_at}
                  </p>
                </div>

                {canManageRules && !s.is_revoked && (
                  <button
                    type="button"
                    disabled={busyId === s.id}
                    onClick={() => void handleRevoke(s.id)}
                    className="px-3 py-1.5 rounded-lg border border-rose-500/35 text-rose-600 dark:text-rose-400 text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                  >
                    {t('لغو فوری', 'Revoke Window')}
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={t('ثبت پنجره نگهداری و سرکوب هشدار', 'Create Maintenance Suppression Window')}
        maxWidth="md"
      >
        <form onSubmit={handleCreate} className="space-y-3 text-xs">
          <label className="block space-y-1">
            <span className="font-bold">{t('نام پنجره *', 'Window Name *')}</span>
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="DB Primary Upgrade Maintenance"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>

          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="font-bold">{t('سرویس (اختیاری)', 'Service Scope')}</span>
              <select
                value={serviceId}
                onChange={(e) => setServiceId(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="">{t('کل سازمان (به‌جز بحرانی امنیتی)', 'Organization-wide')}</option>
                {services.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.slug})
                  </option>
                ))}
              </select>
            </label>

            <label className="block space-y-1">
              <span className="font-bold">{t('محیط (اختیاری)', 'Environment Scope')}</span>
              <select
                value={environmentId}
                disabled={!serviceId}
                onChange={(e) => setEnvironmentId(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] disabled:opacity-50"
              >
                <option value="">{t('همه محیط‌ها', 'All Environments')}</option>
                {environments.map((env) => (
                  <option key={env.id} value={env.id}>
                    {env.name} ({env.slug})
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="font-bold">{t('ماژول (اختیاری)', 'Module Scope')}</span>
              <select
                value={moduleCode}
                onChange={(e) => setModuleCode(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="">{t('همه ماژول‌ها', 'All Modules')}</option>
                {CANONICAL_MODULES.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.shortTitle[lang]}
                  </option>
                ))}
              </select>
            </label>

            <label className="block space-y-1">
              <span className="font-bold">{t('سقف شدت سرکوب', 'Max Severity')}</span>
              <select
                value={maxSeverity}
                onChange={(e) => setMaxSeverity(e.target.value as ApiSeverity)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="info">info</option>
                <option value="warning">warning</option>
                <option value="error">error</option>
                <option value="critical">critical</option>
              </select>
            </label>
          </div>

          <label className="flex items-center gap-2 font-semibold cursor-pointer">
            <input
              type="checkbox"
              checked={allowCriticalSuppression}
              onChange={(e) => setAllowCriticalSuppression(e.target.checked)}
            />
            <span>
              {t(
                'اجازه صریح سرکوب هشدارهای critical (نیازمند دلیل حداقل ۸ کاراکتر)',
                'Explicitly allow critical alert suppression (requires reason >= 8 chars)'
              )}
            </span>
          </label>

          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="font-bold">{t('شروع پنجره *', 'Starts At *')}</span>
              <input
                type="datetime-local"
                required
                value={startsAtLocal}
                onChange={(e) => setStartsAtLocal(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
              />
            </label>

            <label className="block space-y-1">
              <span className="font-bold">{t('پایان پنجره *', 'Ends At *')}</span>
              <input
                type="datetime-local"
                required
                value={endsAtLocal}
                onChange={(e) => setEndsAtLocal(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
              />
            </label>
          </div>

          <label className="block space-y-1">
            <span className="font-bold">{t('دلیل نگهداری', 'Reason / Ticket Reference')}</span>
            <textarea
              rows={2}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="CHG-4021 Planned primary database failover window"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="px-4 py-2 rounded-lg border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {submitting ? t('در حال ثبت...', 'Creating...') : t('ثبت پنجره نگهداری', 'Create Suppression Window')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
