/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { getModuleMeta } from '../../demo/modulesMeta';
import { ExpertVerificationStatus } from '../../types';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge, toneFromSeverity } from '../../components/ui/StatusBadge';
import { DataTable } from '../../components/ui/DataTable';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { ConfirmDialog } from '../../components/ui/ConfirmDialog';
import { DataModeToggle } from '../../components/common/LiveBackendControls';
import {
  LiveAdminExpertsPanel,
  LiveAdminMarketplaceOpsPanel,
  LiveAdminOrganizationsPanel,
  LiveAdminOverviewPanel,
} from '../../components/admin/LivePlatformGovernancePanels';
import {
  Activity,
  Building2,
  CheckCircle2,
  Eye,
  Gavel,
  ShieldAlert,
  UserCheck,
  XCircle,
} from 'lucide-react';

export const PlatformOverviewPage: React.FC = () => {
  const { t } = useUiPreferences();
  const { currentAccount, apiBearerToken } = useAuthSession();
  const {
    organizations,
    members,
    experts,
    expertRequests,
    disputes,
    auditEvents,
    supportSessions,
  } = usePlatformStore();

  const isDemoAdminAccount = Boolean(currentAccount?.id && currentAccount.isPlatformAdmin);
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    apiBearerToken.trim() || !isDemoAdminAccount ? 'api' : 'demo'
  );

  const pendingExperts = experts.filter((e) => e.verificationStatus === 'pending');
  const openDisputes = disputes.filter((d) => d.status !== 'resolved');
  const activeSupport = supportSessions.filter((s) => s.active);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('حاکمیت پلتفرم', 'Platform Governance')}
        title={t('نمای کلی حاکمیت پلتفرم LogBridge', 'LogBridge Platform Governance Overview')}
        subtitle={t(
          'نظارت کلان بر مستاجرها، تایید صلاحیت متخصصان، سلامت بازارگاه و ممیزی امنیتی بدون دسترسی خودسرانه به داده‌های خام سازمان‌ها.',
          'Central governance over tenant organizations, expert credentialing, marketplace integrity, and audited consent-bound support access.'
        )}
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveAdminOverviewPanel onSwitchToDemo={() => setDataSourceMode('demo')} />
      ) : (
        <>
      <DemoNotice
        text={t(
          'مدیر کل پلتفرم به طور پیش‌فرض وارد محیط داخلی سازمان‌ها نمی‌شود؛ دسترسی صرفاً از طریق سشن پشتیبانی زمان‌دار با رضایت سازمان انجام می‌شود.',
          'Platform Admins cannot silently browse raw tenant logs. Tenant inspection requires an active time-bound Support Access session logged in the audit trail.'
        )}
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-muted)]">
            <span>{t('سازمان‌های فعال / کل', 'Organizations')}</span>
            <Building2 className="w-4 h-4 text-violet-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono">{organizations.length}</p>
          <p className="text-[11px] text-[var(--text-secondary)]">{members.length} {t('عضو ثبت‌شده', 'Directory Members')}</p>
        </div>

        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-muted)]">
            <span>{t('متخصصان در صف تایید', 'Pending Verification')}</span>
            <UserCheck className="w-4 h-4 text-amber-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono">{pendingExperts.length}</p>
          <p className="text-[11px] text-[var(--text-secondary)]">
            {experts.filter((e) => e.verificationStatus === 'verified').length} {t('متخصص تاییدشده', 'Verified Total')}
          </p>
        </div>

        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-muted)]">
            <span>{t('درخواست‌ها / اختلافات باز', 'Requests & Open Disputes')}</span>
            <Gavel className="w-4 h-4 text-rose-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono">{expertRequests.length} / {openDisputes.length}</p>
          <p className="text-[11px] text-[var(--text-secondary)]">{t('تخلف یا اختلاف در جریان', 'Disputes under review')}</p>
        </div>

        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-muted)]">
            <span>{t('رویداد ممیزی / پشتیبانی فعال', 'Audit Log / Support')}</span>
            <ShieldAlert className="w-4 h-4 text-emerald-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono">{auditEvents.length} / {activeSupport.length}</p>
          <p className="text-[11px] text-[var(--text-secondary)]">{t('سشن پشتیبانی فعال', 'Active consented sessions')}</p>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-extrabold">{t('صف تایید صلاحیت متخصصان', 'Expert Verification Queue')}</h2>
            <Link to="/admin/experts" className="text-xs font-bold text-violet-600 dark:text-violet-400 hover:underline">
              {t('مدیریت صف →', 'Open Queue →')}
            </Link>
          </div>
          <div className="space-y-2.5">
            {experts.map((exp) => (
              <div key={exp.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-xs font-extrabold truncate">{exp.name}</p>
                  <p className="text-[11px] font-mono text-[var(--text-muted)] truncate">
                    {exp.credentialEntries.map((c) => c.credentialCode).join(', ') || 'No credential code'}
                  </p>
                </div>
                <StatusBadge label={exp.verificationStatus.toUpperCase()} tone={toneFromSeverity(exp.verificationStatus)} dot />
              </div>
            ))}
          </div>
        </div>

        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-extrabold">{t('آخرین رویدادهای ممیزی امنیتی', 'Latest Security & Audit Trail')}</h2>
            <Link to="/admin/audit" className="text-xs font-bold text-violet-600 dark:text-violet-400 hover:underline">
              {t('گزارش کامل →', 'Full Log →')}
            </Link>
          </div>
          <div className="space-y-2">
            {auditEvents.slice(0, 5).map((ev) => (
              <div key={ev.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-bold text-violet-600 dark:text-violet-400">{ev.action}</span>
                  <span className="font-mono text-[10px] text-[var(--text-muted)]">{ev.timestamp}</span>
                </div>
                <p className="text-[11px] text-[var(--text-secondary)]">
                  {ev.actorName} ({ev.actorRole}) → {ev.target}
                </p>
              </div>
            ))}
          </div>
        </div>
      </div>
        </>
      )}
    </div>
  );
};

