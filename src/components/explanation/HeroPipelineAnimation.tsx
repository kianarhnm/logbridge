/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useEffect, useId, useState } from 'react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  Activity,
  ArrowDown,
  BookCheck,
  Database,
  GitBranch,
  Layers,
  Pause,
  Play,
  Server,
  ShieldCheck,
  UserCheck,
} from 'lucide-react';

export interface PipelineStage {
  id: string;
  order: number;
  title: { fa: string; en: string };
  subtitle: { fa: string; en: string };
  detail: { fa: string; en: string };
  zone: 'intake' | 'analysis' | 'governance';
  icon: React.ComponentType<{ className?: string }>;
  isGate?: boolean;
  desktopOrderClass: string;
}

const PIPELINE_STAGES: PipelineStage[] = [
  {
    id: 'sources',
    order: 1,
    title: { fa: 'منابع داده', en: 'Data Sources' },
    subtitle: {
      fa: 'سرویس‌ها، سرورها، دیتابیس و شبکه',
      en: 'Apps, servers, databases & network',
    },
    detail: {
      fa: 'لاگ‌ها، متریک‌ها و هشدارهای ابزارهای پایش فعلی سازمان (Sentry، Prometheus، Zabbix) بدون تغییر زیرساخت جمع‌آوری می‌شوند.',
      en: 'Existing monitoring signals from applications, hosts, databases, and tools like Sentry, Prometheus, and Zabbix enter the pipeline.',
    },
    zone: 'intake',
    icon: Server,
    desktopOrderClass: 'sm:order-1',
  },
  {
    id: 'ingestion',
    order: 2,
    title: { fa: 'دریافت و نرمال‌سازی تله‌متری', en: 'Telemetry Ingestion' },
    subtitle: {
      fa: 'یکسان‌سازی OTLP و وب‌هوک‌ها',
      en: 'OTLP & webhook normalization',
    },
    detail: {
      fa: 'داده‌های پراکنده با استاندارد OpenTelemetry و وب‌هوک‌های امن ساختاریافته، زمان‌بندی یکسان و در ۶ ماژول فنی دسته‌بندی می‌شوند.',
      en: 'Incoming telemetry is validated, timestamped, normalized via OTLP/webhooks, and classified across 6 canonical operational modules.',
    },
    zone: 'intake',
    icon: Layers,
    desktopOrderClass: 'sm:order-2',
  },
  {
    id: 'detection',
    order: 3,
    title: { fa: 'تشخیص و تحلیل', en: 'Detection & Analysis' },
    subtitle: {
      fa: 'ارزیابی آستانه‌ها، SLO و خط‌مشی‌ها',
      en: 'Anomaly, SLO & policy checks',
    },
    detail: {
      fa: 'قوانین خط‌مشی، بودجه خطای SLO و پنجره‌های زمانی لغزان به‌صورت پیوسته ناهنجاری‌ها را پیش از تشدید خطا شناسایی می‌کنند.',
      en: 'Policy rules, SLO burn-rate checks, and sliding aggregation windows filter transient noise and detect genuine operational regressions.',
    },
    zone: 'analysis',
    icon: Activity,
    desktopOrderClass: 'sm:order-3',
  },
  {
    id: 'correlation',
    order: 4,
    title: { fa: 'همبسته‌سازی رخداد و RCA', en: 'Incident Correlation & RCA' },
    subtitle: {
      fa: 'گراف وابستگی و کاندیدای ریشه‌ای',
      en: 'Dependency graph & root-cause cues',
    },
    detail: {
      fa: 'هشدارهای مرتبط در قالب یک رخداد یکپارچه تجمیع شده و با تکیه بر نقشه وابستگی سرویس‌ها، ریشه‌یابی اولیه (RCA) انجام می‌شود.',
      en: 'Related alerts consolidate into a single incident record enriched with upstream/downstream dependency topology and root-cause candidates.',
    },
    zone: 'analysis',
    icon: GitBranch,
    desktopOrderClass: 'sm:order-6',
  },
  {
    id: 'human_review',
    order: 5,
    title: { fa: 'تأیید انسانی و همکاری متخصص', en: 'Human Review & Expert Collaboration' },
    subtitle: {
      fa: 'پالایش اسرار، تأیید مدیر و اتاق امن',
      en: 'Secret redaction gate & scoped room',
    },
    detail: {
      fa: 'اسرار و IPهای داخلی پالایش می‌شوند و انتشار پرونده منوط به «تأیید انسانی» مدیر سازمان است؛ سپس متخصص تاییدشده در اتاق ایزوله همکاری می‌کند.',
      en: 'Sensitive credentials are masked and sharing strictly awaits Human Approval before a vetted specialist joins an isolated collaboration room.',
    },
    zone: 'governance',
    icon: UserCheck,
    isGate: true,
    desktopOrderClass: 'sm:order-5',
  },
  {
    id: 'resolution',
    order: 6,
    title: { fa: 'حل مسئله و ثبت دانش', en: 'Resolution & Knowledge Capture' },
    subtitle: {
      fa: 'تأیید رفع خطا و آرشیو راهنمای عملیات',
      en: 'Verified fix & runbook archive',
    },
    detail: {
      fa: 'راه‌حل نهایی با تأیید تیم سازمان بسته شده و گزارش ریشه‌یابی به‌عنوان راهنمای عملیات (Runbook) در پایگاه دانش سازمانی ماندگار می‌شود.',
      en: 'Once verified by the organization, the remediation report is archived into the organizational Knowledge Base as a reusable runbook.',
    },
    zone: 'governance',
    icon: BookCheck,
    desktopOrderClass: 'sm:order-4',
  },
];

