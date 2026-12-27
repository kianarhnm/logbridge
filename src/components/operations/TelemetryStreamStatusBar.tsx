/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { AlertTriangle, Clock, Pause, Play, Radio, RefreshCw, WifiOff } from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import type { TelemetryStreamStatus } from '../../hooks/useAdaptiveLogTail';
import type {
  LogStreamDataCompleteness,
  LogStreamFreshnessDto,
  LogStreamRetrievalWindowDto,
  LogStreamTailState,
} from '../../services/otelApiService';

interface TelemetryStreamStatusBarProps {
  status: TelemetryStreamStatus;
  freshness: LogStreamFreshnessDto | null;
  visibleCount: number;
  maxEvents: number;
  lastUpdatedAt: string | null;
  retryInSeconds: number | null;
  isHidden: boolean;
  isPaused: boolean;
  loading: boolean;
  deliveryNote?: string;
  truncated?: boolean;
  tailTruncated?: boolean;
  tailState?: LogStreamTailState | null;
  backlogRemaining?: boolean;
  scanBudgetExhausted?: boolean;
  cursorExpiredReset?: boolean;
  scanLimit?: number | null;
  dataCompleteness?: LogStreamDataCompleteness | null;
  retrievalWindow?: LogStreamRetrievalWindowDto | null;
  requestId?: string | null;
  isStale?: boolean;
  currentPollIntervalMs?: number;
  onTogglePause: () => void;
  onRefresh: () => void;
}

const STATUS_STYLE: Record<
  TelemetryStreamStatus,
  { badge: string; dot: string; labelEn: string; labelFa: string }
> = {
  live: {
    badge: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
    dot: 'bg-emerald-500 animate-pulse',
    labelEn: 'Live',
    labelFa: 'زنده',
  },
  delayed: {
    badge: 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300',
    dot: 'bg-amber-500',
    labelEn: 'Delayed',
    labelFa: 'با تأخیر',
  },
  no_data: {
    badge: 'border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]',
    dot: 'bg-[var(--text-muted)]',
    labelEn: 'No Data',
    labelFa: 'بدون داده',
  },
  disconnected: {
    badge: 'border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300',
    dot: 'bg-rose-500',
    labelEn: 'Disconnected',
    labelFa: 'قطع ارتباط',
  },
  paused: {
    badge: 'border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300',
    dot: 'bg-sky-500',
    labelEn: 'Paused',
    labelFa: 'متوقف',
  },
};

function formatClock(iso: string | null): string {
  if (!iso) return '—';
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return '—';
  return new Date(parsed).toISOString().slice(11, 19) + 'Z';
}

