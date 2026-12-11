/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge, toneFromSeverity } from '../../components/ui/StatusBadge';
import { DataTable } from '../../components/ui/DataTable';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { FilterBar } from '../../components/ui/FilterBar';
import { DataModeToggle } from '../../components/common/LiveBackendControls';
import {
  LiveAdminAuditLogsPanel,
  LiveAdminObservabilityPanel,
  LiveAdminSupportSessionsPanel,
} from '../../components/admin/LivePlatformGovernancePanels';
import {
  BarChart3,
  CheckCircle2,
  Eye,
  Lock,
  Server,
  Settings,
  ShieldAlert,
} from 'lucide-react';

export const AdminRevenueAnalyticsPage: React.FC = () => {
  const { t } = useUiPreferences();
  const { organizations, invoices, platformConfig } = usePlatformStore();

  const planDistribution = {
    enterprise: organizations.filter((o) => o.planTier === 'enterprise').length,
    growth: organizations.filter((o) => o.planTier === 'growth').length,
    starter: organizations.filter((o) => o.planTier === 'starter').length,
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('تحلیل درآمد و اشتراک · قابلیت دمو', 'Revenue & Subscriptions · Demo')}
        title={t('تحلیل اشتراک‌ها و مدل درآمدی (دمو)', 'Revenue & Subscription Analytics (Demo)')}
        subtitle={t(
          'نمای تحلیلی پلن‌های سازمانی و کمیسیون نمونه پلتفرم — فاقد اتصال به درگاه پرداخت واقعی.',
          'Demonstrative B2B subscription & commission distribution across demo tenants.'
        )}
        actions={<StatusBadge label={t('قابلیت دمو / آینده', 'Demo / Planned Capability')} tone="neutral" />}
      />

      <DemoNotice
        text={t(
          'اعداد درآمد و فاکتورها صرفاً داده‌های نمونه برای تحلیل کسب‌وکار LogBridge هستند.',
          'All subscription figures and demo invoices are illustrative business analytics.'
        )}
      />

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-xs text-[var(--text-muted)] font-bold">Enterprise Tenants</span>
          <p className="text-2xl font-extrabold font-mono mt-1 tabular-nums">{planDistribution.enterprise}</p>
        </div>
        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-xs text-[var(--text-muted)] font-bold">Growth Tenants</span>
          <p className="text-2xl font-extrabold font-mono mt-1 tabular-nums">{planDistribution.growth}</p>
        </div>
        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-xs text-[var(--text-muted)] font-bold">{t('کارمزد استاندارد پلتفرم', 'Configured Commission')}</span>
          <p className="text-2xl font-extrabold font-mono mt-1 text-violet-600 dark:text-violet-400 tabular-nums">
            {platformConfig.defaultCommissionPercent}%
          </p>
        </div>
      </div>

      <DataTable
        rows={invoices}
        keyExtractor={(i) => i.id}
        columns={[
          { key: 'id', header: 'Invoice', render: (i) => <span className="font-mono font-bold">{i.id}</span> },
          { key: 'org', header: 'Org ID', render: (i) => <span className="font-mono">{i.organizationId}</span> },
          { key: 'plan', header: t('طرح', 'Plan'), render: (i) => i.planName },
          { key: 'amount', header: t('مبلغ دمو', 'Amount'), render: (i) => <span className="font-mono font-bold">{i.amount}</span> },
          { key: 'status', header: t('وضعیت', 'Status'), render: (i) => <StatusBadge label={i.status.toUpperCase()} tone="success" /> },
        ]}
      />
    </div>
  );
};

