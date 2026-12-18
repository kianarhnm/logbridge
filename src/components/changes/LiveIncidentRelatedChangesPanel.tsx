/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowUpRight,
  Clock,
  GitCommitHorizontal,
  Info,
  Link2,
  Lock,
  Plus,
  RefreshCw,
  ShieldAlert,
  Unlink,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  ASSOCIATION_LEVELS,
  AssociationLevel,
  ChangeImpactApiError,
  ChangeSummaryDto,
  IncidentRelatedChangeDto,
  IncidentRelatedChangesResponseDto,
  associationTone,
  formatTemporalOffset,
  formatUtcTimestamp,
  getAssociationLabel,
  getChangeStatusLabel,
  getChangeTypeLabel,
  getTemporalPositionLabel,
  linkIncidentToChange,
  listChanges,
  listIncidentRelatedChanges,
  statusTone,
  temporalPositionTone,
  unlinkIncidentFromChange,
} from '../../services/changeImpactApiService';
import { StatusBadge } from '../ui/StatusBadge';

interface LiveIncidentRelatedChangesPanelProps {
  orgSlug: string;
  incidentId: string;
  onChanged?: () => Promise<void> | void;
}

const DEFAULT_WINDOW_HOURS = 24;

export const LiveIncidentRelatedChangesPanel: React.FC<
  LiveIncidentRelatedChangesPanelProps
