/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { useParams } from 'react-router-dom';
import { DataModeToggle } from '../../components/common/LiveBackendControls';
import { LiveOrgSlosPanel } from '../../components/slos/LiveOrgSlosPanel';
import { SloGovernanceDashboard } from '../../components/slos/SloGovernanceDashboard';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { PageHeader } from '../../components/ui/PageHeader';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';

interface DemoSloItem {
  id: string;
  name: string;
  service: string;
  sliType: 'availability' | 'error_rate' | 'latency';
  targetPct: number;
  observedSliPct: number;
  windowDays: 7 | 30 | 90;
  consumedBudgetPct: number;
  burnRate: number;
  status: 'healthy' | 'warning' | 'breaching';
}

const DEMO_SLOS: DemoSloItem[] = [
  {
    id: 'demo-slo-1',
    name: 'Checkout API Availability',
    service: 'checkout-api · prod',
    sliType: 'availability',
    targetPct: 99.9,
    observedSliPct: 99.94,
    windowDays: 30,
    consumedBudgetPct: 60.0,
    burnRate: 0.6,
    status: 'healthy',
  },
  {
    id: 'demo-slo-2',
    name: 'Auth Gateway Latency (<200ms)',
    service: 'auth-gateway · prod',
    sliType: 'latency',
    targetPct: 99.0,
    observedSliPct: 98.4,
    windowDays: 7,
    consumedBudgetPct: 160.0,
    burnRate: 2.4,
    status: 'breaching',
  },
];

export const OrgSlosPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { organizations } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const [activeTab, setActiveTab] = useState<'slos' | 'governance'>('slos');
  const [demoSlos, setDemoSlos] = useState<DemoSloItem[]>(DEMO_SLOS);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('قابلیت اطمینان سرویس', 'Service Reliability & Error Budgets')}
        title={t('اهداف سطح سرویس (SLO) و بودجه خطا', 'Service Level Objectives & Error Budgets')}
        subtitle={t(
          'تعریف اهداف دسترس‌پذیری، نرخ خطا و تاخیر مبتنی بر تله‌متری واقعی همراه با محاسبه نرخ سوخت و اتصال خودکار به هشدارها و رخدادها.',
          'Deterministic availability, error-rate, and latency SLOs backed by real telemetry, error-budget burn rates, and alert/incident correlation.'
        )}
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' && (
        <div className="flex items-center gap-2 border-b border-[var(--border-subtle)] pb-2">
          <button
            type="button"
            onClick={() => setActiveTab('slos')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer ${
              activeTab === 'slos'
                ? 'bg-emerald-600 text-white'
                : 'bg-[var(--bg-card)] border border-[var(--border-subtle)]'
            }`}
          >
            {t('SLOها و ارزیابی‌ها', 'SLOs & Evaluations')}
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('governance')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer ${
              activeTab === 'governance'
                ? 'bg-emerald-600 text-white'
                : 'bg-[var(--bg-card)] border border-[var(--border-subtle)]'
            }`}
          >
            {t('حاکمیت، بودجه خطا و سیاست‌ها', 'Governance & Policies')}
          </button>
        </div>
      )}

      {dataSourceMode === 'api' ? (
        activeTab === 'governance' ? (
          <SloGovernanceDashboard orgSlug={orgSlug || org.slug} />
        ) : (
          <LiveOrgSlosPanel
            orgSlug={orgSlug || org.slug}
            onSwitchToDemo={() => setDataSourceMode('demo')}
          />
        )
      ) : (
        <div className="space-y-4">
          <DemoNotice
            text={t(
              'این نما از داده‌های نمونه درون مرورگر استفاده می‌کند. برای مدیریت SLOهای واقعی سازمان به API زنده بکند بروید.',
              'Interactive Demo Sandbox SLO preview. Switch to Live Backend API to manage real organization SLOs and burn-rate alerts.'
            )}
          />
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {demoSlos.map((item) => (
              <div
                key={item.id}
                className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-bold">{item.name}</h3>
                    <p className="text-xs text-[var(--text-muted)]">
                      {item.service} · {item.sliType} · {item.windowDays}d
                    </p>
                  </div>
                  <span
                    className={`text-xs font-bold ${
                      item.status === 'breaching' ? 'text-rose-600' : 'text-emerald-600'
                    }`}
                  >
                    {item.status === 'breaching' ? 'Breaching' : 'Healthy'}
                  </span>
                </div>
                <div className="flex items-center justify-between text-xs font-mono tabular-nums">
                  <span>
                    SLI: {item.observedSliPct.toFixed(2)}% / {item.targetPct}%
                  </span>
                  <span>
                    Budget Consumed: {item.consumedBudgetPct.toFixed(1)}% · Burn {item.burnRate}x
                  </span>
                </div>
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() =>
                      setDemoSlos((prev) =>
                        prev.map((row) =>
                          row.id === item.id
                            ? {
                                ...row,
                                observedSliPct: row.targetPct,
                                consumedBudgetPct: 50,
                                burnRate: 0.5,
                                status: 'healthy',
                              }
                            : row
                        )
                      )
                    }
                    className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold cursor-pointer"
                  >
                    {t('شبیه‌سازی ارزیابی', 'Simulate Evaluation')}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
