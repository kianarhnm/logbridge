/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Archive,
  CheckCircle2,
  Clock,
  History,
  Info,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  createOperationalPolicy,
  decidePolicyExecution,
  evaluateAllApplicablePolicies,
  evaluateOperationalPolicy,
  fetchPolicyCatalog,
  fetchPolicyOverview,
  listOperationalPolicies,
  listPolicyEvaluations,
  listPolicyExecutions,
  listPolicyRevisions,
  OperationalPolicyDto,
  PolicyActionTypeValue,
  PolicyCatalogDto,
  PolicyCategoryValue,
  PolicyEngineApiError,
  PolicyEvaluationDto,
  PolicyEvaluationStatusValue,
  PolicyExecutionDto,
  PolicyExecutionStatusValue,
  PolicyOverviewDto,
  PolicyRevisionDto,
  PolicySeverityValue,
  retryPolicyExecution,
  setOperationalPolicyStatus,
  updateOperationalPolicy,
} from '../../services/policyEngineApiService';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';
import { EmptyState } from '../ui/EmptyState';
import { Modal } from '../ui/Modal';

interface PolicyEngineConsoleProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

const EVAL_STATUS_STYLES: Record<PolicyEvaluationStatusValue, string> = {
  matched: 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300',
  not_matched: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
  insufficient_data: 'border-slate-500/40 bg-slate-500/10 text-slate-700 dark:text-slate-300',
  unsupported: 'border-purple-500/40 bg-purple-500/10 text-purple-700 dark:text-purple-300',
  evaluation_error: 'border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300',
};

const EXEC_STATUS_STYLES: Record<PolicyExecutionStatusValue, string> = {
  recommended: 'border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300',
  pending_approval: 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300',
  approved: 'border-indigo-500/40 bg-indigo-500/10 text-indigo-700 dark:text-indigo-300',
  rejected: 'border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300',
  executed: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
  failed: 'border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300',
  skipped: 'border-slate-500/40 bg-slate-500/10 text-slate-600 dark:text-slate-300',
};