> = ({ orgSlug, incidentId, onChanged }) => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  // Keep refs to avoid re-fetching when UiPreferencesContext re-creates helpers
  const tRef = useRef(t);
  tRef.current = t;
  const pushToastRef = useRef(pushToast);
  pushToastRef.current = pushToast;

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const reqSeqRef = useRef(0);
  const [page, setPage] = useState<number>(1);
  const [data, setData] = useState<IncidentRelatedChangesResponseDto | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Inline link-change picker (lazy-loaded only when user opens it)
  const [pickerOpen, setPickerOpen] = useState<boolean>(false);
  const [availableChanges, setAvailableChanges] = useState<ChangeSummaryDto[]>([]);
  const [pickerLoading, setPickerLoading] = useState<boolean>(false);
  const [pickerLoaded, setPickerLoaded] = useState<boolean>(false);
  const [pickerError, setPickerError] = useState<string | null>(null);
  const [selectedChangeId, setSelectedChangeId] = useState<string>('');
  const [relationshipLabel, setRelationshipLabel] = useState<AssociationLevel>(
    'potentially_related'
  );
  const [rationale, setRationale] = useState<string>('');

  const [mutatingId, setMutatingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const loadRelatedChanges = useCallback(
    async (targetPage = 1) => {
      const seq = ++reqSeqRef.current;
      setLoading(true);
      setErrorStatus(null);
      setErrorMessage(null);
      try {
        const res = await listIncidentRelatedChanges(
          orgSlug,
          incidentId,
          {
            include_candidates: true,
            include_analysis: false,
            window_hours: DEFAULT_WINDOW_HOURS,
            page: targetPage,
            page_size: 25,
          },
          clientOptions
        );
        if (seq !== reqSeqRef.current) return;
        setData(res);
        setPage(targetPage);
      } catch (err) {
        if (seq !== reqSeqRef.current) return;
        setData(null);
        if (err instanceof ChangeImpactApiError) {
          setErrorStatus(err.status);
          setErrorMessage(err.message);
        } else {
          setErrorStatus(null);
          setErrorMessage(
            err instanceof Error
              ? err.message
              : tRef.current(
                  'خطای غیرمنتظره در دریافت تغییرات مرتبط.',
                  'Unexpected error while loading related changes.'
                )
          );
        }
      } finally {
        if (seq === reqSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [orgSlug, incidentId, clientOptions]
  );

  useEffect(() => {
    setPickerOpen(false);
    setPickerLoaded(false);
    setAvailableChanges([]);
    setSelectedChangeId('');
    setRationale('');
    setActionError(null);
    void loadRelatedChanges(1);
  }, [loadRelatedChanges]);

  const loadPickerChanges = useCallback(async () => {
    setPickerLoading(true);
    setPickerError(null);
    try {
      const res = await listChanges(orgSlug, { page_size: 50 }, clientOptions);
      setAvailableChanges(res.results);
      setPickerLoaded(true);
    } catch (err) {
      setPickerError(
        err instanceof Error
          ? err.message
          : tRef.current(
              'امکان بارگذاری فهرست تغییرات برای انتخاب وجود نداشت.',
              'Unable to load change registry entries for selection.'
            )
      );
    } finally {
      setPickerLoading(false);
    }
  }, [orgSlug, clientOptions]);

  const handleTogglePicker = () => {
    const next = !pickerOpen;
    setPickerOpen(next);
    setActionError(null);
    if (next && !pickerLoaded && !pickerLoading) {
      void loadPickerChanges();
    }
  };

  const handleLinkSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedChangeId) return;
    setActionError(null);
    setMutatingId(selectedChangeId);
    try {
      await linkIncidentToChange(
        orgSlug,
        selectedChangeId,
        {
          incident_id: incidentId,
          relationship_label: relationshipLabel,
          rationale: rationale.trim(),
        },
        clientOptions
      );
      setSelectedChangeId('');
      setRationale('');
      setRelationshipLabel('potentially_related');
      setPickerOpen(false);
      pushToastRef.current(
        tRef.current(
          'تغییر با موفقیت به این رخداد متصل شد و در خط زمانی ثبت گردید.',
          'Change linked to incident and recorded on the timeline.'
        ),
        'success'
      );
      await loadRelatedChanges(1);
      if (onChanged) await onChanged();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      pushToastRef.current(msg, 'error');
    } finally {
      setMutatingId(null);
    }
  };

  const handleQuickLinkCandidate = async (candidate: IncidentRelatedChangeDto) => {
    setActionError(null);
    setMutatingId(candidate.id);
    try {
      await linkIncidentToChange(
        orgSlug,
        candidate.id,
        {
          incident_id: incidentId,
          relationship_label: 'temporally_correlated',
          rationale: '',
        },
        clientOptions
      );
      pushToastRef.current(
        tRef.current(
          'تغییر کاندیدا به رخداد متصل شد (برچسب غیرعلّی: همبستگی زمانی).',
          'Candidate change linked as temporally correlated (non-causal).'
        ),
        'success'
      );
      await loadRelatedChanges(page);
      if (onChanged) await onChanged();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      pushToastRef.current(msg, 'error');
    } finally {
      setMutatingId(null);
    }
  };

  const handleUnlink = async (item: IncidentRelatedChangeDto) => {
    setActionError(null);
    setMutatingId(item.id);
    try {
      await unlinkIncidentFromChange(orgSlug, item.id, incidentId, clientOptions);
      pushToastRef.current(
        tRef.current(
          'اتصال تغییر از رخداد حذف و در خط زمانی ممیزی ثبت شد.',
          'Change unlinked from incident and recorded on the timeline.'
        ),
        'success'
      );
      await loadRelatedChanges(page);
      if (onChanged) await onChanged();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      pushToastRef.current(msg, 'error');
    } finally {
      setMutatingId(null);
    }
  };

  const linkedIds = useMemo(
    () => new Set((data?.results ?? []).map((item) => item.id)),
    [data]
  );

  const selectableChanges = useMemo(
    () => availableChanges.filter((chg) => !linkedIds.has(chg.id)),
    [availableChanges, linkedIds]
  );

  const renderAnalysisStatus = (item: IncidentRelatedChangeDto) => {
    const latest = item.latest_analysis;
    if (!latest) {
      return (
        <span className="text-[11px] text-[var(--text-muted)]">
          {t('بدون تحلیل ثبت‌شده', 'No analysis snapshot')}
        </span>
      );
    }
    if (latest.redacted_for_scope) {
      return (
        <StatusBadge
          label={t('محدودشده بر اساس سطح دسترسی', 'Redacted for scope')}
          tone="warning"
        />
      );
    }
    const conf =
      latest.confidence_score !== null && latest.confidence_score !== undefined
        ? ` · ${Math.round(latest.confidence_score * 100)}%`
        : '';
    return (
      <StatusBadge
        label={`${getAssociationLabel(latest.association_level, t)}${conf}`}
        tone={associationTone(latest.association_level)}
      />
    );
  };

  const renderChangeRow = (
    item: IncidentRelatedChangeDto,
    variant: 'linked' | 'candidate'
  ) => {
    const detailUrl = `/org/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(item.id)}`;
    const isRowBusy = mutatingId === item.id;
    const offsetLabel = formatTemporalOffset(item.temporal_offset_minutes, t);

    return (
      <div
        key={`${variant}-${item.id}`}
        className="p-3.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2.5"
      >
        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <StatusBadge
                label={getTemporalPositionLabel(item.temporal_position, t)}
                tone={temporalPositionTone(item.temporal_position)}
              />
              {offsetLabel && (
                <span
                  dir="ltr"
                  className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums"
                >
                  ({offsetLabel})
                </span>
              )}
              {item.overlapped_incident_start && (
                <StatusBadge
                  label={t('هم‌پوشان با شروع رخداد', 'Overlapped start')}
                  tone="info"
                />
              )}
              <StatusBadge
                label={getChangeTypeLabel(item.change_type, t)}
                tone="neutral"
              />
              <StatusBadge
                label={getChangeStatusLabel(item.status, t)}
                tone={statusTone(item.status)}
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Link
                to={detailUrl}
                className="font-bold text-[var(--text-primary)] hover:text-emerald-600 dark:hover:text-emerald-400 hover:underline inline-flex items-center gap-1 break-words"
              >
                <span>{item.title}</span>
                <ArrowUpRight className="w-3 h-3 shrink-0" />
              </Link>
              {item.release_identifier && (
                <span
                  dir="ltr"
                  className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)]"
                >
                  {item.release_identifier}
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 shrink-0">
            <Link
              to={detailUrl}
              className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-emerald-500 font-semibold text-[11px] whitespace-nowrap"
            >
              {t('مشاهده تحلیل', 'Inspect Change')}
            </Link>
            {variant === 'linked' && item.can_unlink && (
              <button
                type="button"
                disabled={isRowBusy || mutatingId !== null}
                onClick={() => void handleUnlink(item)}
                aria-label={t(`قطع اتصال ${item.title}`, `Unlink change ${item.title}`)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300 font-bold text-[11px] cursor-pointer disabled:opacity-50 whitespace-nowrap"
              >
                <Unlink className="w-3 h-3" />
                <span>{t('قطع اتصال', 'Unlink')}</span>
              </button>
            )}
            {variant === 'candidate' && item.can_link && (
              <button
                type="button"
                disabled={isRowBusy || mutatingId !== null}
                onClick={() => void handleQuickLinkCandidate(item)}
                aria-label={t(`اتصال تغییر ${item.title}`, `Link change ${item.title}`)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-[11px] cursor-pointer disabled:opacity-50 whitespace-nowrap"
              >
                <Link2 className="w-3 h-3" />
                <span>{t('اتصال تغییر', 'Link Change')}</span>
              </button>
            )}
          </div>
        </div>

        {/* Services & environments */}
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          {item.affected_services.map((svc) => (
            <span
              key={svc.id}
              dir="ltr"
              className="px-2 py-0.5 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono text-[10px] text-[var(--text-secondary)]"
            >
              {svc.service_name}
              {svc.environment_name ? ` / ${svc.environment_name}` : ''}
            </span>
          ))}
          {item.hidden_services_count > 0 && (
            <span className="px-2 py-0.5 rounded bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200 font-mono text-[10px]">
              {t(
                `+${item.hidden_services_count} سرویس/محیط خارج از دسترسی`,
                `+${item.hidden_services_count} restricted target(s)`
              )}
            </span>
          )}
        </div>

        {/* Timestamp & analysis status */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-1.5 border-t border-[var(--border-subtle)] text-[11px]">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[var(--text-muted)]">
            <span className="inline-flex items-center gap-1 font-mono tabular-nums" dir="ltr">
              <Clock className="w-3 h-3 shrink-0" />
              {formatUtcTimestamp(item.started_at, lang)}
            </span>
            {variant === 'linked' && (
              <span className="text-[var(--text-secondary)]">
                {t('برچسب ارتباط:', 'Label:')}{' '}
                <strong className="font-semibold">
                  {getAssociationLabel(item.relationship_label, t)}
                </strong>
              </span>
            )}
            {variant === 'candidate' && (
              <span className="text-amber-700 dark:text-amber-300 font-semibold">
                {t(
                  'هم‌پوشانی زمانی — هنوز متصل یا تایید نشده',
                  'Temporal overlap only — not linked or verified'
                )}
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            <span className="text-[var(--text-muted)]">
              {t('تحلیل اثر:', 'Impact analysis:')}
            </span>
            {renderAnalysisStatus(item)}
          </div>
        </div>

        {variant === 'linked' && item.rationale && (
          <p className="text-[11px] text-[var(--text-secondary)] bg-[var(--bg-card)] border border-[var(--border-subtle)] rounded px-2.5 py-1.5 text-start">
            {item.rationale}
          </p>
        )}
      </div>
    );
  };

  return (
    <section
      aria-label={t('تغییرات مرتبط با رخداد', 'Related Changes')}
      className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3.5 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <GitCommitHorizontal className="w-4 h-4 text-emerald-500 shrink-0" />
          <h3 className="text-sm font-extrabold">
            {t('تغییرات مرتبط (Related Changes)', 'Related Changes')}
          </h3>
          {data && (
            <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
              ({data.count})
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          <button
            type="button"
            onClick={() => void loadRelatedChanges(page)}
            disabled={loading}
            aria-label={t('بازخوانی تغییرات مرتبط', 'Refresh related changes')}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-3 h-3 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بازخوانی', 'Refresh')}</span>
          </button>
          {data?.capabilities.can_link_any_change && (
            <button
              type="button"
              onClick={handleTogglePicker}
              className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer whitespace-nowrap"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>
                {pickerOpen
                  ? t('بستن فرم اتصال', 'Close Link Form')
                  : t('اتصال تغییر جدید', 'Link Existing Change')}
              </span>
            </button>
          )}
        </div>
      </div>

      {/* Loading */}
      {loading && (
        <div
          aria-busy="true"
          className="space-y-2.5"
        >
          <p className="text-[11px] text-[var(--text-muted)]">
            {t('در حال بارگذاری تغییرات مرتبط...', 'Loading related changes...')}
          </p>
          <div className="h-16 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] animate-pulse" />
        </div>
      )}

      {/* Error / Permission states (never fall back to demo fixtures) */}
      {!loading && errorMessage && (
        <div
          role={errorStatus === 403 ? 'status' : 'alert'}
          className={`p-3.5 rounded-lg border space-y-2 ${
            errorStatus === 403
              ? 'border-amber-500/35 bg-amber-500/10 text-amber-800 dark:text-amber-200'
              : 'border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300'
          }`}
        >
          <div className="flex items-start gap-2">
            {errorStatus === 403 ? (
              <Lock className="w-4 h-4 shrink-0 mt-0.5" />
            ) : (
              <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
            )}
            <div className="space-y-0.5 min-w-0">
              <p className="font-bold">
                {errorStatus === 403
                  ? t(
                      'دسترسی به تغییرات مرتبط مجاز نیست',
                      'Permission denied for related changes'
                    )
                  : errorStatus === 401
                  ? t(
                      'برای مشاهده تغییرات مرتبط احراز هویت لازم است',
                      'Authentication required to view related changes'
                    )
                  : errorStatus === 404
                  ? t(
                      'اطلاعات تغییرات مرتبط برای این رخداد در دسترس نیست',
                      'Related changes endpoint or incident record is unavailable'
                    )
                  : t(
                      'خطا در بارگذاری تغییرات مرتبط',
                      'Failed to load related changes'
                    )}
              </p>
              <p className="text-[11px] opacity-90 break-words">
                {errorStatus === 403
                  ? t(
                      'مشاهده تغییرات این محدوده نیازمند مجوز change.view است. سایر بخش‌های رخداد همچنان قابل مشاهده هستند.',
                      'Viewing changes for this scope requires change.view permission. The rest of this incident remains accessible.'
                    )
                  : errorMessage}
              </p>
            </div>
          </div>
          {errorStatus !== 403 && (
            <button
              type="button"
              onClick={() => void loadRelatedChanges(page)}
              className="px-3 py-1 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-primary)] font-bold cursor-pointer"
            >
              {t('تلاش مجدد', 'Retry')}
            </button>
          )}
        </div>
      )}

      {/* Loaded content */}
      {!loading && data && (
        <div className="space-y-3">
          {/* Non-causal epistemic reminder */}
          <div className="flex items-start gap-2 px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]">
            <Info className="w-3.5 h-3.5 text-sky-500 shrink-0 mt-0.5" />
            <span>
              {t(
                'نزدیکی زمانی یا اتصال دستی یک تغییر به این رخداد، اثبات علت ریشه‌ای نیست. پیش از نتیجه‌گیری، با تله‌متری، تفاوت نسخه، لاگ استقرار یا تریس مستقل راستی‌آزمایی کنید.',
                'Temporal proximity or explicit linking does not prove causation. Verify independently with telemetry, release diffs, traces, or rollback checks.'
              )}
            </span>
          </div>

          {!data.capabilities.org_is_operational && (
            <div className="flex items-center gap-2 px-3 py-2 rounded-lg border border-amber-500/35 bg-amber-500/10 text-[11px] text-amber-800 dark:text-amber-200 font-semibold">
              <Lock className="w-3.5 h-3.5 shrink-0" />
              <span>
                {t(
                  `این سازمان در وضعیت غیرعملیاتی (${data.capabilities.org_status}) است؛ اتصال یا قطع اتصال تغییر قفل شده و فقط نمای خواندنی فعال است.`,
                  `This organization is ${data.capabilities.org_status} (read-only); linking or unlinking changes is disabled.`
                )}
              </span>
            </div>
          )}

          {actionError && (
            <div
              role="alert"
              className="px-3 py-2 rounded-lg border border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300 text-[11px] font-semibold"
            >
              {actionError}
            </div>
          )}

          {/* Inline Link Existing Change Form */}
          {pickerOpen && data.capabilities.can_link_any_change && (
            <form
              onSubmit={handleLinkSubmit}
              className="p-3.5 rounded-lg border border-emerald-500/35 bg-[var(--bg-surface)] space-y-2.5"
            >
              <p className="font-bold text-[var(--text-primary)]">
                {t('اتصال یک تغییر ثبت‌شده به این رخداد', 'Link a Recorded Change to This Incident')}
              </p>
              {pickerLoading ? (
                <p className="text-[11px] text-[var(--text-muted)]">
                  {t('در حال بارگذاری فهرست تغییرات...', 'Loading change registry...')}
                </p>
              ) : pickerError ? (
                <p className="text-[11px] text-rose-600 dark:text-rose-400">{pickerError}</p>
              ) : (
                <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
                  <select
                    aria-label={t('انتخاب تغییر برای اتصال', 'Select change to link')}
                    value={selectedChangeId}
                    onChange={(e) => setSelectedChangeId(e.target.value)}
                    className="sm:col-span-5 px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-semibold"
                  >
                    <option value="">
                      {selectableChanges.length === 0
                        ? t('تغییر قابل اتصال دیگری یافت نشد', 'No unlinked changes available')
                        : t('یک تغییر را انتخاب کنید...', 'Choose a change...')}
                    </option>
                    {selectableChanges.map((chg) => (
                      <option key={chg.id} value={chg.id}>
                        {chg.title} ({getChangeTypeLabel(chg.change_type, t)})
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label={t('برچسب غیرعلّی ارتباط', 'Relationship label')}
                    value={relationshipLabel}
                    onChange={(e) => setRelationshipLabel(e.target.value as AssociationLevel)}
                    className="sm:col-span-4 px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-semibold"
                  >
                    {ASSOCIATION_LEVELS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {t(opt.fa, opt.en)}
                      </option>
                    ))}
                  </select>
                  <button
                    type="submit"
                    disabled={!selectedChangeId || mutatingId !== null}
                    className="sm:col-span-3 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50 whitespace-nowrap"
                  >
                    {t('ثبت اتصال', 'Save Link')}
                  </button>
                  <input
                    value={rationale}
                    maxLength={2000}
                    onChange={(e) => setRationale(e.target.value)}
                    placeholder={t(
                      'توضیح یا دلیل بررسی (اختیاری)...',
                      'Investigation rationale or note (optional)...'
                    )}
                    className="sm:col-span-12 px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                  />
                </div>
              )}
            </form>
          )}

          {/* Explicitly linked changes */}
          {data.results.length > 0 ? (
            <div className="space-y-2">
              {data.results.map((item) => renderChangeRow(item, 'linked'))}
            </div>
          ) : data.candidate_changes.length === 0 ? (
            <div className="p-5 rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] text-center space-y-1.5">
              <p className="font-bold text-[var(--text-primary)]">
                {t('هیچ تغییر مرتبطی ثبت نشده است', 'No related changes linked or detected')}
              </p>
              <p className="text-[11px] text-[var(--text-muted)]">
                {t(
                  `هیچ تغییری به این رخداد متصل نشده و در بازه ±${data.window_hours} ساعته سرویس‌های متاثر نیز تغییر قابل مشاهده‌ای یافت نشد.`,
                  `No changes are linked to this incident and no visible changes fell within ±${data.window_hours}h for its affected services.`
                )}
              </p>
            </div>
          ) : (
            <p className="text-[11px] text-[var(--text-muted)]">
              {t(
                'هنوز تغییری به‌صورت دستی متصل نشده است. تغییرات هم‌پوشان در بازه زمانی را در پایین بررسی کنید.',
                'No changes are explicitly linked yet. Review window-detected overlapping changes below.'
              )}
            </p>
          )}

          {/* Pagination for linked changes */}
          {(data.previous || data.next) && (
            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={!data.previous || loading}
                onClick={() => void loadRelatedChanges(Math.max(1, page - 1))}
                className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold cursor-pointer disabled:opacity-50"
              >
                {t('قبلی', 'Previous')}
              </button>
              <span className="font-mono text-[11px] text-[var(--text-muted)]">
                {t(`صفحه ${page}`, `Page ${page}`)}
              </span>
              <button
                type="button"
                disabled={!data.next || loading}
                onClick={() => void loadRelatedChanges(page + 1)}
                className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold cursor-pointer disabled:opacity-50"
              >
                {t('بعدی', 'Next')}
              </button>
            </div>
          )}

          {/* Window-detected candidates (explicitly separated) */}
          {data.candidate_changes.length > 0 && (
            <div className="pt-3 border-t border-[var(--border-subtle)] space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="font-extrabold text-[var(--text-secondary)] flex items-center gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5 text-amber-500 shrink-0" />
                  <span>
                    {t(
                      `کاندیداهای هم‌پوشان زمانی (±${data.window_hours}h — متصل‌نشده)`,
                      `Window-Detected Candidates (±${data.window_hours}h — Unlinked)`
                    )}
                  </span>
                </h4>
                <span className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                  {data.candidate_changes.length}
                </span>
              </div>
              <div className="space-y-2">
                {data.candidate_changes.map((candidate) =>
                  renderChangeRow(candidate, 'candidate')
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
};
