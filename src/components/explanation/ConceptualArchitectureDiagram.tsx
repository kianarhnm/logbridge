/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  ArrowDown,
  ArrowRight,
  Bell,
  BookOpen,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Cpu,
  KeyRound,
  Layers,
  Lock,
  Search,
  Server,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  UserCheck,
  Users,
} from 'lucide-react';

interface StageMeta {
  id: string;
  order: number;
  title: { fa: string; en: string };
  shortRole: { fa: string; en: string };
  zone: 'private' | 'boundary' | 'collaboration';
  isGate?: boolean;
  icon: React.ComponentType<{ className?: string }>;
  description: { fa: string; en: string };
  dataHandled: { fa: string; en: string };
  gateMeta?: {
    approver: { fa: string; en: string };
    artifact: { fa: string; en: string };
    invariant: { fa: string; en: string };
  };
}

const STAGES: StageMeta[] = [
  {
    id: 'sources',
    order: 1,
    title: { fa: '۱. منابع سازمان', en: '1. Org Sources' },
    shortRole: { fa: 'زیرساخت و ابزارهای پایش', en: 'Infra & monitoring sources' },
    zone: 'private',
    icon: Server,
    description: {
      fa: 'سرورهای لینوکس، کانتینرها، اپلیکیشن‌ها، شبکه، پایگاه‌های داده و ابزارهای پایش موجود سازمان (Sentry، Zabbix، Prometheus).',
      en: 'Linux hosts, containers, applications, network devices, databases, and existing monitoring tools (Sentry, Zabbix, Prometheus).',
    },
    dataHandled: {
      fa: 'لاگ‌های خام، متریک‌های کارایی و ردیابی خطاها (حاوی IP داخلی و اسرار)',
      en: 'Raw logs, performance metrics, and exception traces (contains internal IPs & secrets)',
    },
  },
  {
    id: 'ingestion',
    order: 2,
    title: { fa: '۲. دریافت لاگ', en: '2. Log Ingestion' },
    shortRole: { fa: 'استانداردسازی OTLP و وب‌هوک', en: 'OTLP & webhook normalization' },
    zone: 'private',
    icon: Layers,
    description: {
      fa: 'دریافت پیوسته تله‌متری از طریق OTLP، وب‌هوک یا Syslog و نرمال‌سازی با برچسب زمانی UTC و شناسه ردیابی.',
      en: 'Continuous telemetry intake via OTLP, webhooks, or Syslog with UTC timestamp normalization and trace IDs.',
    },
    dataHandled: {
      fa: 'رکوردهای ساختاریافته با برچسب سرویس و Trace ID یکتا',
      en: 'Structured telemetry envelopes stamped with service and trace identifiers',
    },
  },
  {
    id: 'classification',
    order: 3,
    title: { fa: '۳. طبقه‌بندی دامنه‌ها', en: '3. Classification' },
    shortRole: { fa: 'تفکیک در ۶ ماژول تخصصی', en: '6-module domain routing' },
    zone: 'private',
    icon: Cpu,
    description: {
      fa: 'مسیر‌دهی رویدادها به ۶ ماژول عملیاتی: نرم‌افزار، زیرساخت، پایگاه داده، شبکه، امنیت و ذخیره‌سازی/پشتیبان‌گیری.',
      en: 'Routes telemetry into 6 operational modules: Software, Infrastructure, Database, Network, Security, and Storage & Backup.',
    },
    dataHandled: {
      fa: 'برچسب‌های دامنه‌ای برای اعمال ایزوله‌سازی RBAC میان تیم‌های فنی',
      en: 'Domain-scoped labels enforcing tenant RBAC visibility for engineering operators',
    },
  },
  {
    id: 'analysis',
    order: 4,
    title: { fa: '۴. تحلیل رویدادها', en: '4. Event Analysis' },
    shortRole: { fa: 'همبسته‌سازی و کشف الگو', en: 'Correlation & pattern check' },
    zone: 'private',
    icon: Search,
    description: {
      fa: 'همبسته‌سازی لاگ‌های مرتبط، تحلیل گراف وابستگی سرویس‌ها و محاسبه پنجره‌های زمانی لغزان برای حذف نویز.',
      en: 'Correlates related signals across service dependencies and sliding time windows to filter transient noise.',
    },
    dataHandled: {
      fa: 'خوشه‌های خطا، انحراف‌های کارایی و کاندیداهای علت ریشه‌ای (RCA)',
      en: 'Error clusters, baseline deviations, and root-cause analysis (RCA) candidates',
    },
  },
  {
    id: 'policy',
    order: 5,
    title: { fa: '۵. ارزیابی سیاست‌ها', en: '5. Policy Engine' },
    shortRole: { fa: 'آستانه SLO و قواعد هشدار', en: 'SLO budgets & policy rules' },
    zone: 'private',
    icon: Sliders,
    description: {
      fa: 'تطبیق بلادرنگ جریان تحلیل‌شده با قوانین تعریف‌شده سازمان و بودجه خطای SLO برای تصمیم‌گیری خودکار.',
      en: 'Evaluates analyzed streams against organization-defined condition-action policies and SLO error budgets.',
    },
    dataHandled: {
      fa: 'وضعیت نقض آستانه، نرخ مصرف بودجه خطا و محرک ایجاد رخداد',
      en: 'Rule evaluation states, SLO burn rates, and incident escalation triggers',
    },
  },
  {
    id: 'incident',
    order: 6,
    title: { fa: '۶. ثبت رخداد', en: '6. Incident Triage' },
    shortRole: { fa: 'پرونده ساختاریافته و اولویت', en: 'Structured ticket & timeline' },
    zone: 'private',
    icon: ShieldAlert,
    description: {
      fa: 'ایجاد پرونده رخداد رسمی با شناسه یکتا، شدت بحران، سرویس‌های متاثر و خط زمانی شواهد داخلی.',
      en: 'Spawns a formal incident record with unique ID, severity level, affected services, and internal evidence timeline.',
    },
    dataHandled: {
      fa: 'پرونده تریاژشده شامل شواهد داخلی و اقدامات اولیه تیم عملیات',
      en: 'Triaged incident dossier linking correlated alerts and internal response actions',
    },
  },
  {
    id: 'alerts',
    order: 7,
    title: { fa: '۷. هشدار و بررسی اپراتور', en: '7. Alert Review' },
    shortRole: { fa: 'تصمیم برون‌سپاری امن', en: 'Operator triage & escalation' },
    zone: 'private',
    icon: Bell,
    description: {
      fa: 'بررسی اولیه توسط اپراتور داخلی سازمان؛ اگر خطا نیازمند تخصص کمیاب بیرونی باشد، فرآیند پالایش آغاز می‌شود.',
      en: 'Internal operator review; when external specialist help is required, the case advances to the sanitization gate.',
    },
    dataHandled: {
      fa: 'ارزیابی فنی اپراتور و درخواست رسمی آماده‌سازی شواهد برای متخصص',
      en: 'Operator diagnostic summary and explicit escalation request toward sanitization',
    },
  },
  {
    id: 'sanitization',
    order: 8,
    title: { fa: '۸. آماده‌سازی امن پرونده', en: '8. Secure Preparation' },
    shortRole: { fa: 'حذف و ماسک‌گذاری اسرار', en: 'Automated secret redaction' },
    zone: 'boundary',
    icon: Lock,
    description: {
      fa: 'شناسایی و حذف خودکار کلیدهای API، توکن‌ها، رشته‌های اتصال و IPهای داخلی؛ تولید نسخه پالایش‌شده مستقل از داده خام.',
      en: 'Strips API keys, auth tokens, connection strings, and internal IPs; builds a sanitized evidence package detached from raw logs.',
    },
    dataHandled: {
      fa: 'بسته شواهد پالایش‌شده همراه با خلاصه رمزنگاری‌شده نسخه (SHA-256 Digest)',
      en: 'Versioned sanitized evidence package paired with its SHA-256 content digest',
    },
  },
  {
    id: 'approval',
    order: 9,
    title: { fa: '۹. تأیید انسانی مدیر سازمان', en: '9. Org Approval' },
    shortRole: { fa: 'دروازه تصمیم و مجوز انتشار', en: 'Human decision gate' },
    zone: 'boundary',
    isGate: true,
    icon: UserCheck,
    description: {
      fa: 'بازبینی تطبیقی دو ستونه پیش از خروج داده؛ تا پیش از «تأیید انسانی» صریح مدیر، هیچ شواهدی به محیط متخصصان منتقل نمی‌شود.',
      en: 'Side-by-side audit checkpoint before data crosses outside; sharing remains blocked until explicit Org Admin sign-off.',
    },
    dataHandled: {
      fa: 'تأیید رسمی نسخه پالایش‌شده شواهد با قفل نسخه؛ هر ویرایش جدید تأیید را باطل می‌کند',
      en: 'Signed release approval bound to exact digest version; any subsequent edit invalidates approval',
    },
    gateMeta: {
      approver: {
        fa: 'مدیر ارشد سازمان / بازرس محرمانگی',
        en: 'Organization Admin / Privacy Reviewer',
      },
      artifact: {
        fa: 'نسخه پالایش‌شده شواهد + هش SHA-256',
        en: 'Versioned Sanitized Evidence Digest (SHA-256)',
      },
      invariant: {
        fa: 'بدون «تأیید انسانی» صریح مدیر، انتقال به منطقه همکاری قفل می‌ماند و هر ویرایش تأیید قبلی را باطل می‌کند.',
        en: 'Cross-boundary sharing stays locked without explicit Human Approval, and any evidence edit automatically revokes prior approval.',
      },
    },
  },
  {
    id: 'matching',
    order: 10,
    title: { fa: '۱۰. تطبیق متخصصان', en: '10. Expert Matching' },
    shortRole: { fa: 'پروپوزال متخصصان تأییدشده', en: 'Vetted specialist proposals' },
    zone: 'collaboration',
    icon: KeyRound,
    description: {
      fa: 'معرفی پرونده پالایش‌شده به متخصصان احرازصلاحیت‌شده و دریافت پروپوزال‌های شفاف با محدوده کار و زمان‌بندی.',
      en: 'Matches the approved sanitized brief with vetted external specialists who submit scoped remediation proposals.',
    },
    dataHandled: {
      fa: 'پیشنهادهای فنی متخصصان بدون دسترسی به اسرار خام سازمانی',
      en: 'Specialist remediation bids scoped strictly to the approved sanitized brief',
    },
  },
  {
    id: 'collab',
    order: 11,
    title: { fa: '۱۱. اتاق همکاری مشترک', en: '11. Collaboration Room' },
    shortRole: { fa: 'همکاری ممیز‌شده و محدود', en: 'Scoped auditable room' },
    zone: 'collaboration',
    icon: Users,
    description: {
      fa: 'گفت‌وگوی فنی ساختاریافته، بررسی فرضیه‌های ریشه‌ای و تبادل پچ‌های پیشنهادی در اتاق ایزوله با ثبت ممیزی کامل.',
      en: 'Structured technical workspace for hypothesis validation and config/patch review with complete audit trail logging.',
    },
    dataHandled: {
      fa: 'مکاتبات فنی، پچ‌های اصلاحی و گزارش بررسی مشترک در محیط کنترل‌شده',
      en: 'Technical dialogue, remediation patches, and verification checkpoints inside the room',
    },
  },
  {
    id: 'resolution',
    order: 12,
    title: { fa: '۱۲. حل و ذخیره در پایگاه دانش', en: '12. Resolution Archival' },
    shortRole: { fa: 'تأیید نهایی و راهنمای عملیات', en: 'Verified fix & runbook' },
    zone: 'collaboration',
    icon: CheckCircle2,
    description: {
      fa: 'تأیید نهایی حل مشکل توسط سازمان، بستن دسترسی متخصص و تبدیل گزارش ریشه‌یابی به راهنمای ماندگار در پایگاه دانش.',
      en: 'Organization verifies remediation, closes room access, and archives the approved resolution report as an internal runbook.',
    },
    dataHandled: {
      fa: 'گزارش حل نهایی تأییدشده و راهنمای عملیاتی قابل جست‌وجو برای تیم داخلی',
      en: 'Approved resolution report archived into the organizational Knowledge Base',
    },
  },
];

