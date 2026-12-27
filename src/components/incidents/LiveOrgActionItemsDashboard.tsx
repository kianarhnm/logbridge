/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  CalendarClock,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  ListChecks,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  ActionItemCategory,
  ActionItemPriority,
  ActionItemStatus,
  ActionItemVerificationStatus,
  createIncidentActionItem,
  getOrgActionItemsSummary,
  IncidentActionItemDto,
  IncidentApiError,
  IncidentDto,
  listIncidents,
  listOrgActionItems,
  listOrganizationMembers,
  OrgActionItemsSummaryDto,
  OrgMemberSummaryDto,
} from '../../services/incidentApiService';
import { statusClassMap, verificationClassMap } from './LiveIncidentActionItemsTab';

interface LiveOrgActionItemsDashboardProps {
  orgSlug: string;
}

const PAGE_LIMIT = 15;

export const LiveOrgActionItemsDashboard: React.FC<LiveOrgActionItemsDashboardProps> = ({
  orgSlug,
}) => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [items, setItems] = useState<IncidentActionItemDto[]>([]);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [hasMore, setHasMore] = useState<boolean>(false);
  const [offset, setOffset] = useState<number>(0);
  const [summary, setSummary] = useState<OrgActionItemsSummaryDto | null>(null);
  const [members, setMembers] = useState<OrgMemberSummaryDto[]>([]);
  const [incidents, setIncidents] = useState<IncidentDto[]>([]);

  const [statusFilter, setStatusFilter] = useState<ActionItemStatus | ''>('');
  const [priorityFilter, setPriorityFilter] = useState<ActionItemPriority | ''>('');
  const [categoryFilter, setCategoryFilter] = useState<ActionItemCategory | ''>('');
  const [verifFilter, setVerifFilter] = useState<ActionItemVerificationStatus | ''>('');
  const [assigneeFilter, setAssigneeFilter] = useState<string>('');
  const [incidentFilter, setIncidentFilter] = useState<string>('');
  const [overdueOnly, setOverdueOnly] = useState<boolean>(false);
  const [searchInput, setSearchInput] = useState<string>('');

  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Create modal/drawer
  const [createOpen, setCreateOpen] = useState<boolean>(false);
  const [newIncidentId, setNewIncidentId] = useState<string>('');
  const [newTitle, setNewTitle] = useState<string>('');
  const [newPriority, setNewPriority] = useState<ActionItemPriority>('medium');
  const [newCategory, setNewCategory] = useState<ActionItemCategory>('reliability');
  const [newAssigneeId, setNewAssigneeId] = useState<string>('');
  const [newDueAt, setNewDueAt] = useState<string>('');
  const [creating, setCreating] = useState<boolean>(false);

  const loadSeqRef = useRef<number>(0);

  const loadDashboard = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      const [listRes, summaryRes] = await Promise.all([
        listOrgActionItems(
          orgSlug,
          {
            status: statusFilter,
            priority: priorityFilter,
            category: categoryFilter,
            verification_status: verifFilter,
            assignee_membership_id: assigneeFilter || undefined,
            incident_id: incidentFilter || undefined,
            overdue: overdueOnly ? true : undefined,
            search: searchInput.trim() || undefined,
            limit: PAGE_LIMIT,
            offset,
          },
          clientOptions
        ),
        getOrgActionItemsSummary(
          orgSlug,
          {
            priority: priorityFilter,
            category: categoryFilter,
            assignee_membership_id: assigneeFilter || undefined,
            incident_id: incidentFilter || undefined,
            search: searchInput.trim() || undefined,
          },
          clientOptions
        ),
      ]);
      if (seq !== loadSeqRef.current) return;
      setItems(listRes.results);
      setTotalCount(listRes.count);
      setHasMore(listRes.has_more);
      setSummary(summaryRes);
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setError(
        err instanceof IncidentApiError
          ? err.message
          : err instanceof Error
          ? err.message
          : String(err)
      );
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [
    orgSlug,
    statusFilter,
    priorityFilter,
    categoryFilter,
    verifFilter,
    assigneeFilter,
    incidentFilter,
    overdueOnly,
    searchInput,
    offset,
    clientOptions,
  ]);

  useEffect(() => {
    setOffset(0);
  }, [
    orgSlug,
    statusFilter,
    priorityFilter,
    categoryFilter,
    verifFilter,
    assigneeFilter,
    incidentFilter,
    overdueOnly,
    searchInput,
  ]);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      listOrganizationMembers(orgSlug, clientOptions).catch(() => []),
      listIncidents(orgSlug, { page_size: 50 }, clientOptions)
        .then((res) => res.results)
        .catch(() => []),
    ]).then(([mList, incList]) => {
      if (cancelled) return;
      setMembers(mList);
      setIncidents(incList);
      if (incList.length > 0 && !newIncidentId) {
        setNewIncidentId(incList[0].id);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, clientOptions]);

  const handleClearFilters = () => {
    setStatusFilter('');
    setPriorityFilter('');
    setCategoryFilter('');
    setVerifFilter('');
    setAssigneeFilter('');
    setIncidentFilter('');
    setOverdueOnly(false);
    setSearchInput('');
    setOffset(0);
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newIncidentId || !newTitle.trim()) return;
    setCreating(true);
    setError(null);
    try {
      await createIncidentActionItem(
        orgSlug,
        newIncidentId,
        {
          title: newTitle.trim(),
          priority: newPriority,
          category: newCategory,
          assignee_membership_id: newAssigneeId || null,
          due_at: newDueAt ? new Date(newDueAt).toISOString() : null,
          requires_verification: true,
        },
        clientOptions
      );
      setNewTitle('');
      setNewDueAt('');
      setNewAssigneeId('');
      setCreateOpen(false);
      pushToast(t('اقدام اصلاحی جدید ثبت شد.', 'Action item created.'), 'success');
      await loadDashboard();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setCreating(false);
    }
  };

  const summaryCards: Array<{ key: string; label: string; value: number; tone?: string }> = [
    { key: 'total_active', label: t('کل فعال', 'Total Active'), value: summary?.total_active ?? 0 },
    { key: 'open', label: t('باز', 'Open'), value: summary?.open ?? 0, tone: 'text-sky-600' },
    { key: 'in_progress', label: t('در حال انجام', 'In Progress'), value: summary?.in_progress ?? 0, tone: 'text-amber-600' },
    { key: 'blocked', label: t('مسدود', 'Blocked'), value: summary?.blocked ?? 0, tone: 'text-rose-600' },
    { key: 'overdue', label: t('عقب‌افتاده', 'Overdue'), value: summary?.overdue ?? 0, tone: 'text-rose-600' },
    { key: 'completed', label: t('تکمیل‌شده', 'Completed'), value: summary?.completed ?? 0, tone: 'text-emerald-600' },
    { key: 'awaiting_verification', label: t('در انتظار تأیید', 'Awaiting Verification'), value: summary?.awaiting_verification ?? 0, tone: 'text-amber-600' },
    { key: 'failed_verification', label: t('تأیید ناموفق', 'Failed Verification'), value: summary?.failed_verification ?? 0, tone: 'text-rose-600' },
  ];

  return (
    <div
      dir={lang === 'fa' ? 'rtl' : 'ltr'}
      className="space-y-5 text-xs"
      data-testid="org-action-items-dashboard"
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-extrabold flex items-center gap-2">
            <ListChecks className="w-5 h-5 text-emerald-600" />
            <span>{t('اقدامات اصلاحی سازمان', 'Organization Action Items')}</span>
          </h1>
          <p className="text-[var(--text-muted)] mt-1">
            {t(
              'پیگیری متمرکز مالکیت، مهلت‌ها، موارد عقب‌افتاده و راستی‌آزمایی مستقل اقدامات پس از رخداد.',
              'Centralized tracking of corrective action ownership, due dates, overdue work, and independent verification.'
            )}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadDashboard()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-semibold cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>
          <button
            type="button"
            onClick={() => setCreateOpen((v) => !v)}
            disabled={incidents.length === 0}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>{t('اقدام جدید', 'New Action Item')}</span>
          </button>
        </div>
      </div>

      {/* Summary Strip */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
        {summaryCards.map((card) => (
          <div
            key={card.key}
            data-testid={`summary-${card.key}`}
            className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1"
          >
            <div className="text-[10px] text-[var(--text-muted)] font-semibold">{card.label}</div>
            <div className={`text-lg font-extrabold font-mono ${card.tone || ''}`}>
              {card.value}
            </div>
          </div>
        ))}
      </div>

      {/* Error Banner */}
      {error && (
        <div
          role="alert"
          className="p-3 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 flex items-center justify-between gap-2"
        >
          <span className="font-semibold">{error}</span>
          <button
            type="button"
            onClick={() => void loadDashboard()}
            className="px-2.5 py-1 rounded border border-rose-500/40 font-bold cursor-pointer"
          >
            {t('تلاش مجدد', 'Retry')}
          </button>
        </div>
      )}

      {/* Create Form */}
      {createOpen && (
        <form
          onSubmit={handleCreate}
          className="p-4 rounded-xl bg-[var(--bg-card)] border border-emerald-500/30 grid grid-cols-1 md:grid-cols-12 gap-3"
        >
          <label className="md:col-span-4 space-y-1">
            <span className="font-semibold">{t('رخداد مرتبط *', 'Incident *')}</span>
            <select
              required
              value={newIncidentId}
              onChange={(e) => setNewIncidentId(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              {incidents.map((inc) => (
                <option key={inc.id} value={inc.id}>
                  {inc.title}
                </option>
              ))}
            </select>
          </label>
          <label className="md:col-span-4 space-y-1">
            <span className="font-semibold">{t('عنوان اقدام *', 'Title *')}</span>
            <input
              type="text"
              required
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="md:col-span-2 space-y-1">
            <span className="font-semibold">{t('اولویت', 'Priority')}</span>
            <select
              value={newPriority}
              onChange={(e) => setNewPriority(e.target.value as ActionItemPriority)}
              className="w-full px-2 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              <option value="low">low</option>
              <option value="medium">medium</option>
              <option value="high">high</option>
              <option value="critical">critical</option>
            </select>
          </label>
          <label className="md:col-span-2 space-y-1">
            <span className="font-semibold">{t('دسته‌بندی', 'Category')}</span>
            <select
              value={newCategory}
              onChange={(e) => setNewCategory(e.target.value as ActionItemCategory)}
              className="w-full px-2 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              <option value="reliability">reliability</option>
              <option value="performance">performance</option>
              <option value="security">security</option>
              <option value="infrastructure">infrastructure</option>
              <option value="observability">observability</option>
              <option value="process_improvement">process improvement</option>
            </select>
          </label>
          <label className="md:col-span-4 space-y-1">
            <span className="font-semibold">{t('مسئول', 'Assignee')}</span>
            <select
              value={newAssigneeId}
              onChange={(e) => setNewAssigneeId(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              <option value="">{t('بدون مسئول', 'Unassigned')}</option>
              {members.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.email}
                </option>
              ))}
            </select>
          </label>
          <label className="md:col-span-4 space-y-1">
            <span className="font-semibold">{t('مهلت انجام', 'Due At')}</span>
            <input
              type="datetime-local"
              value={newDueAt}
              onChange={(e) => setNewDueAt(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
          <div className="md:col-span-4 flex items-end gap-2">
            <button
              type="submit"
              disabled={creating}
              className="px-4 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer"
            >
              {creating ? t('در حال ثبت...', 'Saving...') : t('ثبت', 'Create')}
            </button>
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
          </div>
        </form>
      )}

      {/* Filter Bar */}
      <div className="p-3.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-2.5 items-center">
        <div className="relative lg:col-span-2">
          <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute top-2.5 left-2.5" />
          <input
            type="text"
            aria-label={t('جستجو در اقدامات اصلاحی', 'Search action items')}
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder={t('جستجو عنوان یا رخداد...', 'Search title or incident...')}
            className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
        </div>
        <select
          aria-label={t('فیلتر وضعیت', 'Filter status')}
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as ActionItemStatus | '')}
          className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
        >
          <option value="">{t('همه وضعیت‌ها', 'All statuses')}</option>
          <option value="open">open</option>
          <option value="in_progress">in_progress</option>
          <option value="blocked">blocked</option>
          <option value="completed">completed</option>
          <option value="cancelled">cancelled</option>
        </select>
        <select
          aria-label={t('فیلتر اولویت', 'Filter priority')}
          value={priorityFilter}
          onChange={(e) => setPriorityFilter(e.target.value as ActionItemPriority | '')}
          className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
        >
          <option value="">{t('همه اولویت‌ها', 'All priorities')}</option>
          <option value="critical">critical</option>
          <option value="high">high</option>
          <option value="medium">medium</option>
          <option value="low">low</option>
        </select>
        <select
          aria-label={t('فیلتر راستی‌آزمایی', 'Filter verification')}
          value={verifFilter}
          onChange={(e) => setVerifFilter(e.target.value as ActionItemVerificationStatus | '')}
          className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
        >
          <option value="">{t('همه وضعیت‌های راستی‌آزمایی', 'All verification')}</option>
          <option value="pending">pending</option>
          <option value="verified">verified</option>
          <option value="failed">failed</option>
          <option value="reopened">reopened</option>
          <option value="not_required">not_required</option>
        </select>
        <select
          aria-label={t('فیلتر مسئول', 'Filter assignee')}
          value={assigneeFilter}
          onChange={(e) => setAssigneeFilter(e.target.value)}
          className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
        >
          <option value="">{t('همه اعضا', 'All assignees')}</option>
          {members.map((m) => (
            <option key={m.id} value={m.id}>
              {m.email}
            </option>
          ))}
        </select>
        <select
          aria-label={t('فیلتر دسته‌بندی', 'Filter category')}
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value as ActionItemCategory | '')}
          className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
        >
          <option value="">{t('همه دسته‌ها', 'All categories')}</option>
          <option value="reliability">reliability</option>
          <option value="performance">performance</option>
          <option value="security">security</option>
          <option value="infrastructure">infrastructure</option>
          <option value="observability">observability</option>
          <option value="process_improvement">process improvement</option>
        </select>
        <select
          aria-label={t('فیلتر رخداد', 'Filter incident')}
          value={incidentFilter}
          onChange={(e) => setIncidentFilter(e.target.value)}
          className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
        >
          <option value="">{t('همه رخدادها', 'All incidents')}</option>
          {incidents.map((inc) => (
            <option key={inc.id} value={inc.id}>
              {inc.title}
            </option>
          ))}
        </select>
        <label className="inline-flex items-center gap-1.5 cursor-pointer font-semibold">
          <input
            type="checkbox"
            checked={overdueOnly}
            onChange={(e) => setOverdueOnly(e.target.checked)}
          />
          <span>{t('فقط عقب‌افتاده', 'Overdue only')}</span>
        </label>
        <button
          type="button"
          onClick={handleClearFilters}
          className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold cursor-pointer"
        >
          {t('پاک‌سازی فیلترها', 'Clear filters')}
        </button>
      </div>

      {/* Results Table */}
      {loading && items.length === 0 ? (
        <div className="p-10 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-center text-[var(--text-muted)]">
          {t('در حال بارگذاری اقدامات اصلاحی...', 'Loading action items...')}
        </div>
      ) : items.length === 0 ? (
        <div className="p-10 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-center text-[var(--text-muted)] space-y-2">
          <ListChecks className="w-7 h-7 mx-auto opacity-50" />
          <p>{t('هیچ اقدام اصلاحی با فیلترهای انتخاب‌شده یافت نشد.', 'No action items match your filters.')}</p>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)]">
          <table className="w-full text-start border-collapse">
            <thead>
              <tr className="border-b border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)] bg-[var(--bg-surface)]">
                <th className="p-3 text-start">{t('اقدام اصلاحی', 'Action Item')}</th>
                <th className="p-3 text-start">{t('رخداد', 'Incident')}</th>
                <th className="p-3 text-start">{t('وضعیت', 'Status')}</th>
                <th className="p-3 text-start">{t('اولویت', 'Priority')}</th>
                <th className="p-3 text-start">{t('مسئول', 'Assignee')}</th>
                <th className="p-3 text-start">{t('مهلت', 'Due')}</th>
                <th className="p-3 text-start">{t('راستی‌آزمایی', 'Verification')}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr
                  key={item.id}
                  className="border-b border-[var(--border-subtle)] last:border-b-0 hover:bg-[var(--bg-surface)]/50"
                >
                  <td className="p-3 min-w-[200px]">
                    <div className="font-bold text-[var(--text-primary)]">{item.title}</div>
                    <div className="text-[10px] text-[var(--text-muted)]">
                      {item.category.replace('_', ' ')} · {item.service_name}
                    </div>
                  </td>
                  <td className="p-3">
                    <Link
                      to={`/org/${orgSlug}/incidents/${item.incident}?tab=action_items`}
                      className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-300 font-semibold hover:underline"
                    >
                      <span>{item.incident_title}</span>
                      <ExternalLink className="w-3 h-3 shrink-0" />
                    </Link>
                  </td>
                  <td className="p-3">
                    <span className={`px-2 py-0.5 rounded font-bold text-[10px] ${statusClassMap[item.status]}`}>
                      {item.status}
                    </span>
                  </td>
                  <td className="p-3 font-mono font-bold uppercase text-[10px]">
                    {item.priority}
                  </td>
                  <td className="p-3 text-[11px]">
                    {item.assignee_email || <span className="text-[var(--text-muted)]">{t('بدون مسئول', 'Unassigned')}</span>}
                  </td>
                  <td className="p-3 whitespace-nowrap">
                    {item.is_overdue ? (
                      <span className="inline-flex items-center gap-1 text-rose-600 font-bold text-[10px]">
                        <AlertTriangle className="w-3 h-3" />
                        <span>{t('عقب‌افتاده', 'Overdue')}</span>
                      </span>
                    ) : item.due_at ? (
                      <span className="inline-flex items-center gap-1 text-[10px] font-mono text-[var(--text-secondary)]">
                        <CalendarClock className="w-3 h-3" />
                        <span>{new Date(item.due_at).toISOString().slice(0, 10)}</span>
                      </span>
                    ) : (
                      <span className="text-[var(--text-muted)]">—</span>
                    )}
                  </td>
                  <td className="p-3 whitespace-nowrap">
                    <span className={`inline-flex items-center gap-1 text-[10px] ${verificationClassMap[item.verification_status] || ''}`}>
                      {item.verification_status === 'verified' && <ShieldCheck className="w-3 h-3" />}
                      {item.verification_status === 'failed' && <ShieldAlert className="w-3 h-3" />}
                      <span>{item.verification_status.replace('_', ' ')}</span>
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Pagination */}
      <div className="flex items-center justify-between gap-2 text-[11px] text-[var(--text-muted)]">
        <span>
          {t(
            `نمایش ${items.length} از ${totalCount} مورد`,
            `Showing ${items.length} of ${totalCount} action items`
          )}
        </span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={offset === 0 || loading}
            onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_LIMIT))}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] disabled:opacity-50 cursor-pointer"
          >
            <ChevronLeft className="w-3.5 h-3.5" />
            <span>{t('قبلی', 'Previous')}</span>
          </button>
          <button
            type="button"
            disabled={!hasMore || loading}
            onClick={() => setOffset((prev) => prev + PAGE_LIMIT)}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] disabled:opacity-50 cursor-pointer"
          >
            <span>{t('بعدی', 'Next')}</span>
            <ChevronRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
};