const SOURCE_CHIPS = [
  { fa: 'اپلیکیشن و API', en: 'Apps & APIs' },
  { fa: 'دیتابیس', en: 'Databases' },
  { fa: 'سرور و کانتینر', en: 'Infra & Hosts' },
  { fa: 'شبکه و امنیت', en: 'Net & Sec' },
];

export const HeroPipelineAnimation: React.FC = () => {
  const { lang, t } = useUiPreferences();
  const uid = useId().replace(/:/g, '');

  const [prefersReducedMotion, setPrefersReducedMotion] = useState(false);
  const [userPaused, setUserPaused] = useState(false);
  const [selectedId, setSelectedId] = useState<string>('human_review');
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return;
    }
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    setPrefersReducedMotion(mq.matches);
    const onChange = (event: MediaQueryListEvent) => {
      setPrefersReducedMotion(event.matches);
    };
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  const isAnimating = !prefersReducedMotion && !userPaused;
  const activeStage =
    PIPELINE_STAGES.find((s) => s.id === (hoveredId || selectedId)) || PIPELINE_STAGES[4];

  const mainPathId = `lb-hero-flow-${uid}`;
  const arrowId = `lb-hero-arrow-${uid}`;
  const gradId = `lb-hero-grad-${uid}`;

  // Continuous serpentine flow connecting centers of the 3x2 grid:
  // Top row: (110, 92) -> (340, 92) -> (570, 92)
  // Smooth right-edge U-turn: (570, 92) -> (632, 92) -> (632, 268) -> (570, 268)
  // Bottom row: (570, 268) -> (340, 268) -> (110, 268)
  const continuousPath =
    'M 110 92 L 340 92 L 570 92 C 632 92 632 268 570 268 L 340 268 L 110 268';

  return (
    <figure
      aria-label={t(
        'نمودار جریان پیوسته عملیاتی LogBridge از منابع داده تا ثبت دانش',
        'LogBridge end-to-end operational flow from data sources to knowledge capture'
      )}
      className="relative rounded-3xl border border-[var(--border-subtle)] bg-[var(--bg-card)]/95 p-4 sm:p-6 shadow-[var(--shadow-card)] overflow-hidden"
    >
      {/* Subtle architectural dot matrix background (pure CSS gradient, no telemetry clutter) */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-[0.22] dark:opacity-[0.16]"
        style={{
          backgroundImage: 'radial-gradient(var(--border-strong) 1px, transparent 1px)',
          backgroundSize: '20px 20px',
        }}
      />

      {/* Minimal Header Caption + Motion Control */}
      <div className="relative z-10 flex flex-wrap items-center justify-between gap-2 pb-4 mb-4 border-b border-[var(--border-subtle)]">
        <div className="space-y-0.5">
          <figcaption className="text-xs sm:text-sm font-bold text-[var(--text-primary)]">
            {t('مسیر پیوسته داده، تحلیل و تصمیم انسانی', 'Continuous Operational & Decision Flow')}
          </figcaption>
          <p className="text-[11px] text-[var(--text-muted)]">
            {t(
              'هر گره را انتخاب کنید تا نقش آن در تبدیل تله‌متری خام به دانش تاییدشده را ببینید',
              'Select any stage to trace how raw telemetry becomes verified organizational knowledge'
            )}
          </p>
        </div>

        <button
          type="button"
          onClick={() => setUserPaused((prev) => !prev)}
          disabled={prefersReducedMotion}
          aria-pressed={!isAnimating}
          className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500/60 text-[11px] font-semibold text-[var(--text-secondary)] disabled:opacity-60 transition cursor-pointer"
        >
          {isAnimating ? <Pause className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" /> : <Play className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />}
          <span>
            {prefersReducedMotion
              ? t('حالت ایستا (کاهش حرکت)', 'Static (Reduced Motion)')
              : isAnimating
              ? t('توقف جریان', 'Pause Flow')
              : t('پخش جریان', 'Resume Flow')}
          </span>
        </button>
      </div>

      {/* Converging Source Inputs Strip */}
      <div className="relative z-10 mb-3 flex flex-wrap items-center gap-1.5 text-[11px]">
        <span className="inline-flex items-center gap-1 font-semibold text-[var(--text-secondary)] me-1">
          <Database className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
          <span>{t('ورودی سیستم‌ها:', 'Incoming streams:')}</span>
        </span>
        {SOURCE_CHIPS.map((chip) => (
          <span
            key={chip.en}
            className="px-2 py-0.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]/80 text-[var(--text-secondary)] font-medium"
          >
            {chip[lang]}
          </span>
        ))}
      </div>

      {/* Main Responsive Operational Pipeline Canvas */}
      <div className="relative z-10">
        {/* Desktop & Tablet Continuous SVG Flow Backdrop (mirrored cleanly in RTL via rtl:-scale-x-100) */}
        <svg
          viewBox="0 0 680 360"
          preserveAspectRatio="none"
          aria-hidden="true"
          className="hidden sm:block pointer-events-none absolute inset-0 w-full h-full rtl:-scale-x-100"
        >
          <defs>
            <linearGradient id={gradId} x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#0284c7" stopOpacity="0.55" />
              <stop offset="50%" stopColor="#159B69" stopOpacity="0.85" />
              <stop offset="82%" stopColor="#d97706" stopOpacity="0.9" />
              <stop offset="100%" stopColor="#10b981" stopOpacity="0.95" />
            </linearGradient>
            <marker
              id={arrowId}
              viewBox="0 0 10 10"
              refX="7"
              refY="5"
              markerWidth="5.5"
              markerHeight="5.5"
              orient="auto"
            >
              <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="#159B69" />
            </marker>
          </defs>

          {/* Base Structural Rail */}
          <path
            id={mainPathId}
            d={continuousPath}
            fill="none"
            stroke={`url(#${gradId})`}
            strokeWidth="2.5"
            strokeLinecap="round"
            markerEnd={`url(#${arrowId})`}
          />

          {/* Directional Mid-Segment Arrows (Static Clear Guidance even when paused) */}
          <path d="M 220 88 L 228 92 L 220 96" fill="none" stroke="#159B69" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          <path d="M 450 88 L 458 92 L 450 96" fill="none" stroke="#159B69" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          <path d="M 460 264 L 452 268 L 460 272" fill="none" stroke="#d97706" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          <path d="M 230 264 L 222 268 L 230 272" fill="none" stroke="#10b981" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />

          {/* Animated Dashed Stream Overlay (Honors CSS reduced-motion + React pause) */}
          {isAnimating && (
            <path
              d={continuousPath}
              fill="none"
              stroke="#34d399"
              strokeWidth="2.5"
              strokeLinecap="round"
              className="flow-stream-line opacity-80"
            />
          )}

          {/* Smooth Flowing Data Packets along the Exact Operational Path */}
          {isAnimating ? (
            <>
              <circle r="4.5" fill="#24B982">
                <animateMotion dur="7.5s" repeatCount="indefinite" begin="0s">
                  <mpath href={`#${mainPathId}`} />
                </animateMotion>
              </circle>
              <circle r="4" fill="#38bdf8">
                <animateMotion dur="7.5s" repeatCount="indefinite" begin="2.5s">
                  <mpath href={`#${mainPathId}`} />
                </animateMotion>
              </circle>
              <circle r="4" fill="#f59e0b">
                <animateMotion dur="7.5s" repeatCount="indefinite" begin="5s">
                  <mpath href={`#${mainPathId}`} />
                </animateMotion>
              </circle>
            </>
          ) : (
            /* Static fallback markers when paused or prefers-reduced-motion */
            <>
              <circle cx="224" cy="92" r="3.5" fill="#159B69" />
              <circle cx="454" cy="92" r="3.5" fill="#159B69" />
              <circle cx="616" cy="180" r="3.5" fill="#159B69" />
              <circle cx="456" cy="268" r="3.5" fill="#d97706" />
              <circle cx="226" cy="268" r="3.5" fill="#10b981" />
            </>
          )}
        </svg>

        {/* 6 Interactive Pipeline Stage Nodes (DOM order 1..6; sm:order places S-curve smoothly) */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 sm:gap-5 relative z-10">
          {PIPELINE_STAGES.map((stage, idx) => {
            const Icon = stage.icon;
            const isActive = activeStage.id === stage.id;
            const isGate = Boolean(stage.isGate);

            const accentClasses = isGate
              ? isActive
                ? 'border-amber-500 bg-amber-50 dark:bg-[#2e2414] ring-2 ring-amber-500/30'
                : 'border-amber-500/50 bg-[var(--bg-elevated)] hover:border-amber-500'
              : stage.zone === 'intake'
              ? isActive
                ? 'border-sky-500 bg-sky-50 dark:bg-[#142533] ring-2 ring-sky-500/25'
                : 'border-[var(--border-strong)]/70 bg-[var(--bg-elevated)] hover:border-sky-500/70'
              : isActive
              ? 'border-emerald-500 bg-emerald-50 dark:bg-[#122b23] ring-2 ring-emerald-500/25'
              : 'border-[var(--border-strong)]/70 bg-[var(--bg-elevated)] hover:border-emerald-500/70';

            return (
              <React.Fragment key={stage.id}>
                <button
                  type="button"
                  onClick={() => setSelectedId(stage.id)}
                  onMouseEnter={() => setHoveredId(stage.id)}
                  onMouseLeave={() => setHoveredId(null)}
                  onFocus={() => setSelectedId(stage.id)}
                  aria-current={isActive ? 'step' : undefined}
                  className={`${stage.desktopOrderClass} group relative text-start p-3.5 sm:p-4 rounded-2xl border transition-all cursor-pointer flex flex-col justify-between gap-2.5 min-h-[116px] sm:min-h-[144px] shadow-xs ${accentClasses}`}
                >
                  <div className="flex items-center justify-between gap-2 w-full">
                    <div
                      className={`w-8 h-8 rounded-xl flex items-center justify-center shrink-0 ${
                        isGate
                          ? 'bg-amber-500/18 text-amber-700 dark:text-amber-300'
                          : stage.zone === 'intake'
                          ? 'bg-sky-500/15 text-sky-700 dark:text-sky-300'
                          : 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                      }`}
                    >
                      <Icon className="w-4 h-4" />
                    </div>

                    <span className="font-mono text-[11px] font-bold text-[var(--text-muted)] tabular-nums">
                      0{stage.order}
                    </span>
                  </div>

                  <div className="space-y-1">
                    {isGate && (
                      <span className="inline-flex items-center gap-1 text-[10px] font-bold text-amber-700 dark:text-amber-300">
                        <ShieldCheck className="w-3 h-3" />
                        <span>{t('تأیید انسانی الزامی', 'Human Gate Required')}</span>
                      </span>
                    )}
                    <h3 className="text-xs sm:text-[13px] font-bold text-[var(--text-primary)] leading-snug">
                      {stage.title[lang]}
                    </h3>
                    <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed">
                      {stage.subtitle[lang]}
                    </p>
                  </div>
                </button>

                {/* Vertical Directional Connector on Mobile (< sm) */}
                {idx < PIPELINE_STAGES.length - 1 && (
                  <div
                    aria-hidden="true"
                    className="sm:hidden flex items-center justify-center -my-1.5 text-emerald-600 dark:text-emerald-400"
                  >
                    <ArrowDown className="w-4 h-4" />
                  </div>
                )}
              </React.Fragment>
            );
          })}
        </div>
      </div>

      {/* Concise Contextual Stage Readout Strip (No fake metrics, explains selected stage) */}
      <div className="relative z-10 mt-4 pt-3.5 border-t border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
        <div className="flex items-start gap-2.5">
          <span className="font-mono text-[11px] font-bold px-2 py-0.5 rounded-md bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 tabular-nums shrink-0 mt-0.5">
            0{activeStage.order}
          </span>
          <div className="space-y-0.5">
            <span className="text-xs font-bold text-[var(--text-primary)] block">
              {activeStage.title[lang]}
            </span>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
              {activeStage.detail[lang]}
            </p>
          </div>
        </div>
      </div>
    </figure>
  );
};
