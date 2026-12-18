/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';
import { DataModeToggle } from '../../components/common/LiveBackendControls';
import { ChangeDependencyGraph } from '../../components/changes/ChangeDependencyGraph';
import { ChangeImpactPanel } from '../../components/changes/ChangeImpactPanel';
import { LiveOrgChangesConsole } from '../../components/changes/LiveOrgChangesConsole';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/StatusBadge';
import {
  DEMO_CHANGES_LIST,
  DEMO_CHANGE_DETAILS_BY_ID,
} from '../../demo/changeImpactDemoData';
import {
  associationTone,
  formatUtcTimestamp,
  getAssociationLabel,
  getChangeStatusLabel,
  getChangeTypeLabel,
  statusTone,
} from '../../services/changeImpactApiService';

export const OrgChangesPage: React.FC = () => {
  const { orgSlug, changeId } = useParams<{ orgSlug: string; changeId?: string }>();
  const { lang, t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { organizations } = usePlatformStore();

  const { org, isDemoOrg, isBackendOrg } = useResolvedOrg(orgSlug);
  const effectiveOrgSlug = orgSlug || org.slug;
  const matchesKnownDemoOrg = Boolean(
    orgSlug && organizations.some((o) => o.slug === orgSlug)
  );

  // Strict Live/Demo separation: non-demo or backend-backed orgs are locked to 'api'
  // with no Demo Sandbox toggle and no silent fallback on API failure.
  const allowDemo = isDemoOrg && matchesKnownDemoOrg && !isBackendOrg;

  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    allowDemo && !apiBearerToken.trim() ? 'demo' : 'api'
  );
  const [selectedDemoId, setSelectedDemoId] = useState<string>(
    DEMO_CHANGES_LIST[0]?.id || ''
  );

  const effectiveMode: 'demo' | 'api' = allowDemo ? dataSourceMode : 'api';
  const activeDemoDetail =
    DEMO_CHANGE_DETAILS_BY_ID[selectedDemoId] ||
    DEMO_CHANGE_DETAILS_BY_ID[DEMO_CHANGES_LIST[0]?.id || ''];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('هوشمندی عملیاتی · تحلیل اثر تغییرات', 'Operational Intelligence · Change Impact Analysis')}
        title={t('تحلیل اثر تغییرات و همبستگی غیرعلّی', 'Change Impact Analysis')}
        subtitle={t(
          'ثبت استقرارها، تغییرات پیکربندی و مهاجرت‌ها و مقایسه قطعی تله‌متری مبنا در برابر پساتغییر، وابستگی‌های سرویس، هشدارها، رخدادها و SLOها در محدوده مجوزهای RBAC.',
          'Track deployments, configuration updates, and migrations with deterministic baseline vs. post-change telemetry, dependency scope, alerts, incidents, and SLO comparisons scoped by RBAC.'
        )}
      />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5 text-xs">
          <Link
            to={`/org/${encodeURIComponent(effectiveOrgSlug)}/overview`}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold"
          >
            {t('نمای کلی عملیات', 'Overview')}
          </Link>
          <Link
            to={`/org/${encodeURIComponent(effectiveOrgSlug)}/dependencies`}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold"
          >
            {t('وابستگی‌ها', 'Dependencies')}
          </Link>
          <Link
            to={`/org/${encodeURIComponent(effectiveOrgSlug)}/observability`}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold"
          >
            {t('مشاهده‌پذیری', 'Observability')}
          </Link>
          <Link
            to={`/org/${encodeURIComponent(effectiveOrgSlug)}/incidents`}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold"
          >
            {t('رخدادها', 'Incidents')}
          </Link>
          <Link
            to={`/org/${encodeURIComponent(effectiveOrgSlug)}/slos`}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold"
          >
            {t('اهداف SLO', 'SLOs')}
          </Link>
        </div>

        {allowDemo && (
          <DataModeToggle mode={effectiveMode} onChange={setDataSourceMode} />
        )}
      </div>

      {effectiveMode === 'api' ? (
        <LiveOrgChangesConsole
          orgSlug={effectiveOrgSlug}
          initialChangeId={changeId || ''}
          onSwitchToDemo={allowDemo ? () => setDataSourceMode('demo') : undefined}
        />
      ) : (
        <div className="space-y-4">
          <DemoNotice
            text={t(
              'حالت سندباکس دموی ایزوله (داده‌های مصنوعی): این نمونه‌ها صرفاً برای آشنایی با ساختار تحلیل اثر تغییرات هستند و هیچ‌گاه با داده‌های زنده بکند ترکیب یا جایگزین نمی‌شوند. برای ارزیابی داده‌های واقعی از دکمه «API زنده بکند» استفاده کنید.',
              'Isolated Demo Sandbox (synthetic fixtures only): These records are strictly synthetic illustrations and are never merged with or silently substituted for live backend data. Switch to Live Backend API above to inspect persisted records.'
            )}
          />

          <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
            <aside className="xl:col-span-4 space-y-2">
              {DEMO_CHANGES_LIST.map((item) => {
                const selected = item.id === activeDemoDetail?.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setSelectedDemoId(item.id)}
                    className={`w-full text-start p-3.5 rounded-xl border transition cursor-pointer space-y-2 ${
                      selected
                        ? 'border-emerald-500 bg-emerald-500/5'
                        : 'border-[var(--border-subtle)] bg-[var(--bg-card)]'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-xs font-extrabold text-[var(--text-primary)]">{item.title}</p>
                      <StatusBadge
                        label={getChangeStatusLabel(item.status, t)}
                        tone={statusTone(item.status)}
                      />
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                      <span className="px-1.5 py-0.5 rounded bg-[var(--bg-panel)] text-[var(--text-secondary)]">
                        {getChangeTypeLabel(item.change_type, t)}
                      </span>
                      {item.latest_analysis && (
                        <StatusBadge
                          label={getAssociationLabel(item.latest_analysis.association_level, t)}
                          tone={associationTone(item.latest_analysis.association_level)}
                        />
                      )}
                    </div>
                    <p className="text-[10px] font-mono text-[var(--text-muted)]" dir="ltr">
                      {formatUtcTimestamp(item.started_at, lang)}
                    </p>
                  </button>
                );
              })}
            </aside>

            {activeDemoDetail && (
              <div className="xl:col-span-8 space-y-4">
                <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 sm:p-5 space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge
                      label={t('فیکسچر مصنوعی دمو', 'Synthetic Demo Fixture')}
                      tone="warning"
                    />
                    <StatusBadge
                      label={getChangeStatusLabel(activeDemoDetail.status, t)}
                      tone={statusTone(activeDemoDetail.status)}
                    />
                  </div>
                  <h2 className="text-base font-extrabold text-[var(--text-primary)]">
                    {activeDemoDetail.title}
                  </h2>
                  <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
                    {activeDemoDetail.description}
                  </p>
                </section>

                <ChangeImpactPanel
                  analysis={activeDemoDetail.latest_analysis}
                  analysisHistory={activeDemoDetail.analysis_history}
                  selectedAnalysisId={activeDemoDetail.latest_analysis?.id || null}
                  canAnalyze={false}
                  analyzing={false}
                  loadingSnapshot={false}
                  onRunAnalysis={() => undefined}
                  onSelectAnalysis={() => undefined}
                  isDemoMode
                />

                {activeDemoDetail.latest_analysis && (
                  <ChangeDependencyGraph
                    directServices={activeDemoDetail.latest_analysis.direct_services}
                    dependentServices={activeDemoDetail.latest_analysis.dependent_services}
                    upstreamServices={activeDemoDetail.latest_analysis.upstream_services}
                    edges={activeDemoDetail.latest_analysis.dependency_edges}
                  />
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
