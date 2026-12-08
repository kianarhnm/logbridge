/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useMemo, useState } from 'react';
import { useParams } from 'react-router-dom';
import { GitBranch, ShieldAlert } from 'lucide-react';
import { DataModeToggle } from '../../components/common/LiveBackendControls';
import { LiveOrgDependenciesPanel } from '../../components/dependencies/LiveOrgDependenciesPanel';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { PageHeader } from '../../components/ui/PageHeader';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';

interface DemoDependencyEdge {
  id: string;
  source: string;
  target: string;
  type: 'hard' | 'soft' | 'async';
  protocol: string;
  sourceMode: 'manual' | 'observed';
  targetHealth: 'healthy' | 'degraded' | 'unknown';
  sourceHealth: 'healthy' | 'degraded' | 'unknown';
}

const INITIAL_DEMO_EDGES: DemoDependencyEdge[] = [
  {
    id: 'demo-edge-1',
    source: 'checkout-api',
    target: 'payment-gateway',
    type: 'hard',
    protocol: 'grpc',
    sourceMode: 'manual',
    sourceHealth: 'healthy',
    targetHealth: 'degraded',
  },
  {
    id: 'demo-edge-2',
    source: 'web-storefront',
    target: 'checkout-api',
    type: 'hard',
    protocol: 'https',
    sourceMode: 'observed',
    sourceHealth: 'healthy',
    targetHealth: 'healthy',
  },
  {
    id: 'demo-edge-3',
    source: 'payment-gateway',
    target: 'ledger-postgres',
    type: 'hard',
    protocol: 'sql',
    sourceMode: 'manual',
    sourceHealth: 'degraded',
    targetHealth: 'healthy',
  },
  {
    id: 'demo-edge-4',
    source: 'receipt-worker',
    target: 'payment-gateway',
    type: 'async',
    protocol: 'kafka',
    sourceMode: 'observed',
    sourceHealth: 'unknown',
    targetHealth: 'degraded',
  },
];

export const OrgDependenciesPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { organizations } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );

  const [demoEdges] = useState<DemoDependencyEdge[]>(INITIAL_DEMO_EDGES);
  const [selectedDemoService, setSelectedDemoService] = useState<string>('payment-gateway');

  const demoServices = useMemo(() => {
    const names = new Set<string>();
    demoEdges.forEach((e) => {
      names.add(e.source);
      names.add(e.target);
    });
    return Array.from(names);
  }, [demoEdges]);

  const demoDirectConsumers = useMemo(
    () => demoEdges.filter((e) => e.target === selectedDemoService),
    [demoEdges, selectedDemoService]
  );

  const demoInferredConsumers = useMemo(() => {
    const directNames = new Set(demoDirectConsumers.map((e) => e.source));
    return demoEdges.filter(
      (e) => directNames.has(e.target) && e.source !== selectedDemoService
    );
  }, [demoEdges, demoDirectConsumers, selectedDemoService]);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('توپولوژی و تحلیل اثرگذاری', 'Dependency Topology & Impact Analysis')}
        title={t('نقشه وابستگی سرویس‌ها و تحلیل اثرگذاری', 'Service Dependency Mapping & Impact Analysis')}
        subtitle={t(
          'ترسیم ارتباطات بالادستی و پایین‌دستی، کشف مبتنی بر تله‌متری و ردیابی اثر رخدادها و SLOها بر سرویس‌های وابسته.',
          'Map upstream/downstream service dependencies, verify telemetry-observed connections, and analyze blast radius across incidents and SLOs.'
        )}
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgDependenciesPanel
          orgSlug={orgSlug || org.slug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <div className="space-y-4 text-xs">
          <DemoNotice
            text={t(
              'این نما از داده‌های نمونه ایزوله درون مرورگر استفاده می‌کند. برای کار با گراف وابستگی واقعی و API بکند، حالت Live Backend API را انتخاب کنید.',
              'Interactive Demo Sandbox dependency preview. Switch to Live Backend API to manage real organization dependencies and telemetry discovery.'
            )}
          />

          <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <GitBranch className="w-4 h-4 text-emerald-600" />
              <span className="font-bold">{t('سرویس منتخب دمو:', 'Sandbox Focus Service:')}</span>
            </div>
            <select
              value={selectedDemoService}
              onChange={(e) => setSelectedDemoService(e.target.value)}
              className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-mono"
            >
              {demoServices.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <h3 className="text-sm font-bold flex items-center gap-2">
                <ShieldAlert className="w-4 h-4 text-amber-600" />
                <span>{t('وابستگان مستقیم (Direct)', 'Direct Dependents')}</span>
              </h3>
              {demoDirectConsumers.length === 0 ? (
                <p className="text-[var(--text-muted)]">—</p>
              ) : (
                demoDirectConsumers.map((edge) => (
                  <div
                    key={edge.id}
                    className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between"
                  >
                    <div>
                      <p className="font-bold">{edge.source}</p>
                      <p className="font-mono text-[11px] text-[var(--text-muted)]">
                        {edge.type}/{edge.protocol} · {edge.sourceMode}
                      </p>
                    </div>
                    <span className="font-mono font-bold text-[11px]">
                      OWN HEALTH: {edge.sourceHealth.toUpperCase()}
                    </span>
                  </div>
                ))
              )}
            </div>

            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <h3 className="text-sm font-bold">
                {t('اثر احتمالی غیرمستقیم (Inferred Potential)', 'Inferred Potential Downstream')}
              </h3>
              {demoInferredConsumers.length === 0 ? (
                <p className="text-[var(--text-muted)]">—</p>
              ) : (
                demoInferredConsumers.map((edge) => (
                  <div
                    key={edge.id}
                    className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between"
                  >
                    <div>
                      <p className="font-bold">{edge.source} (2 hops)</p>
                      <p className="font-mono text-[11px] text-[var(--text-muted)]">
                        via {edge.target} · {edge.type}/{edge.protocol}
                      </p>
                    </div>
                    <span className="font-mono font-bold text-[11px]">
                      OWN HEALTH: {edge.sourceHealth.toUpperCase()}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
