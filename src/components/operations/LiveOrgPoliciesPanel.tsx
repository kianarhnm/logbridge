/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Pencil, Plus, RefreshCw, ShieldCheck } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { CANONICAL_MODULES } from '../../demo/modulesMeta';
import {
  AlertRuleDto,
  ApiRuleType,
  ApiSeverity,
  archiveAlertRule,
  createAlertRule,
  disableAlertRule,
  enableAlertRule,
  listAlertRules,
  OperationsApiError,
  updateAlertRule,
} from '../../services/operationsApiService';
import { ApiServiceSummary, listOrganizationServices } from '../../services/otelApiService';
import { EmptyState } from '../ui/EmptyState';
import { Modal } from '../ui/Modal';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';

interface LiveOrgPoliciesPanelProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

export const LiveOrgPoliciesPanel: React.FC<LiveOrgPoliciesPanelProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [rules, setRules] = useState<AlertRuleDto[]>([]);
  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [includeArchived, setIncludeArchived] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [name, setName] = useState('');
  const [serviceId, setServiceId] = useState('');
  const [moduleCode, setModuleCode] = useState('software');
  const [ruleType, setRuleType] = useState<ApiRuleType>('log_count');
  const [severity, setSeverity] = useState<ApiSeverity>('error');
  const [threshold, setThreshold] = useState<number>(5);
  const [metricName, setMetricName] = useState('http_server_errors');
  const [submitting, setSubmitting] = useState(false);

  const [editingRule, setEditingRule] = useState<AlertRuleDto | null>(null);
  const [editName, setEditName] = useState('');
  const [editSeverity, setEditSeverity] = useState<ApiSeverity>('error');
  const [editWindowSeconds, setEditWindowSeconds] = useState<number>(300);
  const [editThreshold, setEditThreshold] = useState<number>(5);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [ruleList, svcList] = await Promise.all([
        listAlertRules(
          orgSlug,
          { include_archived: includeArchived || undefined },
          clientOptions
        ),
        listOrganizationServices(orgSlug, clientOptions).catch(() => []),
      ]);
      setRules(ruleList);
      setServices(svcList);
      if (svcList.length > 0 && !serviceId) {
        setServiceId(svcList[0].id);
      }
    } catch (err) {
      setRules([]);
      if (err instanceof OperationsApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, clientOptions, includeArchived, serviceId]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  const handleToggle = async (rule: AlertRuleDto) => {
    setBusyId(rule.id);
    try {
      const updated = rule.is_enabled
        ? await disableAlertRule(orgSlug, rule.id, clientOptions)
        : await enableAlertRule(orgSlug, rule.id, clientOptions);
      setRules((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      pushToast(
        updated.is_enabled
          ? t('قانون هشدار فعال شد.', 'Alert rule enabled.')
          : t('قانون هشدار غیرفعال شد.', 'Alert rule disabled.'),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleArchive = async (ruleId: string) => {
    setBusyId(ruleId);
    try {
      const archived = await archiveAlertRule(orgSlug, ruleId, clientOptions);
      setRules((prev) =>
        includeArchived
          ? prev.map((r) => (r.id === archived.id ? archived : r))
          : prev.filter((r) => r.id !== ruleId)
      );
      pushToast(t('قانون هشدار بایگانی شد.', 'Alert rule archived.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const openEditModal = (rule: AlertRuleDto) => {
    setEditingRule(rule);
    setEditName(rule.name);
    setEditSeverity(rule.severity);
    setEditWindowSeconds(rule.evaluation_window_seconds || 300);
    const rawThreshold = rule.condition_config?.threshold;
    setEditThreshold(typeof rawThreshold === 'number' && Number.isFinite(rawThreshold) ? rawThreshold : 1);
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingRule || !editName.trim()) return;
    setSubmitting(true);
    try {
      const nextCondition = {
        ...editingRule.condition_config,
        threshold: editThreshold,
        ...(editingRule.rule_type === 'log_count' ? { min_severity: editSeverity } : {}),
      };
      const updated = await updateAlertRule(
        orgSlug,
        editingRule.id,
        {
          name: editName.trim(),
          severity: editSeverity,
          evaluation_window_seconds: editWindowSeconds,
          condition_config: nextCondition,
        },
        clientOptions
      );
      setRules((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      setEditingRule(null);
      pushToast(t('قانون هشدار بروزرسانی شد.', 'Alert rule updated.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !serviceId) return;
    setSubmitting(true);
    try {
      const conditionConfig =
        ruleType === 'log_count'
          ? { min_severity: severity, threshold }
          : { metric_name: metricName.trim() || 'cpu_utilization', operator: 'gt', threshold };
      const created = await createAlertRule(
        orgSlug,
        {
          service_id: serviceId,
          monitoring_module: moduleCode,
          name: name.trim(),
          rule_type: ruleType,
          condition_config: conditionConfig,
          severity,
          is_enabled: true,
        },
        clientOptions
      );
      setRules((prev) => [created, ...prev]);
      setCreateOpen(false);
      setName('');
      pushToast(t('قانون هشدار جدید در بکند ثبت شد.', 'Alert rule created.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setSubmitting(false);
    }
  };

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchAll}
        onRetry={fetchAll}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void fetchAll()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی قوانین', 'Refresh Rules')}</span>
          </button>

          <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-semibold cursor-pointer">
            <input
              type="checkbox"
              checked={includeArchived}
              onChange={(e) => setIncludeArchived(e.target.checked)}
            />
            <span>{t('نمایش بایگانی‌شده‌ها', 'Show Archived')}</span>
          </label>
        </div>

        <button
          type="button"
          onClick={() => setCreateOpen(true)}
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer"
        >
          <Plus className="w-3.5 h-3.5" />
          <span>{t('قانون هشدار جدید', 'New Alert Rule')}</span>
        </button>
      </div>

      {loading ? (
        <div className="space-y-2.5">
          {[1, 2].map((i) => (
            <div
              key={i}
              className="h-20 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
            />
          ))}
        </div>
      ) : rules.length === 0 ? (
        <EmptyState
          icon={ShieldCheck}
          title={t('قانون هشداری در بکند ثبت نشده است', 'No Alert Rules Configured')}
          description={t(
            'اولین قانون آستانه‌ای خود را برای سرویس‌های سازمان ایجاد کنید.',
            'Create an AlertRule on a service to evaluate ingested telemetry thresholds automatically.'
          )}
          action={
            <button
              type="button"
              onClick={() => setCreateOpen(true)}
              className="px-4 py-2 rounded-lg bg-emerald-600 text-white text-xs font-bold cursor-pointer"
            >
              {t('ایجاد اولین قانون', 'Create First Rule')}
            </button>
          }
        />
      ) : (
        <div className="space-y-3">
          {rules.map((rule) => (
            <div
              key={rule.id}
              className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col md:flex-row md:items-center justify-between gap-4"
            >
              <div className="space-y-1 min-w-0">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="font-mono font-bold text-emerald-600 dark:text-emerald-400">
                    {rule.monitoring_module}
                  </span>
                  <span aria-hidden="true">·</span>
                  <span className="font-mono text-[var(--text-primary)]">{rule.service_slug}</span>
                  <span aria-hidden="true">·</span>
                  <span className="font-mono font-semibold uppercase">{rule.severity}</span>
                  <span aria-hidden="true">·</span>
                  <span className={rule.is_enabled ? 'text-emerald-600 font-bold' : 'text-[var(--text-muted)]'}>
                    {rule.is_enabled ? 'ENABLED' : 'DISABLED'}
                  </span>
                  {rule.is_archived && (
                    <>
                      <span aria-hidden="true">·</span>
                      <span className="font-mono font-bold text-amber-600 dark:text-amber-400">
                        ARCHIVED
                      </span>
                    </>
                  )}
                </div>
                <h3 className="text-sm font-extrabold">{rule.name}</h3>
                <p className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
                  {rule.rule_type} · {JSON.stringify(rule.condition_config)} · window {rule.evaluation_window_seconds}s
                </p>
              </div>

              {!rule.is_archived && (
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    disabled={busyId === rule.id}
                    onClick={() => openEditModal(rule)}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                  >
                    <Pencil className="w-3 h-3" />
                    <span>{t('ویرایش', 'Edit')}</span>
                  </button>
                  <button
                    type="button"
                    disabled={busyId === rule.id}
                    onClick={() => void handleToggle(rule)}
                    className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                  >
                    {rule.is_enabled ? t('غیرفعال‌سازی', 'Disable') : t('فعال‌سازی', 'Enable')}
                  </button>
                  <button
                    type="button"
                    disabled={busyId === rule.id}
                    onClick={() => void handleArchive(rule.id)}
                    className="px-3 py-1.5 rounded-lg border border-rose-500/30 text-rose-600 dark:text-rose-400 text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                  >
                    {t('بایگانی', 'Archive')}
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={t('ایجاد قانون هشدار بکند', 'Create Backend Alert Rule')}
        maxWidth="md"
      >
        <form onSubmit={handleCreate} className="space-y-3 text-xs">
          <label className="block space-y-1">
            <span className="font-bold">{t('نام قانون', 'Rule Name')}</span>
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Checkout 5xx Surge"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('سرویس هدف', 'Target Service')}</span>
            <select
              required
              value={serviceId}
              onChange={(e) => setServiceId(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              {services.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.slug})
                </option>
              ))}
            </select>
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="font-bold">{t('ماژول', 'Module')}</span>
              <select
                value={moduleCode}
                onChange={(e) => setModuleCode(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {CANONICAL_MODULES.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.shortTitle[lang]}
                  </option>
                ))}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="font-bold">{t('نوع قانون', 'Rule Type')}</span>
              <select
                value={ruleType}
                onChange={(e) => setRuleType(e.target.value as ApiRuleType)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="log_count">log_count</option>
                <option value="metric_threshold">metric_threshold</option>
              </select>
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="font-bold">{t('شدت', 'Severity')}</span>
              <select
                value={severity}
                onChange={(e) => setSeverity(e.target.value as ApiSeverity)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="critical">critical</option>
                <option value="error">error</option>
                <option value="warning">warning</option>
                <option value="info">info</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="font-bold">{t('آستانه', 'Threshold')}</span>
              <input
                type="number"
                min={1}
                value={threshold}
                onChange={(e) => setThreshold(Number(e.target.value) || 1)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
              />
            </label>
          </div>
          {ruleType === 'metric_threshold' && (
            <label className="block space-y-1">
              <span className="font-bold">{t('نام متریک', 'Metric Name')}</span>
              <input
                value={metricName}
                onChange={(e) => setMetricName(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </label>
          )}
          <button
            type="submit"
            disabled={submitting || !serviceId}
            className="w-full py-2 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer disabled:opacity-50"
          >
            {submitting ? t('در حال ذخیره...', 'Saving...') : t('ذخیره قانون', 'Create Alert Rule')}
          </button>
        </form>
      </Modal>

      <Modal
        open={Boolean(editingRule)}
        onClose={() => setEditingRule(null)}
        title={t('ویرایش قانون هشدار', 'Edit Alert Rule')}
        maxWidth="md"
      >
        <form onSubmit={handleSaveEdit} className="space-y-3 text-xs">
          <label className="block space-y-1">
            <span className="font-bold">{t('نام قانون', 'Rule Name')}</span>
            <input
              required
              aria-label={t('نام قانون (ویرایش)', 'Edit rule name')}
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <div className="grid grid-cols-3 gap-3">
            <label className="block space-y-1">
              <span className="font-bold">{t('شدت', 'Severity')}</span>
              <select
                aria-label={t('شدت قانون (ویرایش)', 'Edit rule severity')}
                value={editSeverity}
                onChange={(e) => setEditSeverity(e.target.value as ApiSeverity)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="critical">critical</option>
                <option value="error">error</option>
                <option value="warning">warning</option>
                <option value="info">info</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="font-bold">{t('آستانه', 'Threshold')}</span>
              <input
                type="number"
                min={1}
                aria-label={t('آستانه قانون (ویرایش)', 'Edit rule threshold')}
                value={editThreshold}
                onChange={(e) => setEditThreshold(Number(e.target.value) || 1)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
              />
            </label>
            <label className="block space-y-1">
              <span className="font-bold">{t('پنجره (ثانیه)', 'Window (s)')}</span>
              <input
                type="number"
                min={10}
                aria-label={t('بازه ارزیابی (ویرایش)', 'Edit evaluation window')}
                value={editWindowSeconds}
                onChange={(e) => setEditWindowSeconds(Number(e.target.value) || 60)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
              />
            </label>
          </div>
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditingRule(null)}
              className="px-3 py-2 rounded-lg border border-[var(--border-subtle)] font-semibold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="px-4 py-2 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {submitting ? t('در حال ذخیره...', 'Saving...') : t('ذخیره تغییرات', 'Save Rule')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