export const AdminOrgsAndUsersPage: React.FC = () => {
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, apiBearerToken } = useAuthSession();
  const { organizations, members, incidents, toggleOrganizationStatus } = usePlatformStore();
  const isDemoAdminAccount = Boolean(currentAccount?.id && currentAccount.isPlatformAdmin);
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    apiBearerToken.trim() || !isDemoAdminAccount ? 'api' : 'demo'
  );
  const [pendingToggleOrgId, setPendingToggleOrgId] = useState<string | null>(null);

  const pendingOrg = organizations.find((o) => o.id === pendingToggleOrgId);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('حاکمیت مستاجرها', 'Tenant Governance')}
        title={t('سازمان‌ها و کاربران ثبت‌شده', 'Organizations & Directory Users')}
        subtitle={t(
          'مدیریت وضعیت فعال/تعلیق مستاجرها، طرح اشتراک و آمار عملیاتی هر سازمان.',
          'Review provisioned organizations, plan tiers, active directory users, and toggle administrative suspension status.'
        )}
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveAdminOrganizationsPanel onSwitchToDemo={() => setDataSourceMode('demo')} />
      ) : (
        <>

      <DataTable
        rows={organizations}
        keyExtractor={(o) => o.id}
        columns={[
          {
            key: 'org',
            header: t('سازمان', 'Organization'),
            render: (o) => (
              <div>
                <p className="font-extrabold">{o.name[lang]}</p>
                <p className="text-[10px] font-mono text-[var(--text-muted)]">/{o.slug} · {o.industry[lang]}</p>
              </div>
            ),
          },
          {
            key: 'plan',
            header: t('طرح اشتراک', 'Plan Tier'),
            render: (o) => <StatusBadge label={o.planTier.toUpperCase()} tone="info" mono />,
          },
          {
            key: 'counts',
            header: t('اعضا / رخدادها', 'Users / Incidents'),
            render: (o) => {
              const mCount = members.filter((m) => m.organizationId === o.id).length;
              const iCount = incidents.filter((i) => i.organizationId === o.id).length;
              return <span className="font-mono tabular-nums">{mCount} users / {iCount} inc</span>;
            },
          },
          {
            key: 'status',
            header: t('وضعیت', 'Status'),
            render: (o) => (
              <StatusBadge label={o.status.toUpperCase()} tone={o.status === 'active' ? 'success' : 'critical'} dot />
            ),
          },
          {
            key: 'action',
            header: t('حاکمیت', 'Governance Action'),
            render: (o) => (
              <button
                type="button"
                onClick={() => setPendingToggleOrgId(o.id)}
                className="px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-violet-500 text-xs font-bold cursor-pointer whitespace-nowrap"
              >
                {o.status === 'active' ? t('تعلیق موقت', 'Suspend') : t('فعال‌سازی', 'Activate')}
              </button>
            ),
          },
        ]}
      />

      <ConfirmDialog
        open={!!pendingOrg}
        onClose={() => setPendingToggleOrgId(null)}
        onConfirm={() => {
          if (!pendingOrg) return;
          toggleOrganizationStatus(pendingOrg.id, currentAccount?.name || 'Platform Admin');
          pushToast(
            t(`وضعیت سازمان ${pendingOrg.name.fa} به‌روزرسانی شد.`, `Organization ${pendingOrg.name.en} status toggled.`),
            'info'
          );
          setPendingToggleOrgId(null);
        }}
        tone={pendingOrg?.status === 'active' ? 'danger' : 'emerald'}
        title={
          pendingOrg?.status === 'active'
            ? t('تایید تعلیق موقت سازمان', 'Confirm Organization Suspension')
            : t('تایید فعال‌سازی مجدد سازمان', 'Confirm Organization Reactivation')
        }
        description={
          pendingOrg?.status === 'active'
            ? t(
                `آیا از تعلیق موقت سازمان ${pendingOrg.name.fa} اطمینان دارید؟ این رویداد در گزارش ممیزی ثبت می‌شود.`,
                `Suspend ${pendingOrg?.name.en}? This governance action is logged in the security audit trail.`
              )
            : t(
                `آیا از فعال‌سازی مجدد سازمان ${pendingOrg?.name.fa} اطمینان دارید؟`,
                `Reactivate ${pendingOrg?.name.en} and restore standard workspace operations?`
              )
        }
        confirmLabel={pendingOrg?.status === 'active' ? t('تایید تعلیق', 'Confirm Suspend') : t('تایید فعال‌سازی', 'Confirm Activate')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
        </>
      )}
    </div>
  );
};