export const TelemetryStreamStatusBar: React.FC<TelemetryStreamStatusBarProps> = ({
  status,
  freshness,
  visibleCount,
  maxEvents,
  lastUpdatedAt,
  retryInSeconds,
  isHidden,
  isPaused,
  loading,
  deliveryNote,
  truncated = false,
  tailTruncated = false,
  tailState = null,
  backlogRemaining = false,
  scanBudgetExhausted = false,
  cursorExpiredReset = false,
  scanLimit = null,
  dataCompleteness = null,
  retrievalWindow = null,
  requestId = null,
  isStale = false,
  currentPollIntervalMs,
  onTogglePause,
  onRefresh,
}) => {
  const { t } = useUiPreferences();
  const cfg = STATUS_STYLE[status];
  const pollSeconds =
    typeof currentPollIntervalMs === 'number' && currentPollIntervalMs > 0
      ? Math.round(currentPollIntervalMs / 1000)
      : null;

  return (
    <div
      role="status"
      aria-live="polite"
      className="px-3.5 py-2.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2.5 text-[11px]"
    >
      <div className="flex flex-wrap items-center gap-2.5">
        <span
          className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md border font-mono font-bold uppercase ${cfg.badge}`}
        >
          <span className={`w-1.5 h-1.5 rounded-full ${cfg.dot}`} aria-hidden="true" />
          {status === 'disconnected' ? (
            <WifiOff className="w-3 h-3" aria-hidden="true" />
          ) : status === 'delayed' ? (
            <Clock className="w-3 h-3" aria-hidden="true" />
          ) : (
            <Radio className="w-3 h-3" aria-hidden="true" />
          )}
          <span>{t(cfg.labelFa, cfg.labelEn)}</span>
        </span>

        <span className="font-mono tabular-nums text-[var(--text-secondary)]">
          {visibleCount}/{maxEvents} {t('رویداد', 'events')}
        </span>

        {freshness && freshness.ingestion_lag_seconds !== null && (
          <span className="font-mono tabular-nums text-[var(--text-muted)]">
            {t('تأخیر دریافت:', 'lag:')} {freshness.ingestion_lag_seconds}s
          </span>
        )}

        <span className="font-mono tabular-nums text-[var(--text-muted)]">
          {t('آخرین همگام‌سازی:', 'synced:')} {formatClock(lastUpdatedAt)}
        </span>

        {pollSeconds !== null && !isPaused && !isHidden && status !== 'disconnected' && (
          <span className="font-mono tabular-nums text-[var(--text-muted)]">
            {t('بازه:', 'poll:')} {pollSeconds}s
          </span>
        )}

        {retrievalWindow && retrievalWindow.overlap_seconds > 0 && (
          <span className="font-mono tabular-nums text-[var(--text-muted)]">
            {t('هم‌پوشانی:', 'overlap:')} {retrievalWindow.overlap_seconds}s
          </span>
        )}

        {scanLimit !== null && (truncated || dataCompleteness === 'partial') && (
          <span className="font-mono tabular-nums text-[var(--text-muted)]">
            {t('سقف اسکن:', 'limit:')} {scanLimit}
          </span>
        )}

        {scanBudgetExhausted || tailState === 'scan_limit_reached' ? (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300 font-mono font-bold">
            <AlertTriangle className="w-3 h-3" aria-hidden="true" />
            <span>
              {t('سقف اسکن پر شد — ادامه خودکار', 'Scan budget reached — resuming')}
            </span>
          </span>
        ) : backlogRemaining || tailState === 'backlog_detected' || tailState === 'backlog_paging' ? (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300 font-mono font-bold">
            <RefreshCw className="w-3 h-3 animate-spin" aria-hidden="true" />
            <span>
              {t('در حال بازیابی صف رویدادها', 'Recovering backlog')}
            </span>
          </span>
        ) : tailTruncated ? (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300 font-mono font-bold">
            <AlertTriangle className="w-3 h-3" aria-hidden="true" />
            <span>
              {t('دسته زنده بریده شد (افزایش حجم)', 'Tail truncated (burst > limit)')}
            </span>
          </span>
        ) : null}

        {tailState === 'late_arrival_recovery' && !backlogRemaining && (
          <span className="font-mono text-sky-700 dark:text-sky-300">
            {t('(بررسی رویدادهای دیررس)', '(late-arrival check)')}
          </span>
        )}

        {cursorExpiredReset && (
          <span className="font-mono text-amber-700 dark:text-amber-300">
            {t('(مکان‌نما نامعتبر/منقضی — بازنشانی شد)', '(cursor expired/invalid — reset)')}
          </span>
        )}

        {isStale && status !== 'delayed' && (
          <span className="font-mono text-amber-700 dark:text-amber-300">
            {t('(داده‌های قبلی — کهنه)', '(stale cached view)')}
          </span>
        )}

        {requestId && (
          <span
            dir="ltr"
            title={requestId}
            className="hidden lg:inline font-mono text-[10px] text-[var(--text-muted)]"
          >
            req:{requestId.slice(0, 12)}
          </span>
        )}

        {isHidden && !isPaused && (
          <span className="font-mono text-amber-700 dark:text-amber-300">
            {t('(تب مرورگر پنهان — متوقف)', '(tab hidden — idle)')}
          </span>
        )}

        {status === 'disconnected' && retryInSeconds !== null && (
          <span className="font-mono tabular-nums text-rose-700 dark:text-rose-300">
            {t(`تلاش مجدد تا ${retryInSeconds}s`, `retry in ${retryInSeconds}s`)}
          </span>
        )}

        {deliveryNote && (
          <span className="hidden xl:inline text-[10px] text-[var(--text-muted)]">
            {t(
              'تحویل حداقل‌یک‌باره محدود (حذف تکراری با ID)',
              'bounded at-least-once · deduplicated by ID'
            )}
          </span>
        )}
      </div>

      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onTogglePause}
          aria-pressed={isPaused}
          aria-label={isPaused ? t('ادامه جریان زنده لاگ', 'Resume live log tail') : t('توقف جریان زنده لاگ', 'Pause live log tail')}
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold cursor-pointer hover:border-emerald-500 whitespace-nowrap"
        >
          {isPaused ? (
            <>
              <Play className="w-3 h-3 text-emerald-500" aria-hidden="true" />
              <span>{t('ادامه', 'Resume')}</span>
            </>
          ) : (
            <>
              <Pause className="w-3 h-3 text-amber-500" aria-hidden="true" />
              <span>{t('توقف', 'Pause')}</span>
            </>
          )}
        </button>

        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          aria-label={t('بروزرسانی دستی لاگ‌ها', 'Refresh logs now')}
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold cursor-pointer hover:border-emerald-500 whitespace-nowrap disabled:opacity-50"
        >
          <RefreshCw className={`w-3 h-3 ${loading ? 'animate-spin' : ''}`} aria-hidden="true" />
          <span>{t('بروزرسانی', 'Refresh')}</span>
        </button>
      </div>
    </div>
  );
};