export const AdminAuditEventsPage: React.FC = () => {
  const { t } = useUiPreferences();
  const { currentAccount, apiBearerToken } = useAuthSession();
  const { auditEvents } = usePlatformStore();
  const isDemoAdminAccount = Boolean(currentAccount?.id && currentAccount.isPlatformAdmin);
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    apiBearerToken.trim() || !isDemoAdminAccount ? 'api' : 'demo'
  );
  const [query, setQuery] = useState('');
  const [sevFilter, setSevFilter] = useState<'all' | 'info' | 'warning' | 'security'>('all');

  const rows = auditEvents.filter(
    (e) =>
      (sevFilter === 'all' || e.severity === sevFilter) &&
      (!query ||
        e.action.toLowerCase().includes(query.toLowerCase()) ||
        e.actorName.toLowerCase().includes(query.toLowerCase()) ||
        e.target.toLowerCase().includes(query.toLowerCase()))
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="SECURITY & AUDIT LOGS"
        title={t('رویدادهای امنیتی و گزارش ممیزی پلتفرم', 'Platform Security Events & Audit Log')}
        subtitle={t(
          'ثبت تغییرناپذیر اقدامات کلیدی: تایید یا ابطال پالایش شواهد، تغییر وضعیت متخصص، پذیرش پروپوزال و سشن‌های پشتیبانی.',
          'Immutable audit trail capturing sanitization sign-offs, invalidations, expert verification transitions, and support access grants.'
        )}
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveAdminAuditLogsPanel onSwitchToDemo={() => setDataSourceMode('demo')} />
      ) : (
        <>

      <FilterBar
        searchValue={query}
        onSearchChange={setQuery}
        searchPlaceholder={t('فیلتر بر اساس اقدام، بازیگر یا هدف...', 'Filter action, actor, or target...')}
      >
        <select
          value={sevFilter}
          onChange={(e) => setSevFilter(e.target.value as 'all' | 'info' | 'warning' | 'security')}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="all">{t('همه سطوح', 'All Severities')}</option>
          <option value="security">SECURITY</option>
          <option value="warning">WARNING</option>
          <option value="info">INFO</option>
        </select>
      </FilterBar>

      <DataTable
        rows={rows}
        keyExtractor={(e) => e.id}
        columns={[
          { key: 'ts', header: t('زمان', 'Timestamp'), render: (e) => <span className="font-mono text-[11px]">{e.timestamp}</span> },
          { key: 'sev', header: t('سطح', 'Severity'), render: (e) => <StatusBadge label={e.severity.toUpperCase()} tone={e.severity === 'security' ? 'purple' : toneFromSeverity(e.severity)} /> },
          { key: 'action', header: t('عملیات', 'Action'), render: (e) => <span className="font-mono font-bold">{e.action}</span> },
          { key: 'actor', header: t('کاربر', 'Actor'), render: (e) => `${e.actorName} (${e.actorRole})` },
          { key: 'target', header: t('هدف', 'Target'), render: (e) => <span className="font-mono text-[11px]">{e.target}</span> },
        ]}
      />
        </>
      )}
    </div>
  );
};