export const AdminExpertVerificationPage: React.FC = () => {
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, apiBearerToken } = useAuthSession();
  const { experts, verifyExpertStatus } = usePlatformStore();

  const isDemoAdminAccount = Boolean(currentAccount?.id && currentAccount.isPlatformAdmin);
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    apiBearerToken.trim() || !isDemoAdminAccount ? 'api' : 'demo'
  );
  const [filter, setFilter] = useState<'all' | ExpertVerificationStatus>('all');
  const [confirmExpertAction, setConfirmExpertAction] = useState<{
    id: string;
    name: string;
    status: 'rejected' | 'suspended';
  } | null>(null);
  const filtered = experts.filter((e) => (filter === 'all' ? true : e.verificationStatus === filter));

  const setStatus = (expId: string, name: string, status: ExpertVerificationStatus) => {
    verifyExpertStatus(expId, status, currentAccount?.name || 'Platform Admin');
    pushToast(
      t(`وضعیت احراز ${name} به ${status.toUpperCase()} تغییر یافت.`, `Expert ${name} transitioned to ${status.toUpperCase()}.`),
      status === 'verified' ? 'success' : 'warning'
    );
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('دروازه تایید صلاحیت', 'Credential Verification Gate')}
        title={t('بررسی و تایید صلاحیت متخصصان', 'Expert Verification Queue')}
        subtitle={t(
          'تغییر وضعیت متخصص در این صفحه بلافاصله امکان ارسال پروپوزال و حضور در رتبه‌بندی سازمان‌ها را باز یا مسدود می‌کند.',
          'Decisions here immediately govern whether an Expert appears in Organization candidate matching and can submit proposals.'
        )}
        actions={
          dataSourceMode === 'demo' ? (
            <div className="flex items-center gap-1.5 bg-[var(--bg-card)] p-1 rounded-xl border border-[var(--border-subtle)] text-xs">
              {(['all', 'pending', 'verified', 'rejected', 'suspended'] as const).map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setFilter(st)}
                  className={`px-2.5 py-1 rounded-lg font-bold cursor-pointer whitespace-nowrap ${
                    filter === st ? 'bg-violet-600 text-white' : 'text-[var(--text-secondary)]'
                  }`}
                >
                  {st.toUpperCase()}
                </button>
              ))}
            </div>
          ) : undefined
        }
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveAdminExpertsPanel onSwitchToDemo={() => setDataSourceMode('demo')} />
      ) : (
        <>

      <div className="space-y-4">
        {filtered.map((exp) => (
          <div key={exp.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <span className="w-10 h-10 rounded-xl bg-violet-600 text-white font-mono font-bold text-xs flex items-center justify-center">
                  {exp.avatar}
                </span>
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3 className="text-sm font-extrabold">{exp.name}</h3>
                    <StatusBadge label={exp.verificationStatus.toUpperCase()} tone={toneFromSeverity(exp.verificationStatus)} dot />
                  </div>
                  <p className="text-xs text-[var(--text-secondary)]">{exp.title[lang]} · {exp.hourlyRate}</p>
                </div>
              </div>

              <div className="flex items-center gap-2 flex-wrap">
                <button
                  type="button"
                  onClick={() => setStatus(exp.id, exp.name, 'verified')}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer whitespace-nowrap"
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  <span>{t('تایید صلاحیت (Verify)', 'Verify')}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmExpertAction({ id: exp.id, name: exp.name, status: 'rejected' })}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 text-xs font-bold cursor-pointer whitespace-nowrap"
                >
                  <XCircle className="w-3.5 h-3.5" />
                  <span>{t('رد مدرک', 'Reject')}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmExpertAction({ id: exp.id, name: exp.name, status: 'suspended' })}
                  className="px-3 py-1.5 rounded-xl border border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300 text-xs font-bold cursor-pointer whitespace-nowrap"
                >
                  {t('تعلیق', 'Suspend')}
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs pt-3 border-t border-[var(--border-subtle)]">
              <div className="space-y-1">
                <span className="font-bold text-[var(--text-muted)] block">{t('ماژول‌ها و مهارت‌ها', 'Modules & Competencies')}</span>
                <div className="flex flex-wrap gap-1.5">
                  {exp.modules.map((m) => (
                    <StatusBadge key={m} label={getModuleMeta(m).shortTitle[lang]} tone="info" />
                  ))}
                  {exp.skills.slice(0, 5).map((s) => (
                    <span key={s} className="px-2 py-0.5 rounded-md bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[10px]">
                      {s}
                    </span>
                  ))}
                </div>
              </div>

              <div className="space-y-1">
                <span className="font-bold text-[var(--text-muted)] block">{t('مدارک ارائه‌شده جهت ممیزی', 'Submitted Credentials')}</span>
                {exp.credentialEntries.map((c) => (
                  <div key={c.id} className="flex items-center justify-between p-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]">
                    <span>{c.title} ({c.issuer})</span>
                    <span className="text-violet-600 dark:text-violet-400">{c.credentialCode}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        ))}
      </div>

      <ConfirmDialog
        open={!!confirmExpertAction}
        onClose={() => setConfirmExpertAction(null)}
        onConfirm={() => {
          if (!confirmExpertAction) return;
          setStatus(confirmExpertAction.id, confirmExpertAction.name, confirmExpertAction.status);
          setConfirmExpertAction(null);
        }}
        tone={confirmExpertAction?.status === 'rejected' ? 'danger' : 'amber'}
        title={
          confirmExpertAction?.status === 'rejected'
            ? t('تایید رد صلاحیت متخصص', 'Confirm Expert Rejection')
            : t('تایید تعلیق حساب متخصص', 'Confirm Expert Suspension')
        }
        description={
          confirmExpertAction?.status === 'rejected'
            ? t(
                `آیا از رد مدارک ${confirmExpertAction?.name} اطمینان دارید؟ ارسال پروپوزال و حضور در فهرست تطابق مسدود می‌شود.`,
                `Reject ${confirmExpertAction?.name}? Proposal submission and organization matching will be blocked.`
              )
            : t(
                `آیا از تعلیق موقت ${confirmExpertAction?.name} اطمینان دارید؟`,
                `Suspend ${confirmExpertAction?.name}? This immediately blocks proposal submissions.`
              )
        }
        confirmLabel={confirmExpertAction?.status === 'rejected' ? t('تایید رد', 'Confirm Reject') : t('تایید تعلیق', 'Confirm Suspend')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
        </>
      )}
    </div>
  );
};

