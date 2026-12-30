/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { Link } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { CANONICAL_MODULES } from '../../demo/modulesMeta';
import {
  CANONICAL_FRAMEWORK_REGISTRY,
  PLATFORM_CAPABILITY_STATUSES,
} from '../../data/socRegulatoryRegistryData';
import { ConceptualArchitectureDiagram } from '../../components/explanation/ConceptualArchitectureDiagram';
import { HeroPipelineAnimation } from '../../components/explanation/HeroPipelineAnimation';
import {
  ArrowDown,
  ArrowRight,
  BookOpen,
  Lock,
  Plug,
  ShieldCheck,
  Users,
} from 'lucide-react';

export const LandingPage: React.FC = () => {
  const { lang, t } = useUiPreferences();

  const mvpStages = [
    {
      num: '01',
      title: t('اتصال و دریافت رویداد', 'Connect & Ingest'),
      desc: t(
        'اتصال به ابزارهای پایش فعلی و گروه‌بندی در ۶ ماژول عملیاتی.',
        'Connect existing monitoring tools across 6 operational modules.'
      ),
    },
    {
      num: '02',
      title: t('تبدیل به رخداد', 'Correlate Incidents'),
      desc: t(
        'همبسته‌سازی هشدارها و مدیریت ساختاریافته چرخه عمر رخداد.',
        'Correlate alerts into structured incidents with priority & ownership.'
      ),
    },
    {
      num: '03',
      title: t('پالایش و تأیید انسانی', 'Sanitize & Approve'),
      desc: t(
        'حذف داده‌های حساس و «تأیید انسانی» نسخه شواهد پیش از اشتراک.',
        'Redact secrets and approve the exact shareable artifact before release.'
      ),
    },
    {
      num: '04',
      title: t('انتخاب متخصص تأییدشده', 'Select Vetted Expert'),
      desc: t(
        'انتشار پرونده پالایش‌شده و انتخاب یک پروپوزال اصلاحی.',
        'Invite verified specialists and select a single remediation proposal.'
      ),
    },
    {
      num: '05',
      title: t('همکاری و حفظ دانش', 'Collaborate & Archive'),
      desc: t(
        'حل مسئله در اتاق امن و ثبت راه‌حل در پایگاه دانش سازمان.',
        'Resolve inside an isolated room and archive the approved runbook.'
      ),
    },
  ];

  const differentiators = [
    {
      icon: Plug,
      title: t('مکمل ابزارهای مانیتورینگ موجود', 'Complements Your Monitoring Stack'),
      desc:
        lang === 'fa' ? (
          <>
            به جای تعویض زیرساخت پایش فعلی، هشدارها و لاگ‌های{' '}
            <span className="bidi-tech font-medium">Sentry</span>،{' '}
            <span className="bidi-tech font-medium">Zabbix</span> و{' '}
            <span className="bidi-tech font-medium">Prometheus</span> را در یک چرخه رخداد یکپارچه می‌کند.
          </>
        ) : (
          'Connects to Sentry, Zabbix, and Prometheus so engineering teams keep their agents while gaining unified incident governance.'
        ),
    },
    {
      icon: Lock,
      title: t('دروازه محرمانگی با ابطال خودکار تأیید', 'Privacy Gate With Approval Invalidation'),
      desc: t(
        'داده‌های حساس قبل از خروج از سازمان پالایش می‌شوند؛ هر ویرایش تأیید قبلی را باطل می‌کند و تا «تأیید انسانی» مدیر، پرونده منتشر نمی‌شود.',
        'Raw telemetry stays inside your tenant. Sanitized artifacts track version digests, and any edit invalidates prior sharing approval.'
      ),
    },
    {
      icon: BookOpen,
      title: t('حفظ راه‌حل‌های تأییدشده به عنوان دانش', 'Resolutions Preserved as Runbooks'),
      desc: t(
        'همکاری متخصص صرفاً با ثبت گزارش حل نهایی و تأیید مدیر بسته می‌شود تا دانش فنی همیشه درون سازمان باقی بماند.',
        'Approved expert Resolution Reports close the incident and automatically archive root-cause runbooks into your Knowledge Base.'
      ),
    },
  ];

  return (
    <div className="space-y-16 sm:space-y-20 pb-14">
      {/* Hero Section: Editorial Value Prop + Operational Flow Pipeline */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pt-8 sm:pt-12">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-10 items-center">
          <div className="lg:col-span-5 space-y-5">
            <span className="inline-flex items-center gap-2 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
              <ShieldCheck className="w-4 h-4 shrink-0" />
              <span>
                {lang === 'fa' ? (
                  <>
                    برای تیم‌های مهندسی، <span className="bidi-tech">DevOps</span> و عملیات فناوری اطلاعات
                  </>
                ) : (
                  'For Engineering, DevOps & IT Operations Teams'
                )}
              </span>
            </span>

            <h1 className="text-3xl sm:text-4xl lg:text-[2.6rem] font-bold text-[var(--text-primary)]">
              {t(
                'مدیریت رخدادهای فنی و همکاری امن با متخصصان، بدون افشای داده‌های محرمانه',
                'Resolve Complex Incidents With Verified Experts—Without Exposing Raw Secrets'
              )}
            </h1>

            <p className="text-sm sm:text-[15.5px] font-medium text-emerald-800 dark:text-emerald-300 editorial-prose">
              {t(
                'LogBridge پیوند میان تشخیص عملیاتی و رفع کنترل‌شده رخداد است.',
                'LogBridge bridges operational detection and governed resolution.'
              )}
            </p>

            <p className="text-sm sm:text-[15px] text-[var(--text-secondary)] leading-relaxed editorial-prose">
              {lang === 'fa' ? (
                <>
                  <span className="bidi-tech font-semibold text-[var(--text-primary)]">LogBridge</span> جایگزین{' '}
                  <span className="bidi-tech">Sentry</span>، <span className="bidi-tech">Zabbix</span> یا{' '}
                  <span className="bidi-tech">Prometheus</span> نیست؛ بلکه رویدادهای آن‌ها را به رخدادهای ساختاریافته
                  تبدیل می‌کند، شواهد حساس را با تأیید انسانی پالایش می‌کند و مسیر امن همکاری با متخصصان و ذخیره دانش
                  سازمانی را می‌سازد.
                </>
              ) : (
                'LogBridge does not replace Sentry, Zabbix, or Prometheus. It turns their scattered alerts into structured incidents, sanitizes sensitive evidence under explicit admin approval, connects vetted specialists, and preserves approved fixes as organizational knowledge.'
              )}
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <Link
                to="/security-demo"
                className="inline-flex items-center gap-2 px-5 py-3 rounded-2xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs sm:text-sm font-semibold whitespace-nowrap shadow-sm transition"
              >
                <span>{t('بررسی دموی عملیات امنیت', 'Explore Security Operations Demo')}</span>
                <ArrowRight className="w-4 h-4 rtl:rotate-180" />
              </Link>
              <Link
                to="/login"
                className="inline-flex items-center gap-2 px-5 py-3 rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-card)] hover:border-emerald-500 text-xs sm:text-sm font-semibold whitespace-nowrap transition"
              >
                <span>{t('ورود به فضای کار', 'Open Interactive Demo')}</span>
              </Link>
              <Link
                to="/dossier"
                className="inline-flex items-center gap-2 px-4 py-2.5 text-xs sm:text-sm font-semibold text-emerald-700 dark:text-emerald-400 hover:underline whitespace-nowrap"
              >
                <span>{t('پرونده جامع (۴ فاز)', 'Business Dossier')}</span>
              </Link>
              <Link
                to="/experts/apply"
                className="inline-flex items-center gap-1.5 px-2.5 py-2.5 text-xs sm:text-sm font-semibold text-[var(--text-secondary)] hover:text-[var(--text-primary)] whitespace-nowrap"
              >
                <span>{t('ثبت‌نام متخصصان', 'Apply as Expert')}</span>
              </Link>
            </div>

            <div className="grid grid-cols-3 gap-4 pt-4 border-t border-[var(--border-subtle)] text-xs">
              <div>
                <span className="font-mono font-bold text-lg text-emerald-600 dark:text-emerald-400 tabular-nums block">
                  6
                </span>
                <span className="text-[var(--text-secondary)]">
                  {t('ماژول پایش یکپارچه', 'Monitoring Modules')}
                </span>
              </div>
              <div>
                <span className="font-bold text-base sm:text-lg text-emerald-600 dark:text-emerald-400 block">
                  {t('تأیید انسانی', 'Human Gate')}
                </span>
                <span className="text-[var(--text-secondary)]">
                  {t('کنترل اشتراک شواهد', 'Before Expert Sharing')}
                </span>
              </div>
              <div>
                <span className="font-mono font-bold text-lg text-emerald-600 dark:text-emerald-400 tabular-nums block">
                  4
                </span>
                <span className="text-[var(--text-secondary)]">
                  {t('محیط مجزای دسترسی', 'Isolated Workspaces')}
                </span>
              </div>
            </div>
          </div>

          <div className="lg:col-span-7">
            <HeroPipelineAnimation />
          </div>
        </div>
      </section>

      {/* Core 5-Stage Sequential Pipeline Track (Open connected progression, no card grid) */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
          <div className="space-y-1">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-emerald-600 dark:text-emerald-400 block">
              {t('جریان اصلی محصول', 'Core Workflow')}
            </span>
            <h2 className="text-xl sm:text-2xl font-bold text-[var(--text-primary)]">
              {t(
                'از هشدار خام تا راه‌حل تأییدشده و پایگاه دانش',
                'From Raw Telemetry to Verified Resolution & Runbooks'
              )}
            </h2>
          </div>
          <Link
            to="/how-it-works"
            className="text-xs font-semibold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap"
          >
            {t('مشاهده جزئیات کامل مراحل ←', 'Full 15-Step Breakdown →')}
          </Link>
        </div>

        <ol className="grid grid-cols-1 lg:grid-cols-5 gap-6 lg:gap-3 relative">
          {mvpStages.map((stage, index) => (
            <li key={stage.num} className="relative flex flex-col gap-2.5 lg:pe-4">
              {/* Top progression rail */}
              <div className="flex items-center gap-2">
                <span className="font-mono text-xs font-bold text-emerald-700 dark:text-emerald-400 tabular-nums shrink-0">
                  {stage.num}
                </span>
                <span aria-hidden="true" className="h-px flex-1 bg-emerald-500/35" />
                {index < mvpStages.length - 1 && (
                  <span aria-hidden="true" className="text-emerald-600 dark:text-emerald-400 shrink-0">
                    <ArrowRight className="w-3.5 h-3.5 hidden lg:block rtl:rotate-180" />
                    <ArrowDown className="w-3.5 h-3.5 lg:hidden" />
                  </span>
                )}
              </div>

              <h3 className="text-sm sm:text-[15px] font-bold text-[var(--text-primary)]">{stage.title}</h3>
              <p className="text-xs sm:text-[13.5px] text-[var(--text-secondary)] leading-relaxed">{stage.desc}</p>
            </li>
          ))}
        </ol>
      </section>

      {/* Why LogBridge Differs — Open Divided Editorial Columns */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="border-y border-[var(--border-subtle)] bg-[var(--bg-surface)]/50 rounded-2xl grid grid-cols-1 md:grid-cols-3 divide-y md:divide-y-0 md:divide-x rtl:md:divide-x-reverse divide-[var(--border-subtle)]">
          {differentiators.map((item, i) => {
            const Icon = item.icon;
            return (
              <div key={i} className="p-6 sm:p-7 space-y-3">
                <div className="flex items-center gap-2.5">
                  <div className="w-8 h-8 rounded-xl bg-emerald-500/12 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0">
                    <Icon className="w-4 h-4" />
                  </div>
                  <h3 className="text-sm sm:text-[15px] font-bold text-[var(--text-primary)]">
                    {item.title}
                  </h3>
                </div>
                <p className="text-xs sm:text-[13px] text-[var(--text-secondary)] leading-relaxed">
                  {item.desc}
                </p>
              </div>
            );
          })}
        </div>
      </section>

      {/* 6 Canonical Monitoring Modules — Crisp Hairline Matrix */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3">
          <div className="space-y-1">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-emerald-600 dark:text-emerald-400 block">
              {t('ساختار پایش استاندارد', 'Canonical Taxonomy')}
            </span>
            <h2 className="text-xl sm:text-2xl font-bold text-[var(--text-primary)]">
              {t('۶ ماژول یکپارچه پایش فنی', 'Six Canonical Monitoring Modules')}
            </h2>
          </div>
          <Link
            to="/domains"
            className="text-xs font-semibold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap"
          >
            {t('مشاهده جزئیات ۶ ماژول ←', 'Explore All 6 Modules →')}
          </Link>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-px bg-[var(--border-subtle)] rounded-2xl overflow-hidden border border-[var(--border-subtle)]">
          {CANONICAL_MODULES.map((m) => (
            <div
              key={m.id}
              className="p-5 sm:p-6 bg-[var(--bg-card)] hover:bg-[var(--bg-surface)] transition-colors space-y-2"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-xs font-semibold text-emerald-600 dark:text-emerald-400 tabular-nums">
                  0{m.order} · {m.shortTitle[lang]}
                </span>
              </div>
              <h3 className="text-sm font-bold text-[var(--text-primary)]">{m.title[lang]}</h3>
              <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{m.subtitle[lang]}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Interactive Three-Zone Operational Architecture Diagram */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <ConceptualArchitectureDiagram />
      </section>

      {/* Four Product Pillars & Differentiated B2B Positioning */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
          <div className="space-y-1 max-w-3xl">
            <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-400 block">
              {t('موقعیت‌یابی محصول', 'Platform Positioning')}
            </span>
            <h2 className="text-xl sm:text-2xl font-bold text-[var(--text-primary)]">
              {t(
                'چهار ستون LogBridge برای عملیات قابل‌ممیزی و همکاری تخصصی',
                'Four Pillars Unifying Operations, Governance, and Specialist Resolution'
              )}
            </h2>
          </div>
          <Link
            to="/features"
            className="text-xs font-semibold text-emerald-700 dark:text-emerald-400 hover:underline whitespace-nowrap"
          >
            {t('مرور کامل قابلیت‌ها ←', 'Explore Platform Features →')}
          </Link>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] divide-y sm:divide-y-0 sm:divide-x rtl:sm:divide-x-reverse divide-[var(--border-subtle)] overflow-hidden">
          {[
            {
              num: '01',
              title: t('پایش و جمع‌آوری', 'Monitor & Collect'),
              status: t('در دسترس (API و دمو)', 'Available'),
              desc: t(
                'اتصال OTLP و وب‌هوک از ابزارهای پایش موجود در ۶ ماژول استاندارد بدون جایگزینی عامل‌ها.',
                'Ingests OTLP and webhook telemetry across 6 canonical modules without replacing existing agents.'
              ),
            },
            {
              num: '02',
              title: t('تحلیل و مدیریت', 'Analyze & Manage'),
              status: t('در دسترس (بخش‌هایی دمو)', 'Available'),
              desc: t(
                'چرخه عمر واحد رخداد، همبسته‌سازی غیردقیق‌نما (متمایز از علیت اثبات‌شده) و تحلیل اثر تغییرات.',
                'Single Incident source of truth, dependency-aware correlation (distinct from causation), and change impact.'
              ),
            },
            {
              num: '03',
              title: t('محافظت و همکاری', 'Protect & Collaborate'),
              status: t('در دسترس (هش SHA-256)', 'Available'),
              desc: t(
                'دروازه پالایش اسرار با تأیید انسانی، ابطال خودکار تأیید پس از ویرایش و اسنپ‌شات تغییرناپذیر EvidenceShare.',
                'Sanitization gate with human approval, edit-based invalidation, and immutable SHA-256 EvidenceShare.'
              ),
            },
            {
              num: '04',
              title: t('اتصال و حل مسئله', 'Connect & Resolve'),
              status: t('دمو / پرداخت برنامه‌ریزی‌شده', 'Partial / External'),
              desc: t(
                'تطبیق متخصص و ثبت راه‌حل در پایگاه دانش؛ تسویه مالی زنده و اتصال‌دهنده‌های اجرایی نیازمند ادغام بیرونی هستند.',
                'Specialist collaboration and runbook archiving; live escrow settlement and live infra connectors require external setup.'
              ),
            },
          ].map((pillar) => (
            <div key={pillar.num} className="p-5 space-y-2">
              <div className="flex items-center justify-between gap-2 text-xs text-[var(--text-muted)]">
                <span className="font-mono font-semibold tabular-nums text-emerald-700 dark:text-emerald-400">
                  {pillar.num}
                </span>
                <span className="text-[11px]">{pillar.status}</span>
              </div>
              <h3 className="text-sm sm:text-[15px] font-bold text-[var(--text-primary)]">{pillar.title}</h3>
              <p className="text-xs sm:text-[13.5px] text-[var(--text-secondary)] leading-relaxed">{pillar.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Four Audience Entry Paths */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-5">
        <div className="space-y-1 pb-3 border-b border-[var(--border-subtle)]">
          <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-400 block">
            {t('مسیرهای مطالعه بر اساس نقش', 'Tailored Evaluation Paths')}
          </span>
          <h2 className="text-xl sm:text-2xl font-bold text-[var(--text-primary)]">
            {t('LogBridge را از زاویه نیاز خود بررسی کنید', 'Explore LogBridge From Your Perspective')}
          </h2>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[
            {
              role: t('مدیران ارشد و امنیت', 'Executives & Security Leaders'),
              question: t(
                'چه سیاست‌ها، کنترل‌ها، تفکیک وظایف و ریسک‌هایی بر عملیات حاکم است؟',
                'How are policies, approvals, accountability, and regulatory obligations governed?'
              ),
              cta: t('مرور دموی حاکمیت ←', 'Inspect Governance Demo →'),
              to: '/security-demo',
            },
            {
              role: t('تیم‌های DevOps، SRE و SOC', 'Ops, DevOps, SRE & SOC'),
              question: t(
                'زنجیره دریافت داده، پالایش SHA-256، سطوح اقدام ۱ تا ۵ و محدودیت‌ها چیست؟',
                'How do ingestion, SHA-256 sanitization, Tiers 1–5, and API boundaries actually work?'
              ),
              cta: t('مطالعه مستندات فنی ←', 'Read Technical Docs →'),
              to: '/docs',
            },
            {
              role: t('اساتید و ارزیابان دانشگاهی', 'Professors & Evaluators'),
              question: t(
                'مسئله، معماری، ADRها، شواهد تست و افشای شفاف استفاده از هوش مصنوعی چیست؟',
                'What motivated the design, how was it validated, and where was AI used?'
              ),
              cta: t('ورود به پرونده ۴ فاز ←', 'Open 4-Phase Dossier →'),
              to: '/dossier',
            },
            {
              role: t('مشتریان، شرکا و سرمایه‌گذاران', 'Customers, Partners & Investors'),
              question: t(
                'تمایز واقعی نسبت به رقبا، فرضیات مدل درآمدی و نقشه راه محصول کدام است؟',
                'How does LogBridge differ from 6 alternatives, and what is live vs planned?'
              ),
              cta: t('ویژگی‌ها و مقایسه ←', 'Features & Comparison →'),
              to: '/features',
            },
          ].map((path) => (
            <Link
              key={path.to}
              to={path.to}
              className="group p-5 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-emerald-600/60 transition-colors flex flex-col justify-between gap-4"
            >
              <div className="space-y-2">
                <h3 className="text-[15px] font-bold text-[var(--text-primary)]">{path.role}</h3>
                <p className="text-[13px] text-[var(--text-secondary)] leading-relaxed">{path.question}</p>
              </div>
              <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-400 group-hover:underline">
                {path.cta}
              </span>
            </Link>
          ))}
        </div>
      </section>

      {/* Regulatory Governance & Honest Capability Availability */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3 pb-3 border-b border-[var(--border-subtle)]">
          <div className="space-y-1 max-w-3xl">
            <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-400 block">
              {t('حاکمیت مقرراتی و شفافیت قابلیت‌ها', 'Governance & Capability Transparency')}
            </span>
            <h2 className="text-xl sm:text-2xl font-bold text-[var(--text-primary)]">
              {t(
                'هم‌راستایی با چارچوب‌های امنیتی، بدون ادعای گواهینامه جعلی',
                'Aligned With Security Frameworks — Without Unverified Compliance Claims'
              )}
            </h2>
          </div>
          <Link
            to="/security-demo"
            className="text-xs font-semibold text-emerald-700 dark:text-emerald-400 hover:underline whitespace-nowrap"
          >
            {t('مشاهده زنجیره ردیابی ۹ مرحله‌ای ←', 'Inspect 9-Stage Traceability →')}
          </Link>
        </div>

        <p className="text-xs text-[var(--text-secondary)] bg-[var(--bg-card)] border border-[var(--border-subtle)] rounded-xl px-4 py-3 font-mono overflow-x-auto whitespace-nowrap">
          Framework → Requirement → Control → Organization Policy → Incident → Action → Evidence → Verification → Audit
        </p>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <div className="lg:col-span-5 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
            <div className="px-5 py-3 border-b border-[var(--border-subtle)] text-xs font-semibold text-[var(--text-primary)]">
              {t('مرجع چارچوب‌های ثبت‌شده', 'Canonical Framework Registry')}
            </div>
            <ul className="divide-y divide-[var(--border-subtle)] text-xs">
              {CANONICAL_FRAMEWORK_REGISTRY.map((fw) => (
                <li key={fw.frameworkCode} className="px-5 py-3 space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-[var(--text-primary)]">{fw.frameworkName}</span>
                    <span
                      className={`font-mono text-[11px] ${
                        fw.verificationStatus === 'verified'
                          ? 'text-emerald-700 dark:text-emerald-400'
                          : 'text-amber-800 dark:text-amber-300 font-semibold'
                      }`}
                    >
                      {fw.verificationStatus.toUpperCase()}
                    </span>
                  </div>
                  <p className="text-[11px] text-[var(--text-secondary)]">
                    {fw.issuingAuthority} · {fw.version}
                  </p>
                </li>
              ))}
            </ul>
            <p className="px-5 py-3 border-t border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)] leading-relaxed">
              {t(
                'LogBridge دارای گواهینامه ISO/IEC 27001، NIST یا افتا نیست؛ این پلتفرم ابزارهای فنی پشتیبانی از حاکمیت سازمانی را فراهم می‌کند.',
                'LogBridge is NOT certified by ISO, NIST, or AFTA. It provides governance, evidence, and traceability workflows for organizations managing their own obligations.'
              )}
            </p>
          </div>

          <div className="lg:col-span-7 border border-[var(--border-subtle)] rounded-2xl bg-[var(--bg-card)] overflow-hidden">
            <div className="px-5 py-3 border-b border-[var(--border-subtle)] text-xs font-semibold text-[var(--text-primary)]">
              {t('وضعیت واقعی قابلیت‌های محصول', 'Product Capability Status')}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-[var(--bg-surface)] text-[var(--text-secondary)]">
                  <tr>
                    <th className="text-start font-semibold px-4 py-2.5">{t('قابلیت', 'Capability')}</th>
                    <th className="text-start font-semibold px-4 py-2.5">{t('وضعیت استاندارد', 'Canonical Status')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {PLATFORM_CAPABILITY_STATUSES.map((row) => (
                    <tr key={row.capability}>
                      <td className="px-4 py-3">
                        <div className="font-semibold text-[var(--text-primary)]">{row.capability}</div>
                        <div className="text-xs text-[var(--text-secondary)] mt-0.5 leading-relaxed">{row.detail}</div>
                      </td>
                      <td className="px-4 py-3 align-top whitespace-nowrap">
                        <span
                          className={`bidi-code font-semibold px-2 py-0.5 rounded border text-[11px] ${
                            row.canonicalStatus === 'VERIFIED' || row.canonicalStatus === 'VERIFIED_WITH_LIMITATIONS'
                              ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-800 dark:text-emerald-300'
                              : row.canonicalStatus === 'BLOCKED' || row.canonicalStatus === 'FAILED'
                              ? 'border-amber-500/40 bg-amber-500/10 text-amber-900 dark:text-amber-300'
                              : 'border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--text-secondary)]'
                          }`}
                        >
                          {row.canonicalStatus}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </section>

      {/* CTA Strip */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="p-7 sm:p-9 rounded-3xl bg-neutral-900 dark:bg-[#292426] border border-neutral-800 text-white flex flex-col lg:flex-row lg:items-center justify-between gap-6">
          <div className="space-y-2 min-w-0">
            <h2 className="text-xl sm:text-2xl font-bold">
              {t('آماده آزمودن هر ۴ محیط LogBridge هستید؟', 'Ready to Walk Through All 4 LogBridge Environments?')}
            </h2>
            <p className="text-xs sm:text-sm text-neutral-300 max-w-2xl leading-relaxed">
              {t(
                'با حساب‌های دموی تفکیک‌شده وارد کنسول سازمان، میزکار متخصصان تأییدشده و پنل مدیر کل پلتفرم شوید.',
                'Sign in with role-isolated demo accounts to test Organization Onboarding, Incident Triage, Sanitization Approval, Expert Collaboration, and Platform Governance.'
              )}
            </p>
          </div>
          <div className="flex flex-wrap gap-3 min-w-0 lg:justify-end">
            <Link
              to="/login"
              className="inline-flex items-center gap-2 px-5 py-3 rounded-2xl bg-emerald-500 hover:bg-emerald-600 text-neutral-950 font-bold text-xs whitespace-nowrap transition"
            >
              <Users className="w-4 h-4" />
              <span>{t('انتخاب حساب دمو', 'Choose Demo Account')}</span>
            </Link>
            <Link
              to="/dossier"
              className="inline-flex items-center gap-2 px-5 py-3 rounded-2xl border border-emerald-400/60 bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-200 font-semibold text-xs whitespace-nowrap transition"
            >
              <span>{t('پرونده ۴ فاز و ۷۱ مؤلفه', '4-Phase Dossier & Rubric')}</span>
            </Link>
            <Link
              to="/signup"
              className="inline-flex items-center gap-2 px-5 py-3 rounded-2xl border border-neutral-600 hover:border-emerald-400 text-white font-semibold text-xs whitespace-nowrap transition"
            >
              <span>{t('ساخت فضای کار سازمان', 'Create Org Workspace')}</span>
            </Link>
            <Link
              to="/docs"
              className="inline-flex items-center gap-2 px-5 py-3 rounded-2xl border border-neutral-700 hover:border-emerald-400 text-white font-semibold text-xs whitespace-nowrap transition"
            >
              <span>{t('مطالعه مستندات معماری', 'Read Architecture Docs')}</span>
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
};
