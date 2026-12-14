/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Download,
  Lock,
  RefreshCw,
  RotateCcw,
  Search,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  AuditLogOrdering,
  AuthorizationAuditLogDto,
  AuthorizationAuditLogQuery,
  downloadAuthorizationAuditLogsExport,
  GovernanceApiError,
  queryAuthorizationAuditLogs,
} from '../../services/governanceApiService';
import { EmptyState } from '../ui/EmptyState';
import { StatusBadge } from '../ui/StatusBadge';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';

interface LiveOrgAuditLogsPanelProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

interface AuditFilterDraft {
  search: string;
  outcome: '' | 'success' | 'denied';
  action: string;
  actor: string;
  targetType: string;
  targetId: string;
  startDate: string;
  endDate: string;
  ordering: AuditLogOrdering;
  pageSize: number;
}

const DEFAULT_DRAFT: AuditFilterDraft = {
  search: '',
  outcome: '',
  action: '',
  actor: '',
  targetType: '',
  targetId: '',
  startDate: '',
  endDate: '',
  ordering: '-created_at',
  pageSize: 25,
};

export const LiveOrgAuditLogsPanel: React.FC<LiveOrgAuditLogsPanelProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [draft, setDraft] = useState<AuditFilterDraft>(DEFAULT_DRAFT);
  const [applied, setApplied] = useState<AuditFilterDraft>(DEFAULT_DRAFT);
  const [page, setPage] = useState(1);

  const [logs, setLogs] = useState<AuthorizationAuditLogDto[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrevious, setHasPrevious] = useState(false);

  const [loading, setLoading] = useState(true);
  const [exportingFormat, setExportingFormat] = useState<'csv' | 'json' | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [expandedRowId, setExpandedRowId] = useState<string | null>(null);

  const buildFilterQuery = useCallback(
    (source: AuditFilterDraft): Omit<AuthorizationAuditLogQuery, 'page' | 'page_size'> => ({
      outcome: source.outcome || undefined,
      action: source.action.trim() || undefined,
      actor: source.actor.trim() || undefined,
      target_type: source.targetType.trim() || undefined,
      target_id: source.targetId.trim() || undefined,
      start_date: source.startDate || undefined,
      end_date: source.endDate || undefined,
      search: source.search.trim() || undefined,
      ordering: source.ordering,
    }),
    []
  );

  const fetchLogs = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    const query: AuthorizationAuditLogQuery = {
      ...buildFilterQuery(applied),
      page,
      page_size: applied.pageSize,
    };

    try {
      const data = await queryAuthorizationAuditLogs(orgSlug, query, clientOptions);
      setLogs(data.results);
      setTotalCount(data.count);
      setHasNext(Boolean(data.next));
      setHasPrevious(Boolean(data.previous));
    } catch (err) {
      if (err instanceof GovernanceApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorStatus(null);
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, applied, page, clientOptions, buildFilterQuery]);

  useEffect(() => {
    void fetchLogs();
  }, [fetchLogs]);

  const handleApplyFilters = (e: React.FormEvent) => {
    e.preventDefault();
    if (draft.startDate && draft.endDate && draft.startDate > draft.endDate) {
      setValidationError(
        t(
          'تاریخ پایان باید برابر یا بعد از تاریخ شروع باشد.',
          'End date must be on or after start date.'
        )
      );
      return;
    }
    setValidationError(null);
    setPage(1);
    setApplied(draft);
  };

  const handleResetFilters = () => {
    setValidationError(null);
    setExportError(null);
    setDraft(DEFAULT_DRAFT);
    setApplied(DEFAULT_DRAFT);
    setPage(1);
    setExpandedRowId(null);
  };

  const handleExport = async (exportFormat: 'csv' | 'json') => {
    setExportingFormat(exportFormat);
    setExportError(null);
    try {
      const result = await downloadAuthorizationAuditLogsExport(
        orgSlug,
        buildFilterQuery(applied),
        exportFormat,
        clientOptions
      );
      const blob = new Blob([result.content], { type: result.mimeType });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = result.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      if (err instanceof GovernanceApiError) {
        setExportError(err.message);
      } else {
        setExportError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setExportingFormat(null);
    }
  };

  const applyQuickTargetFilter = (targetType: string, targetId: string) => {
    const nextDraft: AuditFilterDraft = {
      ...draft,
      targetType,
      targetId,
    };
    setValidationError(null);
    setDraft(nextDraft);
    setApplied(nextDraft);
    setPage(1);
  };

  const applyQuickCorrelationFilter = (correlationId: string) => {
    const nextDraft: AuditFilterDraft = {
      ...draft,
      search: correlationId,
    };
    setValidationError(null);
    setDraft(nextDraft);
    setApplied(nextDraft);
    setPage(1);
  };

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchLogs}
        onRetry={fetchLogs}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  const totalPages = Math.max(1, Math.ceil(totalCount / applied.pageSize));
  const rangeStart = totalCount === 0 ? 0 : (page - 1) * applied.pageSize + 1;
  const rangeEnd = totalCount === 0 ? 0 : Math.min(totalCount, rangeStart + logs.length - 1);

  return (
    <div className="space-y-4 text-xs">
      {/* Header Summary Strip */}
      <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Lock className="w-4 h-4 text-emerald-500" />
            <span className="font-extrabold text-sm">
              {t('گزارش ممیزی غیرقابل تغییر سازمان', 'Immutable Organization Audit Trail')}
            </span>
            <StatusBadge label="APPEND-ONLY · SCRUBBED" tone="success" mono />
          </div>
          <p className="text-[11px] text-[var(--text-secondary)]">
            {t(
              'تمامی رویدادهای مجوز، عضویت، عملیات رخداد و رد دسترسی با حذف خودکار مقادیر حساس ثبت می‌شوند.',
              'All authorization decisions, membership changes, and operational governance actions are recorded with automatic secret scrubbing.'
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={exportingFormat !== null}
            onClick={() => void handleExport('csv')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
          >
            <Download className="w-3.5 h-3.5" />
            <span>{exportingFormat === 'csv' ? t('در حال دریافت...', 'Exporting...') : 'Export CSV'}</span>
          </button>
          <button
            type="button"
            disabled={exportingFormat !== null}
            onClick={() => void handleExport('json')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
          >
            <Download className="w-3.5 h-3.5" />
            <span>{exportingFormat === 'json' ? t('در حال دریافت...', 'Exporting...') : 'Export JSON'}</span>
          </button>
          <button
            type="button"
            onClick={() => void fetchLogs()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold whitespace-nowrap shrink-0 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>
        </div>
      </div>

      {exportError && (
        <p
          role="alert"
          className="px-4 py-2.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-600 dark:text-rose-400 font-bold"
        >
          {exportError}
        </p>
      )}

      {/* Multi-Criteria Filter & Sort Bar */}
      <form
        onSubmit={handleApplyFilters}
        className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
      >
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
          <label className="space-y-1 block">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('جستجوی سراسری', 'Search')}
            </span>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute top-2.5 start-2.5 pointer-events-none" />
              <input
                type="text"
                value={draft.search}
                onChange={(e) => setDraft((prev) => ({ ...prev, search: e.target.value }))}
                placeholder={t('عملیات، شناسه همبستگی، ایمیل...', 'Action, target, correlation ID...')}
                className="w-full ps-8 pe-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </div>
          </label>

          <label className="space-y-1 block">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('نتیجه مجوز', 'Outcome')}
            </span>
            <select
              aria-label={t('نتیجه مجوز', 'Outcome')}
              value={draft.outcome}
              onChange={(e) =>
                setDraft((prev) => ({
                  ...prev,
                  outcome: e.target.value as AuditFilterDraft['outcome'],
                }))
              }
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            >
              <option value="">{t('همه نتایج', 'All outcomes')}</option>
              <option value="success">{t('موفق (success)', 'success')}</option>
              <option value="denied">{t('رد شده (denied)', 'denied')}</option>
            </select>
          </label>

          <label className="space-y-1 block">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('عمل (Action)', 'Action Filter')}
            </span>
            <input
              type="text"
              value={draft.action}
              onChange={(e) => setDraft((prev) => ({ ...prev, action: e.target.value }))}
              placeholder="e.g. role.assigned, incident.view_denied"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>

          <label className="space-y-1 block">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('عامل (ایمیل یا UUID)', 'Actor (Email or UUID)')}
            </span>
            <input
              type="text"
              value={draft.actor}
              onChange={(e) => setDraft((prev) => ({ ...prev, actor: e.target.value }))}
              placeholder="admin@company.com"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>

          <label className="space-y-1 block">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('نوع هدف (Target Type)', 'Target Type')}
            </span>
            <input
              type="text"
              value={draft.targetType}
              onChange={(e) => setDraft((prev) => ({ ...prev, targetType: e.target.value }))}
              placeholder="organization, role, incident"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>

          <label className="space-y-1 block">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('شناسه هدف (Target ID)', 'Target ID')}
            </span>
            <input
              type="text"
              value={draft.targetId}
              onChange={(e) => setDraft((prev) => ({ ...prev, targetId: e.target.value }))}
              placeholder="UUID or resource ID"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>

          <label className="space-y-1 block">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('از تاریخ', 'Start Date')}
            </span>
            <input
              type="date"
              aria-label={t('از تاریخ', 'Start Date')}
              value={draft.startDate}
              onChange={(e) => setDraft((prev) => ({ ...prev, startDate: e.target.value }))}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>

          <label className="space-y-1 block">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('تا تاریخ', 'End Date')}
            </span>
            <input
              type="date"
              aria-label={t('تا تاریخ', 'End Date')}
              value={draft.endDate}
              onChange={(e) => setDraft((prev) => ({ ...prev, endDate: e.target.value }))}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>

          <label className="space-y-1 block">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('مرتب‌سازی', 'Sort Order')}
            </span>
            <select
              aria-label={t('مرتب‌سازی', 'Sort Order')}
              value={draft.ordering}
              onChange={(e) =>
                setDraft((prev) => ({
                  ...prev,
                  ordering: e.target.value as AuditLogOrdering,
                }))
              }
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            >
              <option value="-created_at">{t('جدیدترین (-created_at)', 'Newest first (-created_at)')}</option>
              <option value="created_at">{t('قدیمی‌ترین (created_at)', 'Oldest first (created_at)')}</option>
              <option value="action">{t('عملیات (A-Z)', 'Action (A-Z)')}</option>
              <option value="-action">{t('عملیات (Z-A)', 'Action (Z-A)')}</option>
              <option value="outcome">{t('نتیجه (A-Z)', 'Outcome (A-Z)')}</option>
              <option value="-outcome">{t('نتیجه (Z-A)', 'Outcome (Z-A)')}</option>
            </select>
          </label>
        </div>

        {validationError && (
          <p role="alert" className="text-rose-600 dark:text-rose-400 font-bold">
            {validationError}
          </p>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="flex items-center gap-2">
            <label className="text-[11px] text-[var(--text-muted)] font-bold" htmlFor="audit-page-size">
              {t('تعداد در صفحه', 'Rows per page')}
            </label>
            <select
              id="audit-page-size"
              value={draft.pageSize}
              onChange={(e) =>
                setDraft((prev) => ({ ...prev, pageSize: Number(e.target.value) || 25 }))
              }
              className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            >
              <option value={10}>10</option>
              <option value={25}>25</option>
              <option value={50}>50</option>
            </select>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleResetFilters}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold whitespace-nowrap shrink-0 cursor-pointer"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>{t('بازنشانی فیلترها', 'Reset Filters')}</span>
            </button>
            <button
              type="submit"
              className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
            >
              {t('اعمال فیلترها', 'Apply Filters')}
            </button>
          </div>
        </div>
      </form>

      {/* Audit Entries List */}
      {loading ? (
        <div className="space-y-2">
          {[0, 1, 2, 3].map((idx) => (
            <div
              key={idx}
              className="h-16 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
            />
          ))}
        </div>
      ) : logs.length === 0 ? (
        <EmptyState
          title={t('رویداد ممیزی با این فیلترها یافت نشد', 'No Audit Events Match Filters')}
          description={t(
            'فیلترهای جستجو یا بازه زمانی را تغییر دهید تا رویدادهای سازمان نمایش داده شوند.',
            'Try broadening your search, outcome, actor, or date range filters.'
          )}
        />
      ) : (
        <div className="space-y-2">
          {logs.map((entry) => {
            const isExpanded = expandedRowId === entry.id;
            const metadataEntries = Object.entries(entry.metadata || {});
            return (
              <div
                key={entry.id}
                className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2"
              >
                <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <StatusBadge
                      label={entry.outcome.toUpperCase()}
                      tone={entry.outcome === 'denied' ? 'critical' : 'success'}
                      mono
                    />
                    <span className="font-mono font-bold text-[var(--text-primary)] break-all">
                      {entry.action}
                    </span>
                    <button
                      type="button"
                      onClick={() => applyQuickTargetFilter(entry.target_type, entry.target_id)}
                      title={t('فیلتر بر اساس این هدف', 'Filter by this target')}
                      className="px-2 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500/40 font-mono text-[11px] text-[var(--text-secondary)] cursor-pointer"
                    >
                      {entry.target_type} · {entry.target_id}
                    </button>
                    {entry.correlation_id && (
                      <button
                        type="button"
                        onClick={() => applyQuickCorrelationFilter(entry.correlation_id)}
                        title={t('ردیابی با شناسه همبستگی', 'Trace by correlation ID')}
                        className="font-mono text-[10px] text-[var(--text-muted)] hover:text-emerald-500 underline decoration-dotted cursor-pointer"
                      >
                        corr:{entry.correlation_id}
                      </button>
                    )}
                  </div>

                  <div className="flex items-center gap-3 shrink-0">
                    <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                      {entry.actor_email || entry.actor || t('سیستم', 'system')}
                    </span>
                    <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                      {entry.created_at}
                    </span>
                    <button
                      type="button"
                      onClick={() => setExpandedRowId(isExpanded ? null : entry.id)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] font-bold whitespace-nowrap cursor-pointer"
                    >
                      <span>{t('جزئیات', 'Metadata')}</span>
                      {isExpanded ? (
                        <ChevronUp className="w-3.5 h-3.5" />
                      ) : (
                        <ChevronDown className="w-3.5 h-3.5" />
                      )}
                    </button>
                  </div>
                </div>

                {isExpanded && (
                  <div className="pt-2 border-t border-[var(--border-subtle)] space-y-2">
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 font-mono text-[11px] text-[var(--text-secondary)]">
                      <div>
                        <span className="text-[var(--text-muted)]">event_id: </span>
                        {entry.id}
                      </div>
                      <div>
                        <span className="text-[var(--text-muted)]">actor_id: </span>
                        {entry.actor || 'null'}
                      </div>
                      <div>
                        <span className="text-[var(--text-muted)]">correlation_id: </span>
                        {entry.correlation_id || '—'}
                      </div>
                    </div>
                    {metadataEntries.length === 0 ? (
                      <p className="font-mono text-[11px] text-[var(--text-muted)]">
                        {t('متادیتای اضافی ندارد.', 'No scrubbed metadata recorded for this event.')}
                      </p>
                    ) : (
                      <pre className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] overflow-x-auto">
                        {JSON.stringify(entry.metadata, null, 2)}
                      </pre>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Pagination Footer */}
      <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
        <span className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
          {t(
            `نمایش ${rangeStart}-${rangeEnd} از ${totalCount} رویداد`,
            `Showing ${rangeStart}-${rangeEnd} of ${totalCount} events`
          )}
        </span>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={!hasPrevious && page <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold whitespace-nowrap cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
          >
            <ChevronLeft className="w-3.5 h-3.5" />
            <span>{t('قبلی', 'Previous')}</span>
          </button>
          <span className="font-mono text-[11px] px-2 tabular-nums">
            {t(`صفحه ${page} از ${totalPages}`, `Page ${page} of ${totalPages}`)}
          </span>
          <button
            type="button"
            disabled={!hasNext && page >= totalPages}
            onClick={() => setPage((p) => p + 1)}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold whitespace-nowrap cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
          >
            <span>{t('بعدی', 'Next')}</span>
            <ChevronRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
};
