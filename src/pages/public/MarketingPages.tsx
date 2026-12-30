/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { Link } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { CANONICAL_MODULES } from '../../demo/modulesMeta';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/StatusBadge';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { WORKFLOW_NODES_DATA } from '../../data/phase1Data';
import { CheckCircle2, Lock, ShieldCheck, Star } from 'lucide-react';

export const FeaturesPage: React.FC = () => {
  const { t } = useUiPreferences();

  const capabilities = [
    {
      title: t('اتصال به ابزارهای مانیتورینگ و لاگ موجود', 'Existing Observability Connector Layer'),
      desc: t(
        'دریافت رویدادها از Sentry، Prometheus، Zabbix، OpenTelemetry و وب‌هوک‌های اختصاصی و نرمال‌سازی آن‌ها در ساختار رخدادمحور.',
        'Ingests alerts and logs from Sentry, Prometheus, Zabbix, and OpenTelemetry into unified correlated event timelines.'
      ),
    },
    {
      title: t('موتور سیاست و سرکوب هشدار تکراری', 'Policy Engine & Alert Storm Suppression'),
      desc: t(
        'قوانین آستانه‌ای قابل فعال/غیرفعال‌سازی با پیشگیری از ایجاد هشدارهای تکراری هنگام باز بودن هشدار قبلی و تولید خودکار رخداد بحرانی.',
        'Deterministic threshold evaluation respecting disabled rules, suppressing alert storms while alerts remain unacknowledged, and creating P1 incidents.'
      ),
    },
    {
      title: t('پالایش شواهد با باطل‌شدن خودکار پس از ویرایش', 'Versioned Sanitization & Dirty-State Gate'),
      desc: t(
        'تشخیص رشته اتصال، توکن JWT، کلید API، IP داخلی و ایمیل با محاسبه هش نسخه؛ هرگونه ویرایش پس از تایید، مجوز اشتراک را خودکار باطل می‌کند.',
        'Masks DSNs, JWTs, API keys, RFC-1918 IPs, and PII with version digests. Manual edits automatically invalidate prior approvals.'
      ),
    },
    {
      title: t('چرخه کامل همکاری و ثبت دانش سازمانی', 'Scoped Collaboration → Knowledge Base'),
      desc: t(
        'انتخاب تک‌نفره پیشنهاد متخصص، فضای گفتگوی ایزوله، ارسال گزارش حل نهایی توسط کارشناس و ثبت آن در پایگاه دانش سازمان با تایید مدیر.',
        'Single-winner proposal acceptance, scoped collaboration rooms, structured Resolution Reports, and one-click archiving into searchable runbooks.'
      ),
    },
  ];

  const capabilityMatrix = [
    {
      name: t('جمع‌آوری در ۶ ماژول استاندارد', '6-Module Telemetry Ingestion'),
      value: t('دریافت یکسان هشدارها بدون تعویض ابزار فعلی', 'Normalizes existing telemetry without agent replacement'),
      roles: 'Ops / SRE / DevOps',
      controls: 'Tenant RBAC · OTLP / Webhook',
      output: t('رویداد ساختاریافته با زمان‌بندی یکسان', 'Normalized Event timeline'),
      status: 'VERIFIED_WITH_LIMITATIONS',
    },
    {
      name: t('رخداد واحد و تحلیل همبستگی', 'Single Incident & Correlation'),
      value: t('یک منبع حقیقت برای رخدادهای فنی و امنیتی', 'One source of truth (no SecurityIncident split)'),
      roles: 'Ops / SOC L1–L2',
      controls: 'Deterministic heuristics (non-causal)',
      output: t('پرونده رخداد و کاندیداهای همبسته', 'Correlated Incident record'),
      status: 'VERIFIED_WITH_LIMITATIONS',
    },
    {
      name: t('پالایش اسرار و EvidenceShare تغییرناپذیر', 'Sanitization Gate & SHA-256 Snapshot'),
      value: t('خروج کنترل‌شده شواهد با تأیید انسانی', 'Zero raw secret leakage outside tenant boundary'),
      roles: 'Privacy Reviewer / Org Admin',
      controls: 'SHA-256 digest · Edit invalidates approval',
      output: t('بسته شواهد امضاشده و قفل‌شده', 'Immutable EvidenceShare'),
      status: 'VERIFIED_WITH_LIMITATIONS',
    },
    {
      name: t('موتور سیاست Fail-Closed', 'Fail-Closed Policy Engine'),
      value: t('شواهد ناکافی هیچ‌گاه MET محسوب نمی‌شود', 'Missing evidence never evaluates as MET'),
      roles: 'Security / Compliance Manager',
      controls: 'MET / NOT_MET / INSUFFICIENT_DATA · 7→9 chain',
      output: t('نتیجه قابل‌ممیزی ارزیابی خط‌مشی', 'Auditable PolicyEvaluation'),
      status: 'VERIFIED_WITH_LIMITATIONS',
    },
    {
      name: t('دفتر نقض GDPR (شرطی ۷۲ ساعته)', 'GDPR Conditional Breach Register'),
      value: t('تفکیک ماده ۳۳(۵)، ۳۳ و ۳۴ با وضعیت سه‌حالته', 'Separates internal docs, supervisory, and subject notices'),
      roles: 'DPO / Legal / Admin',
      controls: 'Nullable tri-state booleans · Contradiction guard',
      output: t('رکورد تصمیم و ساعت شرطی ۷۲ ساعته', 'Breach register decision log'),
      status: 'BLOCKED',
    },
    {
      name: t('اقدامات اصلاحی کنترل‌شده (سطوح ۱ تا ۵)', 'Controlled Remediation (Tiers 1–5)'),
      value: t('جداسازی سطح SOC از مجوز اجرا', 'SOC tier never grants execution rights; Tier 5 blocked'),
      roles: 'Requester ≠ Independent Approver',
      controls: 'SoD · Dry-run default (dry_run_completed)',
      output: t('گزارش شبیه‌سازی و تأیید مستقل', 'Dry-run & verification record'),
      status: 'BLOCKED',
    },
  ];

  const competitors = [
    {
      name: 'Sentry',
      strength: t('ردیابی خطای اپلیکیشن، استک‌تریس و عملکرد کد', 'Application error tracking, stack traces & APM'),
      role: t('مکمل (منبع ورودی)', 'Complementary (Upstream)'),
      diff: t('لاگ‌های Sentry را به چرخه رخداد، پالایش و همکاری متخصص پیوند می‌دهد.', 'Ingests Sentry signals into governed incidents & sanitized collaboration.'),
    },
    {
      name: 'Datadog',
      strength: t('پلتفرم جامع مانیتورینگ، APM، لاگ و SIEM در مقیاس بالا', 'Broad cloud observability, APM, logs & SIEM ecosystem'),
      role: t('مکمل / هم‌پوشان جزئی', 'Complementary / Partial Overlap'),
      diff: t('جایگزین APM/SIEM نیست؛ تمرکز بر دروازه پالایش و همکاری برون‌سازمانی است.', 'Not a telemetry suite replacement; focuses on human-gated sharing & specialist workflow.'),
    },
    {
      name: 'Better Stack',
      strength: t('مانیتورینگ آپتایم، مدیریت لاگ و آنکال سبک', 'Uptime monitoring, log management & modern on-call'),
      role: t('هم‌پوشان در هشداردهی', 'Overlap in Alerting'),
      diff: t('تلفن/آنکال زنده ندارد؛ بر سیاست‌های Fail-Closed و شواهد ممیزی تمرکز دارد.', 'No live telephony paging; centers on fail-closed policy & audit evidence.'),
    },
    {
      name: 'PagerDuty',
      strength: t('تشدید هشدار، برنامه‌ریزی شیفت آنکال و پاسخ رخداد سازمانی', 'Enterprise on-call scheduling, escalation & paging'),
      role: t('هم‌پوشان در تریاژ', 'Overlap in Escalation'),
      diff: t('دروازه پالایش SHA-256، ثبت GDPR و اتاق همکاری متخصص تأییدشده را اضافه می‌کند.', 'Adds SHA-256 sanitization gate, GDPR register & vetted expert room.'),
    },
    {
      name: 'Upwork',
      strength: t('بازارچه جهانی فریلنسری با نقدینگی و اسکرو واقعی', 'Global freelance liquidity with live escrow & contracts'),
      role: t('جایگزین در تأمین متخصص', 'Alternative for Talent'),
      diff: t('اسکرو زنده هنوز فعال نیست؛ مزیت LogBridge اتصال مستقیم به رخداد و شواهد پالایش‌شده است.', 'LogBridge escrow is contract-only/planned; differentiator is incident-bound sanitized evidence.'),
    },
    {
      name: 'Freelancer.com',
      strength: t('شبکه گسترده فریلنسر، رقابت و پرداخت نقطه‌عطفی', 'Large global talent pool, contests & milestone payments'),
      role: t('جایگزین در تأمین متخصص', 'Alternative for Talent'),
      diff: t('برای پروژه عمومی نیست؛ اختصاصاً برای همکاری کنترل‌شده روی رخدادهای فنی طراحی شده است.', 'Purpose-built for scoped incident resolution rather than general freelance bidding.'),
    },
  ];

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-12">
      <PageHeader
        eyebrow="CAPABILITIES & DIFFERENTIATION"
        title={t('ویژگی‌های هسته LogBridge', 'Core Platform Capabilities')}
        subtitle={t(
          'LogBridge پیوند میان تشخیص عملیاتی و رفع کنترل‌شده رخداد است — طراحی‌شده برای تیم‌هایی که ابزارهای پایش فعلی را حفظ کرده و حاکمیت، پالایش و همکاری امن را اضافه می‌کنند.',
          'LogBridge bridges operational detection and governed resolution — complementing existing monitoring tools with incident governance, secret redaction, and vetted specialist collaboration.'
        )}
      />

      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        {capabilities.map((cap, idx) => (
          <div key={idx} className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
            <span className="font-mono text-xs font-bold text-emerald-700 dark:text-emerald-400">0{idx + 1}</span>
            <h3 className="text-base font-bold text-[var(--text-primary)]">{cap.title}</h3>
            <p className="text-sm text-[var(--text-secondary)] leading-relaxed">{cap.desc}</p>
          </div>
        ))}
      </div>

      {/* Standardized Capability Specification Matrix */}
      <section className="space-y-4">
        <div className="space-y-1">
          <h2 className="text-xl sm:text-2xl font-bold text-[var(--text-primary)]">
            {t('مشخصات استاندارد قابلیت‌ها و وضعیت واقعی', 'Standardized Capability Specifications')}
          </h2>
          <p className="text-sm text-[var(--text-secondary)] editorial-prose">
            {t(
              'وضعیت هر قابلیت صرفاً از ۶ برچسب رسمی پروژه پیروی می‌کند. موارد نیازمند مایگریشن PostgreSQL 16 صریحاً BLOCKED علامت‌گذاری شده‌اند.',
              'Every capability uses one of the 6 canonical statuses. Capabilities awaiting PostgreSQL 16 migrations or CI are marked BLOCKED.'
            )}
          </p>
        </div>

        <div className="overflow-x-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)]">
          <table className="w-full text-sm">
            <thead className="bg-[var(--bg-surface)] text-xs text-[var(--text-secondary)]">
              <tr>
                <th className="text-start font-semibold px-4 py-3">{t('قابلیت', 'Capability')}</th>
                <th className="text-start font-semibold px-4 py-3">{t('نقش‌ها', 'Roles')}</th>
                <th className="text-start font-semibold px-4 py-3">{t('کنترل امنیتی / سیاست', 'Policy & Security Control')}</th>
                <th className="text-start font-semibold px-4 py-3">{t('خروجی', 'Output')}</th>
                <th className="text-start font-semibold px-4 py-3">{t('وضعیت', 'Status')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)]">
              {capabilityMatrix.map((row) => (
                <tr key={row.name}>
                  <td className="px-4 py-3 align-top">
                    <div className="font-semibold text-[var(--text-primary)]">{row.name}</div>
                    <div className="text-xs text-[var(--text-secondary)] mt-0.5">{row.value}</div>
                  </td>
                  <td className="px-4 py-3 align-top text-xs text-[var(--text-secondary)]">{row.roles}</td>
                  <td className="px-4 py-3 align-top text-xs text-[var(--text-secondary)]">{row.controls}</td>
                  <td className="px-4 py-3 align-top text-xs text-[var(--text-secondary)]">{row.output}</td>
                  <td className="px-4 py-3 align-top whitespace-nowrap">
                    <span className="bidi-code px-2 py-0.5 rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] text-[11px] font-semibold">
                      {row.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Evidence-Based Competitive Positioning */}
      <section className="space-y-4">
        <div className="space-y-1">
          <h2 className="text-xl sm:text-2xl font-bold text-[var(--text-primary)]">
            {t('مقایسه مستند با ۶ ابزار و بازارچه موجود', 'Grounded Positioning vs. 6 Existing Platforms')}
          </h2>
          <p className="text-sm text-[var(--text-secondary)] editorial-prose">
            {t(
              'ماتریس کامل ۲۳ بُعدی و منابع رسمی در پرونده پروژه موجود است. عبارت «NOT FOUND IN REVIEWED SOURCES» هیچ‌گاه به معنای نبود قطعی قابلیت در رقیب نیست و هیچ ادعای برتری جهانی بدون شاهد مطرح نمی‌شود.',
              'The full 23-dimension matrix and source URLs live in the project dossier. This summary credits competitor strengths honestly and treats unverified absences as NOT FOUND IN REVIEWED SOURCES.'
            )}
          </p>
        </div>

        <div className="overflow-x-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)]">
          <table className="w-full text-sm">
            <thead className="bg-[var(--bg-surface)] text-xs text-[var(--text-secondary)]">
              <tr>
                <th className="text-start font-semibold px-4 py-3">{t('پلتفرم', 'Platform')}</th>
                <th className="text-start font-semibold px-4 py-3">{t('نقطه قوت اصلی رقیب', 'Primary Strength')}</th>
                <th className="text-start font-semibold px-4 py-3">{t('نسبت با LogBridge', 'Relationship')}</th>
                <th className="text-start font-semibold px-4 py-3">{t('تفاوت یا شکاف واقعی', 'Differentiation / Honest Gap')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)]">
              {competitors.map((c) => (
                <tr key={c.name}>
                  <td className="px-4 py-3 font-semibold text-[var(--text-primary)] whitespace-nowrap">{c.name}</td>
                  <td className="px-4 py-3 text-xs sm:text-[13px] text-[var(--text-secondary)]">{c.strength}</td>
                  <td className="px-4 py-3 text-xs font-medium text-emerald-800 dark:text-emerald-300 whitespace-nowrap">{c.role}</td>
                  <td className="px-4 py-3 text-xs sm:text-[13px] text-[var(--text-secondary)]">{c.diff}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};

export const HowItWorksPage: React.FC = () => {
  const { lang, t } = useUiPreferences();

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-8">
      <PageHeader
        eyebrow="END-TO-END WORKFLOW"
        title={t('نحوه عملکرد LogBridge از دریافت لاگ تا حفظ دانش', 'How LogBridge Works End-to-End')}
        subtitle={t(
          'سه مرز امنیتی شفاف میان داده خام درون‌سازمانی، پیش‌نمایش پالایش‌شده و فضای همکاری متخصص.',
          'Three strict boundaries separate private raw organization logs, sanitized approval artifacts, and verified expert collaboration.'
        )}
      />

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {WORKFLOW_NODES_DATA.map((node) => (
          <div
            key={node.id}
            className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
          >
            <div className="flex items-center justify-between">
              <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                STEP #{node.order}
              </span>
              <StatusBadge
                label={node.privacyLevel.replace(/_/g, ' ').toUpperCase()}
                tone={
                  node.privacyLevel === 'private'
                    ? 'info'
                    : node.privacyLevel === 'sanitized_sharable'
                    ? 'success'
                    : 'warning'
                }
              />
            </div>
            <h3 className="text-sm sm:text-[15px] font-bold">{node.name[lang]}</h3>
            <p className="text-xs sm:text-[13.5px] text-[var(--text-secondary)] leading-relaxed">{node.detailedDesc[lang]}</p>
          </div>
        ))}
      </div>
    </div>
  );
};

export const DomainsOverviewPage: React.FC = () => {
  const { lang, t } = useUiPreferences();

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-8">
      <PageHeader
        eyebrow="CANONICAL 6 MODULES"
        title={t('۶ ماژول پایش فنی LogBridge', '6 Canonical Monitoring Modules')}
        subtitle={t(
          'پوشش کامل لایه‌های نرم‌افزار، زیرساخت (شامل سخت‌افزار فیزیکی)، پایگاه‌داده، شبکه، امنیت و ذخیره‌سازی و پشتیبان‌گیری.',
          'All telemetry, policies, and alerts map cleanly to 6 canonical modules — with physical hardware unified inside Infrastructure and Security operated independently.'
        )}
      />

      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        {CANONICAL_MODULES.map((mod) => (
          <div
            key={mod.id}
            className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
          >
            <div className="flex items-center justify-between">
              <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                0{mod.order} · {mod.id}
              </span>
              <StatusBadge label={mod.shortTitle[lang]} tone="success" />
            </div>
            <h3 className="text-base font-bold">{mod.title[lang]}</h3>
            <p className="text-sm text-[var(--text-secondary)] leading-relaxed">{mod.subtitle[lang]}</p>
            <ul className="space-y-1.5 pt-2 border-t border-[var(--border-subtle)]">
              {mod.subLayers[lang].map((sub, i) => (
                <li key={i} className="text-xs sm:text-[13px] text-[var(--text-primary)] flex items-center gap-2">
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400 shrink-0" />
                  <span>{sub}</span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </div>
  );
};

export const ExpertNetworkPage: React.FC = () => {
  const { lang, t } = useUiPreferences();
  const { experts } = usePlatformStore();
  const verifiedExperts = experts.filter((e) => e.verificationStatus === 'verified');

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-8">
      <PageHeader
        eyebrow="VERIFIED SPECIALIST POOL"
        title={t('شبکه متخصصان تاییدصلاحیت‌شده LogBridge', 'Verified Technical Expert Network')}
        subtitle={t(
          'فقط کارشناسانی که مدارک و سوابق آن‌ها توسط مدیر کل پلتفرم تایید شده است در بازارگاه ظاهر می‌شوند و صرفاً به شواهد پالایش‌شده دسترسی دارند.',
          'Experts undergo Platform Admin credential verification before bidding on requests and strictly view sanitized, organization-approved evidence.'
        )}
        actions={
          <Link
            to="/experts/apply"
            className="px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold"
          >
            {t('درخواست عضویت به عنوان متخصص', 'Apply to Join Network')}
          </Link>
        }
      />

      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        {verifiedExperts.map((exp) => (
          <div
            key={exp.id}
            className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-3">
                <span className="w-10 h-10 rounded-xl bg-emerald-600 text-white font-mono font-bold text-xs flex items-center justify-center">
                  {exp.avatar}
                </span>
                <div>
                  <h3 className="text-sm font-extrabold">{exp.name}</h3>
                  <p className="text-[11px] text-[var(--text-secondary)]">{exp.title[lang]}</p>
                </div>
              </div>
              <ShieldCheck className="w-4 h-4 text-emerald-500 shrink-0" />
            </div>

            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{exp.bio[lang]}</p>

            <div className="flex flex-wrap gap-1.5">
              {exp.skills.slice(0, 4).map((s) => (
                <span
                  key={s}
                  className="px-2 py-0.5 rounded-md bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[10px] font-mono"
                >
                  {s}
                </span>
              ))}
            </div>

            <div className="pt-3 border-t border-[var(--border-subtle)] flex items-center justify-between text-xs">
              <span className="flex items-center gap-1 font-bold text-amber-600 dark:text-amber-400">
                <Star className="w-3.5 h-3.5 fill-current" />
                {exp.rating} ({exp.completedCases} {t('پرونده', 'cases')})
              </span>
              <span className="font-mono text-[11px] text-[var(--text-muted)]">{exp.hourlyRate}</span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};

export const PricingPage: React.FC = () => {
  const { t } = useUiPreferences();

  const tiers = [
    {
      name: 'Starter',
      price: '$49 / mo',
      desc: t('برای تیم‌های کوچک و استارتاپ‌ها با حداکثر ۵ سرویس فعال.', 'Up to 5 services, 30-day log retention, core 6-module triage.'),
      features: [
        t('پایش ۶ ماژول پایه و ثبت رخداد', 'All 6 monitoring modules & incident lifecycle'),
        t('پالایش استاندارد شواهد حساس', 'Standard deterministic sanitization engine'),
        t('دسترسی به بازارگاه متخصصان تاییدشده', 'Access to verified expert marketplace'),
      ],
    },
    {
      name: 'Growth',
      price: '$190 / mo',
      highlight: true,
      desc: t('برای شرکت‌های در حال رشد نیازمند تحلیل پیشرفته و سرویس‌های نامحدود.', 'Unlimited services, 60-day retention, and analytics exports.'),
      features: [
        t('تمام امکانات Starter + سرویس‌های نامحدود', 'Everything in Starter + unlimited services'),
        t('داشبورد تحلیلی MTTR و توزیع حوادث', 'MTTR & incident trend analytics'),
        t('قوانین سیاست خودکار پیشرفته', 'Advanced custom policy rule quotas'),
      ],
    },
    {
      name: 'Enterprise',
      price: '$490 / mo',
      desc: t('حاکمیت کامل، تایید دوامضایی حریم خصوصی و نگهداری ۱۸۰ روزه.', 'Dual privacy sign-off gate, 180-day retention, and custom SLA.'),
      features: [
        t('الزام تایید دوگانه برای اشتراک‌گذاری شواهد', 'Dual-approval sanitization release gate'),
        t('تیم‌ها و نقش‌های چندلایه با ممیزی کامل', 'Multi-department RBAC & security audit trail'),
        t('مدیریت اختصاصی پشتیبانی با رضایت زمان‌دار', 'Consent-based time-bound support session audit'),
      ],
    },
  ];

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-8">
      <PageHeader
        eyebrow="COMMERCIAL HYPOTHESES · DEMO_ONLY"
        title={t('طرح‌های اشتراک سازمانی (فرضیات نمایشی)', 'Subscription Plans & Commercial Hypotheses')}
        subtitle={t(
          'مبالغ و سطوح اشتراک صرفاً فرضیات مدل کسب‌وکار و قوانین دسترسی نمایشی هستند. هیچ مشتری پولی، درآمد تاییدشده یا درگاه پرداخت زنده‌ای وجود ندارد.',
          'Tiers and prices represent business-model hypotheses and simulated feature entitlements only — no paying customers, revenue claims, or live PSP billing exist.'
        )}
      />

      <DemoNotice
        text={t(
          'مبالغ و وضعیت پرداخت در این نسخه کاملاً نمایشی بوده (DEMO_ONLY / PLANNED) و هیچ درگاه پرداخت واقعی متصل نیست.',
          'Pricing tiers and invoices are DEMO_ONLY / PLANNED — live settlement and PSP integration remain disabled (LIVE_SETTLEMENT_ENABLED=False).'
        )}
      />

      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 rounded-2xl bg-[var(--bg-card)] border border-emerald-500/30 text-xs">
        <span className="text-[var(--text-secondary)]">
          {t(
            'جزئیات منطق درآمدی ترکیبی (SaaS + کارمزد بازارچه)، ۴ کارکرد واسطه‌گری و تحلیل رقبا در پرونده فاز ۲ قابل بررسی است.',
            'Inspect the hybrid revenue calculator (SaaS + marketplace take rate), 4 intermediary functions, and competitor matrix in the Phase 2 Dossier.'
          )}
        </span>
        <Link to="/dossier/phase-2" className="font-bold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap">
          {t('مشاهده مدل کسب‌وکار فاز ۲ ←', 'Open Phase 2 Business Model →')}
        </Link>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {tiers.map((tier) => (
          <div
            key={tier.name}
            className={`p-6 rounded-3xl border flex flex-col justify-between space-y-6 ${
              tier.highlight
                ? 'bg-[var(--bg-card)] border-emerald-500 ring-1 ring-emerald-500 shadow-lg'
                : 'bg-[var(--bg-card)] border-[var(--border-subtle)]'
            }`}
          >
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-lg font-extrabold">{tier.name}</h3>
                {tier.highlight && <StatusBadge label={t('پیشنهادی', 'Popular')} tone="success" />}
              </div>
              <div className="text-2xl font-mono font-extrabold text-emerald-600 dark:text-emerald-400">
                {tier.price} <span className="text-xs font-normal text-[var(--text-muted)]">(Demo)</span>
              </div>
              <p className="text-xs text-[var(--text-secondary)]">{tier.desc}</p>
              <ul className="space-y-2 pt-3 border-t border-[var(--border-subtle)]">
                {tier.features.map((f, i) => (
                  <li key={i} className="text-xs flex items-start gap-2">
                    <Lock className="w-3.5 h-3.5 text-emerald-500 shrink-0 mt-0.5" />
                    <span>{f}</span>
                  </li>
                ))}
              </ul>
            </div>

            <Link
              to="/register-organization"
              className={`block text-center py-2.5 rounded-xl text-xs font-bold transition ${
                tier.highlight
                  ? 'bg-emerald-600 hover:bg-emerald-700 text-white'
                  : 'bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500'
              }`}
            >
              {t('شروع با این طرح', 'Get Started')}
            </Link>
          </div>
        ))}
      </div>
    </div>
  );
};
