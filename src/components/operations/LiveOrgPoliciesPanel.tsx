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
import { listTeams, TeamDto } from '../../services/governanceApiService';
import { listSlos, SloDto } from '../../services/sloApiService';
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
  const [teams, setTeams] = useState<TeamDto[]>([]);
  const [slos, setSlos] = useState<SloDto[]>([]);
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
  const [metricOperator, setMetricOperator] = useState<'gt' | 'gte' | 'lt' | 'lte'>('gt');
  const [eventTypeFilter, setEventTypeFilter] = useState('');
  const [minEvents, setMinEvents] = useState<number>(10);
  const [selectedSloId, setSelectedSloId] = useState('');
  const [burnRateThreshold, setBurnRateThreshold] = useState<number>(2);
  const [healthTargets, setHealthTargets] = useState<string[]>(['degraded']);
  const [includeUpstreamDegradation, setIncludeUpstreamDegradation] = useState(false);

  // Phase 4.5 noise-reduction & routing fields
  const [sustainedSeconds, setSustainedSeconds] = useState<string>('');
  const [consecutiveBreaches, setConsecutiveBreaches] = useState<number>(1);
  const [correlationDims, setCorrelationDims] = useState('');
  const [ownerTeamId, setOwnerTeamId] = useState('');
  const [escalateAfterMinutes, setEscalateAfterMinutes] = useState<string>('');
  const [groupKey, setGroupKey] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const [editingRule, setEditingRule] = useState<AlertRuleDto | null>(null);
  const [editName, setEditName] = useState('');
  const [editSeverity, setEditSeverity] = useState<ApiSeverity>('error');
  const [editWindowSeconds, setEditWindowSeconds] = useState<number>(300);
  const [editThreshold, setEditThreshold] = useState<number>(5);
  const [editOwnerTeamId, setEditOwnerTeamId] = useState<string>('');
  const [editEscalateAfterMinutes, setEditEscalateAfterMinutes] = useState<string>('');

  const loadModalDependencies = useCallback(() => {
    void Promise.all([
      listTeams(orgSlug, clientOptions).catch(() => []),
      listSlos(orgSlug, {}, clientOptions).catch(() => []),
    ]).then(([tRes, sRes]) => {
      setTeams(tRes);
      setSlos(sRes.map((bundle) => bundle.slo).filter((s) => s.status === 'active'));
    });
  }, [orgSlug, clientOptions]);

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

  const openCreateModal = () => {
    setCreateOpen(true);
    loadModalDependencies();
  };

  const openEditModal = (rule: AlertRuleDto) => {
    setEditingRule(rule);
    setEditName(rule.name);
    setEditSeverity(rule.severity);
    setEditWindowSeconds(rule.evaluation_window_seconds || 300);
    const rawThreshold =
      rule.condition_config?.threshold ??
      rule.condition_config?.threshold_count ??
      rule.condition_config?.threshold_percent ??
      rule.condition_config?.burn_rate_threshold;
    setEditThreshold(typeof rawThreshold === 'number' && Number.isFinite(rawThreshold) ? rawThreshold : 1);
    setEditOwnerTeamId(rule.owner_team || '');
    const esc = rule.routing_config?.escalate_after_minutes;
    setEditEscalateAfterMinutes(typeof esc === 'number' ? String(esc) : '');
    loadModalDependencies();
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingRule || !editName.trim()) return;
    setSubmitting(true);
    try {
      const nextCondition: Record<string, unknown> = {
        ...editingRule.condition_config,
      };
      if (editingRule.rule_type === 'event_threshold') {
        nextCondition.threshold_count = editThreshold;
      } else if (editingRule.rule_type === 'error_rate') {
        nextCondition.threshold_percent = editThreshold;
      } else if (editingRule.rule_type === 'slo_burn_rate') {
        nextCondition.burn_rate_threshold = editThreshold;
      } else {
        nextCondition.threshold = editThreshold;
      }
      if (editingRule.rule_type === 'log_count') {
        nextCondition.min_severity = editSeverity;
      }

      const updatePayload: Parameters<typeof updateAlertRule>[2] = {
        name: editName.trim(),
        severity: editSeverity,
        evaluation_window_seconds: editWindowSeconds,
        condition_config: nextCondition,
      };

      const prevTeam = editingRule.owner_team || '';
      if (editOwnerTeamId !== prevTeam) {
        updatePayload.owner_team_id = editOwnerTeamId || null;
      }
      const prevEsc =
        typeof editingRule.routing_config?.escalate_after_minutes === 'number'
          ? String(editingRule.routing_config.escalate_after_minutes)
          : '';
      if (editEscalateAfterMinutes.trim() !== prevEsc) {
        const nextRouting = { ...(editingRule.routing_config || {}) };
        if (editEscalateAfterMinutes.trim()) {
          nextRouting.escalate_after_minutes = Number(editEscalateAfterMinutes.trim());
        } else {
          delete nextRouting.escalate_after_minutes;
        }
        updatePayload.routing_config = nextRouting;
      }

      const updated = await updateAlertRule(
        orgSlug,
        editingRule.id,
        updatePayload,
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
      const parsedDims = correlationDims
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
        .slice(0, 3);
      const sustainedNum = sustainedSeconds.trim() ? Number(sustainedSeconds.trim()) : null;

      let conditionConfig: Record<string, unknown>;
      if (ruleType === 'log_count') {
        conditionConfig = { min_severity: severity, threshold };
      } else if (ruleType === 'event_match') {
        conditionConfig = {
          severity_in: [severity],
          ...(eventTypeFilter.trim() ? { event_type: eventTypeFilter.trim() } : {}),
        };
      } else if (ruleType === 'event_threshold') {
        conditionConfig = {
          threshold_count: threshold,
          severity_in: [severity],
          ...(eventTypeFilter.trim() ? { event_type: eventTypeFilter.trim() } : {}),
        };
      } else if (ruleType === 'error_rate') {
        conditionConfig = {
          threshold_percent: threshold,
          min_events: minEvents,
          ...(eventTypeFilter.trim() ? { event_type: eventTypeFilter.trim() } : {}),
        };
      } else if (ruleType === 'slo_burn_rate') {
        conditionConfig = {
          burn_rate_threshold: burnRateThreshold,
          ...(selectedSloId ? { slo_id: selectedSloId } : {}),
        };
      } else if (ruleType === 'slo_compliance') {
        conditionConfig = {
          breach_statuses: ['breaching', 'exhausted'],
          min_events: minEvents,
          ...(selectedSloId ? { slo_id: selectedSloId } : {}),
        };
      } else if (ruleType === 'service_health') {
        conditionConfig = {
          target_health_statuses: healthTargets.length > 0 ? healthTargets : ['degraded'],
          consecutive_checks: consecutiveBreaches > 0 ? consecutiveBreaches : 1,
          include_upstream_degradation: includeUpstreamDegradation,
        };
      } else {
        conditionConfig = {
          metric_name: metricName.trim() || 'cpu_utilization',
          operator: metricOperator,
          threshold,
        };
      }

      if (
        sustainedNum &&
        Number.isFinite(sustainedNum) &&
        ['event_threshold', 'error_rate', 'metric_threshold'].includes(ruleType)
      ) {
        conditionConfig.sustained_seconds = sustainedNum;
      }
      if (
        consecutiveBreaches > 1 &&
        ['event_threshold', 'error_rate', 'metric_threshold', 'slo_compliance'].includes(ruleType)
      ) {
        conditionConfig.consecutive_breaches = consecutiveBreaches;
      }
      if (
        parsedDims.length > 0 &&
        ['event_match', 'event_threshold', 'error_rate', 'metric_threshold'].includes(ruleType)
      ) {
        conditionConfig.correlation_dimensions = parsedDims;
      }

      const payload: Parameters<typeof createAlertRule>[1] = {
        service_id: serviceId,
        monitoring_module: moduleCode,
        name: name.trim(),
        rule_type: ruleType,
        condition_config: conditionConfig,
        severity,
        is_enabled: true,
      };
      if (ownerTeamId) {
        payload.owner_team_id = ownerTeamId;
      }
      if (escalateAfterMinutes.trim()) {
        payload.routing_config = {
          escalate_after_minutes: Number(escalateAfterMinutes.trim()),
        };
      }
      if (groupKey.trim() || parsedDims.length > 0) {
        payload.grouping_config = {
          ...(groupKey.trim() ? { group_key: groupKey.trim() } : {}),
          ...(parsedDims.length > 0 ? { correlation_dimensions: parsedDims } : {}),
        };
      }

      const created = await createAlertRule(orgSlug, payload, clientOptions);
      setRules((prev) => [created, ...prev]);
      setCreateOpen(false);
      setName('');
      setSustainedSeconds('');
      setConsecutiveBreaches(1);
      setCorrelationDims('');
      setEscalateAfterMinutes('');
      setGroupKey('');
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
          onClick={openCreateModal}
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
            'اولین قانون آستانه‌ای، SLO یا سلامت سرویس خود را ایجاد کنید.',
            'Create an AlertRule on a service to evaluate telemetry, SLO compliance, or service health.'
          )}
          action={
            <button
              type="button"
              onClick={openCreateModal}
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
                  {rule.owner_team_name && (
                    <>
                      <span aria-hidden="true">·</span>
                      <span className="font-mono text-[var(--text-secondary)]">
                        Team: {rule.owner_team_name}
                      </span>
                    </>
                  )}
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
                <p className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums break-all">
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
        maxWidth="lg"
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
                <option value="event_match">event_match</option>
                <option value="event_threshold">event_threshold</option>
                <option value="error_rate">error_rate</option>
                <option value="metric_threshold">metric_threshold</option>
                <option value="slo_burn_rate">slo_burn_rate</option>
                <option value="slo_compliance">slo_compliance</option>
                <option value="service_health">service_health</option>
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
            {['log_count', 'event_threshold', 'error_rate', 'metric_threshold'].includes(ruleType) && (
              <label className="block space-y-1">
                <span className="font-bold">
                  {ruleType === 'error_rate'
                    ? t('آستانه درصد خطا (%)', 'Error Rate Threshold (%)')
                    : t('آستانه', 'Threshold')}
                </span>
                <input
                  type="number"
                  min={1}
                  value={threshold}
                  onChange={(e) => setThreshold(Number(e.target.value) || 1)}
                  className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
                />
              </label>
            )}
            {ruleType === 'slo_burn_rate' && (
              <label className="block space-y-1">
                <span className="font-bold">{t('آستانه نرخ مصرف بودجه', 'Burn Rate Threshold')}</span>
                <input
                  type="number"
                  min={0.1}
                  step={0.1}
                  value={burnRateThreshold}
                  onChange={(e) => setBurnRateThreshold(Number(e.target.value) || 2)}
                  className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
                />
              </label>
            )}
            {ruleType === 'slo_compliance' && (
              <label className="block space-y-1">
                <span className="font-bold">{t('حداقل نمونه رویداد', 'Min Telemetry Events')}</span>
                <input
                  type="number"
                  min={1}
                  value={minEvents}
                  onChange={(e) => setMinEvents(Number(e.target.value) || 1)}
                  className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
                />
              </label>
            )}
          </div>

          {ruleType === 'metric_threshold' && (
            <div className="grid grid-cols-2 gap-3">
              <label className="block space-y-1">
                <span className="font-bold">{t('نام متریک', 'Metric Name')}</span>
                <input
                  value={metricName}
                  onChange={(e) => setMetricName(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-bold">{t('عملگر', 'Operator')}</span>
                <select
                  value={metricOperator}
                  onChange={(e) => setMetricOperator(e.target.value as 'gt' | 'gte' | 'lt' | 'lte')}
                  className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                >
                  <option value="gt">&gt;</option>
                  <option value="gte">&gt;=</option>
                  <option value="lt">&lt;</option>
                  <option value="lte">&lt;=</option>
                </select>
              </label>
            </div>
          )}

          {['event_match', 'event_threshold', 'error_rate'].includes(ruleType) && (
            <div className="grid grid-cols-2 gap-3">
              <label className="block space-y-1">
                <span className="font-bold">{t('نوع رویداد (اختیاری)', 'Event Type Filter')}</span>
                <input
                  value={eventTypeFilter}
                  onChange={(e) => setEventTypeFilter(e.target.value)}
                  placeholder="http_error"
                  className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
              {ruleType === 'error_rate' && (
                <label className="block space-y-1">
                  <span className="font-bold">{t('حداقل رویدادها', 'Min Events')}</span>
                  <input
                    type="number"
                    min={1}
                    value={minEvents}
                    onChange={(e) => setMinEvents(Number(e.target.value) || 1)}
                    className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
                  />
                </label>
              )}
            </div>
          )}

          {(ruleType === 'slo_compliance' || ruleType === 'slo_burn_rate') && (
            <label className="block space-y-1">
              <span className="font-bold">{t('SLO هدف (اختیاری)', 'Target SLO (optional)')}</span>
              <select
                value={selectedSloId}
                onChange={(e) => setSelectedSloId(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="">{t('همه SLOهای فعال سرویس', 'All Active SLOs on Service')}</option>
                {slos
                  .filter((s) => !serviceId || s.service_id === serviceId)
                  .map((slo) => (
                    <option key={slo.id} value={slo.id}>
                      {slo.name} ({slo.target_pct}%)
                    </option>
                  ))}
              </select>
            </label>
          )}

          {ruleType === 'service_health' && (
            <div className="space-y-2 pt-1">
              <div className="flex flex-wrap items-center gap-4">
                <label className="inline-flex items-center gap-1.5 font-semibold cursor-pointer">
                  <input
                    type="checkbox"
                    checked={healthTargets.includes('degraded')}
                    onChange={(e) =>
                      setHealthTargets((prev) =>
                        e.target.checked
                          ? Array.from(new Set([...prev, 'degraded']))
                          : prev.filter((x) => x !== 'degraded')
                      )
                    }
                  />
                  <span>degraded</span>
                </label>
                <label className="inline-flex items-center gap-1.5 font-semibold cursor-pointer">
                  <input
                    type="checkbox"
                    checked={healthTargets.includes('warning')}
                    onChange={(e) =>
                      setHealthTargets((prev) =>
                        e.target.checked
                          ? Array.from(new Set([...prev, 'warning']))
                          : prev.filter((x) => x !== 'warning')
                      )
                    }
                  />
                  <span>warning</span>
                </label>
                <label className="inline-flex items-center gap-1.5 font-semibold cursor-pointer">
                  <input
                    type="checkbox"
                    checked={includeUpstreamDegradation}
                    onChange={(e) => setIncludeUpstreamDegradation(e.target.checked)}
                  />
                  <span>{t('شامل افت سلامت سرویس‌های بالادستی', 'Include Upstream Degradation')}</span>
                </label>
              </div>
            </div>
          )}

          <div className="pt-2 border-t border-[var(--border-subtle)] space-y-2.5">
            <div className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('کاهش نویز، مسیردهی تیمی و همبستگی (اختیاری)', 'Noise Reduction, Team Routing & Grouping (Optional)')}
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
              <label className="block space-y-1">
                <span className="font-semibold">{t('تداوم خطا (ثانیه)', 'Sustained (s)')}</span>
                <input
                  type="number"
                  min={5}
                  value={sustainedSeconds}
                  onChange={(e) => setSustainedSeconds(e.target.value)}
                  placeholder="60"
                  className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-semibold">{t('تکرار متوالی', 'Consecutive Checks')}</span>
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={consecutiveBreaches}
                  onChange={(e) => setConsecutiveBreaches(Number(e.target.value) || 1)}
                  className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-semibold">{t('ابعاد همبستگی', 'Correlation Keys')}</span>
                <input
                  value={correlationDims}
                  onChange={(e) => setCorrelationDims(e.target.value)}
                  placeholder="route,region"
                  className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-semibold">{t('تیم مالک قانون', 'Owner Team')}</span>
                <select
                  value={ownerTeamId}
                  onChange={(e) => setOwnerTeamId(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                >
                  <option value="">{t('پیش‌فرض سرویس', 'Service Default')}</option>
                  {teams.map((tm) => (
                    <option key={tm.id} value={tm.id}>
                      {tm.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block space-y-1">
                <span className="font-semibold">{t('ارجاع خودکار (دقیقه)', 'Escalate After (m)')}</span>
                <input
                  type="number"
                  min={1}
                  value={escalateAfterMinutes}
                  onChange={(e) => setEscalateAfterMinutes(e.target.value)}
                  placeholder="15"
                  className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-semibold">{t('کلید گروه (Group Key)', 'Group Key')}</span>
                <input
                  value={groupKey}
                  onChange={(e) => setGroupKey(e.target.value)}
                  placeholder="checkout-critical"
                  className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
            </div>
          </div>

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
          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="font-semibold">{t('تیم مالک قانون', 'Owner Team')}</span>
              <select
                aria-label={t('تیم مالک قانون (ویرایش)', 'Edit owner team')}
                value={editOwnerTeamId}
                onChange={(e) => setEditOwnerTeamId(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="">{t('پیش‌فرض سرویس', 'Service Default')}</option>
                {teams.map((tm) => (
                  <option key={tm.id} value={tm.id}>
                    {tm.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="font-semibold">{t('ارجاع خودکار (دقیقه)', 'Escalate After (m)')}</span>
              <input
                type="number"
                min={1}
                aria-label={t('مهلت ارجاع خودکار (ویرایش)', 'Edit escalation minutes')}
                value={editEscalateAfterMinutes}
                onChange={(e) => setEditEscalateAfterMinutes(e.target.value)}
                placeholder="15"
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
