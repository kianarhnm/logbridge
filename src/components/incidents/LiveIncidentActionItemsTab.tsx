/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  Ban,
  CalendarClock,
  CheckCircle2,
  ExternalLink,
  ListChecks,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  XCircle,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  ActionItemCategory,
  ActionItemPriority,
  ActionItemStatus,
  assignActionItem,
  completeActionItem,
  createIncidentActionItem,
  IncidentActionItemDto,
  IncidentApiError,
  IncidentDto,
  IncidentEvidenceItemDto,
  listIncidentActionItems,
  listIncidentEvidenceItems,
  OrgMemberSummaryDto,
  reopenActionItem,
  transitionActionItemStatus,
  verifyActionItem,
} from '../../services/incidentApiService';

interface LiveIncidentActionItemsTabProps {
  orgSlug: string;
  incident: IncidentDto;
  members: OrgMemberSummaryDto[];
  canEdit: boolean;
  canVerify?: boolean;
  currentUserEmail?: string | null;
  onUpdated?: () => Promise<void> | void;
}

const PRIORITY_CHOICES: ActionItemPriority[] = ['low', 'medium', 'high', 'critical'];
const CATEGORY_CHOICES: ActionItemCategory[] = [
  'reliability',
  'performance',
  'security',
  'infrastructure',
  'observability',
  'process_improvement',
];

function formatDateTime(iso: string | null, lang: string): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return d.toLocaleString(lang === 'fa' ? 'fa-IR' : 'en-US', {
      year: 'numeric',
      month: 'short',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return d.toISOString().slice(0, 16).replace('T', ' ');
  }
}

export const statusClassMap: Record<ActionItemStatus, string> = {
  open: 'bg-sky-500/10 text-sky-700 dark:text-sky-300 border border-sky-500/30',
  in_progress: 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/30',
  blocked: 'bg-rose-500/10 text-rose-700 dark:text-rose-300 border border-rose-500/30',
  completed: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30',
  cancelled: 'bg-slate-500/10 text-slate-600 dark:text-slate-300 border border-slate-500/30',
};

export const verificationClassMap: Record<string, string> = {
  not_required: 'text-[var(--text-muted)]',
  pending: 'text-amber-700 dark:text-amber-300 font-semibold',
  verified: 'text-emerald-700 dark:text-emerald-300 font-bold',
  failed: 'text-rose-700 dark:text-rose-300 font-bold',
  reopened: 'text-violet-700 dark:text-violet-300 font-semibold',
};

