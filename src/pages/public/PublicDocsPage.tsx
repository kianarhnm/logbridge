/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { DETAILED_DOCUMENTATION_ITEMS } from '../../data/logBridgeDocsData';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { PageHeader } from '../../components/ui/PageHeader';
import { FilterBar } from '../../components/ui/FilterBar';
import { StatusBadge } from '../../components/ui/StatusBadge';
import { ArrowLeft, BookOpen } from 'lucide-react';

export const PublicDocsPage: React.FC = () => {
  const { docId } = useParams<{ docId?: string }>();
  const { lang, t } = useUiPreferences();
  const navigate = useNavigate();
  const [search, setSearch] = useState('');

  if (docId) {
    const doc = DETAILED_DOCUMENTATION_ITEMS.find((d) => d.id === docId);
    if (!doc) {
      return (
        <div className="max-w-4xl mx-auto px-4 py-12 space-y-4">
          <h1 className="text-xl font-extrabold">{t('سند مورد نظر یافت نشد', 'Document Not Found')}</h1>
          <Link to="/docs" className="text-xs font-bold text-emerald-600 hover:underline">
            {t('بازگشت به فهرست مستندات', 'Back to Documentation Index')}
          </Link>
        </div>
      );
    }

    const sections = [
      { title: t('مقدمه', 'Introduction'), body: doc.introduction[lang] },
      { title: t('تعریف دقیق', 'Definition'), body: doc.definition[lang] },
      { title: t('چرایی وجود', 'Why It Exists'), body: doc.whyExists[lang] },
      { title: t('مسئله حل‌شده', 'Problem Addressed'), body: doc.problemAddressed[lang] },
      { title: t('نحوه عملکرد', 'How It Works'), body: doc.howItWorks[lang] },
      { title: t('مثال واقعی', 'Realistic Scenario'), body: doc.realisticExample[lang] },
      { title: t('رویکرد پیاده‌سازی', 'Implementation Approach'), body: doc.implementationApproach[lang] },
      { title: t('روش ارزیابی', 'Evaluation Method'), body: doc.evaluationMethod[lang] },
    ];

    return (
      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-6">
        <button
          onClick={() => navigate('/docs')}
          className="inline-flex items-center gap-2 text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline cursor-pointer"
        >
          <ArrowLeft className="w-4 h-4 rtl:rotate-180" />
          <span>{t('بازگشت به فهرست مستندات', 'Back to Documentation Index')}</span>
        </button>

        <PageHeader
          eyebrow={`DOC-${doc.groupId}${doc.itemNumber}`}
          title={doc.title[lang]}
          subtitle={doc.summary[lang]}
        />

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {sections.map((s, i) => (
            <div key={i} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
              <h3 className="text-sm font-extrabold text-emerald-600 dark:text-emerald-400">{s.title}</h3>
              <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{s.body}</p>
            </div>
          ))}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
            <h3 className="text-sm font-extrabold">{t('اجزای اصلی', 'Main Components')}</h3>
            <ul className="list-disc list-inside space-y-1 text-xs text-[var(--text-secondary)]">
              {doc.mainComponents[lang].map((c, idx) => (
                <li key={idx}>{c}</li>
              ))}
            </ul>
          </div>
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
            <h3 className="text-sm font-extrabold">{t('گام‌های فرآیند', 'Step-by-Step Process')}</h3>
            <ul className="list-disc list-inside space-y-1 text-xs text-[var(--text-secondary)]">
              {doc.stepByStepProcess[lang].map((c, idx) => (
                <li key={idx}>{c}</li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    );
  }

  const filtered = DETAILED_DOCUMENTATION_ITEMS.filter((item) => {
    if (!search.trim()) return true;
    const q = search.toLowerCase();
    return (
      item.title[lang].toLowerCase().includes(q) ||
      item.summary[lang].toLowerCase().includes(q)
    );
  });

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-6">
      <PageHeader
        eyebrow="ARCHITECTURE & PRODUCT DOCS"
        title={t('مرکز مستندات فنی و معماری LogBridge', 'LogBridge Documentation & Architecture Center')}
        subtitle={t(
          'مرجع کامل مفاهیم کسب‌وکار، ساختار ۶ ماژول، جریان پالایش امن اسرار و معماری همکاری با متخصصان.',
          'Complete system specifications covering product positioning, 6 monitoring modules, sanitization workflows, and expert collaboration architecture.'
        )}
      />

      <FilterBar
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder={t('جستجو در مستندات...', 'Search documentation topics...')}
      />

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {filtered.map((item) => (
          <Link
            key={item.id}
            to={`/docs/${item.id}`}
            className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-2.5 block"
          >
            <div className="flex items-center justify-between">
              <span className="font-mono text-[11px] font-bold text-emerald-600 dark:text-emerald-400">
                GROUP {item.groupId} // #{item.itemNumber}
              </span>
              <StatusBadge label={t('در دسترس', 'Available')} tone="success" />
            </div>
            <h3 className="text-sm font-extrabold text-[var(--text-primary)] flex items-center gap-2">
              <BookOpen className="w-4 h-4 text-emerald-500 shrink-0" />
              <span>{item.title[lang]}</span>
            </h3>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{item.summary[lang]}</p>
          </Link>
        ))}
      </div>
    </div>
  );
};