export const AdminSupportAccessPage: React.FC = () => {
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, apiBearerToken } = useAuthSession();
  const { organizations, supportSessions, requestSupportSession, toggleSupportSession } = usePlatformStore();
  const navigate = useNavigate();

  const isDemoAdminAccount = Boolean(currentAccount?.id && currentAccount.isPlatformAdmin);
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    apiBearerToken.trim() || !isDemoAdminAccount ? 'api' : 'demo'
  );
  const [orgId, setOrgId] = useState(organizations[0]?.id || 'org-ecom');
  const [reason, setReason] = useState('Investigate telemetry ingestion pipeline lag (Read-Only Support Scope)');

  const handleGrant = (e: React.FormEvent) => {
    e.preventDefault();
    if (!reason.trim()) return;
    const sess = requestSupportSession(orgId, reason, currentAccount?.name || 'Platform Admin');
    if (sess) {
      pushToast(
        t(`سشن پشتیبانی زمان‌دار برای ${sess.targetOrganizationName} فعال شد.`, `Audited read-only support session started for ${sess.targetOrganizationName}.`),
        'success'
      );
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="CONSENT-BOUND SUPPORT ACCESS"
        title={t('دسترسی پشتیبانی زمان‌دار با رضایت سازمان', 'Controlled Read-Only Support Access')}
        subtitle={t(
          'ورود مدیر پلتفرم به کنسول هر سازمان بدون سشن فعال مسدود است و هر ورود در گزارش ممیزی ثبت می‌شود.',
          'Platform Admin access to any tenant Organization Console is blocked unless an active consented Support Session exists.'
        )}
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveAdminSupportSessionsPanel onSwitchToDemo={() => setDataSourceMode('demo')} />
      ) : (
        <>

      <form onSubmit={handleGrant} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] grid grid-cols-1 sm:grid-cols-4 gap-3 text-xs items-end">
        <label className="space-y-1 block">
          <span className="font-bold">{t('سازمان مقصد', 'Target Organization')}</span>
          <select value={orgId} onChange={(e) => setOrgId(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold">
            {organizations.map((o) => (
              <option key={o.id} value={o.id}>{o.name[lang]}</option>
            ))}
          </select>
        </label>
        <label className="space-y-1 sm:col-span-2 block">
          <span className="font-bold">{t('علت عملیاتی و شماره تیکت رضایت', 'Support Justification & Consent Ref')}</span>
          <input value={reason} onChange={(e) => setReason(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
        </label>
        <button type="submit" className="py-2 px-4 rounded-xl bg-violet-600 text-white font-bold cursor-pointer">
          {t('شروع سشن پشتیبانی ممیزی‌شده', 'Start Audited Session')}
        </button>
      </form>

      <div className="space-y-3">
        {supportSessions.map((s) => {
          const targetOrg = organizations.find((o) => o.id === s.targetOrganizationId);
          return (
            <div key={s.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col md:flex-row md:items-center justify-between gap-4">
              <div className="space-y-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-sm font-extrabold">{s.targetOrganizationName}</span>
                  <StatusBadge label={s.active ? 'ACTIVE · READ-ONLY' : 'REVOKED · INACTIVE'} tone={s.active ? 'purple' : 'neutral'} dot />
                </div>
                <p className="text-xs text-[var(--text-secondary)]">{s.reason}</p>
                <p className="text-[11px] font-mono text-[var(--text-muted)]">
                  Consent: {s.consentedByOrgAdmin} • Granted: {s.grantedAt} • Expires: {s.expiresAt}
                </p>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {s.active && targetOrg && (
                  <button
                    type="button"
                    onClick={() => navigate(`/org/${targetOrg.slug}/overview`)}
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-violet-600 text-white text-xs font-bold cursor-pointer"
                  >
                    <Eye className="w-3.5 h-3.5" />
                    <span>{t('ورود به کنسول سازمان', 'Enter Read-Only View')}</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    toggleSupportSession(s.id, !s.active, currentAccount?.name || 'Platform Admin');
                    pushToast(s.active ? t('سشن پشتیبانی بسته شد.', 'Support session revoked.') : t('سشن پشتیبانی فعال شد.', 'Support session activated.'), 'info');
                  }}
                  className="px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold cursor-pointer"
                >
                  {s.active ? t('لغو دسترسی', 'Revoke') : t('فعال‌سازی مجدد', 'Activate')}
                </button>
              </div>
            </div>
          );
        })}
      </div>
        </>
      )}
    </div>
  );
};

export const AdminConfigPage: React.FC = () => {
  const { t, pushToast } = useUiPreferences();
  const { currentAccount } = useAuthSession();
  const { platformConfig, updatePlatformConfig } = usePlatformStore();

  const [requireManualExpertVerification, setRequireManual] = useState(platformConfig.requireManualExpertVerification);
  const [strictSanitizationMandatory, setStrictSanitization] = useState(platformConfig.strictSanitizationMandatory);
  const [maxArtifactExpiryHours, setMaxExpiry] = useState(platformConfig.maxArtifactExpiryHours);
  const [defaultCommissionPercent, setCommission] = useState(platformConfig.defaultCommissionPercent);
  const [maintenanceBannerEnabled, setMaintenance] = useState(platformConfig.maintenanceBannerEnabled);

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    updatePlatformConfig(
      {
        requireManualExpertVerification,
        strictSanitizationMandatory,
        maxArtifactExpiryHours: Number(maxArtifactExpiryHours) || 72,
        defaultCommissionPercent: Number(defaultCommissionPercent) || 12,
        maintenanceBannerEnabled,
      },
      currentAccount?.name || 'Platform Admin'
    );
    pushToast(t('پیکربندی کلان پلتفرم ذخیره و در Audit ثبت شد.', 'Platform configuration saved & audited.'), 'success');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="GLOBAL PLATFORM CONFIG"
        title={t('پیکربندی و سیاست‌های کلان پلتفرم', 'Platform Governance Configuration')}
        subtitle={t('تنظیم قوانین اجباری پالایش، مهلت انقضای شواهد و احراز صلاحیت متخصصان.', 'Enforce global guardrails across all LogBridge workspaces.')}
      />

      <form onSubmit={handleSave} className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 max-w-2xl text-xs">
        <label className="flex items-center justify-between gap-4 p-3 rounded-xl bg-[var(--bg-surface)] cursor-pointer">
          <div>
            <p className="font-bold">{t('تایید دستی مدارک متخصص الزامی است', 'Require Manual Expert Verification')}</p>
            <p className="text-[11px] text-[var(--text-muted)]">Blocks unverified applicants from bidding on organization requests.</p>
          </div>
          <input type="checkbox" checked={requireManualExpertVerification} onChange={(e) => setRequireManual(e.target.checked)} className="w-4 h-4 accent-violet-600" />
        </label>

        <label className="flex items-center justify-between gap-4 p-3 rounded-xl bg-[var(--bg-surface)] cursor-pointer">
          <div>
            <p className="font-bold">{t('اجباری‌بودن دروازه پالایش و امضای انسانی', 'Mandatory Strict Sanitization Approval Gate')}</p>
            <p className="text-[11px] text-[var(--text-muted)]">Prevents any expert request publication without an approved non-dirty artifact.</p>
          </div>
          <input type="checkbox" checked={strictSanitizationMandatory} onChange={(e) => setStrictSanitization(e.target.checked)} className="w-4 h-4 accent-violet-600" />
        </label>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="space-y-1 block">
            <span className="font-bold">{t('حداکثر عمر شواهد اشتراک‌گذاری (ساعت)', 'Max Sanitized Artifact TTL (hours)')}</span>
            <input type="number" value={maxArtifactExpiryHours} onChange={(e) => setMaxExpiry(Number(e.target.value))} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('درصد کارمزد پلتفرم (دمو)', 'Platform Commission % (Demo)')}</span>
            <input type="number" value={defaultCommissionPercent} onChange={(e) => setCommission(Number(e.target.value))} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
          </label>
        </div>

        <label className="flex items-center gap-2 cursor-pointer font-bold">
          <input type="checkbox" checked={maintenanceBannerEnabled} onChange={(e) => setMaintenance(e.target.checked)} className="w-4 h-4 accent-violet-600" />
          <span>{t('نمایش بنر اعلان پنجره نگهداری', 'Enable Platform Maintenance Notice Flag')}</span>
        </label>

        <button type="submit" className="px-5 py-2.5 rounded-xl bg-violet-600 hover:bg-violet-700 text-white font-bold inline-flex items-center gap-2 cursor-pointer">
          <Settings className="w-4 h-4" />
          <span>{t('ذخیره پیکربندی', 'Save Configuration')}</span>
        </button>
      </form>
    </div>
  );
};