export const ConceptualArchitectureDiagram: React.FC = () => {
  const { lang, t } = useUiPreferences();
  const [selectedStageId, setSelectedStageId] = useState<string>('approval');

  const selectedIndex = Math.max(
    0,
    STAGES.findIndex((s) => s.id === selectedStageId)
  );
  const selectedStage = STAGES[selectedIndex] || STAGES[8];

  const zoneAIntake = STAGES.filter((s) => s.zone === 'private' && s.order <= 3);
  const zoneATriage = STAGES.filter((s) => s.zone === 'private' && s.order >= 4);
  const stage8 = STAGES.find((s) => s.id === 'sanitization')!;
  const stage9 = STAGES.find((s) => s.id === 'approval')!;
  const zoneCStages = STAGES.filter((s) => s.zone === 'collaboration');

  const goPrev = () => {
    const prevIdx = (selectedIndex - 1 + STAGES.length) % STAGES.length;
    setSelectedStageId(STAGES[prevIdx].id);
  };

  const goNext = () => {
    const nextIdx = (selectedIndex + 1) % STAGES.length;
    setSelectedStageId(STAGES[nextIdx].id);
  };

  const zoneBadgeLabel = (zone: StageMeta['zone']) => {
    if (zone === 'private') return t('منطقه خصوصی سازمان', 'Organization Private Zone');
    if (zone === 'boundary') return t('مرز امنیتی و تأیید انسانی', 'Security & Approval Boundary');
    return t('منطقه همکاری متخصصان', 'Collaboration Zone');
  };

  const renderStageNode = (stage: StageMeta, tone: 'private' | 'boundary' | 'collaboration') => {
    const Icon = stage.icon;
    const isSelected = selectedStage.id === stage.id;
    const toneStyle =
      tone === 'private'
        ? isSelected
          ? 'border-sky-500 bg-sky-500/12 ring-2 ring-sky-500/30'
          : 'border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-sky-500/70'
        : tone === 'boundary'
        ? isSelected
          ? 'border-amber-500 bg-amber-500/14 ring-2 ring-amber-500/30'
          : 'border-amber-500/45 bg-[var(--bg-card)] hover:border-amber-500'
        : isSelected
        ? 'border-emerald-500 bg-emerald-500/12 ring-2 ring-emerald-500/30'
        : 'border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-emerald-500/70';

    const iconColor =
      tone === 'private'
        ? 'text-sky-600 dark:text-sky-400 bg-sky-500/12'
        : tone === 'boundary'
        ? 'text-amber-600 dark:text-amber-400 bg-amber-500/15'
        : 'text-emerald-600 dark:text-emerald-400 bg-emerald-500/12';

    return (
      <button
        type="button"
        onClick={() => setSelectedStageId(stage.id)}
        aria-pressed={isSelected}
        className={`group flex-1 min-w-0 text-start px-3 py-2.5 rounded-xl border transition-all cursor-pointer flex items-center gap-2.5 ${toneStyle}`}
      >
        <div className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${iconColor}`}>
          <Icon className="w-3.5 h-3.5" />
        </div>
        <div className="min-w-0 flex-1">
          <span className="text-xs font-bold text-[var(--text-primary)] block truncate">
            {stage.title[lang]}
          </span>
          <span className="text-[11px] text-[var(--text-muted)] block truncate">
            {stage.shortRole[lang]}
          </span>
        </div>
      </button>
    );
  };

  const renderInlineMobileInspector = (targetZone: StageMeta['zone']) => {
    if (selectedStage.zone !== targetZone) return null;
    return (
      <div className="lg:hidden mt-3 pt-3 border-t border-[var(--border-subtle)] space-y-2 text-xs">
        <div className="flex items-center justify-between gap-2">
          <span className="font-bold text-[var(--text-primary)]">{selectedStage.title[lang]}</span>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={goPrev}
              aria-label={t('مرحله قبل', 'Previous stage')}
              className="p-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] cursor-pointer"
            >
              <ChevronRight className="w-3.5 h-3.5 ltr:rotate-180" />
            </button>
            <button
              type="button"
              onClick={goNext}
              aria-label={t('مرحله بعد', 'Next stage')}
              className="p-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] cursor-pointer"
            >
              <ChevronLeft className="w-3.5 h-3.5 ltr:rotate-180" />
            </button>
          </div>
        </div>
        <p className="text-[var(--text-secondary)] leading-relaxed">{selectedStage.description[lang]}</p>
        <p className="text-[11px] text-[var(--text-muted)] font-mono">
          {selectedStage.dataHandled[lang]}
        </p>
      </div>
    );
  };

  return (
    <section
      aria-label={t('معماری جریان عملیاتی LogBridge', 'LogBridge Operational Architecture Workflow')}
      className="space-y-6"
    >
      {/* Open Architectural Header (no boxed pulse dot) */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4 pb-4 border-b border-[var(--border-subtle)]">
        <div className="space-y-1.5">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-emerald-600 dark:text-emerald-400 block">
            {t('معماری سه‌منطقه‌ای جریان داده', 'Three-Zone Operational Architecture')}
          </span>
          <h2 className="text-xl sm:text-2xl font-bold text-[var(--text-primary)]">
            {t(
              'خط‌لوله ۱۲ مرحله‌ای از تله‌متری خصوصی تا همکاری کنترل‌شده',
              '12-Stage Pipeline from Private Telemetry to Governed Collaboration'
            )}
          </h2>
          <p className="text-xs sm:text-sm text-[var(--text-secondary)] max-w-2xl">
            {t(
              'داده‌های خام در منطقه خصوصی سازمان باقی می‌مانند؛ عبور به منطقه همکاری تنها پس از پالایش و «تأیید انسانی» در دروازه مرحله ۹ ممکن است.',
              'Raw operational signals remain inside your private zone; crossing into external collaboration requires redaction and explicit Human Approval at Stage 9.'
            )}
          </p>
        </div>

        {/* Boundary Legend (Clean inline indicators, no pill overload) */}
        <div className="flex flex-wrap items-center gap-4 text-xs text-[var(--text-secondary)] shrink-0">
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-xs bg-sky-500" />
            <span>{t('منطقه خصوصی سازمان (۱–۷)', 'Private Zone (1–7)')}</span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rotate-45 bg-amber-500" />
            <span>{t('مرز امنیتی و دروازه تأیید (۸–۹)', 'Security & Approval Gate (8–9)')}</span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-xs bg-emerald-500" />
            <span>{t('همکاری و دانش (۱۰–۱۲)', 'Collaboration Zone (10–12)')}</span>
          </span>
        </div>
      </div>

      {/* Main Split Workspace: Flow Map (8 cols) + Integrated Contextual Side Inspector (4 cols) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Connected Multi-Zone Pipeline Map */}
        <div className="lg:col-span-8 space-y-3">
          {/* ZONE A — Organization Private Zone (Stages 1–7) */}
          <div className="rounded-2xl border border-sky-500/35 bg-sky-500/[0.03] dark:bg-sky-500/[0.05] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-sky-600 dark:text-sky-400" />
                <span className="text-xs font-bold text-[var(--text-primary)]">
                  {t('منطقه A — منطقه خصوصی سازمان', 'Zone A — Organization Private Zone')}
                </span>
              </div>
              <span className="text-[11px] text-sky-700 dark:text-sky-300 font-medium">
                {t('ایزوله‌سازی کامل تله‌متری خام (مراحل ۱ تا ۷)', 'Raw telemetry strictly internal (Stages 1–7)')}
              </span>
            </div>

            {/* Sub-flow 1: Intake & Domain Classification (1 -> 2 -> 3) */}
            <div className="flex flex-col md:flex-row items-stretch md:items-center gap-2">
              {zoneAIntake.map((stage, idx) => (
                <React.Fragment key={stage.id}>
                  {renderStageNode(stage, 'private')}
                  {idx < zoneAIntake.length - 1 && (
                    <div
                      aria-hidden="true"
                      className="flex items-center justify-center text-sky-500/80 shrink-0 py-0.5 md:py-0"
                    >
                      <ArrowRight className="w-4 h-4 hidden md:block rtl:rotate-180" />
                      <ArrowDown className="w-4 h-4 md:hidden" />
                    </div>
                  )}
                </React.Fragment>
              ))}
            </div>

            {/* Flow transition between Sub-flow 1 and Sub-flow 2 */}
            <div aria-hidden="true" className="flex items-center justify-center md:justify-end md:pe-8 text-sky-500/80">
              <ArrowDown className="w-4 h-4" />
            </div>

            {/* Sub-flow 2: Analysis, Policy, Incident & Operator Review (4 -> 5 -> 6 -> 7) */}
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2 relative">
              {zoneATriage.map((stage, idx) => (
                <div key={stage.id} className="flex flex-col sm:flex-row items-stretch sm:items-center gap-1.5">
                  {renderStageNode(stage, 'private')}
                  {idx < zoneATriage.length - 1 && (
                    <ArrowRight
                      aria-hidden="true"
                      className="w-3.5 h-3.5 text-sky-500/80 shrink-0 hidden xl:block rtl:rotate-180"
                    />
                  )}
                </div>
              ))}
            </div>

            {renderInlineMobileInspector('private')}
          </div>

          {/* Boundary Crossing Connector A -> B */}
          <div aria-hidden="true" className="flex items-center justify-center gap-2 text-amber-600 dark:text-amber-400">
            <div className="h-px flex-1 border-t border-dashed border-amber-500/40" />
            <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold">
              <ArrowDown className="w-3.5 h-3.5" />
              <span>{t('عبور از مرز داخلی به آماده­‌سازی امن', 'Crossing to Sanitization Boundary')}</span>
            </div>
            <div className="h-px flex-1 border-t border-dashed border-amber-500/40" />
          </div>

          {/* ZONE B — Security and Approval Boundary (Stage 8 + Explicit Decision Gate Stage 9) */}
          <div className="rounded-2xl border-2 border-dashed border-amber-500/55 bg-amber-500/[0.04] dark:bg-amber-500/[0.06] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Lock className="w-4 h-4 text-amber-600 dark:text-amber-400" />
                <span className="text-xs font-bold text-[var(--text-primary)]">
                  {t('منطقه B — مرز امنیتی و دروازه تأیید', 'Zone B — Security & Approval Boundary')}
                </span>
              </div>
              <span className="text-[11px] font-semibold text-amber-700 dark:text-amber-300">
                {t('ایست بازرسی الزامی پیش از خروج شواهد', 'Mandatory checkpoint before external release')}
              </span>
            </div>

            <div className="flex flex-col md:flex-row items-stretch md:items-center gap-3">
              {/* Stage 8: Redaction Step */}
              <div className="md:w-5/12 flex">{renderStageNode(stage8, 'boundary')}</div>

              <div aria-hidden="true" className="flex items-center justify-center text-amber-500 shrink-0">
                <ArrowRight className="w-4 h-4 hidden md:block rtl:rotate-180" />
                <ArrowDown className="w-4 h-4 md:hidden" />
              </div>

              {/* Stage 9: Explicit Human Decision Gate */}
              <button
                type="button"
                onClick={() => setSelectedStageId(stage9.id)}
                aria-pressed={selectedStage.id === stage9.id}
                className={`md:w-7/12 text-start p-3.5 rounded-2xl border-2 transition-all cursor-pointer flex items-start gap-3 ${
                  selectedStage.id === stage9.id
                    ? 'border-amber-500 bg-amber-500/15 ring-2 ring-amber-500/35 shadow-sm'
                    : 'border-amber-500/60 bg-[var(--bg-elevated)] hover:border-amber-500'
                }`}
              >
                {/* Diamond Decision Gate Marker */}
                <div className="relative w-10 h-10 shrink-0 flex items-center justify-center mt-0.5">
                  <span
                    aria-hidden="true"
                    className="w-8 h-8 rotate-45 rounded-md border-2 border-amber-500 bg-amber-500/15"
                  />
                  <UserCheck className="w-4 h-4 text-amber-700 dark:text-amber-300 absolute" />
                </div>

                <div className="min-w-0 flex-1 space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <span className="text-xs sm:text-[13px] font-bold text-[var(--text-primary)]">
                      {stage9.title[lang]}
                    </span>
                    <span className="text-[10px] font-bold uppercase tracking-wider text-amber-700 dark:text-amber-300">
                      {t('دروازه تصمیم انسانی', 'Decision Gate')}
                    </span>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-[11px] pt-1 border-t border-amber-500/25">
                    <div>
                      <span className="text-[var(--text-muted)] block">
                        {t('مسئول تأیید:', 'Approver:')}
                      </span>
                      <span className="font-semibold text-[var(--text-primary)]">
                        {stage9.gateMeta?.approver[lang]}
                      </span>
                    </div>
                    <div>
                      <span className="text-[var(--text-muted)] block">
                        {t('مورد تأیید:', 'Approved artifact:')}
                      </span>
                      <span className="font-semibold text-[var(--text-primary)]">
                        {stage9.gateMeta?.artifact[lang]}
                      </span>
                    </div>
                  </div>
                </div>
              </button>
            </div>

            {renderInlineMobileInspector('boundary')}
          </div>

          {/* Boundary Crossing Connector B -> C */}
          <div aria-hidden="true" className="flex items-center justify-center gap-2 text-emerald-600 dark:text-emerald-400">
            <div className="h-px flex-1 border-t border-emerald-500/35" />
            <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold">
              <ArrowDown className="w-3.5 h-3.5" />
              <span>{t('انتشار مجاز فقط پس از امضای مرحله ۹', 'Released only after Stage 9 sign-off')}</span>
            </div>
            <div className="h-px flex-1 border-t border-emerald-500/35" />
          </div>

          {/* ZONE C — Collaboration Zone (Stages 10–12) */}
          <div className="rounded-2xl border border-emerald-500/35 bg-emerald-500/[0.03] dark:bg-emerald-500/[0.05] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <BookOpen className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                <span className="text-xs font-bold text-[var(--text-primary)]">
                  {t('منطقه C — منطقه همکاری و ثبت دانش', 'Zone C — Collaboration & Knowledge Zone')}
                </span>
              </div>
              <span className="text-[11px] text-emerald-700 dark:text-emerald-300 font-medium">
                {t('دسترسی محدود متخصصان به نسخه پالایش‌شده (مراحل ۱۰ تا ۱۲)', 'Scoped specialist workspace (Stages 10–12)')}
              </span>
            </div>

            <div className="flex flex-col md:flex-row items-stretch md:items-center gap-2">
              {zoneCStages.map((stage, idx) => (
                <React.Fragment key={stage.id}>
                  {renderStageNode(stage, 'collaboration')}
                  {idx < zoneCStages.length - 1 && (
                    <div
                      aria-hidden="true"
                      className="flex items-center justify-center text-emerald-500/80 shrink-0 py-0.5 md:py-0"
                    >
                      <ArrowRight className="w-4 h-4 hidden md:block rtl:rotate-180" />
                      <ArrowDown className="w-4 h-4 md:hidden" />
                    </div>
                  )}
                </React.Fragment>
              ))}
            </div>

            {renderInlineMobileInspector('collaboration')}
          </div>
        </div>

        {/* Integrated Sticky Side Inspector (Desktop lg+: no bulky panel below diagram) */}
        <aside
          aria-live="polite"
          className="hidden lg:block lg:col-span-4 lg:sticky lg:top-24 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-5 space-y-4"
        >
          {/* Inspector Header + Sequential Stepper */}
          <div className="flex items-center justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
            <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
              {t(`مرحله ${selectedStage.order} از ۱۲`, `Stage ${selectedStage.order} / 12`)}
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={goPrev}
                aria-label={t('مرحله قبل', 'Previous stage')}
                className="p-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500 transition cursor-pointer"
              >
                <ChevronRight className="w-3.5 h-3.5 ltr:rotate-180" />
              </button>
              <button
                type="button"
                onClick={goNext}
                aria-label={t('مرحله بعد', 'Next stage')}
                className="p-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500 transition cursor-pointer"
              >
                <ChevronLeft className="w-3.5 h-3.5 ltr:rotate-180" />
              </button>
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center gap-2.5">
              <div
                className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 ${
                  selectedStage.zone === 'private'
                    ? 'bg-sky-500/15 text-sky-600 dark:text-sky-400'
                    : selectedStage.zone === 'boundary'
                    ? 'bg-amber-500/15 text-amber-600 dark:text-amber-400'
                    : 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
                }`}
              >
                <selectedStage.icon className="w-4 h-4" />
              </div>
              <div>
                <h3 className="text-sm font-bold text-[var(--text-primary)]">
                  {selectedStage.title[lang]}
                </h3>
                <span className="text-[11px] font-medium text-[var(--text-muted)] block">
                  {zoneBadgeLabel(selectedStage.zone)}
                </span>
              </div>
            </div>

            <p className="text-xs text-[var(--text-secondary)] leading-relaxed pt-1">
              {selectedStage.description[lang]}
            </p>
          </div>

          <div className="pt-3 border-t border-[var(--border-subtle)] space-y-1.5">
            <span className="text-[11px] font-bold text-[var(--text-primary)] block">
              {t('داده و وضعیت در این مرحله', 'Data & Artifact State')}
            </span>
            <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed bg-[var(--bg-surface)] p-2.5 rounded-xl border border-[var(--border-subtle)]">
              {selectedStage.dataHandled[lang]}
            </p>
          </div>

          {/* Explicit Human Gate Contract Callout */}
          <div className="pt-3 border-t border-[var(--border-subtle)] space-y-2">
            <div className="flex items-center gap-1.5 text-xs font-bold text-amber-700 dark:text-amber-300">
              <UserCheck className="w-3.5 h-3.5 shrink-0" />
              <span>{t('قرارداد دروازه تأیید انسانی (گام ۹)', 'Human Approval Contract (Stage 9)')}</span>
            </div>
            <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed">
              {stage9.gateMeta?.invariant[lang]}
            </p>
          </div>
        </aside>
      </div>
    </section>
  );
};
