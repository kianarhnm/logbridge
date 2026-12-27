/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2,
  Clock,
  ExternalLink,
  FileText,
  ListChecks,
  Lock,
  Plus,
  Send,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  getPostIncidentReview,
  IncidentActionItemDto,
  IncidentApiError,
  IncidentDto,
  IncidentEvidenceItemDto,
  IncidentPriority,
  OrgMemberSummaryDto,
  PostIncidentFollowUpTaskDto,
  PostIncidentReviewDto,
  PostIncidentReviewResponseDto,
  PostIncidentTimelineFactDto,
  publishPostIncidentReview,
  savePostIncidentReview,
} from '../../services/incidentApiService';
import type { ApiServiceSummary } from '../../services/otelApiService';
import { StatusBadge } from '../ui/StatusBadge';
import { PostIncidentReviewChangesSection } from '../changes/PostIncidentReviewChangesSection';

interface LiveIncidentPostmortemTabProps {
  orgSlug: string;
  incident: IncidentDto;
  services: ApiServiceSummary[];
  members: OrgMemberSummaryDto[];
  canEdit: boolean;
  onUpdated?: () => Promise<void> | void;
  changesRefreshNonce?: number;
}

const PRIORITY_OPTIONS: IncidentPriority[] = ['P1', 'P2', 'P3', 'P4'];