export const AdminMarketplaceOpsPage: React.FC = () => {
  const { lang, t } = useUiPreferences();
  const { currentAccount, apiBearerToken } = useAuthSession();
  const { expertRequests, proposals, projects } = usePlatformStore();

  const isDemoAdminAccount = Boolean(currentAccount?.id && currentAccount.isPlatformAdmin);
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    apiBearerToken.trim() || !isDemoAdminAccount ? 'api' : 'demo'
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="MARKETPLACE OPERATIONS"
        title={t('نظارت بر جریان بازارگاه و انطباق پالایش', 'Marketplace & Sanitization Gate Operations')}
        subtitle={t(
          'پایش درخواست‌های تاییدشده، تعداد پروپوزال‌ها و وضعیت تکمیل مایلستون‌ها بدون مشاهده لاگ خام.',
          'Track request funnel velocity, sanitization gate status, proposals, and active engagements at metadata level.'
        )}
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveAdminMarketplaceOpsPanel onSwitchToDemo={() => setDataSourceMode('demo')} />
      ) : (
        <>
          <DataTable
            rows={expertRequests}
            keyExtractor={(r) => r.id}
            columns={[
              { key: 'id', header: 'Request ID', render: (r) => <span className="font-mono font-bold">{r.requestId}</span> },
              { key: 'org', header: t('سازمان', 'Tenant'), render: (r) => r.organizationName },
              { key: 'mod', header: t('ماژول', 'Module'), render: (r) => <StatusBadge label={getModuleMeta(r.moduleId).shortTitle[lang]} tone="info" /> },
              { key: 'san', header: t('دروازه پالایش', 'Sanitization Gate'), render: (r) => <StatusBadge label={r.sanitizationApproved ? `APPROVED v${r.sanitizedVersion}` : 'BLOCKED / DRAFT'} tone={r.sanitizationApproved ? 'success' : 'warning'} /> },
              { key: 'prop', header: t('پروپوزال‌ها', 'Proposals'), render: (r) => <span className="font-mono">{proposals.filter((p) => p.requestId === r.id).length}</span> },
              { key: 'status', header: t('وضعیت', 'Lifecycle'), render: (r) => <StatusBadge label={r.status.toUpperCase()} tone={toneFromSeverity(r.status)} /> },
            ]}
          />

          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
            <h3 className="text-xs font-extrabold flex items-center gap-2">
              <Activity className="w-4 h-4 text-violet-500" />
              <span>{t(`پروژه‌های همکاری در جریان: ${projects.length}`, `Active & Completed Collaboration Rooms: ${projects.length}`)}</span>
            </h3>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
              {projects.map((p) => (
                <div key={p.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between">
                  <div>
                    <p className="font-bold">{p.incidentTicket} — {p.organizationName}</p>
                    <p className="text-[11px] text-[var(--text-muted)]">Expert: {p.expertName} • {p.agreedRate}</p>
                  </div>
                  <StatusBadge label={p.status.toUpperCase()} tone={toneFromSeverity(p.status)} />
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
};

export const AdminDisputesPage: React.FC = () => {
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount } = useAuthSession();
  const { disputes, updateDisputeStatus } = usePlatformStore();
  const [decisions, setDecisions] = useState<Record<string, string>>({});

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="DISPUTE RESOLUTION"
        title={t('اختلاف‌ها و گزارش‌های تخلف', 'Disputes & Compliance Reports')}
        subtitle={t('بررسی اختلافات قراردادی یا محدوده SLA بین سازمان‌ها و متخصصان.', 'Investigate milestone scope disputes and record binding platform mediation notes.')}
      />

      <div className="space-y-4">
        {disputes.map((d) => (
          <div key={d.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-mono text-xs font-bold text-violet-600 dark:text-violet-400">{d.incidentTicket}</span>
                <StatusBadge label={d.status.toUpperCase()} tone={d.status === 'resolved' ? 'success' : 'warning'} dot />
              </div>
              <span className="text-[11px] font-mono text-[var(--text-muted)]">Opened by {d.openedBy} • {d.openedAt}</span>
            </div>
            <p className="text-xs font-bold">{d.organizationName} ↔ {d.expertName}</p>
            <p className="text-xs text-[var(--text-secondary)]">{d.reason[lang]}</p>

            {d.resolutionDecision && (
              <p className="text-xs text-emerald-700 dark:text-emerald-300 font-semibold">
                {t('تصمیم ثبت‌شده:', 'Recorded Decision:')} {d.resolutionDecision}
              </p>
            )}

            <div className="flex flex-col sm:flex-row gap-2 pt-2">
              <input
                value={decisions[d.id] || ''}
                onChange={(e) => setDecisions((prev) => ({ ...prev, [d.id]: e.target.value }))}
                placeholder={t('متن رای یا یادداشت داوری...', 'Enter mediation decision note...')}
                className="flex-1 px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
              />
              <button
                type="button"
                onClick={() => {
                  updateDisputeStatus(
                    d.id,
                    'resolved',
                    decisions[d.id] || 'Resolved after reviewing milestone SLA logs.',
                    currentAccount?.name || 'Platform Admin'
                  );
                  pushToast(t('پرونده اختلاف بسته شد.', 'Dispute marked resolved.'), 'success');
                }}
                className="px-4 py-2 rounded-xl bg-violet-600 text-white text-xs font-bold cursor-pointer"
              >
                {t('ثبت رای و بستن اختلاف', 'Resolve Dispute')}
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