export const PolicyEngineConsole: React.FC<PolicyEngineConsoleProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const loadSeqRef = useRef(0);

  const [catalog, setCatalog] = useState<PolicyCatalogDto | null>(null);
  const [overview, setOverview] = useState<PolicyOverviewDto | null>(null);
  const [policies, setPolicies] = useState<OperationalPolicyDto[]>([]);
  const [evaluations, setEvaluations] = useState<PolicyEvaluationDto[]>([]);
  const [executions, setExecutions] = useState<PolicyExecutionDto[]>([]);

  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [activeSection, setActiveSection] = useState<
    'policies' | 'evaluations' | 'executions' | 'approvals'
  >('policies');
  const [categoryFilter, setCategoryFilter] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [includeArchived, setIncludeArchived] = useState(false);

  const [busyId, setBusyId] = useState<string | null>(null);
  const [batchEvaluating, setBatchEvaluating] = useState(false);

  // Selected Policy Details & Immutable Revisions
  const [selectedPolicy, setSelectedPolicy] = useState<OperationalPolicyDto | null>(null);
  const [revisions, setRevisions] = useState<PolicyRevisionDto[]>([]);
  const [revisionsLoading, setRevisionsLoading] = useState(false);

  // Create / Edit Modal state
  const [formOpen, setFormOpen] = useState(false);
  const [editingPolicy, setEditingPolicy] = useState<OperationalPolicyDto | null>(null);
  const [formName, setFormName] = useState('');
  const [formDescription, setFormDescription] = useState('');
  const [formCategory, setFormCategory] = useState<PolicyCategoryValue>('error_rate');
  const [formSeverity, setFormSeverity] = useState<PolicySeverityValue>('warning');
  const [formConditionType, setFormConditionType] = useState('error_rate_exceeded');
  const [formThreshold, setFormThreshold] = useState('5');
  const [formMetricName, setFormMetricName] = useState('');
  const [formWindowMinutes, setFormWindowMinutes] = useState('60');
  const [formActionType, setFormActionType] =
    useState<PolicyActionTypeValue>('record_operational_recommendation');
  const [formActionSummary, setFormActionSummary] = useState('');
  const [formAlertRuleId, setFormAlertRuleId] = useState('');
  const [formIncidentId, setFormIncidentId] = useState('');
  const [formChangeSummary, setFormChangeSummary] = useState('');
  const [submitting, setSubmitting] = useState(false);

  // Decision rationale input per pending execution
  const [decisionNotes, setDecisionNotes] = useState<Record<string, string>>({});

  const loadAll = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [catRes, ovRes, polRes, evalRes, execRes] = await Promise.all([
        fetchPolicyCatalog(orgSlug, clientOptions),
        fetchPolicyOverview(orgSlug, clientOptions),
        listOperationalPolicies(
          orgSlug,
          {
            category: categoryFilter || undefined,
            status: statusFilter || undefined,
            include_archived: includeArchived || statusFilter === 'archived',
          },
          clientOptions
        ),
        listPolicyEvaluations(orgSlug, {}, clientOptions),
        listPolicyExecutions(orgSlug, {}, clientOptions),
      ]);
      if (seq !== loadSeqRef.current) return;
      setCatalog(catRes);
      setOverview(ovRes);
      setPolicies(polRes.results || []);
      setEvaluations(evalRes);
      setExecutions(execRes);
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      if (err instanceof PolicyEngineApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [orgSlug, clientOptions, categoryFilter, statusFilter, includeArchived]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const availableConditions = useMemo(() => {
    if (!catalog) return [];
    return catalog.conditions.filter((c) => c.categories.includes(formCategory));
  }, [catalog, formCategory]);

  const selectedConditionSpec = useMemo(
    () => availableConditions.find((c) => c.condition_type === formConditionType) || availableConditions[0] || null,
    [availableConditions, formConditionType]
  );

  const openCreateModal = () => {
    setEditingPolicy(null);
    const defaultCat: PolicyCategoryValue = 'error_rate';
    const cond = catalog?.conditions.find((c) => c.categories.includes(defaultCat));
    setFormName('');
    setFormDescription('');
    setFormCategory(defaultCat);
    setFormSeverity('warning');
    setFormConditionType(cond?.condition_type || 'error_rate_exceeded');
    setFormThreshold(String(cond?.default_threshold ?? 5));
    setFormMetricName('');
    setFormWindowMinutes('60');
    setFormActionType('record_operational_recommendation');
    setFormActionSummary('');
    setFormAlertRuleId('');
    setFormIncidentId('');
    setFormChangeSummary('Initial policy creation');
    setFormOpen(true);
  };

  const openEditModal = (policy: OperationalPolicyDto) => {
    setEditingPolicy(policy);
    setFormName(policy.name);
    setFormDescription(policy.description || '');
    setFormCategory(policy.category);
    setFormSeverity(policy.severity);
    const condCfg = policy.condition_config || {};
    const cType = String(condCfg.condition_type || 'error_rate_exceeded');
    setFormConditionType(cType);
    const condSpec = catalog?.conditions.find((c) => c.condition_type === cType);
    const rawThreshold = condSpec ? condCfg[condSpec.threshold_key] : condCfg.threshold;
    setFormThreshold(rawThreshold !== undefined ? String(rawThreshold) : String(condSpec?.default_threshold ?? 5));
    setFormMetricName(String(condCfg.metric_name || ''));
    setFormWindowMinutes(String((policy.evaluation_config || {}).window_minutes ?? 60));
    const firstAction = policy.response_config?.actions?.[0];
    setFormActionType(
      (firstAction?.action_type as PolicyActionTypeValue) || 'record_operational_recommendation'
    );
    setFormActionSummary(String(firstAction?.summary || ''));
    setFormAlertRuleId(String(firstAction?.alert_rule_id || ''));
    setFormIncidentId(String(firstAction?.incident_id || ''));
    setFormChangeSummary('');
    setFormOpen(true);
  };

  const handleCategoryChange = (nextCat: PolicyCategoryValue) => {
    setFormCategory(nextCat);
    const matching = catalog?.conditions.find((c) => c.categories.includes(nextCat));
    if (matching) {
      setFormConditionType(matching.condition_type);
      setFormThreshold(String(matching.default_threshold));
    }
  };

  const handleSavePolicy = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formName.trim()) return;
    setSubmitting(true);
    try {
      const condSpec = selectedConditionSpec;
      const thresholdKey = condSpec?.threshold_key || 'threshold';
      const conditionConfig: Record<string, unknown> = {
        condition_type: condSpec?.condition_type || formConditionType,
        [thresholdKey]: Number(formThreshold) || condSpec?.default_threshold || 1,
      };
      if (formMetricName.trim()) {
        conditionConfig.metric_name = formMetricName.trim();
      }
      const actionEntry: Record<string, unknown> = {
        action_type: formActionType,
      };
      if (formActionSummary.trim()) actionEntry.summary = formActionSummary.trim();
      if (formAlertRuleId.trim()) actionEntry.alert_rule_id = formAlertRuleId.trim();
      if (formIncidentId.trim()) actionEntry.incident_id = formIncidentId.trim();

      const payload = {
        name: formName.trim(),
        description: formDescription.trim(),
        category: formCategory,
        severity: formSeverity,
        condition_config: conditionConfig,
        evaluation_config: {
          window_minutes: Math.max(1, Number(formWindowMinutes) || 60),
          evaluation_mode: 'on_demand',
        },
        response_config: {
          actions: [actionEntry],
          require_approval: true,
        },
        change_summary: formChangeSummary.trim() || (editingPolicy ? 'Updated via Policy Console' : 'Initial creation'),
      };

      if (editingPolicy) {
        await updateOperationalPolicy(orgSlug, editingPolicy.id, payload, clientOptions);
        pushToast(t('سیاست عملیاتی با نسخه جدید ذخیره شد.', 'Operational policy updated with a new immutable revision.'), 'success');
      } else {
        await createOperationalPolicy(orgSlug, { ...payload, enabled: true }, clientOptions);
        pushToast(t('سیاست عملیاتی جدید ایجاد شد.', 'Operational policy created.'), 'success');
      }
      setFormOpen(false);
      await loadAll();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleStatusChange = async (
    policy: OperationalPolicyDto,
    action: 'enable' | 'disable' | 'archive'
  ) => {
    setBusyId(policy.id);
    try {
      await setOperationalPolicyStatus(
        orgSlug,
        policy.id,
        action,
        `Status action: ${action}`,
        clientOptions
      );
      pushToast(
        action === 'enable'
          ? t('سیاست فعال شد.', 'Policy enabled.')
          : action === 'disable'
          ? t('سیاست غیرفعال شد.', 'Policy disabled.')
          : t('سیاست بایگانی شد.', 'Policy archived.'),
        'success'
      );
      await loadAll();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleEvaluateOne = async (policy: OperationalPolicyDto) => {
    setBusyId(policy.id);
    try {
      const res = await evaluateOperationalPolicy(orgSlug, policy.id, undefined, clientOptions);
      const tone =
        res.evaluation.evaluation_status === 'matched'
          ? 'warning'
          : res.evaluation.evaluation_status === 'insufficient_data' ||
            res.evaluation.evaluation_status === 'unsupported'
          ? 'info'
          : 'success';
      pushToast(res.evaluation.explanation, tone);
      await loadAll();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleBatchEvaluate = async () => {
    setBatchEvaluating(true);
    try {
      const res = await evaluateAllApplicablePolicies(
        orgSlug,
        categoryFilter || undefined,
        clientOptions
      );
      pushToast(
        t(
          `${res.evaluated_count} سیاست فعال به‌صورت درخواستی ارزیابی شد.`,
          `Evaluated ${res.evaluated_count} enabled policy(ies) on demand.`
        ),
        'success'
      );
      await loadAll();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBatchEvaluating(false);
    }
  };

  const handleOpenDetail = async (policy: OperationalPolicyDto) => {
    setSelectedPolicy(policy);
    setRevisionsLoading(true);
    try {
      const revs = await listPolicyRevisions(orgSlug, policy.id, clientOptions);
      setRevisions(revs);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
      setRevisions([]);
    } finally {
      setRevisionsLoading(false);
    }
  };

  const handleDecision = async (executionId: string, decision: 'approve' | 'reject') => {
    const note = (decisionNotes[executionId] || '').trim();
    if (note.length < 5) {
      pushToast(
        t('ثبت دلیل حداقل ۵ کاراکتری الزامی است.', 'Please enter a rationale of at least 5 characters.'),
        'warning'
      );
      return;
    }
    setBusyId(executionId);
    try {
      const updated = await decidePolicyExecution(orgSlug, executionId, decision, note, clientOptions);
      pushToast(
        updated.result_summary || t('تصمیم با موفقیت ثبت شد.', 'Decision recorded.'),
        updated.status === 'failed' ? 'error' : 'success'
      );
      setDecisionNotes((prev) => {
        const next = { ...prev };
        delete next[executionId];
        return next;
      });
      await loadAll();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleRetry = async (executionId: string) => {
    setBusyId(executionId);
    try {
      const updated = await retryPolicyExecution(orgSlug, executionId, clientOptions);
      pushToast(updated.result_summary || t('تلاش مجدد انجام شد.', 'Retry completed.'), updated.status === 'failed' ? 'error' : 'success');
      await loadAll();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const pendingApprovals = useMemo(
    () => executions.filter((e) => e.status === 'pending_approval'),
    [executions]
  );

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={loadAll}
        onRetry={loadAll}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  return (
    <div className="space-y-5 text-xs">
      {/* On-Demand Execution Notice */}
      <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1 max-w-3xl">
          <div className="flex items-center gap-2 font-extrabold text-sm text-[var(--text-primary)]">
            <ShieldCheck className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span>{t('موتور سیاست عملیاتی (L8)', 'Operational Policy Engine (L8)')}</span>
          </div>
          <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed flex items-start gap-1.5">
            <Info className="w-3.5 h-3.5 mt-0.5 shrink-0 text-sky-500" />
            <span>
              {t(
                'ارزیابی سیاست‌ها صرفاً به‌صورت درخواستی (on-demand) بر اساس داده‌های واقعی انجام می‌شود. زمان‌بند پس‌زمینه فعال نیست؛ داده ناقص هرگز به عنوان ۰ یا موفقیت محسوب نمی‌شود؛ اقدامات حساس نیازمند تأیید انسانی هستند و هرگز رخدادها به‌صورت خودکار بسته نمی‌شوند.',
                'Policy evaluation runs strictly on demand against real telemetry and operational records. No background scheduler is active; missing telemetry is never treated as zero or healthy; consequential actions require human approval and incidents are never auto-closed.'
              )}
            </span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            disabled={batchEvaluating || loading}
            onClick={() => void handleBatchEvaluate()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-bold cursor-pointer disabled:opacity-50"
          >
            <Play className="w-3.5 h-3.5" />
            <span>
              {batchEvaluating
                ? t('در حال ارزیابی...', 'Evaluating...')
                : t('ارزیابی سیاست‌های فعال', 'Evaluate Enabled')}
            </span>
          </button>
          <button
            type="button"
            onClick={openCreateModal}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>{t('سیاست عملیاتی جدید', 'New Operational Policy')}</span>
          </button>
        </div>
      </div>

      {/* Overview KPIs */}
      {overview && (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
          {[
            { label: t('فعال', 'Enabled'), value: overview.policies.enabled, tone: 'text-emerald-600 dark:text-emerald-400' },
            { label: t('غیرفعال', 'Disabled'), value: overview.policies.disabled, tone: 'text-[var(--text-secondary)]' },
            { label: t('بایگانی', 'Archived'), value: overview.policies.archived, tone: 'text-[var(--text-muted)]' },
            { label: t('ارزیابی‌ها', 'Evaluations'), value: overview.evaluations.total, tone: 'text-sky-600 dark:text-sky-400' },
            { label: t('در انتظار تأیید', 'Pending Approvals'), value: overview.executions.pending_approval, tone: 'text-amber-600 dark:text-amber-400' },
            { label: t('اجرای ناموفق', 'Failed Actions'), value: overview.executions.failed, tone: 'text-rose-600 dark:text-rose-400' },
          ].map((item) => (
            <div
              key={item.label}
              className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1"
            >
              <div className="text-[11px] font-semibold text-[var(--text-muted)]">{item.label}</div>
              <div className={`text-xl font-extrabold font-mono tabular-nums ${item.tone}`} dir="ltr">
                {item.value}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Sub-navigation tabs */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5" role="tablist">
          {(
            [
              { id: 'policies', label: t('سیاست‌ها', 'Policies'), count: policies.length },
              { id: 'evaluations', label: t('تاریخچه ارزیابی', 'Evaluations'), count: evaluations.length },
              { id: 'executions', label: t('تاریخچه اجرا و توصیه‌ها', 'Executions'), count: executions.length },
              { id: 'approvals', label: t('تأییدیه‌های در انتظار', 'Pending Approvals'), count: pendingApprovals.length },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeSection === tab.id}
              onClick={() => setActiveSection(tab.id)}
              className={`px-3 py-1.5 rounded-lg border font-bold cursor-pointer ${
                activeSection === tab.id
                  ? 'border-emerald-500/50 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)]'
              }`}
            >
              {tab.label} <span className="font-mono opacity-80" dir="ltr">({tab.count})</span>
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {activeSection === 'policies' && (
            <>
              <select
                aria-label={t('فیلتر دسته‌بندی', 'Filter by category')}
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-semibold"
              >
                <option value="">{t('همه دسته‌ها', 'All Categories')}</option>
                {(catalog?.categories || []).map((c) => (
                  <option key={c.value} value={c.value}>{c.label}</option>
                ))}
              </select>
              <select
                aria-label={t('فیلتر وضعیت', 'Filter by status')}
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-semibold"
              >
                <option value="">{t('همه وضعیت‌ها', 'Active & Disabled')}</option>
                <option value="enabled">{t('فعال', 'Enabled')}</option>
                <option value="disabled">{t('غیرفعال', 'Disabled')}</option>
                <option value="archived">{t('بایگانی‌شده', 'Archived')}</option>
              </select>
              <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-semibold cursor-pointer">
                <input
                  type="checkbox"
                  checked={includeArchived}
                  onChange={(e) => setIncludeArchived(e.target.checked)}
                />
                <span>{t('شامل بایگانی', 'Include Archived')}</span>
              </label>
            </>
          )}
          <button
            type="button"
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>
        </div>
      </div>

      {loading ? (
        <div role="status" className="space-y-2.5">
          {[1, 2, 3].map((i) => (
            <div
              key={i}
              className="h-20 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
            />
          ))}
        </div>
      ) : activeSection === 'policies' ? (
        policies.length === 0 ? (
          <EmptyState
            icon={ShieldCheck}
            title={t('سیاست عملیاتی ثبت نشده است', 'No Operational Policies Configured')}
            description={t(
              'یک سیاست محدود و قابل‌ردیابی برای پایش دسترس‌پذیری، نرخ خطا، تأخیر، هشدارها، رخدادها یا بودجه خطای SLO تعریف کنید.',
              'Create a bounded, versioned policy covering availability, error rate, latency, resource utilization, alerts, incidents, or SLOs.'
            )}
            action={
              <button
                type="button"
                onClick={openCreateModal}
                className="px-4 py-2 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer"
              >
                {t('ایجاد اولین سیاست', 'Create First Policy')}
              </button>
            }
          />
        ) : (
          <div className="space-y-3">
            {policies.map((pol) => (
              <div
                key={pol.id}
                className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col lg:flex-row lg:items-center justify-between gap-4"
              >
                <div className="space-y-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2 text-[11px]">
                    <span className="font-mono font-bold text-emerald-600 dark:text-emerald-400" dir="ltr">
                      {pol.category}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono uppercase font-bold" dir="ltr">{pol.status}</span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono uppercase" dir="ltr">{pol.severity}</span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono text-[var(--text-muted)]" dir="ltr">v{pol.current_version}</span>
                    {pol.service_slug && (
                      <>
                        <span aria-hidden="true">·</span>
                        <span className="font-mono text-[var(--text-secondary)]" dir="ltr">{pol.service_slug}</span>
                      </>
                    )}
                  </div>
                  <h3 className="text-sm font-extrabold">{pol.name}</h3>
                  {pol.description && (
                    <p className="text-[11px] text-[var(--text-secondary)]">{pol.description}</p>
                  )}
                  <p className="font-mono text-[11px] text-[var(--text-muted)] break-all" dir="ltr">
                    {JSON.stringify(pol.condition_config)} · window={String(pol.evaluation_config?.window_minutes ?? 60)}m
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => void handleOpenDetail(pol)}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold cursor-pointer"
                  >
                    <History className="w-3.5 h-3.5" />
                    <span>{t('جزئیات و نسخه‌ها', 'Details & Revisions')}</span>
                  </button>
                  {!pol.is_archived && (
                    <>
                      <button
                        type="button"
                        disabled={busyId === pol.id}
                        onClick={() => openEditModal(pol)}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold cursor-pointer disabled:opacity-50"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                        <span>{t('ویرایش', 'Edit')}</span>
                      </button>
                      <button
                        type="button"
                        disabled={busyId === pol.id}
                        onClick={() => void handleStatusChange(pol, pol.is_enabled ? 'disable' : 'enable')}
                        className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold cursor-pointer disabled:opacity-50"
                      >
                        {pol.is_enabled ? t('غیرفعال‌سازی', 'Disable') : t('فعال‌سازی', 'Enable')}
                      </button>
                      {pol.is_enabled && (
                        <button
                          type="button"
                          disabled={busyId === pol.id}
                          onClick={() => void handleEvaluateOne(pol)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
                        >
                          <Play className="w-3.5 h-3.5" />
                          <span>{t('ارزیابی', 'Evaluate')}</span>
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={busyId === pol.id}
                        onClick={() => void handleStatusChange(pol, 'archive')}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-rose-500/30 text-rose-600 dark:text-rose-400 font-bold cursor-pointer disabled:opacity-50"
                      >
                        <Archive className="w-3.5 h-3.5" />
                        <span>{t('بایگانی', 'Archive')}</span>
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        )
      ) : activeSection === 'evaluations' ? (
        evaluations.length === 0 ? (
          <EmptyState
            icon={Clock}
            title={t('هنوز ارزیابی ثبت نشده است', 'No Policy Evaluations Yet')}
            description={t(
              'برای مشاهده نتایج واقعی، یکی از سیاست‌های فعال را ارزیابی کنید.',
              'Trigger an on-demand evaluation on any enabled policy to record results here.'
            )}
          />
        ) : (
          <div className="space-y-2.5">
            {evaluations.map((ev) => (
              <div
                key={ev.id}
                className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={`px-2 py-0.5 rounded border font-mono text-[11px] font-bold ${EVAL_STATUS_STYLES[ev.evaluation_status]}`} dir="ltr">
                      {ev.evaluation_status}
                    </span>
                    <span className="font-extrabold text-sm">{ev.policy_name}</span>
                    <span className="font-mono text-[11px] text-[var(--text-muted)]" dir="ltr">
                      v{ev.policy_version}
                    </span>
                  </div>
                  <span className="font-mono text-[11px] text-[var(--text-muted)]" dir="ltr">
                    {ev.evaluated_at}
                  </span>
                </div>
                <p className="text-[var(--text-secondary)] leading-relaxed">{ev.explanation}</p>
                {ev.evaluation_status === 'insufficient_data' && (
                  <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                    <span>
                      {t(
                        'داده تله‌متری کافی موجود نیست — این نتیجه به هیچ عنوان معادل ۰ یا وضعیت سالم نیست.',
                        'Insufficient telemetry — this outcome is never treated as zero or healthy.'
                      )}
                    </span>
                  </div>
                )}
                <div className="flex flex-wrap gap-3 font-mono text-[11px] text-[var(--text-muted)]" dir="ltr">
                  <span>result={String(ev.condition_result)}</span>
                  <span>completeness={JSON.stringify(ev.data_completeness)}</span>
                  <span>refs={JSON.stringify(ev.source_references)}</span>
                </div>
              </div>
            ))}
          </div>
        )
      ) : activeSection === 'executions' ? (
        executions.length === 0 ? (
          <EmptyState
            icon={CheckCircle2}
            title={t('هنوز اقدام یا توصیه‌ای ثبت نشده است', 'No Policy Executions or Recommendations')}
            description={t(
              'پس از تطابق شرط یک سیاست، توصیه‌ها و تأییدیه‌های انسانی اینجا ثبت می‌شوند.',
              'Matched policy evaluations record recommendations and approval-gated actions here.'
            )}
          />
        ) : (
          <div className="space-y-2.5">
            {executions.map((ex) => (
              <div
                key={ex.id}
                className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={`px-2 py-0.5 rounded border font-mono text-[11px] font-bold ${EXEC_STATUS_STYLES[ex.status]}`} dir="ltr">
                      {ex.status}
                    </span>
                    <span className="font-mono font-bold text-[var(--text-primary)]" dir="ltr">
                      {ex.action_type}
                    </span>
                    <span className="text-[var(--text-muted)]">· {ex.policy_name}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[11px] text-[var(--text-muted)]" dir="ltr">
                      attempts={ex.attempt_count}/{ex.max_attempts}
                    </span>
                    {ex.can_retry && (
                      <button
                        type="button"
                        disabled={busyId === ex.id}
                        onClick={() => void handleRetry(ex.id)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300 font-bold cursor-pointer disabled:opacity-50"
                      >
                        <RotateCcw className="w-3 h-3" />
                        <span>{t('تلاش مجدد امن', 'Safe Retry')}</span>
                      </button>
                    )}
                  </div>
                </div>
                <p className="text-[var(--text-secondary)]">{ex.result_summary}</p>
                {ex.status === 'recommended' && (
                  <p className="text-[11px] font-semibold text-sky-600 dark:text-sky-400">
                    {t('این مورد صرفاً توصیه است و به عنوان اقدام اجراشده ثبت نشده است.', 'Advisory recommendation only — not recorded as an executed action.')}
                  </p>
                )}
                {ex.error_message && (
                  <p className="text-[11px] font-mono text-rose-600 dark:text-rose-400" dir="ltr">
                    {ex.error_message}
                  </p>
                )}
                {ex.target_id && (
                  <p className="text-[11px] font-mono text-[var(--text-muted)]" dir="ltr">
                    target={ex.target_type}:{ex.target_id}
                  </p>
                )}
              </div>
            ))}
          </div>
        )
      ) : pendingApprovals.length === 0 ? (
        <EmptyState
          icon={CheckCircle2}
          title={t('موردی در انتظار تأیید انسانی نیست', 'No Pending Human Approvals')}
          description={t(
            'اقدامات حساس ناشی از ارزیابی سیاست‌ها برای تأیید یا رد همراه با دلیل اینجا نمایش داده می‌شوند.',
            'Consequential actions triggered by matched policies appear here for human sign-off.'
          )}
        />
      ) : (
        <div className="space-y-3">
          {pendingApprovals.map((ex) => (
            <div
              key={ex.id}
              className="p-4 rounded-xl bg-[var(--bg-card)] border border-amber-500/40 space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="space-y-0.5">
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-bold text-amber-700 dark:text-amber-300" dir="ltr">
                      {ex.action_type}
                    </span>
                    <span className="font-extrabold text-sm">{ex.policy_name}</span>
                    <span className="font-mono text-[11px] text-[var(--text-muted)]" dir="ltr">v{ex.policy_version}</span>
                  </div>
                  <p className="text-[var(--text-secondary)]">{ex.result_summary}</p>
                </div>
              </div>
              <div className="flex flex-col sm:flex-row gap-2">
                <input
                  type="text"
                  aria-label={t('دلیل تصمیم اپراتور', 'Decision rationale')}
                  placeholder={t('دلیل تأیید یا رد (حداقل ۵ کاراکتر)...', 'Approval or rejection rationale (min 5 chars)...')}
                  value={decisionNotes[ex.id] || ''}
                  onChange={(e) =>
                    setDecisionNotes((prev) => ({ ...prev, [ex.id]: e.target.value }))
                  }
                  className="flex-1 px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
                <button
                  type="button"
                  disabled={busyId === ex.id}
                  onClick={() => void handleDecision(ex.id, 'approve')}
                  className="inline-flex items-center justify-center gap-1 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  <span>{t('تأیید و اجرا', 'Approve')}</span>
                </button>
                <button
                  type="button"
                  disabled={busyId === ex.id}
                  onClick={() => void handleDecision(ex.id, 'reject')}
                  className="inline-flex items-center justify-center gap-1 px-4 py-2 rounded-lg border border-rose-500/40 text-rose-600 dark:text-rose-400 font-bold cursor-pointer disabled:opacity-50"
                >
                  <XCircle className="w-3.5 h-3.5" />
                  <span>{t('رد', 'Reject')}</span>
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Create / Edit Policy Modal */}
      <Modal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title={
          editingPolicy
            ? t('ویرایش سیاست عملیاتی (ایجاد نسخه جدید)', 'Edit Operational Policy (New Revision)')
            : t('ایجاد سیاست عملیاتی جدید', 'Create Operational Policy')
        }
        maxWidth="lg"
      >
        <form onSubmit={(e) => void handleSavePolicy(e)} className="space-y-3 text-xs">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="font-bold">{t('نام سیاست', 'Policy Name')}</span>
              <input
                required
                aria-label={t('نام سیاست عملیاتی', 'Operational policy name')}
                value={formName}
                onChange={(e) => setFormName(e.target.value)}
                placeholder="Checkout Error Rate Guard"
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              />
            </label>
            <label className="block space-y-1">
              <span className="font-bold">{t('شدت', 'Severity')}</span>
              <select
                aria-label={t('شدت سیاست', 'Policy severity')}
                value={formSeverity}
                onChange={(e) => setFormSeverity(e.target.value as PolicySeverityValue)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="info">info</option>
                <option value="warning">warning</option>
                <option value="error">error</option>
                <option value="critical">critical</option>
              </select>
            </label>
          </div>

          <label className="block space-y-1">
            <span className="font-bold">{t('توضیحات', 'Description')}</span>
            <input
              value={formDescription}
              onChange={(e) => setFormDescription(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="font-bold">{t('دسته‌بندی', 'Category')}</span>
              <select
                aria-label={t('دسته‌بندی سیاست', 'Policy category')}
                value={formCategory}
                onChange={(e) => handleCategoryChange(e.target.value as PolicyCategoryValue)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {(catalog?.categories || []).map((c) => (
                  <option key={c.value} value={c.value}>{c.label}</option>
                ))}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="font-bold">{t('شرط ارزیابی', 'Condition Type')}</span>
              <select
                aria-label={t('نوع شرط', 'Condition type')}
                value={formConditionType}
                onChange={(e) => {
                  setFormConditionType(e.target.value);
                  const found = availableConditions.find((c) => c.condition_type === e.target.value);
                  if (found) setFormThreshold(String(found.default_threshold));
                }}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {availableConditions.map((c) => (
                  <option key={c.condition_type} value={c.condition_type}>
                    {lang === 'fa' ? c.label_fa : c.label_en}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <label className="block space-y-1">
              <span className="font-bold">
                {t('آستانه', 'Threshold')} ({selectedConditionSpec?.threshold_unit || ''})
              </span>
              <input
                type="number"
                step="any"
                required
                aria-label={t('آستانه شرط', 'Condition threshold')}
                value={formThreshold}
                onChange={(e) => setFormThreshold(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                dir="ltr"
              />
            </label>
            <label className="block space-y-1">
              <span className="font-bold">{t('بازه ارزیابی (دقیقه)', 'Window (minutes)')}</span>
              <input
                type="number"
                min={1}
                max={43200}
                value={formWindowMinutes}
                onChange={(e) => setFormWindowMinutes(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                dir="ltr"
              />
            </label>
            {(formConditionType === 'latency_exceeded' ||
              formConditionType === 'resource_utilization_exceeded') && (
              <label className="block space-y-1">
                <span className="font-bold">{t('نام متریک (اختیاری)', 'Metric Name (optional)')}</span>
                <input
                  value={formMetricName}
                  onChange={(e) => setFormMetricName(e.target.value)}
                  placeholder="cpu_utilization"
                  className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                  dir="ltr"
                />
              </label>
            )}
          </div>

          <div className="pt-2 border-t border-[var(--border-subtle)] space-y-2.5">
            <label className="block space-y-1">
              <span className="font-bold">{t('اقدام پاسخ کنترل‌شده', 'Controlled Response Action')}</span>
              <select
                aria-label={t('اقدام پاسخ', 'Response action')}
                value={formActionType}
                onChange={(e) => setFormActionType(e.target.value as PolicyActionTypeValue)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {(catalog?.actions || []).map((a) => (
                  <option key={a.action_type} value={a.action_type}>
                    {lang === 'fa' ? a.label_fa : a.label_en}
                    {a.consequential ? (lang === 'fa' ? ' (نیازمند تأیید انسانی)' : ' (Approval Required)') : ''}
                  </option>
                ))}
              </select>
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              {formActionType === 'create_alert' && (
                <label className="block space-y-1">
                  <span className="font-semibold">{t('شناسه قانون هشدار (UUID)', 'AlertRule UUID')}</span>
                  <input
                    value={formAlertRuleId}
                    onChange={(e) => setFormAlertRuleId(e.target.value)}
                    className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                    dir="ltr"
                  />
                </label>
              )}
              {(formActionType === 'link_existing_incident' ||
                formActionType === 'create_action_item') && (
                <label className="block space-y-1">
                  <span className="font-semibold">{t('شناسه رخداد (اختیاری)', 'Incident UUID (optional)')}</span>
                  <input
                    value={formIncidentId}
                    onChange={(e) => setFormIncidentId(e.target.value)}
                    className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                    dir="ltr"
                  />
                </label>
              )}
              <label className="block space-y-1 sm:col-span-2">
                <span className="font-semibold">{t('یادداشت یا خلاصه اقدام', 'Action Summary / Guidance')}</span>
                <input
                  value={formActionSummary}
                  onChange={(e) => setFormActionSummary(e.target.value)}
                  className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
              </label>
            </div>
          </div>

          <label className="block space-y-1">
            <span className="font-bold">{t('خلاصه تغییر نسخه', 'Revision Change Summary')}</span>
            <input
              value={formChangeSummary}
              onChange={(e) => setFormChangeSummary(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>

          <button
            type="submit"
            disabled={submitting}
            className="w-full py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
          >
            {submitting
              ? t('در حال ذخیره...', 'Saving...')
              : editingPolicy
              ? t('ثبت نسخه جدید', 'Save New Revision')
              : t('ایجاد سیاست', 'Create Policy')}
          </button>
        </form>
      </Modal>

      {/* Policy Details & Immutable Revisions Modal */}
      <Modal
        open={Boolean(selectedPolicy)}
        onClose={() => setSelectedPolicy(null)}
        title={selectedPolicy ? `${selectedPolicy.name} (v${selectedPolicy.current_version})` : ''}
        maxWidth="lg"
      >
        {selectedPolicy && (
          <div className="space-y-4 text-xs">
            <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1.5 font-mono text-[11px]" dir="ltr">
              <div><strong>id:</strong> {selectedPolicy.id}</div>
              <div><strong>category:</strong> {selectedPolicy.category}</div>
              <div><strong>status:</strong> {selectedPolicy.status}</div>
              <div><strong>condition_config:</strong> {JSON.stringify(selectedPolicy.condition_config)}</div>
              <div><strong>evaluation_config:</strong> {JSON.stringify(selectedPolicy.evaluation_config)}</div>
              <div><strong>response_config:</strong> {JSON.stringify(selectedPolicy.response_config)}</div>
            </div>

            <div className="space-y-2">
              <h4 className="font-extrabold text-sm">{t('تاریخچه نسخه‌های تغییرناپذیر', 'Immutable Version History')}</h4>
              {revisionsLoading ? (
                <div className="p-3 text-[var(--text-muted)]">{t('در حال بارگذاری...', 'Loading revisions...')}</div>
              ) : revisions.length === 0 ? (
                <div className="p-3 text-[var(--text-muted)]">{t('نسخه‌ای یافت نشد.', 'No revisions found.')}</div>
              ) : (
                <div className="space-y-2 max-h-64 overflow-y-auto">
                  {revisions.map((rev) => (
                    <div
                      key={rev.id}
                      className="p-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] space-y-1"
                    >
                      <div className="flex items-center justify-between font-mono text-[11px]" dir="ltr">
                        <span className="font-bold">v{rev.version} · {rev.status} · {rev.severity}</span>
                        <span className="text-[var(--text-muted)]">{rev.created_at}</span>
                      </div>
                      <p className="text-[var(--text-secondary)]">{rev.change_summary || '—'}</p>
                      <div className="font-mono text-[10px] text-[var(--text-muted)] break-all" dir="ltr">
                        {JSON.stringify(rev.condition_config)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};