function generateTaskId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `task-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
}

export const LiveIncidentPostmortemTab: React.FC<LiveIncidentPostmortemTabProps> = ({
  orgSlug,
  incident,
  services,
  members,
  canEdit,
  onUpdated,
  changesRefreshNonce = 0,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [loading, setLoading] = useState<boolean>(true);
  const [saving, setSaving] = useState<boolean>(false);
  const [publishing, setPublishing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [review, setReview] = useState<PostIncidentReviewDto | null>(null);
  const [incidentFacts, setIncidentFacts] = useState<PostIncidentReviewResponseDto['incident_facts'] | null>(
    null
  );
  const [confirmedEvidence, setConfirmedEvidence] = useState<IncidentEvidenceItemDto[]>([]);
  const [structuredActionItems, setStructuredActionItems] = useState<IncidentActionItemDto[]>([]);
  const [investigationUrlPath, setInvestigationUrlPath] = useState<string>('');

  // Editable form fields
  const [summary, setSummary] = useState<string>('');
  const [rootCause, setRootCause] = useState<string>('');
  const [contributingFactors, setContributingFactors] = useState<string[]>([]);
  const [newFactorInput, setNewFactorInput] = useState<string>('');
  const [customerImpact, setCustomerImpact] = useState<string>('');
  const [timelineEntries, setTimelineEntries] = useState<PostIncidentTimelineFactDto[]>([]);
  const [newTimelineTs, setNewTimelineTs] = useState<string>('');
  const [newTimelineEvent, setNewTimelineEvent] = useState<string>('');
  const [resolutionActions, setResolutionActions] = useState<string>('');
  const [lessonsLearned, setLessonsLearned] = useState<string>('');
  const [followUpTasks, setFollowUpTasks] = useState<PostIncidentFollowUpTaskDto[]>([]);
  const [selectedServiceIds, setSelectedServiceIds] = useState<string[]>([]);

  const hydrateFormFromResponse = useCallback(
    (payload: PostIncidentReviewResponseDto) => {
      setReview(payload.review);
      setIncidentFacts(payload.incident_facts);
      setConfirmedEvidence(Array.isArray(payload.confirmed_evidence) ? payload.confirmed_evidence : []);
      setStructuredActionItems(Array.isArray(payload.action_items) ? payload.action_items : []);
      setInvestigationUrlPath(
        payload.investigation_url_path || `/org/${orgSlug}/incidents/${incident.id}?tab=evidence`
      );
      if (payload.review) {
        setSummary(payload.review.summary || '');
        setRootCause(payload.review.root_cause || '');
        setContributingFactors(payload.review.contributing_factors || []);
        setCustomerImpact(payload.review.customer_and_service_impact || '');
        setTimelineEntries(payload.review.detection_and_response_timeline || []);
        setResolutionActions(payload.review.resolution_actions || '');
        setLessonsLearned(payload.review.lessons_learned || '');
        setFollowUpTasks(payload.review.follow_up_tasks || []);
        setSelectedServiceIds((payload.review.affected_services || []).map((s) => s.id));
      } else {
        setSummary('');
        setRootCause('');
        setContributingFactors([]);
        setCustomerImpact('');
        setTimelineEntries(payload.incident_facts?.suggested_timeline || []);
        setResolutionActions(
          payload.incident_facts?.resolution_summary || incident.resolution_summary || ''
        );
        setLessonsLearned('');
        setFollowUpTasks([]);
        setSelectedServiceIds([incident.service]);
      }
    },
    [incident.id, incident.resolution_summary, incident.service, orgSlug]
  );

  const loadReview = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const payload = await getPostIncidentReview(orgSlug, incident.id, clientOptions);
      hydrateFormFromResponse(payload);
    } catch (err) {
      if (err instanceof IncidentApiError) {
        setError(err.message);
      } else {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, incident.id, clientOptions, hydrateFormFromResponse]);

  useEffect(() => {
    void loadReview();
  }, [loadReview]);

  const handleSave = async (targetStatus: 'draft' | 'in_review') => {
    setError(null);
    setSaving(true);
    try {
      const saved = await savePostIncidentReview(
        orgSlug,
        incident.id,
        {
          status: targetStatus,
          summary,
          root_cause: rootCause,
          contributing_factors: contributingFactors.filter((item) => item.trim().length > 0),
          customer_and_service_impact: customerImpact,
          detection_and_response_timeline: timelineEntries,
          resolution_actions: resolutionActions,
          lessons_learned: lessonsLearned,
          follow_up_tasks: followUpTasks,
          affected_service_ids: selectedServiceIds,
        },
        clientOptions
      );
      setReview(saved);
      pushToast(
        targetStatus === 'in_review'
          ? t('مرور پس از رخداد برای بازبینی ثبت شد.', 'Post-incident review marked In Review.')
          : t('پیش‌نویس مرور پس از رخداد ذخیره شد.', 'Post-incident review draft saved.'),
        'success'
      );
      if (onUpdated) {
        await onUpdated();
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setError(msg);
      pushToast(msg, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handlePublish = async () => {
    if (!summary.trim() || !rootCause.trim()) {
      const msg = t(
        'برای انتشار مرور پس از رخداد، وارد کردن خلاصه اجرایی و علت ریشه‌ای الزامی است.',
        'Executive summary and root cause analysis are required before publishing.'
      );
      setError(msg);
      pushToast(msg, 'error');
      return;
    }
    setError(null);
    setPublishing(true);
    try {
      await savePostIncidentReview(
        orgSlug,
        incident.id,
        {
          summary,
          root_cause: rootCause,
          contributing_factors: contributingFactors.filter((item) => item.trim().length > 0),
          customer_and_service_impact: customerImpact,
          detection_and_response_timeline: timelineEntries,
          resolution_actions: resolutionActions,
          lessons_learned: lessonsLearned,
          follow_up_tasks: followUpTasks,
          affected_service_ids: selectedServiceIds,
        },
        clientOptions
      );
      const published = await publishPostIncidentReview(orgSlug, incident.id, clientOptions);
      setReview(published);
      pushToast(
        t('مرور پس از رخداد با موفقیت منتشر شد.', 'Post-incident review published.'),
        'success'
      );
      if (onUpdated) {
        await onUpdated();
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setError(msg);
      pushToast(msg, 'error');
    } finally {
      setPublishing(false);
    }
  };

  const handleImportMilestones = () => {
    const facts = incidentFacts?.suggested_timeline || [];
    if (facts.length === 0) return;
    setTimelineEntries((prev) => {
      const seen = new Set(prev.map((e) => `${e.timestamp}|${e.summary}`));
      const merged = [...prev];
      for (const entry of facts) {
        const key = `${entry.timestamp}|${entry.summary}`;
        if (!seen.has(key)) {
          merged.push(entry);
          seen.add(key);
        }
      }
      return merged;
    });
  };

  const handleAddFactor = () => {
    const text = newFactorInput.trim();
    if (!text) return;
    setContributingFactors((prev) => [...prev, text]);
    setNewFactorInput('');
  };

  const handleAddTimelineEntry = () => {
    if (!newTimelineEvent.trim()) return;
    const ts = newTimelineTs.trim() || new Date().toISOString();
    setTimelineEntries((prev) => [
      ...prev,
      {
        timestamp: ts,
        event_type: 'operator_note',
        summary: newTimelineEvent.trim(),
      },
    ]);
    setNewTimelineTs('');
    setNewTimelineEvent('');
  };

  const handleAddTask = () => {
    setFollowUpTasks((prev) => [
      ...prev,
      {
        id: generateTaskId(),
        title: '',
        description: '',
        owner_membership_id: null,
        status: 'open',
        priority: incident.priority || 'P2',
        due_date: null,
      },
    ]);
  };

  const handleUpdateTask = (
    taskId: string,
    patch: Partial<PostIncidentFollowUpTaskDto>
  ) => {
    setFollowUpTasks((prev) =>
      prev.map((task) => (task.id === taskId ? { ...task, ...patch } : task))
    );
  };

  const toggleAffectedService = (serviceId: string) => {
    setSelectedServiceIds((prev) =>
      prev.includes(serviceId)
        ? prev.filter((id) => id !== serviceId)
        : [...prev, serviceId]
    );
  };

  if (loading) {
    return (
      <div className="space-y-4">
        <div className="h-24 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
        <div className="h-56 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      </div>
    );
  }

  const reviewStatus = review?.status ?? 'draft';
  const statusTone =
    reviewStatus === 'published'
      ? 'success'
      : reviewStatus === 'in_review'
      ? 'info'
      : 'warning';
  const isBusy = saving || publishing;

  return (
    <div className="space-y-5 text-xs">
      {/* Header & Lifecycle Bar */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <FileText className="w-4 h-4 text-emerald-500" />
            <h2 className="text-sm font-extrabold">
              {t('گزارش مرور پس از رخداد (Postmortem)', 'Structured Post-Incident Review')}
            </h2>
            <StatusBadge
              label={review ? reviewStatus.replace('_', ' ').toUpperCase() : 'NOT SAVED'}
              tone={review ? statusTone : 'neutral'}
              mono
            />
          </div>
          <p className="font-mono text-[11px] text-[var(--text-muted)]">
            {review?.published_at
              ? t(
                  `منتشرشده توسط ${review.published_by_email || '—'} در ${review.published_at}`,
                  `Published by ${review.published_by_email || '—'} at ${review.published_at}`
                )
              : t(
                  'مستندسازی رسمی بدون داده ساختگی برای تحلیل علت ریشه‌ای، زمان‌بندی واکنش و اقدامات پیگیری.',
                  'Evidence-backed post-incident analysis, detection/response timeline, and corrective action items.'
                )}
          </p>
        </div>

        {canEdit ? (
          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              disabled={isBusy}
              onClick={() => void handleSave('draft')}
              className="px-3.5 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold cursor-pointer disabled:opacity-50"
            >
              {saving ? t('در حال ذخیره...', 'Saving...') : t('ذخیره پیش‌نویس', 'Save Draft')}
            </button>
            <button
              type="button"
              disabled={isBusy}
              onClick={() => void handleSave('in_review')}
              className="px-3.5 py-2 rounded-lg border border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300 font-bold cursor-pointer disabled:opacity-50"
            >
              {t('ارسال برای بازبینی', 'Mark In Review')}
            </button>
            <button
              type="button"
              disabled={isBusy || !summary.trim() || !rootCause.trim()}
              onClick={() => void handlePublish()}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              <Send className="w-3.5 h-3.5" />
              <span>
                {publishing
                  ? t('در حال انتشار...', 'Publishing...')
                  : t('انتشار مرور', 'Publish Review')}
              </span>
            </button>
          </div>
        ) : (
          <div className="flex items-center gap-1.5 text-[var(--text-muted)] font-semibold">
            <Lock className="w-3.5 h-3.5" />
            <span>{t('فقط قابل مشاهده (ویرایش قفل است)', 'Read-only view')}</span>
          </div>
        )}
      </div>

      {error && (
        <div
          role="alert"
          className="p-3.5 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 font-semibold"
        >
          {error}
        </div>
      )}

      {/* Core Narrative Fields */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
          <label className="space-y-1.5 block">
            <span className="font-bold">
              {t('خلاصه اجرایی *', 'Executive Summary *')}
            </span>
            <textarea
              rows={4}
              disabled={!canEdit}
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              placeholder={t(
                'شرح دقیق آنچه رخ داد، مدت اختلال و نتیجه نهایی...',
                'Concise summary of what happened, duration, and recovery outcome...'
              )}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] disabled:opacity-60"
            />
          </label>

          <label className="space-y-1.5 block">
            <span className="font-bold">
              {t('علت ریشه‌ای (Root Cause) *', 'Root Cause Analysis *')}
            </span>
            <textarea
              rows={4}
              disabled={!canEdit}
              value={rootCause}
              onChange={(e) => setRootCause(e.target.value)}
              placeholder={t(
                'علت فنی تاییدشده یا فرضیه مستند بر پایه شواهد...',
                'Verified technical root cause supported by telemetry and RCA findings...'
              )}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] disabled:opacity-60"
            />
          </label>

          <label className="space-y-1.5 block">
            <span className="font-bold">
              {t('تاثیر بر مشتریان و سرویس‌ها', 'Customer & Service Impact')}
            </span>
            <textarea
              rows={3}
              disabled={!canEdit}
              value={customerImpact}
              onChange={(e) => setCustomerImpact(e.target.value)}
              placeholder={t(
                'کدام جریان‌ها، محیط‌ها یا کاربران متاثر شدند...',
                'Which workflows, environments, or customer capabilities were impacted...'
              )}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] disabled:opacity-60"
            />
          </label>
        </div>

        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
          <label className="space-y-1.5 block">
            <span className="font-bold">
              {t('اقدامات رفع و کاهش اثر', 'Resolution & Mitigation Actions')}
            </span>
            <textarea
              rows={4}
              disabled={!canEdit}
              value={resolutionActions}
              onChange={(e) => setResolutionActions(e.target.value)}
              placeholder={t(
                'تغییرات پیکربندی، بازگشت نسخه یا اقدامات کاهشی اجراشده...',
                'Rollbacks, config changes, scaling actions, or traffic shifts applied...'
              )}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] disabled:opacity-60"
            />
          </label>

          <label className="space-y-1.5 block">
            <span className="font-bold">
              {t('درس‌های آموخته‌شده', 'Lessons Learned')}
            </span>
            <textarea
              rows={3}
              disabled={!canEdit}
              value={lessonsLearned}
              onChange={(e) => setLessonsLearned(e.target.value)}
              placeholder={t(
                'چه مواردی خوب پیش رفت و چه شکاف‌هایی در پایش یا واکنش وجود داشت...',
                'What went well, monitoring blind spots, and operational improvements...'
              )}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] disabled:opacity-60"
            />
          </label>

          {/* Contributing Factors */}
          <div className="space-y-2">
            <span className="font-bold block">
              {t('عوامل هم‌افزا (Contributing Factors)', 'Contributing Factors')}
            </span>
            {contributingFactors.length > 0 && (
              <ul className="space-y-1.5">
                {contributingFactors.map((factor, idx) => (
                  <li
                    key={`${idx}-${factor}`}
                    className="flex items-center justify-between gap-2 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  >
                    <span>{factor}</span>
                    {canEdit && (
                      <button
                        type="button"
                        onClick={() =>
                          setContributingFactors((prev) => prev.filter((_, i) => i !== idx))
                        }
                        className="text-rose-600 hover:text-rose-700 cursor-pointer shrink-0"
                        aria-label={t('حذف عامل', 'Remove contributing factor')}
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {canEdit && (
              <div className="flex gap-2">
                <input
                  value={newFactorInput}
                  onChange={(e) => setNewFactorInput(e.target.value)}
                  placeholder={t('افزودن عامل هم‌افزا...', 'Add contributing factor...')}
                  className="flex-1 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
                <button
                  type="button"
                  onClick={handleAddFactor}
                  className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" />
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Affected Services Tags */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
        <h3 className="text-sm font-extrabold">
          {t('سرویس‌های متاثر در مرور پس از رخداد', 'Affected Services Covered by Review')}
        </h3>
        {services.length === 0 ? (
          <p className="text-[var(--text-muted)]">
            {t('فهرست سرویس‌های سازمان در دسترس نیست.', 'Organization service list unavailable.')}
          </p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {services.map((svc) => {
              const checked = selectedServiceIds.includes(svc.id);
              return (
                <button
                  key={svc.id}
                  type="button"
                  disabled={!canEdit}
                  onClick={() => toggleAffectedService(svc.id)}
                  className={`px-3 py-1.5 rounded-lg border font-mono font-semibold cursor-pointer disabled:opacity-60 ${
                    checked
                      ? 'bg-emerald-600 border-emerald-600 text-white'
                      : 'bg-[var(--bg-surface)] border-[var(--border-subtle)] text-[var(--text-secondary)]'
                  }`}
                >
                  {svc.name} ({svc.slug})
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Related Changes & Impact Analysis Context */}
      <PostIncidentReviewChangesSection
        orgSlug={orgSlug}
        incidentId={incident.id}
        refreshNonce={changesRefreshNonce}
      />

      {/* Detection & Response Timeline */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-extrabold flex items-center gap-2">
            <Clock className="w-4 h-4 text-sky-500" />
            <span>{t('خط زمانی تشخیص و واکنش', 'Detection & Response Timeline')}</span>
          </h3>
          {canEdit && (incidentFacts?.suggested_timeline?.length ?? 0) > 0 && (
            <button
              type="button"
              onClick={handleImportMilestones}
              className="px-3 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold cursor-pointer"
            >
              {t('وارد کردن نقاط عطف ثبت‌شده', 'Import Recorded Milestones')}
            </button>
          )}
        </div>

        {timelineEntries.length === 0 ? (
          <p className="text-[var(--text-muted)]">
            {t('رویدادی در خط زمانی مرور ثبت نشده است.', 'No timeline entries added yet.')}
          </p>
        ) : (
          <div className="space-y-2">
            {timelineEntries.map((entry, idx) => (
              <div
                key={`${entry.timestamp}-${idx}`}
                className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-3"
              >
                <div className="min-w-0 space-y-0.5">
                  <span className="font-mono text-[11px] text-[var(--text-muted)] block">
                    {entry.timestamp}
                    {entry.event_type ? ` · ${entry.event_type}` : ''}
                  </span>
                  <span className="font-semibold text-[var(--text-primary)]">{entry.summary}</span>
                </div>
                {canEdit && (
                  <button
                    type="button"
                    onClick={() =>
                      setTimelineEntries((prev) => prev.filter((_, i) => i !== idx))
                    }
                    className="text-rose-600 hover:text-rose-700 cursor-pointer shrink-0"
                    aria-label={t('حذف رویداد خط زمانی', 'Remove timeline entry')}
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            ))}
          </div>
        )}

        {canEdit && (
          <div className="grid grid-cols-1 sm:grid-cols-12 gap-2 pt-1">
            <input
              value={newTimelineTs}
              onChange={(e) => setNewTimelineTs(e.target.value)}
              placeholder="2026-12-12T11:15:00Z"
              className="sm:col-span-4 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
            <input
              value={newTimelineEvent}
              onChange={(e) => setNewTimelineEvent(e.target.value)}
              placeholder={t('شرح نقطه عطف واکنش...', 'Describe detection or response milestone...')}
              className="sm:col-span-6 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
            <button
              type="button"
              onClick={handleAddTimelineEntry}
              className="sm:col-span-2 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold cursor-pointer"
            >
              {t('افزودن', 'Add')}
            </button>
          </div>
        )}
      </div>

      {/* Structured Corrective Action Items Reference (live, no duplication) */}
      <div
        className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
        data-testid="pir-structured-action-items"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-extrabold flex items-center gap-2">
            <ListChecks className="w-4 h-4 text-emerald-500" />
            <span>
              {t('اقدامات اصلاحی ساختاریافته (ارجاع زنده)', 'Structured Action Items')} (
              {structuredActionItems.length})
            </span>
          </h3>
          <Link
            to={`/org/${orgSlug}/incidents/${incident.id}?tab=action_items`}
            className="inline-flex items-center gap-1 text-[11px] font-bold text-emerald-700 dark:text-emerald-300 hover:underline whitespace-nowrap"
          >
            <span>{t('مدیریت و راستی‌آزمایی اقدامات', 'Manage & Verify Action Items')}</span>
            <ExternalLink className="w-3 h-3" />
          </Link>
        </div>
        {structuredActionItems.length === 0 ? (
          <p className="text-[var(--text-muted)]">
            {t(
              'هنوز اقدام اصلاحی ساختاریافته‌ای برای این رخداد ایجاد نشده است.',
              'No structured corrective action items are linked to this incident yet.'
            )}
          </p>
        ) : (
          <ul className="space-y-2">
            {structuredActionItems.map((item) => (
              <li
                key={item.id}
                className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-2"
              >
                <div className="space-y-0.5 min-w-0">
                  <div className="flex flex-wrap items-center gap-2 text-[10px] font-mono">
                    <span className="font-bold text-emerald-700 dark:text-emerald-300">
                      {item.status}
                    </span>
                    <span className="uppercase">{item.priority}</span>
                    {item.is_overdue && (
                      <span className="text-rose-600 font-bold">overdue</span>
                    )}
                    <span className="text-[var(--text-muted)]">
                      verification: {item.verification_status}
                    </span>
                  </div>
                  <p className="font-semibold text-[var(--text-primary)] break-words">
                    {item.title}
                  </p>
                  <p className="text-[11px] text-[var(--text-muted)]">
                    {item.assignee_email || t('بدون مسئول', 'Unassigned')}
                    {item.due_at ? ` · ${item.due_at.slice(0, 10)}` : ''}
                  </p>
                </div>
                <Link
                  to={`/org/${orgSlug}/incidents/${incident.id}?tab=action_items`}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-sky-700 dark:text-sky-300 hover:underline shrink-0"
                >
                  <span>{t('مشاهده اقدام', 'Open Action Item')}</span>
                  <ExternalLink className="w-3 h-3" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* Legacy Follow-Up Tasks (kept for backward compatibility) */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-extrabold flex items-center gap-2">
            <ListChecks className="w-4 h-4 text-emerald-500" />
            <span>
              {t('وظایف پیگیری قدیمی (سازگاری معکوس)', 'Legacy Follow-Up Tasks (Compatibility)')} (
              {followUpTasks.length})
            </span>
          </h3>
          {canEdit && (
            <button
              type="button"
              onClick={handleAddTask}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{t('افزودن اقدام پیگیری', 'Add Action Item')}</span>
            </button>
          )}
        </div>

        {followUpTasks.length === 0 ? (
          <p className="text-[var(--text-muted)]">
            {t('هنوز اقدام پیگیری ثبت نشده است.', 'No corrective action items recorded yet.')}
          </p>
        ) : (
          <div className="space-y-3">
            {followUpTasks.map((task) => (
              <div
                key={task.id}
                className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2.5"
              >
                <div className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center">
                  <input
                    disabled={!canEdit}
                    aria-label={t('عنوان اقدام پیگیری', 'Action item title')}
                    value={task.title}
                    onChange={(e) => handleUpdateTask(task.id, { title: e.target.value })}
                    placeholder={t('عنوان اقدام اصلاحی...', 'Action item title...')}
                    className="md:col-span-4 px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-semibold"
                  />
                  <select
                    disabled={!canEdit}
                    aria-label={t('مالک اقدام پیگیری', 'Action item owner')}
                    value={task.owner_membership_id || ''}
                    onChange={(e) =>
                      handleUpdateTask(task.id, {
                        owner_membership_id: e.target.value || null,
                      })
                    }
                    className="md:col-span-3 px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                  >
                    <option value="">{t('بدون مالک', 'Unassigned')}</option>
                    {members.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.email}
                      </option>
                    ))}
                  </select>
                  <select
                    disabled={!canEdit}
                    aria-label={t('اولویت اقدام', 'Action item priority')}
                    value={task.priority}
                    onChange={(e) =>
                      handleUpdateTask(task.id, {
                        priority: e.target.value as IncidentPriority,
                      })
                    }
                    className="md:col-span-1 px-2 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono font-bold"
                  >
                    {PRIORITY_OPTIONS.map((p) => (
                      <option key={p} value={p}>
                        {p}
                      </option>
                    ))}
                  </select>
                  <select
                    disabled={!canEdit}
                    aria-label={t('وضعیت اقدام', 'Action item status')}
                    value={task.status}
                    onChange={(e) =>
                      handleUpdateTask(task.id, {
                        status: e.target.value as PostIncidentFollowUpTaskDto['status'],
                      })
                    }
                    className="md:col-span-2 px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-semibold"
                  >
                    <option value="open">open</option>
                    <option value="in_progress">in_progress</option>
                    <option value="done">done</option>
                  </select>
                  <input
                    type="date"
                    disabled={!canEdit}
                    aria-label={t('مهلت انجام', 'Due date')}
                    value={task.due_date || ''}
                    onChange={(e) =>
                      handleUpdateTask(task.id, { due_date: e.target.value || null })
                    }
                    className="md:col-span-2 px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono"
                  />
                </div>
                <div className="flex items-center gap-2">
                  <input
                    disabled={!canEdit}
                    value={task.description || ''}
                    onChange={(e) =>
                      handleUpdateTask(task.id, { description: e.target.value })
                    }
                    placeholder={t('توضیحات یا معیار پذیرش...', 'Implementation notes or acceptance criteria...')}
                    className="flex-1 px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                  />
                  {task.status === 'done' && (
                    <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                  )}
                  {canEdit && (
                    <button
                      type="button"
                      onClick={() =>
                        setFollowUpTasks((prev) => prev.filter((item) => item.id !== task.id))
                      }
                      className="text-rose-600 hover:text-rose-700 cursor-pointer shrink-0"
                      aria-label={t('حذف اقدام پیگیری', 'Remove action item')}
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Confirmed Investigation Evidence Reference (no duplication) */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-extrabold flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-emerald-600" />
            <span>
              {t('شواهد تأییدشده بررسی (ارجاع مستقیم)', 'Confirmed Investigation Evidence')} ({confirmedEvidence.length})
            </span>
          </h4>
          <Link
            to={investigationUrlPath || `/org/${orgSlug}/incidents/${incident.id}?tab=evidence`}
            className="inline-flex items-center gap-1 text-[11px] font-bold text-emerald-700 dark:text-emerald-300 hover:underline whitespace-nowrap"
          >
            <span>{t('بازگشت به فضای بررسی شواهد', 'Open Evidence Workspace')}</span>
            <ExternalLink className="w-3 h-3" />
          </Link>
        </div>
        {confirmedEvidence.length === 0 ? (
          <p className="text-[var(--text-muted)]">
            {t(
              'هنوز شاهد تأییدشده‌ای به این رخداد پیوست نشده است. از تب «شواهد و سلامت سرویس» می‌توانید لاگ، تریس، هشدار یا متریک مرتبط را تأیید و پیوست کنید.',
              'No confirmed evidence items are linked yet. Attach logs, traces, alerts, or metrics from the Evidence tab.'
            )}
          </p>
        ) : (
          <ul className="space-y-2">
            {confirmedEvidence.map((item) => (
              <li
                key={item.id}
                className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-2"
              >
                <div className="space-y-0.5 min-w-0">
                  <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                    <span className="font-bold text-emerald-700 dark:text-emerald-300">
                      {item.source_type}
                    </span>
                    <span
                      className={
                        item.source_status === 'available'
                          ? 'text-emerald-600 dark:text-emerald-400 font-semibold'
                          : 'text-amber-600 dark:text-amber-400 font-semibold'
                      }
                    >
                      {item.source_status}
                    </span>
                    {!item.redacted && item.source_identifier && (
                      <span dir="ltr" className="text-[var(--text-muted)]">
                        {item.source_identifier.slice(0, 20)}
                      </span>
                    )}
                  </div>
                  <p className="text-[var(--text-primary)] font-semibold break-words">
                    {item.source_label}
                  </p>
                  {item.evidence_note && (
                    <p className="text-[var(--text-secondary)] break-words">
                      {item.evidence_note}
                    </p>
                  )}
                </div>
                <Link
                  to={`/org/${orgSlug}/incidents/${incident.id}?tab=evidence&evidenceId=${encodeURIComponent(item.id)}`}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-sky-700 dark:text-sky-300 hover:underline shrink-0"
                >
                  <span>{t('مشاهده در بررسی', 'View in Investigation')}</span>
                  <ExternalLink className="w-3 h-3" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
};