export const LiveIncidentActionItemsTab: React.FC<LiveIncidentActionItemsTabProps> = ({
  orgSlug,
  incident,
  members,
  canEdit,
  canVerify = true,
  currentUserEmail = null,
  onUpdated,
}) => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [items, setItems] = useState<IncidentActionItemDto[]>([]);
  const [evidenceItems, setEvidenceItems] = useState<IncidentEvidenceItemDto[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  // Create form state
  const [createOpen, setCreateOpen] = useState<boolean>(false);
  const [title, setTitle] = useState<string>('');
  const [description, setDescription] = useState<string>('');
  const [priority, setPriority] = useState<ActionItemPriority>('medium');
  const [category, setCategory] = useState<ActionItemCategory>('reliability');
  const [assigneeId, setAssigneeId] = useState<string>('');
  const [dueDateInput, setDueDateInput] = useState<string>('');
  const [requiresVerification, setRequiresVerification] = useState<boolean>(true);
  const [attachToPir, setAttachToPir] = useState<boolean>(true);
  const [selectedEvidenceIds, setSelectedEvidenceIds] = useState<string[]>([]);
  const [creating, setCreating] = useState<boolean>(false);

  // Inline action prompts (avoid window.prompt / window.alert)
  const [activeAction, setActiveAction] = useState<{
    id: string;
    kind: 'complete' | 'cancel' | 'verify_pass' | 'verify_fail' | 'reopen';
    text: string;
  } | null>(null);

  const loadSeqRef = useRef<number>(0);

  const loadData = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      const [fetchedItems, fetchedEvidence] = await Promise.all([
        listIncidentActionItems(orgSlug, incident.id, clientOptions),
        listIncidentEvidenceItems(orgSlug, incident.id, clientOptions).catch(() => []),
      ]);
      if (seq !== loadSeqRef.current) return;
      setItems(fetchedItems);
      setEvidenceItems(fetchedEvidence);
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
  }, [orgSlug, incident.id, clientOptions]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const replaceItem = (updated: IncidentActionItemDto) => {
    setItems((prev) => prev.map((it) => (it.id === updated.id ? updated : it)));
  };

  const handleToggleEvidence = (evidenceId: string) => {
    setSelectedEvidenceIds((prev) =>
      prev.includes(evidenceId) ? prev.filter((id) => id !== evidenceId) : [...prev, evidenceId]
    );
  };

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanedTitle = title.trim();
    if (!cleanedTitle) {
      setError(t('عنوان اقدام اصلاحی الزامی است.', 'Action item title is required.'));
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const dueAtIso = dueDateInput ? new Date(dueDateInput).toISOString() : null;
      const { action_item: createdItem } = await createIncidentActionItem(
        orgSlug,
        incident.id,
        {
          title: cleanedTitle,
          description: description.trim(),
          priority,
          category,
          assignee_membership_id: assigneeId || null,
          due_at: dueAtIso,
          linked_evidence_ids: selectedEvidenceIds,
          requires_verification: requiresVerification,
          attach_to_pir: attachToPir,
        },
        clientOptions
      );
      setItems((prev) => [createdItem, ...prev.filter((it) => it.id !== createdItem.id)]);
      setTitle('');
      setDescription('');
      setPriority('medium');
      setCategory('reliability');
      setAssigneeId('');
      setDueDateInput('');
      setSelectedEvidenceIds([]);
      setCreateOpen(false);
      pushToast(t('اقدام اصلاحی ایجاد شد.', 'Action item created.'), 'success');
      if (onUpdated) await onUpdated();
    } catch (err) {
      setError(
        err instanceof IncidentApiError
          ? err.message
          : err instanceof Error
          ? err.message
          : String(err)
      );
    } finally {
      setCreating(false);
    }
  };

  const handleAssign = async (itemId: string, membershipId: string) => {
    setBusyId(itemId);
    setError(null);
    try {
      const updated = await assignActionItem(
        orgSlug,
        itemId,
        membershipId || null,
        clientOptions
      );
      replaceItem(updated);
      pushToast(t('مسئول اقدام اصلاحی به‌روزرسانی شد.', 'Assignee updated.'), 'success');
      if (onUpdated) await onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  };

  const handleQuickStatus = async (itemId: string, target: 'in_progress' | 'blocked') => {
    setBusyId(itemId);
    setError(null);
    try {
      const updated = await transitionActionItemStatus(
        orgSlug,
        itemId,
        target,
        '',
        clientOptions
      );
      replaceItem(updated);
      pushToast(
        t(`وضعیت به ${target} تغییر یافت.`, `Status changed to ${target}.`),
        'success'
      );
      if (onUpdated) await onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  };

  const handleInlineActionSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeAction) return;
    const { id, kind, text } = activeAction;
    setBusyId(id);
    setError(null);
    try {
      let updated: IncidentActionItemDto;
      if (kind === 'complete') {
        updated = await completeActionItem(orgSlug, id, text, clientOptions);
        pushToast(
          t(
            'اقدام تکمیل شد؛ رخداد اصلی تغییر نکرد و برای تأیید مستقل آماده است.',
            'Action item completed. Parent incident remains unchanged and item awaits verification.'
          ),
          'success'
        );
      } else if (kind === 'cancel') {
        updated = await transitionActionItemStatus(orgSlug, id, 'cancelled', text, clientOptions);
        pushToast(t('اقدام اصلاحی لغو شد.', 'Action item cancelled.'), 'info');
      } else if (kind === 'verify_pass') {
        updated = await verifyActionItem(orgSlug, id, 'verified', text, clientOptions);
        pushToast(t('راستی‌آزمایی اقدام اصلاحی تأیید شد.', 'Action item verified.'), 'success');
      } else if (kind === 'verify_fail') {
        updated = await verifyActionItem(orgSlug, id, 'failed', text, clientOptions);
        pushToast(
          t('راستی‌آزمایی رد شد؛ سوابق تکمیل حفظ گردید.', 'Verification failed; completion record preserved.'),
          'warning'
        );
      } else {
        updated = await reopenActionItem(orgSlug, id, text, clientOptions);
        pushToast(
          t('اقدام اصلاحی مجدداً باز شد.', 'Action item reopened to in progress.'),
          'info'
        );
      }
      replaceItem(updated);
      setActiveAction(null);
      if (onUpdated) await onUpdated();
    } catch (err) {
      setError(
        err instanceof IncidentApiError
          ? err.message
          : err instanceof Error
          ? err.message
          : String(err)
      );
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div
      dir={lang === 'fa' ? 'rtl' : 'ltr'}
      className="space-y-4 text-xs"
      data-testid="incident-action-items-tab"
    >
      {/* Header */}
      <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <h3 className="text-sm font-extrabold flex items-center gap-2">
            <ListChecks className="w-4 h-4 text-emerald-600" />
            <span>
              {t('اقدامات اصلاحی و راستی‌آزمایی پیگیری', 'Corrective Action Items & Verification')}{' '}
              ({items.length})
            </span>
          </h3>
          <p className="text-[11px] text-[var(--text-muted)]">
            {t(
              'تکمیل یک اقدام اصلاحی به‌صورت خودکار رخداد را حل نمی‌کند و راستی‌آزمایی آن باید توسط فرد مستقل انجام شود.',
              'Completing an action item does not auto-resolve the incident and requires independent follow-up verification.'
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to={`/org/${orgSlug}/incidents/${incident.id}?tab=recurrence`}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold hover:bg-[var(--bg-card)]"
          >
            <span>{t('مشاهدات تکرار', 'Recurrence Observations')}</span>
            <ExternalLink className="w-3.5 h-3.5" />
          </Link>
          <Link
            to={`/org/${orgSlug}/action-items`}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold hover:bg-[var(--bg-card)]"
          >
            <span>{t('داشبورد کل سازمان', 'Org Action Items')}</span>
            <ExternalLink className="w-3.5 h-3.5" />
          </Link>
          <button
            type="button"
            onClick={() => void loadData()}
            disabled={loading}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>
          {canEdit && (
            <button
              type="button"
              onClick={() => setCreateOpen((v) => !v)}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{t('اقدام اصلاحی جدید', 'New Action Item')}</span>
            </button>
          )}
        </div>
      </div>

      {/* Error Alert */}
      {error && (
        <div
          role="alert"
          className="p-3 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 flex flex-wrap items-center justify-between gap-2"
        >
          <span className="font-semibold">{error}</span>
          <button
            type="button"
            onClick={() => void loadData()}
            className="px-2.5 py-1 rounded-lg border border-rose-500/40 font-bold cursor-pointer"
          >
            {t('تلاش مجدد', 'Retry')}
          </button>
        </div>
      )}

      {/* Create Form */}
      {createOpen && canEdit && (
        <form
          onSubmit={handleCreateSubmit}
          className="p-4 rounded-xl bg-[var(--bg-card)] border border-emerald-500/30 space-y-3"
          data-testid="create-action-item-form"
        >
          <h4 className="font-extrabold text-sm">
            {t('ثبت اقدام اصلاحی ساختاریافته', 'Create Structured Action Item')}
          </h4>
          <div className="grid grid-cols-1 md:grid-cols-12 gap-3">
            <label className="md:col-span-6 space-y-1">
              <span className="font-semibold">{t('عنوان *', 'Title *')}</span>
              <input
                type="text"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder={t('مثلاً افزودن محدودیت نرخ برای سرویس پرداخت', 'e.g., Add retry backoff to payments client')}
                className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              />
            </label>
            <label className="md:col-span-3 space-y-1">
              <span className="font-semibold">{t('اولویت', 'Priority')}</span>
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value as ActionItemPriority)}
                className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {PRIORITY_CHOICES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </label>
            <label className="md:col-span-3 space-y-1">
              <span className="font-semibold">{t('دسته‌بندی', 'Category')}</span>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value as ActionItemCategory)}
                className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {CATEGORY_CHOICES.map((c) => (
                  <option key={c} value={c}>
                    {c.replace('_', ' ')}
                  </option>
                ))}
              </select>
            </label>
            <label className="md:col-span-6 space-y-1">
              <span className="font-semibold">{t('مسئول', 'Assignee')}</span>
              <select
                value={assigneeId}
                onChange={(e) => setAssigneeId(e.target.value)}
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
            <label className="md:col-span-6 space-y-1">
              <span className="font-semibold">{t('مهلت انجام (UTC)', 'Due Date & Time')}</span>
              <input
                type="datetime-local"
                value={dueDateInput}
                onChange={(e) => setDueDateInput(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </label>
            <label className="md:col-span-12 space-y-1">
              <span className="font-semibold">{t('توضیحات و معیار پذیرش', 'Description & Acceptance Criteria')}</span>
              <textarea
                rows={2}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              />
            </label>
          </div>

          {evidenceItems.length > 0 && (
            <div className="space-y-1.5">
              <span className="font-semibold block">
                {t('پیوند به شواهد تأییدشده رخداد', 'Link Confirmed Evidence')}
              </span>
              <div className="flex flex-wrap gap-2">
                {evidenceItems.map((ev) => (
                  <label
                    key={ev.id}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={selectedEvidenceIds.includes(ev.id)}
                      onChange={() => handleToggleEvidence(ev.id)}
                    />
                    <span className="font-mono text-[10px] text-emerald-600">{ev.source_type}</span>
                    <span>{ev.source_label}</span>
                  </label>
                ))}
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-4">
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={requiresVerification}
                onChange={(e) => setRequiresVerification(e.target.checked)}
              />
              <span>{t('نیازمند راستی‌آزمایی مستقل پس از تکمیل', 'Requires independent verification')}</span>
            </label>
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={attachToPir}
                onChange={(e) => setAttachToPir(e.target.checked)}
              />
              <span>{t('متصل به مرور پس از رخداد (PIR)', 'Link to Post-Incident Review')}</span>
            </label>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="submit"
              disabled={creating}
              className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-60"
            >
              {creating ? t('در حال ثبت...', 'Creating...') : t('ثبت اقدام اصلاحی', 'Create Action Item')}
            </button>
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
          </div>
        </form>
      )}

      {/* List */}
      {loading && items.length === 0 ? (
        <div className="p-8 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-center text-[var(--text-muted)]">
          {t('در حال بارگذاری اقدامات اصلاحی...', 'Loading action items...')}
        </div>
      ) : items.length === 0 ? (
        <div className="p-8 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-center text-[var(--text-muted)] space-y-2">
          <ListChecks className="w-6 h-6 mx-auto opacity-50" />
          <p>
            {t(
              'هنوز اقدام اصلاحی ساختاریافته‌ای برای این رخداد ثبت نشده است.',
              'No corrective action items have been created for this incident yet.'
            )}
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((item) => {
            const isBusy = busyId === item.id;
            const isSelfCompleter =
              Boolean(currentUserEmail) &&
              Boolean(item.completed_by_email) &&
              item.completed_by_email?.toLowerCase() === currentUserEmail?.toLowerCase();
            const allowVerifyButton =
              canVerify &&
              item.status === 'completed' &&
              (item.verification_status === 'pending' || item.verification_status === 'failed') &&
              item.can_verify &&
              !isSelfCompleter;

            return (
              <div
                key={item.id}
                data-testid={`action-item-card-${item.id}`}
                className={`p-4 rounded-xl bg-[var(--bg-card)] border space-y-3 ${
                  item.is_overdue
                    ? 'border-rose-500/50'
                    : 'border-[var(--border-subtle)]'
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className={`px-2 py-0.5 rounded font-bold text-[11px] ${statusClassMap[item.status]}`}>
                        {item.status}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono font-bold text-[10px] uppercase">
                        {item.priority}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[10px]">
                        {item.category.replace('_', ' ')}
                      </span>
                      {item.is_overdue && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-500/15 text-rose-700 dark:text-rose-300 font-bold text-[10px]">
                          <AlertTriangle className="w-3 h-3" />
                          <span>{t('عقب‌افتاده (Overdue)', 'Overdue')}</span>
                        </span>
                      )}
                      {!item.is_overdue && item.due_timing !== 'none' && (
                        <span className="inline-flex items-center gap-1 text-[10px] text-[var(--text-muted)]">
                          <CalendarClock className="w-3 h-3" />
                          <span>{item.due_timing.replace(/_/g, ' ')}</span>
                        </span>
                      )}
                    </div>
                    <h4 className="font-extrabold text-sm text-[var(--text-primary)] break-words">
                      {item.title}
                    </h4>
                    {item.description && (
                      <p className="text-[var(--text-secondary)] break-words">{item.description}</p>
                    )}
                  </div>

                  {/* Verification badge */}
                  <div className="text-right shrink-0 space-y-0.5">
                    <div className={`inline-flex items-center gap-1 text-[11px] ${verificationClassMap[item.verification_status] || ''}`}>
                      {item.verification_status === 'verified' ? (
                        <ShieldCheck className="w-3.5 h-3.5" />
                      ) : item.verification_status === 'failed' ? (
                        <ShieldAlert className="w-3.5 h-3.5" />
                      ) : null}
                      <span>
                        {t('راستی‌آزمایی:', 'Verification:')} {item.verification_status.replace('_', ' ')}
                      </span>
                    </div>
                    {item.due_at && (
                      <div className="text-[10px] text-[var(--text-muted)] font-mono" dir="ltr">
                        {formatDateTime(item.due_at, lang)}
                      </div>
                    )}
                  </div>
                </div>

                {/* Metadata row */}
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2 pt-2 border-t border-[var(--border-subtle)] text-[11px]">
                  <div className="flex items-center gap-2">
                    <UserCheck className="w-3.5 h-3.5 text-[var(--text-muted)] shrink-0" />
                    {canEdit && item.status !== 'cancelled' ? (
                      <select
                        aria-label={t('تغییر مسئول اقدام', 'Assign action item')}
                        disabled={isBusy}
                        value={item.assignee_membership_id || ''}
                        onChange={(e) => void handleAssign(item.id, e.target.value)}
                        className="px-2 py-1 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                      >
                        <option value="">{t('بدون مسئول', 'Unassigned')}</option>
                        {members.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.email}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span>{item.assignee_email || t('بدون مسئول', 'Unassigned')}</span>
                    )}
                  </div>
                  <div className="text-[var(--text-muted)]">
                    {item.completed_at ? (
                      <span>
                        {t('تکمیل توسط:', 'Completed by:')}{' '}
                        <strong className="text-[var(--text-primary)]">{item.completed_by_email || '—'}</strong>
                      </span>
                    ) : (
                      <span>{t('هنوز تکمیل نشده', 'Not completed yet')}</span>
                    )}
                  </div>
                  <div className="text-[var(--text-muted)]">
                    {item.verified_at ? (
                      <span>
                        {t('بررسی توسط:', 'Verified by:')}{' '}
                        <strong className="text-[var(--text-primary)]">{item.verified_by_email || '—'}</strong>
                      </span>
                    ) : (
                      <span>{item.requires_verification ? t('در انتظار بررسی مستقل', 'Independent review required') : t('نیازی به بررسی ندارد', 'No review required')}</span>
                    )}
                  </div>
                </div>

                {/* Completion & Verification Details */}
                {item.completion_summary && (
                  <div className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                    <span className="font-bold text-[11px] block">
                      {t('خلاصه تکمیل:', 'Completion Summary:')}
                    </span>
                    <p className="text-[var(--text-secondary)] break-words">{item.completion_summary}</p>
                  </div>
                )}
                {item.verification_notes && (
                  <div
                    className={`p-2.5 rounded-lg border ${
                      item.verification_status === 'failed'
                        ? 'bg-rose-500/10 border-rose-500/30'
                        : 'bg-emerald-500/10 border-emerald-500/30'
                    }`}
                  >
                    <span className="font-bold text-[11px] block">
                      {t('یادداشت راستی‌آزمایی:', 'Verification Notes:')}
                    </span>
                    <p className="break-words">{item.verification_notes}</p>
                  </div>
                )}
                {item.reopen_reason && (
                  <div className="p-2.5 rounded-lg bg-violet-500/10 border border-violet-500/30 text-[11px]">
                    <strong>{t('دلیل بازگشایی مجدد:', 'Reopen Reason:')}</strong> {item.reopen_reason}
                  </div>
                )}
                {item.cancellation_reason && (
                  <div className="p-2.5 rounded-lg bg-slate-500/10 border border-slate-500/30 text-[11px]">
                    <strong>{t('دلیل لغو:', 'Cancellation Reason:')}</strong> {item.cancellation_reason}
                  </div>
                )}

                {/* Linked Evidence Chips */}
                {item.linked_evidence.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[10px] font-bold text-[var(--text-muted)]">
                      {t('شواهد مرتبط:', 'Linked Evidence:')}
                    </span>
                    {item.linked_evidence.map((ev) => (
                      <Link
                        key={ev.id}
                        to={`/org/${orgSlug}/incidents/${incident.id}?tab=evidence&evidenceId=${encodeURIComponent(ev.id)}`}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[10px] hover:underline"
                      >
                        <span className="font-mono text-emerald-600">{ev.source_type}</span>
                        <span>{ev.source_label}</span>
                        <ExternalLink className="w-2.5 h-2.5" />
                      </Link>
                    ))}
                  </div>
                )}

                {/* Actions Toolbar */}
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {canEdit && item.allowed_transitions.includes('in_progress') && (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleQuickStatus(item.id, 'in_progress')}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-amber-500/15 text-amber-700 dark:text-amber-300 font-bold cursor-pointer"
                    >
                      <Play className="w-3 h-3" />
                      <span>{t('شروع / ادامه', 'Start')}</span>
                    </button>
                  )}
                  {canEdit && item.allowed_transitions.includes('blocked') && (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleQuickStatus(item.id, 'blocked')}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-500/15 text-rose-700 dark:text-rose-300 font-bold cursor-pointer"
                    >
                      <Ban className="w-3 h-3" />
                      <span>{t('مسدود شد', 'Block')}</span>
                    </button>
                  )}
                  {canEdit && item.allowed_transitions.includes('completed') && (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => setActiveAction({ id: item.id, kind: 'complete', text: '' })}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer"
                    >
                      <CheckCircle2 className="w-3 h-3" />
                      <span>{t('ثبت تکمیل', 'Complete')}</span>
                    </button>
                  )}
                  {canEdit && item.allowed_transitions.includes('cancelled') && (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => setActiveAction({ id: item.id, kind: 'cancel', text: '' })}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] text-[var(--text-secondary)] font-semibold cursor-pointer"
                    >
                      <XCircle className="w-3 h-3" />
                      <span>{t('لغو', 'Cancel')}</span>
                    </button>
                  )}
                  {allowVerifyButton && (
                    <>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => setActiveAction({ id: item.id, kind: 'verify_pass', text: '' })}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30 font-bold cursor-pointer"
                      >
                        <ShieldCheck className="w-3 h-3" />
                        <span>{t('تأیید راستی‌آزمایی', 'Verify')}</span>
                      </button>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => setActiveAction({ id: item.id, kind: 'verify_fail', text: '' })}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-500/15 text-rose-700 dark:text-rose-300 border border-rose-500/30 font-bold cursor-pointer"
                      >
                        <ShieldAlert className="w-3 h-3" />
                        <span>{t('رد راستی‌آزمایی', 'Mark Failed')}</span>
                      </button>
                    </>
                  )}
                  {item.status === 'completed' &&
                    (item.verification_status === 'pending' || item.verification_status === 'failed') &&
                    (!item.can_verify || isSelfCompleter) && (
                      <span className="text-[10px] text-amber-700 dark:text-amber-300">
                        {t(
                          'تأیید مستقل لازم است: تکمیل‌کننده نمی‌تواند اقدام خود را تأیید کند.',
                          'Independent verification required: completer cannot verify their own work.'
                        )}
                      </span>
                    )}
                  {canEdit && item.status === 'completed' && (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => setActiveAction({ id: item.id, kind: 'reopen', text: '' })}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-violet-500/15 text-violet-700 dark:text-violet-300 font-bold cursor-pointer"
                    >
                      <RotateCcw className="w-3 h-3" />
                      <span>{t('بازگشایی', 'Reopen')}</span>
                    </button>
                  )}
                </div>

                {/* Inline Action Prompt Form */}
                {activeAction?.id === item.id && (
                  <form
                    onSubmit={handleInlineActionSubmit}
                    className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2"
                  >
                    <label className="block space-y-1">
                      <span className="font-bold">
                        {activeAction.kind === 'complete' &&
                          t('خلاصه تکمیل اقدام اصلاحی *', 'Completion summary *')}
                        {activeAction.kind === 'cancel' &&
                          t('دلیل لغو (اختیاری)', 'Cancellation reason (optional)')}
                        {activeAction.kind === 'verify_pass' &&
                          t('یادداشت تأیید راستی‌آزمایی (اختیاری)', 'Verification notes (optional)')}
                        {activeAction.kind === 'verify_fail' &&
                          t('دلیل رد راستی‌آزمایی *', 'Failure reason *')}
                        {activeAction.kind === 'reopen' &&
                          t('دلیل بازگشایی مجدد *', 'Reopen reason *')}
                      </span>
                      <input
                        type="text"
                        required={
                          activeAction.kind === 'complete' ||
                          activeAction.kind === 'verify_fail' ||
                          activeAction.kind === 'reopen'
                        }
                        minLength={
                          activeAction.kind === 'complete' ||
                          activeAction.kind === 'verify_fail' ||
                          activeAction.kind === 'reopen'
                            ? 3
                            : undefined
                        }
                        value={activeAction.text}
                        onChange={(e) =>
                          setActiveAction({ ...activeAction, text: e.target.value })
                        }
                        className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                      />
                    </label>
                    <div className="flex items-center gap-2">
                      <button
                        type="submit"
                        disabled={isBusy}
                        className="px-3 py-1 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer"
                      >
                        {t('ثبت', 'Submit')}
                      </button>
                      <button
                        type="button"
                        onClick={() => setActiveAction(null)}
                        className="px-3 py-1 rounded-lg border border-[var(--border-subtle)] cursor-pointer"
                      >
                        {t('انصراف', 'Cancel')}
                      </button>
                    </div>
                  </form>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
