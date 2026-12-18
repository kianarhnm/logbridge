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
import { LiveOrgObservabilityConsole } from '../../components/observability/LiveOrgObservabilityConsole';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { PageHeader } from '../../components/ui/PageHeader';

export const OrgObservabilityPage: React.FC = () => {
  const { orgSlug, serviceId } = useParams<{ orgSlug: string; serviceId?: string }>();
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { organizations, services, alerts, incidents, logs } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const effectiveOrgSlug = orgSlug || org.slug;
  const matchesKnownDemoOrg = Boolean(
    orgSlug && organizations.some((o) => o.slug === orgSlug)
  );
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );

  const demoServices = services.filter((s) => s.organizationId === org.id);
  const demoLogs = logs.filter((l) => l.organizationId === org.id);
  const demoAlerts = alerts.filter(
    (a) => a.organizationId === org.id && !a.acknowledged
  );
  const demoIncidents = incidents.filter(
    (i) => i.organizationId === org.id && !['RESOLVED', 'CLOSED'].includes(i.status)
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('مشاهده‌پذیری پیشرفته · فاز ۴.۶', 'Advanced Observability · Phase 4.6')}
        title={t('کنسول مشاهده‌پذیری و ردیابی سرویس‌ها', 'Service Observability & Telemetry Console')}
        subtitle={t(
          'تحلیل سیگنال‌های طلایی، کاوش متریک‌ها، خوشه‌بندی خطاهای لاگ، ردیابی توزیع‌شده (Trace Waterfall) و تشخیص ناهنجاری آماری در محدوده مجوزهای سرویس و محیط.',
          'Unified Golden Signals, interactive Metrics Explorer, Log Intelligence, Distributed Trace Waterfalls, and deterministic anomaly detection scoped by service and environment RBAC.'
        )}
      />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5 text-xs">
          <Link
            to={`/org/${effectiveOrgSlug}/overview`}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold"
          >
            {t('نمای کلی عملیات', 'Operations Overview')}
          </Link>
          <Link
            to={`/org/${effectiveOrgSlug}/logs`}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold"
          >
            {t('لاگ‌های زنده', 'Live Logs')}
          </Link>
          <Link
            to={`/org/${effectiveOrgSlug}/dependencies`}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold"
          >
            {t('توپولوژی وابستگی‌ها', 'Dependencies')}
          </Link>
          <Link
            to={`/org/${effectiveOrgSlug}/slos`}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold"
          >
            {t('اهداف SLO', 'SLOs')}
          </Link>
        </div>

        <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />
      </div>

      {dataSourceMode === 'api' ? (
        <LiveOrgObservabilityConsole
          orgSlug={effectiveOrgSlug}
          initialServiceId={serviceId || ''}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <div className="space-y-4">
          <DemoNotice
            text={t(
              'در حالت شبیه‌ساز دمو هستید. برای سیگنال‌های طلایی زنده، ردیابی OTLP و تشخیص ناهنجاری واقعی از دکمه «API بکند زنده» استفاده کنید.',
              'Viewing Demo Sandbox summary. Switch to Live Backend API above for real OpenTelemetry Golden Signals, Trace Waterfalls, and statistical anomaly detection.'
            )}
          />

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 text-xs">
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
              <span className="text-[var(--text-muted)]">{t('سرویس‌های دمو', 'Demo Services')}</span>
              <p className="text-2xl font-mono font-extrabold tabular-nums">{demoServices.length}</p>
            </div>
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
              <span className="text-[var(--text-muted)]">{t('رویداد لاگ دمو', 'Demo Log Events')}</span>
              <p className="text-2xl font-mono font-extrabold tabular-nums">{demoLogs.length}</p>
            </div>
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
              <span className="text-[var(--text-muted)]">{t('هشدارهای دمو', 'Demo Open Alerts')}</span>
              <p className="text-2xl font-mono font-extrabold tabular-nums">{demoAlerts.length}</p>
            </div>
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
              <span className="text-[var(--text-muted)]">{t('رخدادهای دمو', 'Demo Active Incidents')}</span>
              <p className="text-2xl font-mono font-extrabold tabular-nums">{demoIncidents.length}</p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