export const AdminObservabilityPage: React.FC = () => {
  const { t } = useUiPreferences();
  const { currentAccount, apiBearerToken } = useAuthSession();
  const isDemoAdminAccount = Boolean(currentAccount?.id && currentAccount.isPlatformAdmin);
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    apiBearerToken.trim() || !isDemoAdminAccount ? 'api' : 'demo'
  );

  const platformServices = [
    { name: 'RBAC Tenant & Module Guard', status: 'operational', latency: '0.4 ms', note: 'Client-side enforcement across 4 environments' },
    { name: 'Deterministic Sanitization Engine', status: 'operational', latency: '2.1 ms', note: 'Regex entity detection + FNV-1a artifact digesting' },
    { name: 'Policy Rule Evaluator', status: 'operational', latency: '1.3 ms', note: 'Evaluates all 6 canonical monitoring modules' },
    { name: 'Audit & Storage Persistence Adapter', status: 'operational', latency: '0.8 ms', note: 'LocalStorage namespace logbridge_v3_* (Demo)' },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="PLATFORM OBSERVABILITY"
        title={t('رصدپذیری فنی پلتفرم LogBridge', 'LogBridge Platform Observability')}
        subtitle={t(
          'سلامت سرویس‌های زیرساختی خود پلتفرم (کاملاً مجزا از لاگ‌ها و رخدادهای مستاجرهای سازمانی).',
          'Internal health diagnostics of LogBridge platform services — strictly separated from customer organization telemetry.'
        )}
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveAdminObservabilityPanel onSwitchToDemo={() => setDataSourceMode('demo')} />
      ) : (
        <>
          <DemoNotice
            text={t(
              'نمایش دمو: معیارهای نمونه برای پیش‌نمایش معماری رصدپذیری پلتفرم.',
              'Demo preview mode: simulated diagnostics shown locally; switch to Live Backend for real /api/v1/platform/observability/ metrics.'
            )}
          />

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {platformServices.map((srv) => (
              <div key={srv.name} className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Server className="w-4 h-4 text-emerald-500" />
                    <h3 className="text-sm font-extrabold">{srv.name}</h3>
                  </div>
                  <StatusBadge label="OPERATIONAL (DEMO)" tone="success" dot />
                </div>
                <p className="text-xs text-[var(--text-secondary)]">{srv.note}</p>
                <p className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">Avg Check Latency: {srv.latency}</p>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
};

