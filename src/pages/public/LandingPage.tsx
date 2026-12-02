/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { Suspense, lazy } from 'react';
import { Link } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { CANONICAL_MODULES } from '../../demo/modulesMeta';
import { ConceptualArchitectureDiagram } from '../../components/explanation/ConceptualArchitectureDiagram';
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  Lock,
  Plug,
  ShieldCheck,
  Users,
} from 'lucide-react';

const Lazy3DCore = lazy(() =>
  import('../../components/common/Signature3DLogAnimation').then((m) => ({
    default: m.Signature3DLogAnimation,
  }))
);

export const LandingPage: React.FC = () => {
  const { lang, t } = useUiPreferences();

  const mvpStages = [
    {
      num: '01',
      title: t('اتصال و دریافت رویداد', 'Connect & Ingest'),
      desc: t('اتصال به ابزارهای پایش فعلی و گروه‌بندی در ۶ ماژول.', 'Connect existing monitoring tools across 6 operational modules.'),
    },
    {
      num: '02',
      title: t('تبدیل به رخداد', 'Manage Incidents'),
      desc: t('همبسته‌سازی هشدارها و مدیریت چرخه عمر رخداد.', 'Correlate alerts into structured incidents with priority & ownership.'),
    },
    {
      num: '03',
      title: t('پالایش و تایید اسرار', 'Sanitize & Approve'),
      desc: t('حذف داده‌های حساس و تایید انسانی آرتیفکت پیش از اشتراک.', 'Redact secrets and approve the exact shareable artifact.'),
    },
    {
      num: '04',
      title: t('انتخاب متخصص تاییدشده', 'Select Vetted Expert'),
      desc: t('انتشار پرونده پالایش‌شده و انتخاب یک پروپوزال.', 'Invite verified specialists and select a single remediation proposal.'),
    },
    {
      num: '05',
      title: t('همکاری و حفظ دانش', 'Collaborate & Archive'),
      desc: t('حل مسئله در اتاق امن و ثبت در پایگاه دانش سازمان.', 'Resolve inside an isolated room and archive the approved runbook.'),
    },
  ];

  return (
    <div className="space-y-14 pb-12">
      {/* Hero Section: Directly answers Problem, Audience, How it works, Differentiation, Expert Collaboration */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pt-8 sm:pt-12">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-center">
          <div className="lg:col-span-6 space-y-5">
            <span className="inline-flex items-center gap-2 text-xs font-bold text-emerald-700 dark:text-emerald-400">
              <ShieldCheck className="w-4 h-4" />
              <span>
                {t(
                  'برای تیم‌های مهندسی، DevOps و عملیات فناوری اطلاعات',
                  'For Engineering, DevOps & IT Operations Teams'
                )}
              </span>
            </span>

            <h1 className="text-3xl sm:text-4xl lg:text-5xl font-extrabold tracking-tight leading-tight text-[var(--text-primary)]">
              {t(
                'مدیریت رخدادهای فنی و همکاری امن با متخصصان، بدون افشای داده‌های محرمانه',
                'Resolve Complex Incidents With Verified Experts—Without Exposing Raw Secrets'
              )}
            </h1>

            <p className="text-sm sm:text-base text-[var(--text-secondary)] leading-relaxed">
              {t(
                'LogBridge جایگزین Sentry، Zabbix یا Prometheus نیست؛ بلکه رویدادهای آن‌ها را به رخدادهای ساختاریافته تبدیل می‌کند، شواهد حساس را با تایید انسانی پالایش می‌کند و مسیر امن همکاری با متخصصان و ذخیره دانش سازمانی را می‌سازد.',
                'LogBridge does not replace Sentry, Zabbix, or Prometheus. It turns their scattered alerts into structured incidents, sanitizes sensitive evidence under explicit admin approval, connects vetted specialists, and preserves approved fixes as organizational knowledge.'
              )}
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <Link
                to="/login"
                className="inline-flex items-center gap-2 px-5 py-3 rounded-2xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs sm:text-sm font-bold whitespace-nowrap shadow-sm transition"
              >
                <span>{t('ورود به دموی تعاملی', 'Explore Interactive Demo')}</span>
                <ArrowRight className="w-4 h-4 rtl:rotate-180" />
              </Link>
              <Link
                to="/register-organization"
                className="inline-flex items-center gap-2 px-5 py-3 rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-card)] hover:border-emerald-500 text-xs sm:text-sm font-bold whitespace-nowrap transition"
              >
                <span>{t('شروع فضای کار سازمان', 'Create Org Workspace')}</span>
              </Link>
              <Link
                to="/experts/apply"
                className="inline-flex items-center gap-1.5 px-3 py-3 text-xs sm:text-sm font-bold text-emerald-700 dark:text-emerald-400 hover:underline whitespace-nowrap"
              >
                <span>{t('ثبت‌نام متخصصان', 'Apply as Expert')}</span>
              </Link>
            </div>

            <div className="grid grid-cols-3 gap-4 pt-3 border-t border-[var(--border-subtle)] text-xs">
              <div>
                <span className="font-mono font-extrabold text-lg text-emerald-600 dark:text-emerald-400 tabular-nums block">
                  6
                </span>
                <span className="text-[var(--text-secondary)]">{t('ماژول پایش یکپارچه', 'Monitoring Modules')}</span>
              </div>
              <div>
                <span className="font-mono font-extrabold text-lg text-emerald-600 dark:text-emerald-400 block">
                  {t('تایید انسانی', 'Human Gate')}
                </span>
                <span className="text-[var(--text-secondary)]">{t('کنترل اشتراک شواهد', 'Before Expert Sharing')}</span>
              </div>
              <div>
                <span className="font-mono font-extrabold text-lg text-emerald-600 dark:text-emerald-400 tabular-nums block">
                  4
                </span>
                <span className="text-[var(--text-secondary)]">{t('محیط مجزای دسترسی', 'Isolated Workspaces')}</span>
              </div>
            </div>
          </div>

          <div className="lg:col-span-6">
            <Suspense
              fallback={
                <div className="h-[360px] rounded-2xl bg-neutral-900 border border-neutral-800 flex items-center justify-center text-xs font-mono text-neutral-400">
                  Loading Telemetry Core Visualization...
                </div>
              }
            >
              <Lazy3DCore variant="hero" />
            </Suspense>
          </div>
        </div>
      </section>

      {/* Core 5-Stage End-to-End Flow */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2">
          <div>
            <span className="text-[11px] font-semibold uppercase tracking-wider text-emerald-600 dark:text-emerald-400">
              {t('جریان اصلی محصول', 'Core Workflow')}
            </span>
            <h2 className="text-xl sm:text-2xl font-extrabold">
              {t('از هشدار خام تا راه‌حل تاییدشده و پایگاه دانش', 'From Raw Telemetry to Verified Resolution & Runbooks')}
            </h2>
          </div>
          <Link to="/how-it-works" className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap">
            {t('مشاهده جزئیات کامل مراحل ←', 'Full 15-Step Breakdown →')}
          </Link>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
          {mvpStages.map((stage) => (
            <div
              key={stage.num}
              className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2"
            >
              <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                {stage.num}
              </span>
              <h3 className="text-sm font-extrabold text-[var(--text-primary)]">{stage.title}</h3>
              <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{stage.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Why LogBridge Differs */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
          {[
            {
              icon: Plug,
              title: t('مکمل ابزارهای مانیتورینگ موجود', 'Complements Your Monitoring Stack'),
              desc: t(
                'به جای تعویض زیرساخت پایش فعلی، هشدارها و لاگ‌های Sentry، Zabbix و Prometheus را در یک چرخه رخداد یکپارچه می‌کند.',
                'Connects to Sentry, Zabbix, and Prometheus so engineering teams keep their agents while gaining unified incident governance.'
              ),
            },
            {
              icon: Lock,
              title: t('پالایش کنترل‌شده با ابطال خودکار تایید', 'Privacy Gate With Approval Invalidation'),
              desc: t(
                'داده‌های حساس قبل از خروج از سازمان پالایش می‌شوند؛ هر ویرایش تایید قبلی را باطل می‌کند و تا امضای مدیر چیزی منتشر نمی‌شود.',
                'Raw telemetry stays inside your tenant. Sanitized artifacts track version digests, and any edit invalidates prior sharing approval.'
              ),
            },
            {
              icon: BookOpen,
              title: t('حفظ راه‌حل‌های تاییدشده به عنوان دانش', 'Resolutions Preserved as Runbooks'),
              desc: t(
                'همکاری متخصص صرفاً با ثبت گزارش حل نهایی و تایید مدیر بسته می‌شود تا دانش فنی همیشه درون سازمان باقی بماند.',
                'Approved expert Resolution Reports close the incident and automatically archive root-cause runbooks into your Knowledge Base.'
              ),
            },
          ].map((card, i) => {
            const Icon = card.icon;
            return (
              <div
                key={i}
                className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
              >
                <div className="w-9 h-9 rounded-xl bg-emerald-500/12 text-emerald-600 dark:text-emerald-400 flex items-center justify-center">
                  <Icon className="w-5 h-5" />
                </div>
                <h3 className="text-base font-extrabold text-[var(--text-primary)]">{card.title}</h3>
                <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{card.desc}</p>
              </div>
            );
          })}
        </div>
      </section>

      {/* 6 Canonical Monitoring Domains Preview */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3">
          <div>
            <span className="text-[11px] font-semibold uppercase tracking-wider text-emerald-600 dark:text-emerald-400">
              {t('ساختار پایش استاندارد', 'Canonical Taxonomy')}
            </span>
            <h2 className="text-xl sm:text-2xl font-extrabold">{t('۶ ماژول یکپارچه پایش فنی', 'Six Canonical Monitoring Modules')}</h2>
          </div>
          <Link to="/domains" className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap">
            {t('مشاهده جزئیات ۶ ماژول ←', 'Explore All 6 Modules →')}
          </Link>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {CANONICAL_MODULES.map((m) => (
            <div
              key={m.id}
              className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2"
            >
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                  0{m.order} · {m.shortTitle[lang]}
                </span>
                <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
              </div>
              <h3 className="text-sm font-extrabold">{m.title[lang]}</h3>
              <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{m.subtitle[lang]}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Interactive Conceptual Architecture Diagram */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <ConceptualArchitectureDiagram />
      </section>

      {/* CTA Strip */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="p-7 sm:p-8 rounded-3xl bg-neutral-900 dark:bg-[#292426] border border-neutral-800 text-white flex flex-col md:flex-row items-center justify-between gap-6">
          <div className="space-y-2">
            <h2 className="text-xl sm:text-2xl font-extrabold">
              {t('آماده آزمودن هر ۴ محیط LogBridge هستید؟', 'Ready to Walk Through All 4 LogBridge Environments?')}
            </h2>
            <p className="text-xs sm:text-sm text-neutral-300 max-w-2xl">
              {t(
                'با حساب‌های دموی تفکیک‌شده وارد کنسول سازمان، میزکار متخصصان تاییدشده و پنل مدیر کل پلتفرم شوید.',
                'Sign in with role-isolated demo accounts to test Organization Onboarding, Incident Triage, Sanitization Approval, Expert Collaboration, and Platform Governance.'
              )}
            </p>
          </div>
          <div className="flex flex-wrap gap-3 shrink-0">
            <Link
              to="/login"
              className="inline-flex items-center gap-2 px-5 py-3 rounded-2xl bg-emerald-500 hover:bg-emerald-600 text-neutral-950 font-extrabold text-xs whitespace-nowrap transition"
            >
              <Users className="w-4 h-4" />
              <span>{t('انتخاب حساب دمو', 'Choose Demo Account')}</span>
            </Link>
            <Link
              to="/docs"
              className="inline-flex items-center gap-2 px-5 py-3 rounded-2xl border border-neutral-700 hover:border-emerald-400 text-white font-bold text-xs whitespace-nowrap transition"
            >
              <span>{t('مطالعه مستندات معماری', 'Read Architecture Docs')}</span>
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
};
