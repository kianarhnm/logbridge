/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';
import { CANONICAL_MODULES, getModuleMeta } from '../../demo/modulesMeta';
import { rankExpertsForCase } from '../../services/expertService';
import { formatDigestForDisplay } from '../../services/sanitizationService';
import {
  INCIDENT_TRANSITIONS,
  IncidentLifecycleStatus,
  IncidentPriority,
  IncidentSeverity,
  MonitoringModuleId,
  SanitizedArtifact,
} from '../../types';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge, toneFromSeverity } from '../../components/ui/StatusBadge';
import { FilterBar } from '../../components/ui/FilterBar';
import { DataTable, ColumnDef } from '../../components/ui/DataTable';
import { Modal } from '../../components/ui/Modal';
import { ConfirmDialog } from '../../components/ui/ConfirmDialog';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { TimelineView } from '../../components/ui/TimelineView';
import { LiveIncidentsConsole } from '../../components/incidents/LiveIncidentsConsole';
import { LiveIncidentDetailView } from '../../components/incidents/LiveIncidentDetailView';
import { IncidentGovernancePanel } from '../../components/incidents/IncidentGovernancePanel';
import { DataModeToggle } from '../../components/common/LiveBackendControls';
import { LiveOrgPoliciesPanel } from '../../components/operations/LiveOrgPoliciesPanel';
import { PolicyEngineConsole } from '../../components/policies/PolicyEngineConsole';
import { PolicyExceptionsPanel } from '../../components/policies/PolicyExceptionsPanel';
import { isUuid } from '../../services/incidentApiService';
import {
  BookOpen,
  ChevronDown,
  Edit3,
  FileCheck2,
  Lock,
  MessageSquare,
  Play,
  Plus,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';

export const OrgIncidentsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, can, canEnterModule } = useAuthSession();
  const {
    organizations,
    services,
    incidents,
    artifacts,
    expertRequests,
    proposals,
    resolutionReports,
    createIncident,
  } = usePlatformStore();
  const navigate = useNavigate();

  const { org } = useResolvedOrg(orgSlug);
  const activeSlug = orgSlug || org.slug;
  const orgServices = services.filter((s) => s.organizationId === org.id);

  const [dataSourceMode, setDataSourceMode] = useState<'api' | 'demo'>('api');
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [createOpen, setCreateOpen] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);

  const [title, setTitle] = useState('');
  const [serviceId, setServiceId] = useState(orgServices[0]?.id || '');
  const [environment, setEnvironment] = useState<'production' | 'staging' | 'development' | 'qa'>('production');
  const [moduleId, setModuleId] = useState<MonitoringModuleId>('software');
  const [severity, setSeverity] = useState<IncidentSeverity>('high');
  const [priority, setPriority] = useState<IncidentPriority>('P2');
  const [affectedSystem, setAffectedSystem] = useState('');
  const [description, setDescription] = useState('');
  const [rawLogs, setRawLogs] = useState('');

  const filtered = incidents.filter((inc) => {
    if (inc.organizationId !== org.id) return false;
    if (!canEnterModule(org.id, inc.moduleId)) return false;
    if (statusFilter !== 'all' && inc.status !== statusFilter) return false;
    if (search.trim()) {
      const q = search.toLowerCase();
      return (
        inc.title.toLowerCase().includes(q) ||
        inc.ticketNumber.toLowerCase().includes(q) ||
        inc.serviceName.toLowerCase().includes(q)
      );
    }
    return true;
  });

  const getRequiredNextAction = (row: typeof filtered[number]) => {
    if (row.status === 'RESOLVED' || row.status === 'CLOSED') {
      return { text: t('بسته‌شده / آرشیوشده', 'Resolved & Archived'), tone: 'success' as const };
    }
    const rep = resolutionReports.find((r) => r.incidentId === row.id && r.status === 'submitted');
    if (rep) return { text: t('تایید گزارش حل نهایی', 'Review Resolution Report'), tone: 'success' as const };
    const req = expertRequests.find((r) => r.incidentId === row.id);
    if (req && !req.selectedProposalId && proposals.some((p) => p.requestId === req.id && p.status === 'submitted')) {
      return { text: t('انتخاب پیشنهاد متخصص', 'Select Expert Proposal'), tone: 'info' as const };
    }
    const art = artifacts.find((a) => a.incidentId === row.id);
    if (art && art.approvalStatus !== 'approved') {
      return { text: t('تایید پالایش شواهد', 'Approve Sanitization'), tone: 'warning' as const };
    }
    if (row.status === 'AWAITING_EXTERNAL') {
      return { text: t('همکاری با متخصص در جریان', 'Expert Collaboration Active'), tone: 'info' as const };
    }
    if (row.status === 'OPEN') {
      return { text: t('تایید و شروع تریاژ', 'Acknowledge & Investigate'), tone: 'warning' as const };
    }
    return { text: t('بررسی داخلی یا پالایش برای متخصص', 'Investigate or Sanitize'), tone: 'neutral' as const };
  };

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault();
    if (title.trim().length < 5 || description.trim().length < 10) {
      pushToast(t('عنوان و شرح رخداد را کامل وارد کنید.', 'Provide full incident title and description.'), 'warning');
      return;
    }
    const created = createIncident({
      organizationId: org.id,
      serviceId: serviceId || orgServices[0]?.id || 'srv-core',
      environment,
      moduleId,
      title: title.trim(),
      severity,
      priority,
      affectedSystem: affectedSystem.trim() || orgServices.find((s) => s.id === serviceId)?.name || 'service',
      description: description.trim(),
      rawLogs: rawLogs.trim() || undefined,
      actorName: currentAccount?.name || 'Operator',
    });
    setCreateOpen(false);
    setTitle('');
    setDescription('');
    setRawLogs('');
    pushToast(t(`رخداد ${created.ticketNumber} ثبت شد.`, `Incident ${created.ticketNumber} created.`), 'success');
    navigate(`/org/${org.slug}/incidents/${created.id}`);
  };

  const columns: ColumnDef<typeof filtered[number]>[] = [
    {
      key: 'title',
      header: t('رخداد و سرویس', 'Incident & Service'),
      render: (row) => (
        <div className="max-w-xs space-y-0.5">
          <div className="flex items-center gap-2">
            <span className="font-mono text-[11px] font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
              {row.ticketNumber}
            </span>
            <span className="text-[11px] font-mono text-[var(--text-muted)]">
              {row.serviceName} · {row.environment}
            </span>
          </div>
          <p className="font-bold text-[var(--text-primary)] truncate">{row.title}</p>
        </div>
      ),
    },
    {
      key: 'severity',
      header: t('شدت / اولویت', 'Severity / Priority'),
      render: (row) => (
        <div className="flex items-center gap-1.5">
          <StatusBadge label={row.severity.toUpperCase()} tone={toneFromSeverity(row.severity)} />
          <StatusBadge label={row.priority} tone={toneFromSeverity(row.priority)} mono />
        </div>
      ),
    },
    {
      key: 'status',
      header: t('وضعیت', 'Status'),
      render: (row) => <StatusBadge label={row.status} tone={toneFromSeverity(row.status)} dot />,
    },
    {
      key: 'time',
      header: t('زمان / مسئول', 'Updated / Assignee'),
      render: (row) => (
        <div className="space-y-0.5">
          <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums block">
            {row.updatedAt}
          </span>
          <span className="text-[11px] text-[var(--text-secondary)]">
            {row.assigneeName || t('تخصیص‌نیافته', 'Unassigned')}
          </span>
        </div>
      ),
    },
    {
      key: 'nextAction',
      header: t('اقدام بعدی لازم', 'Required Next Action'),
      render: (row) => {
        const next = getRequiredNextAction(row);
        return <StatusBadge label={next.text} tone={next.tone} />;
      },
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('مدیریت رخدادها', 'Incident Management')}
        title={t('رخدادهای فنی سازمان', 'Organization Incidents')}
        subtitle={t(
          'همه رخدادها با شدت فنی، اولویت عملیاتی، وضعیت فعلی و چرخه عمر در یک نمای متمرکز نمایش داده می‌شوند.',
          'Track technical severity, lifecycle status, alert correlation, assignee, and evidence across organization incidents.'
        )}
        actions={
          <div className="flex items-center gap-2 flex-wrap">
            <div className="flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs">
              <button
                type="button"
                onClick={() => setDataSourceMode('api')}
                className={`px-3 py-1 rounded-md font-bold transition cursor-pointer whitespace-nowrap ${
                  dataSourceMode === 'api'
                    ? 'bg-emerald-600 text-white'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {t('API زنده سرور', 'Live Backend API')}
              </button>
              <button
                type="button"
                onClick={() => setDataSourceMode('demo')}
                className={`px-3 py-1 rounded-md font-bold transition cursor-pointer whitespace-nowrap ${
                  dataSourceMode === 'demo'
                    ? 'bg-emerald-600 text-white'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {t('حالت دمو', 'Demo Sandbox')}
              </button>
            </div>
            {dataSourceMode === 'demo' && can('org:triage_incidents', org) && (
              <button
                type="button"
                onClick={() => setCreateOpen(true)}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                <Plus className="w-4 h-4" />
                <span>{t('ثبت رخداد جدید', 'New Incident')}</span>
              </button>
            )}
          </div>
        }
      />

      {dataSourceMode === 'api' ? (
        <LiveIncidentsConsole
          orgSlug={activeSlug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
          <FilterBar
            searchValue={search}
            onSearchChange={setSearch}
            searchPlaceholder={t('جستجو بر اساس تیکت، عنوان یا سرویس...', 'Search ticket, title, or service...')}
          >
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
            >
              <option value="all">{t('همه وضعیت‌ها', 'All Statuses')}</option>
              {Object.keys(INCIDENT_TRANSITIONS).map((st) => (
                <option key={st} value={st}>{st}</option>
              ))}
            </select>
          </FilterBar>

          <DataTable
            rows={filtered}
            columns={columns}
            keyExtractor={(r) => r.id}
            onRowClick={(r) => navigate(`/org/${org.slug}/incidents/${r.id}`)}
          />
        </>
      )}

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={t('ثبت رخداد فنی جدید', 'Create Technical Incident')}
        maxWidth="lg"
      >
        <form onSubmit={handleCreate} className="space-y-3 text-xs">
          <label className="space-y-1 block">
            <span className="font-bold">{t('عنوان رخداد *', 'Incident Title *')}</span>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Checkout API 504 timeout spike"
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <label className="space-y-1 block">
              <span className="font-bold">{t('سرویس', 'Service')}</span>
              <select
                value={serviceId}
                onChange={(e) => setServiceId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {orgServices.map((s) => (
                  <option key={s.id} value={s.id}>{s.name}</option>
                ))}
              </select>
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('ماژول', 'Module')}</span>
              <select
                value={moduleId}
                onChange={(e) => setModuleId(e.target.value as MonitoringModuleId)}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {CANONICAL_MODULES.map((m) => (
                  <option key={m.id} value={m.id}>{m.shortTitle[lang]}</option>
                ))}
              </select>
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('شدت', 'Severity')}</span>
              <select
                value={severity}
                onChange={(e) => setSeverity(e.target.value as IncidentSeverity)}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="low">low</option>
                <option value="medium">medium</option>
                <option value="high">high</option>
                <option value="critical">critical</option>
              </select>
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('اولویت', 'Priority')}</span>
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value as IncidentPriority)}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="P1">P1 (Urgent)</option>
                <option value="P2">P2 (High)</option>
                <option value="P3">P3 (Normal)</option>
                <option value="P4">P4 (Low)</option>
              </select>
            </label>
          </div>
          <label className="space-y-1 block">
            <span className="font-bold">{t('شرح رخداد *', 'Description *')}</span>
            <textarea
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder={t('خلاصه علائم و تاثیر روی سرویس...', 'Summarize symptoms and user/system impact...')}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>

          {/* Progressive Disclosure for Optional Context & Private Raw Logs */}
          <button
            type="button"
            onClick={() => setShowAdvanced(!showAdvanced)}
            className="inline-flex items-center gap-1.5 text-[11px] font-bold text-emerald-600 dark:text-emerald-400 cursor-pointer"
          >
            <ChevronDown className={`w-3.5 h-3.5 transition-transform ${showAdvanced ? 'rotate-180' : ''}`} />
            <span>{t('فیلدهای تکمیلی و لاگ خام اولیه (اختیاری)', 'Optional: Environment, Target & Raw Logs')}</span>
          </button>

          {showAdvanced && (
            <div className="space-y-3 pt-1">
              <div className="grid grid-cols-2 gap-3">
                <label className="space-y-1 block">
                  <span className="font-bold">{t('محیط', 'Environment')}</span>
                  <select
                    value={environment}
                    onChange={(e) => setEnvironment(e.target.value as any)}
                    className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  >
                    <option value="production">production</option>
                    <option value="staging">staging</option>
                    <option value="development">development</option>
                    <option value="qa">qa</option>
                  </select>
                </label>
                <label className="space-y-1 block">
                  <span className="font-bold">{t('جزئی متاثر', 'Affected Target')}</span>
                  <input
                    value={affectedSystem}
                    onChange={(e) => setAffectedSystem(e.target.value)}
                    placeholder="pg-primary"
                    className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  />
                </label>
              </div>
              <label className="space-y-1 block">
                <span className="font-bold">{t('شواهد / لاگ خام اولیه (محرمانه)', 'Initial Raw Evidence / Logs (Private)')}</span>
                <textarea
                  rows={3}
                  value={rawLogs}
                  onChange={(e) => setRawLogs(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="px-4 py-2 rounded-xl border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer"
            >
              {t('ثبت رخداد', 'Submit Incident')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};

export const OrgIncidentDetailPage: React.FC = () => {
  const { orgSlug, incidentId } = useParams<{ orgSlug: string; incidentId: string }>();
  if (isUuid(incidentId)) {
    const resolvedSlug = orgSlug || 'hypershop';
    return (
      <div className="space-y-6">
        <LiveIncidentDetailView orgSlug={resolvedSlug} incidentId={incidentId!} />
        <IncidentGovernancePanel orgSlug={resolvedSlug} incidentId={incidentId!} isLiveMode />
      </div>
    );
  }
  return <DemoIncidentDetailView orgSlug={orgSlug} incidentId={incidentId} />;
};

const DemoIncidentDetailView: React.FC<{
  orgSlug?: string;
  incidentId?: string;
}> = ({ orgSlug, incidentId }) => {
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, can } = useAuthSession();
  const {
    organizations,
    incidents,
    members,
    alerts,
    logs,
    artifacts,
    experts,
    expertRequests,
    proposals,
    projects,
    resolutionReports,
    transitionIncidentStatus,
    assignIncident,
    updateAlertStatus,
    createOrUpdateArtifactFromIncident,
    editSanitizedArtifactText,
    approveSanitizedArtifact,
    createExpertRequest,
    publishApprovedExpertRequest,
    acceptExpertProposal,
    reviewResolutionReport,
  } = usePlatformStore();
  const navigate = useNavigate();

  const { org } = useResolvedOrg(orgSlug);
  const incident = incidents.find((i) => i.id === incidentId && i.organizationId === org.id);

  type DetailTab = 'overview' | 'evidence' | 'timeline' | 'privacy' | 'expert' | 'resolution';
  const [activeTab, setActiveTab] = useState<DetailTab>('overview');

  const activeArtifact = incident
    ? artifacts.find((a) => a.incidentId === incident.id) || null
    : null;
  const linkedRequest = incident
    ? expertRequests.find((r) => r.incidentId === incident.id) || null
    : null;
  const linkedProposals = linkedRequest
    ? proposals.filter((p) => p.requestId === linkedRequest.id)
    : [];
  const linkedProject = incident
    ? projects.find((p) => p.incidentId === incident.id) || null
    : null;
  const linkedReport = incident
    ? resolutionReports.find((r) => r.incidentId === incident.id) || null
    : null;

  // Inline Sanitization editor state
  const [rawDraft, setRawDraft] = useState('');
  const [sanitizedEditor, setSanitizedEditor] = useState('');
  const [scope, setScope] = useState<SanitizedArtifact['sharingScope']>('matched_experts');

  // Inline Expert Request creation state
  const [skillsText, setSkillsText] = useState('PostgreSQL, Lock Contention, Kubernetes');
  const [expectedOutcome, setExpectedOutcome] = useState('Identify root cause from sanitized logs and provide safe remediation runbook.');
  const [budget, setBudget] = useState('$90 - $120 / hr (Demo)');
  const [confirmProposalId, setConfirmProposalId] = useState<string | null>(null);
  const [confirmApproveReport, setConfirmApproveReport] = useState(false);
  const [reviewComment, setReviewComment] = useState('');

  useEffect(() => {
    if (!incident) return;
    setRawDraft(
      activeArtifact?.rawSnapshot ||
        incident.rawLogs ||
        `[${incident.createdAt}] CRITICAL ${incident.serviceName}\n${incident.description}\ninternal_node=app-01.internal client_ip=10.20.4.15`
    );
    setSanitizedEditor(activeArtifact?.sanitizedText || '');
    if (activeArtifact?.sharingScope) setScope(activeArtifact.sharingScope);
  }, [incident?.id, activeArtifact?.id, activeArtifact?.version, activeArtifact?.approvalStatus]);

  if (!incident) {
    return (
      <div className="space-y-4">
        <p className="text-sm font-bold">{t('رخداد مورد نظر یافت نشد.', 'Incident not found in this organization.')}</p>
        <Link to={`/org/${org.slug}/incidents`} className="text-xs text-emerald-600 font-bold hover:underline">
          {t('بازگشت به فهرست رخدادها', 'Back to Incidents')}
        </Link>
      </div>
    );
  }

  const orgMembers = members.filter((m) => m.organizationId === org.id);
  const allowedNextStatuses = INCIDENT_TRANSITIONS[incident.status] || [];
  const relatedAlerts = alerts.filter(
    (a) => a.organizationId === org.id && (a.incidentId === incident.id || a.serviceId === incident.serviceId)
  );
  const relatedLogs = logs.filter(
    (l) =>
      l.organizationId === org.id &&
      (l.relatedIncidentId === incident.id || incident.correlatedEventIds?.includes(l.id))
  );

  // Determine explicit next-step guidance
  const nextGuidance = (() => {
    if (incident.status === 'RESOLVED' || incident.status === 'CLOSED') {
      return {
        label: t('این رخداد حل و در دانش سازمانی ثبت شده است.', 'Incident resolved. Review archived runbook in Resolution tab.'),
        ctaLabel: t('مشاهده نتیجه', 'View Resolution'),
        targetTab: 'resolution' as DetailTab,
      };
    }
    if (linkedReport && linkedReport.status === 'submitted') {
      return {
        label: t('گزارش حل نهایی متخصص ارسال شده و منتظر تایید شماست.', 'Expert submitted a Resolution Report — review and approve to resolve incident.'),
        ctaLabel: t('بررسی گزارش حل', 'Review Resolution'),
        targetTab: 'resolution' as DetailTab,
      };
    }
    if (linkedProject) {
      return {
        label: t('اتاق همکاری با متخصص فعال است.', 'Active collaboration room open with selected specialist.'),
        ctaLabel: t('مدیریت همکاری', 'Collaboration'),
        targetTab: 'expert' as DetailTab,
      };
    }
    if (linkedRequest && linkedProposals.some((p) => p.status === 'submitted') && !linkedRequest.selectedProposalId) {
      return {
        label: t('پروپوزال جدید دریافت شده — یک متخصص را انتخاب کنید.', 'Proposals received — select one specialist proposal to start collaboration.'),
        ctaLabel: t('انتخاب پروپوزال', 'Review Proposals'),
        targetTab: 'expert' as DetailTab,
      };
    }
    if (!activeArtifact || activeArtifact.approvalStatus !== 'approved') {
      return {
        label: t('قبل از دعوت متخصص، شواهد را پالایش و تایید انسانی کنید.', 'Before requesting an expert, generate and approve the Sanitized Evidence Artifact.'),
        ctaLabel: t('پالایش و تایید اسرار', 'Privacy & Approval Gate'),
        targetTab: 'privacy' as DetailTab,
      };
    }
    if (!linkedRequest) {
      return {
        label: t('شواهد پالایش‌شده تایید شده است — می‌توانید درخواست متخصص ثبت کنید.', 'Sanitized evidence approved — ready to dispatch an Expert Request.'),
        ctaLabel: t('درخواست متخصص', 'Request Expert'),
        targetTab: 'expert' as DetailTab,
      };
    }
    return {
      label: t('در انتظار دریافت پیشنهاد از متخصصان تاییدشده.', 'Waiting for proposals from verified specialists.'),
      ctaLabel: t('وضعیت درخواست', 'Expert Status'),
      targetTab: 'expert' as DetailTab,
    };
  })();

  const handleTransition = (next: IncidentLifecycleStatus) => {
    const res = transitionIncidentStatus(incident.id, next, currentAccount?.name || 'Operator');
    if (!res.ok) {
      pushToast(res.reason || 'Transition rejected', 'error');
      return;
    }
    pushToast(t(`وضعیت رخداد به ${next} تغییر یافت.`, `Incident transitioned to ${next}.`), 'success');
  };

  const handleRunSanitizer = () => {
    const art = createOrUpdateArtifactFromIncident(incident.id, rawDraft, scope);
    if (art) {
      setSanitizedEditor(art.sanitizedText);
      pushToast(t(`آرتیفکت نسخه v${art.version} آماده بررسی است.`, `Sanitized Artifact v${art.version} generated.`), 'info');
    }
  };

  const handleSaveManualEdit = () => {
    if (!activeArtifact) return;
    const updated = editSanitizedArtifactText(activeArtifact.id, sanitizedEditor, currentAccount?.name || 'Operator');
    if (updated) {
      pushToast(
        t('متن پالایش‌شده ویرایش شد؛ تایید قبلی باطل گردید.', 'Manual edit applied — prior approval invalidated.'),
        'warning'
      );
    }
  };

  const handleApproveArtifact = () => {
    if (!activeArtifact) return;
    approveSanitizedArtifact(activeArtifact.id, currentAccount?.name || 'Privacy Reviewer', scope);
    pushToast(t('آرتیفکت پالایش‌شده تایید شد.', 'Sanitized artifact approved for sharing.'), 'success');
  };

  const handleCreateRequestInline = (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeArtifact) {
      pushToast(t('ابتدا در تب حریم خصوصی، آرتیفکت پالایش‌شده بسازید.', 'Generate a sanitized artifact first.'), 'warning');
      setActiveTab('privacy');
      return;
    }
    const res = createExpertRequest({
      incidentId: incident.id,
      artifactId: activeArtifact.id,
      requiredSkills: skillsText.split(',').map((s) => s.trim()).filter(Boolean),
      expectedOutcome,
      budgetPreference: budget,
      actorName: currentAccount?.name || 'Operator',
    });
    if (!res.ok) {
      pushToast(res.error || 'Error', 'error');
      return;
    }
    pushToast(
      res.request?.sanitizationApproved
        ? t('درخواست متخصص منتشر شد!', 'Expert Request published to verified network!')
        : t('پیش‌نویس درخواست ساخته شد (در انتظار تایید پالایش).', 'Request drafted (pending sanitization approval).'),
      'success'
    );
  };

  const handleAcceptProposal = () => {
    if (!confirmProposalId) return;
    const proj = acceptExpertProposal(confirmProposalId, currentAccount?.name || 'Org Admin');
    if (proj) {
      pushToast(t('پروپوزال تایید شد و اتاق همکاری باز گردید.', 'Proposal accepted — Collaboration Room ready!'), 'success');
    }
  };

  const handleApproveReport = () => {
    if (!linkedReport) return;
    const kb = reviewResolutionReport(linkedReport.id, 'approved', currentAccount?.name || 'Org Admin', reviewComment);
    if (kb) {
      pushToast(
        t('گزارش تایید شد، رخداد بسته شد و مقاله دانش ثبت گردید!', 'Resolution approved, incident resolved, and Knowledge Runbook saved!'),
        'success'
      );
    }
  };

  const tabs: Array<{ id: DetailTab; label: string }> = [
    { id: 'overview', label: t('نمای کلی', 'Overview') },
    { id: 'evidence', label: `${t('شواهد و هشدارها', 'Evidence & Alerts')} (${relatedAlerts.length})` },
    { id: 'timeline', label: `${t('خط زمانی', 'Timeline')} (${incident.timeline.length})` },
    { id: 'privacy', label: t('حریم خصوصی و پالایش', 'Privacy & Approval') },
    { id: 'expert', label: t('همکاری متخصص', 'Expert Collaboration') },
    { id: 'resolution', label: t('نتیجه و دانش', 'Resolution') },
  ];

  const rankedMatches = linkedRequest
    ? rankExpertsForCase(experts, {
        moduleId: linkedRequest.moduleId,
        technicalDomain: linkedRequest.technicalDomain,
        requiredSkills: linkedRequest.requiredSkills,
      })
    : [];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={`${incident.ticketNumber} · ${getModuleMeta(incident.moduleId).shortTitle[lang]}`}
        title={incident.title}
        subtitle={`${incident.serviceName} (${incident.environment}) · ${t('به‌روزرسانی:', 'Updated:')} ${incident.updatedAt}`}
        breadcrumbs={[
          { label: t('رخدادها', 'Incidents'), onClick: () => navigate(`/org/${org.slug}/incidents`) },
          { label: incident.ticketNumber },
        ]}
        actions={
          <div className="flex items-center gap-2">
            <StatusBadge label={incident.severity.toUpperCase()} tone={toneFromSeverity(incident.severity)} />
            <StatusBadge label={incident.priority} tone={toneFromSeverity(incident.priority)} mono />
            <StatusBadge label={incident.status} tone={toneFromSeverity(incident.status)} dot />
          </div>
        }
      />

      {/* Explicit Required Next Action Strip */}
      <div className="p-3.5 rounded-2xl bg-[var(--bg-card)] border border-emerald-500/35 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
        <div className="flex items-center gap-2.5">
          <ShieldCheck className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
          <span className="font-semibold text-[var(--text-primary)]">{nextGuidance.label}</span>
        </div>
        <button
          type="button"
          onClick={() => setActiveTab(nextGuidance.targetTab)}
          className="px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap cursor-pointer shrink-0"
        >
          {nextGuidance.ctaLabel}
        </button>
      </div>

      {/* Progressive Disclosure Tabs */}
      <div className="flex flex-wrap gap-1.5 border-b border-[var(--border-subtle)] pb-3">
        {tabs.map((tb) => (
          <button
            key={tb.id}
            type="button"
            onClick={() => setActiveTab(tb.id)}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-bold transition whitespace-nowrap cursor-pointer ${
              activeTab === tb.id
                ? 'bg-emerald-600 text-white'
                : 'bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
            }`}
          >
            {tb.label}
          </button>
        ))}
      </div>

      {/* TAB 1: Overview */}
      {activeTab === 'overview' && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <div className="lg:col-span-2 p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
            <h2 className="text-sm font-extrabold">{t('شرح رخداد و تاثیر عملیاتی', 'Incident Description & Context')}</h2>
            <p className="text-xs text-[var(--text-primary)] leading-relaxed">{incident.description}</p>
            {incident.stepsTaken && (
              <div className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs space-y-1">
                <span className="font-bold block">{t('اقدامات داخلی انجام‌شده:', 'Internal Steps Taken')}</span>
                <p className="text-[var(--text-secondary)]">{incident.stepsTaken}</p>
              </div>
            )}
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 pt-2 border-t border-[var(--border-subtle)] text-xs">
              <div>
                <span className="text-[var(--text-muted)] block">{t('سیستم متاثر', 'Affected System')}</span>
                <span className="font-mono font-bold">{incident.affectedSystem}</span>
              </div>
              <div>
                <span className="text-[var(--text-muted)] block">{t('زمان ثبت', 'Created At')}</span>
                <span className="font-mono tabular-nums">{incident.createdAt}</span>
              </div>
              <div>
                <span className="text-[var(--text-muted)] block">{t('ماژول', 'Module')}</span>
                <span className="font-bold">{getModuleMeta(incident.moduleId).shortTitle[lang]}</span>
              </div>
            </div>
          </div>

          <div className="space-y-4">
            <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <h3 className="text-xs font-extrabold">{t('انتقال کنترل‌شده وضعیت', 'Lifecycle Transitions')}</h3>
              <div className="flex flex-wrap gap-2">
                {allowedNextStatuses.map((next) => (
                  <button
                    key={next}
                    type="button"
                    disabled={!can('org:triage_incidents', org)}
                    onClick={() => handleTransition(next)}
                    className="px-3 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 text-[11px] font-mono font-bold cursor-pointer disabled:opacity-50"
                  >
                    → {next}
                  </button>
                ))}
              </div>
            </div>

            <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <h3 className="text-xs font-extrabold">{t('مسئول پیگیری', 'Assignment')}</h3>
              <select
                value={incident.assigneeId || ''}
                disabled={!can('org:triage_incidents', org)}
                onChange={(e) => {
                  const mem = orgMembers.find((m) => m.id === e.target.value);
                  if (mem) {
                    assignIncident(incident.id, mem.id, mem.name, currentAccount?.name || 'Operator');
                    pushToast(t(`رخداد به ${mem.name} منتسب شد.`, `Assigned to ${mem.name}.`), 'info');
                  }
                }}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
              >
                <option value="">{t('انتخاب عضو تیم...', 'Select assignee...')}</option>
                {orgMembers.map((m) => (
                  <option key={m.id} value={m.id}>{m.name} ({m.role})</option>
                ))}
              </select>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: Evidence & Related Alerts */}
      {activeTab === 'evidence' && (
        <div className="space-y-5">
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-xs font-extrabold">
                {t('شواهد خام درون‌سازمانی (هرگز خارج از سازمان به اشتراک گذاشته نمی‌شود)', 'Raw Internal Evidence (Tenant-Private Only)')}
              </h3>
              <StatusBadge label="PRIVATE RAW" tone="critical" />
            </div>
            <pre className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] overflow-x-auto whitespace-pre-wrap">
              {incident.rawLogs || t('لاگ خامی ثبت نشده است.', 'No raw logs attached yet.')}
            </pre>
            {relatedLogs.length > 0 && (
              <div className="space-y-1.5 pt-2">
                <span className="text-[11px] font-bold text-[var(--text-muted)] block">
                  {t('رویدادهای همبسته‌شده:', 'Correlated Telemetry Events')}
                </span>
                {relatedLogs.map((l) => (
                  <div key={l.id} className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] flex items-center justify-between gap-2">
                    <span className="truncate">{l.eventId} · {l.message}</span>
                    <span className="text-[var(--text-muted)] shrink-0 tabular-nums">{l.timestamp}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <h3 className="text-xs font-extrabold">{t('هشدارهای مرتبط با این سرویس / رخداد', 'Related Alerts')} ({relatedAlerts.length})</h3>
            {relatedAlerts.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)]">{t('هشدار مرتبطی یافت نشد.', 'No linked alerts.')}</p>
            ) : (
              <div className="space-y-2">
                {relatedAlerts.map((alt) => (
                  <div key={alt.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-3 text-xs">
                    <div className="min-w-0">
                      <p className="font-bold">{alt.title[lang]}</p>
                      <p className="text-[11px] text-[var(--text-secondary)] truncate">{alt.message[lang]}</p>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <StatusBadge label={alt.status} tone={toneFromSeverity(alt.severity)} />
                      {!alt.acknowledged && (
                        <button
                          type="button"
                          onClick={() => updateAlertStatus(alt.id, 'acknowledged')}
                          className="px-2.5 py-1 rounded-lg bg-emerald-600 text-white text-[11px] font-bold cursor-pointer"
                        >
                          {t('تایید', 'Ack')}
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: Timeline */}
      {activeTab === 'timeline' && (
        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="text-sm font-extrabold">{t('خط زمانی ممیزی رخداد', 'Incident Audit Timeline')}</h3>
          <TimelineView events={incident.timeline} />
        </div>
      )}

      {/* TAB 4: Privacy & Sharing Approval */}
      {activeTab === 'privacy' && (
        <div className="space-y-4">
          <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs font-extrabold">{t('وضعیت آرتیفکت پالایش‌شده:', 'Sanitized Artifact Status:')}</span>
              {activeArtifact ? (
                <>
                  <StatusBadge label={`v${activeArtifact.version}`} tone="neutral" mono />
                  <StatusBadge
                    label={formatDigestForDisplay(activeArtifact.contentDigest)}
                    title={activeArtifact.contentDigest}
                    tone="neutral"
                    mono
                  />
                  <StatusBadge
                    label={
                      activeArtifact.dirtySinceApproval
                        ? 'INVALIDATED (NEEDS RE-APPROVAL)'
                        : activeArtifact.approvalStatus.toUpperCase()
                    }
                    tone={activeArtifact.dirtySinceApproval ? 'critical' : toneFromSeverity(activeArtifact.approvalStatus)}
                    dot
                  />
                </>
              ) : (
                <StatusBadge label={t('هنوز ساخته نشده', 'NOT GENERATED')} tone="neutral" />
              )}
            </div>
            <Link
              to={`/org/${org.slug}/sanitization?incidentId=${incident.id}`}
              className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline"
            >
              {t('باز کردن مرکز کامل پالایش ←', 'Open Full Sanitization Center →')}
            </Link>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-extrabold">{t('۱. لاگ خام درون‌سازمانی', '1. Private Raw Evidence')}</h4>
                <StatusBadge label="INTERNAL ONLY" tone="critical" />
              </div>
              <textarea
                rows={7}
                value={rawDraft}
                onChange={(e) => setRawDraft(e.target.value)}
                className="w-full p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]"
              />
              <button
                type="button"
                onClick={handleRunSanitizer}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-neutral-900 dark:bg-emerald-600 text-white text-xs font-bold cursor-pointer"
              >
                <Sparkles className="w-3.5 h-3.5" />
                <span>{t('تولید نسخه پالایش‌شده', 'Run Sanitizer & Build Artifact')}</span>
              </button>
            </div>

            <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-extrabold">{t('۲. خروجی قابل ویرایش برای اشتراک', '2. Shareable Sanitized Artifact')}</h4>
                <StatusBadge
                  label={activeArtifact?.approvalStatus === 'approved' ? 'APPROVED' : 'PENDING SIGN-OFF'}
                  tone={activeArtifact?.approvalStatus === 'approved' ? 'success' : 'warning'}
                />
              </div>
              <textarea
                rows={7}
                value={sanitizedEditor}
                onChange={(e) => setSanitizedEditor(e.target.value)}
                className="w-full p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]"
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <select
                  value={scope}
                  onChange={(e) => setScope(e.target.value as SanitizedArtifact['sharingScope'])}
                  className="px-3 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
                >
                  <option value="matched_experts">{t('متخصصان منطبق تاییدشده', 'Matched Verified Experts')}</option>
                  <option value="single_expert">{t('فقط متخصص منتخب', 'Selected Expert Only')}</option>
                  <option value="internal_only">{t('فقط بازبینی داخلی', 'Internal Only')}</option>
                </select>
                <div className="flex flex-wrap items-center gap-2">
                  {activeArtifact && (
                    <button
                      type="button"
                      onClick={handleSaveManualEdit}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300 text-xs font-bold cursor-pointer"
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                      <span>{t('ذخیره ویرایش', 'Save Edit')}</span>
                    </button>
                  )}
                  {activeArtifact && can('org:approve_sanitization', org) && (
                    <button
                      type="button"
                      onClick={handleApproveArtifact}
                      className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
                    >
                      <ShieldCheck className="w-3.5 h-3.5" />
                      <span>{t('تایید و امضا', 'Approve & Sign')}</span>
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB 5: Expert Collaboration */}
      {activeTab === 'expert' && (
        <div className="space-y-5">
          {!linkedRequest ? (
            can('org:request_expert', org) ? (
              <form
                onSubmit={handleCreateRequestInline}
                className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 text-xs"
              >
                <div className="flex items-center justify-between flex-wrap gap-2">
                  <h3 className="text-sm font-extrabold">{t('ایجاد درخواست متخصص برای این رخداد', 'Request Verified Specialist')}</h3>
                  {activeArtifact ? (
                    <StatusBadge
                      label={`Artifact v${activeArtifact.version} · ${activeArtifact.approvalStatus.toUpperCase()}`}
                      tone={activeArtifact.approvalStatus === 'approved' ? 'success' : 'warning'}
                      mono
                    />
                  ) : (
                    <button
                      type="button"
                      onClick={() => setActiveTab('privacy')}
                      className="text-amber-600 font-bold underline cursor-pointer"
                    >
                      {t('ابتدا در تب حریم خصوصی آرتیفکت بسازید →', 'Generate Sanitized Artifact first →')}
                    </button>
                  )}
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <label className="space-y-1 block">
                    <span className="font-bold">{t('مهارت‌های مورد نیاز', 'Required Skills')}</span>
                    <input
                      value={skillsText}
                      onChange={(e) => setSkillsText(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                    />
                  </label>
                  <label className="space-y-1 block">
                    <span className="font-bold">{t('بودجه نمایشی', 'Budget Preference (Demo)')}</span>
                    <input
                      value={budget}
                      onChange={(e) => setBudget(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                    />
                  </label>
                </div>
                <label className="space-y-1 block">
                  <span className="font-bold">{t('خروجی مورد انتظار', 'Expected Outcome')}</span>
                  <input
                    value={expectedOutcome}
                    onChange={(e) => setExpectedOutcome(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  />
                </label>
                <button
                  type="submit"
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer"
                >
                  {t('ثبت درخواست متخصص', 'Create Expert Request')}
                </button>
              </form>
            ) : (
              <p className="text-xs text-[var(--text-muted)]">
                {t('نقش فعلی شما مجوز درخواست متخصص ندارد.', 'Your role cannot dispatch external expert requests.')}
              </p>
            )
          ) : (
            <div className="space-y-4">
              <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                      {linkedRequest.requestId}
                    </span>
                    <StatusBadge
                      label={linkedRequest.sanitizationApproved ? `SANITIZED v${linkedRequest.sanitizedVersion} APPROVED` : 'AWAITING SANITIZATION SIGN-OFF'}
                      tone={linkedRequest.sanitizationApproved ? 'success' : 'warning'}
                      dot
                    />
                    <StatusBadge label={linkedRequest.status} tone={toneFromSeverity(linkedRequest.status)} />
                  </div>
                  <p className="text-xs text-[var(--text-secondary)] mt-1">{linkedRequest.expectedOutcome}</p>
                </div>

                <div className="flex items-center gap-2">
                  {!linkedRequest.sanitizationApproved && can('org:approve_sanitization', org) && (
                    <button
                      type="button"
                      onClick={() => {
                        const res = publishApprovedExpertRequest(linkedRequest.id, currentAccount?.name || 'Org Admin');
                        if (!res.ok) pushToast(res.error || 'Blocked', 'error');
                        else pushToast(t('درخواست تایید و منتشر شد.', 'Request approved & published!'), 'success');
                      }}
                      className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                    >
                      {t('انتشار درخواست تاییدشده', 'Publish Approved Request')}
                    </button>
                  )}
                  {linkedProject && (
                    <Link
                      to={`/org/${org.slug}/collaboration/${linkedProject.id}`}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold"
                    >
                      <MessageSquare className="w-3.5 h-3.5" />
                      <span>{t('ورود به اتاق همکاری', 'Open Collaboration Room')}</span>
                    </Link>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
                  <h4 className="text-xs font-extrabold">{t('متخصصان پیشنهادی تاییدشده', 'Recommended Verified Experts')}</h4>
                  {rankedMatches.slice(0, 2).map((m) => (
                    <div key={m.expert.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs flex items-center justify-between gap-2">
                      <div>
                        <p className="font-bold">{m.expert.name} ({m.expert.hourlyRate})</p>
                        <p className="text-[11px] text-[var(--text-secondary)]">{m.reasons[0]?.[lang]}</p>
                      </div>
                      <StatusBadge label={`${m.overallScore}% MATCH`} tone="success" mono />
                    </div>
                  ))}
                </div>

                <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
                  <h4 className="text-xs font-extrabold">{t('پروپوزال‌های دریافت‌شده', 'Received Proposals')} ({linkedProposals.length})</h4>
                  {linkedProposals.length === 0 ? (
                    <p className="text-xs text-[var(--text-muted)]">{t('هنوز پیشنهادی ثبت نشده است.', 'No proposals submitted yet.')}</p>
                  ) : (
                    linkedProposals.map((p) => (
                      <div key={p.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="font-bold">{p.expertName} · {p.proposedRate}</span>
                          <StatusBadge label={p.status.toUpperCase()} tone={toneFromSeverity(p.status)} />
                        </div>
                        <p className="text-[11px] text-[var(--text-secondary)]">{p.coverNote[lang]}</p>
                        {p.status === 'submitted' && can('org:hire_expert', org) && !linkedRequest.selectedProposalId && (
                          <button
                            type="button"
                            onClick={() => setConfirmProposalId(p.id)}
                            className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-[11px] font-bold cursor-pointer"
                          >
                            {t('پذیرش پیشنهاد و شروع همکاری', 'Accept Proposal & Open Room')}
                          </button>
                        )}
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 6: Resolution */}
      {activeTab === 'resolution' && (
        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 text-xs">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-extrabold flex items-center gap-2">
              <FileCheck2 className="w-4 h-4 text-emerald-500" />
              <span>{t('گزارش حل نهایی و ثبت در پایگاه دانش', 'Resolution Report & Knowledge Archiving')}</span>
            </h3>
            {linkedReport && (
              <StatusBadge label={linkedReport.status.toUpperCase()} tone={toneFromSeverity(linkedReport.status)} />
            )}
          </div>

          {!linkedReport ? (
            <div className="space-y-2 text-[var(--text-secondary)]">
              <p>
                {linkedProject
                  ? t('منتظر ارسال گزارش حل نهایی از سوی متخصص در اتاق همکاری هستیم.', 'Waiting for the selected expert to submit a structured Resolution Report.')
                  : t('هنوز پروژه همکاری یا گزارش حلی برای این رخداد ثبت نشده است.', 'No Resolution Report submitted yet. If resolved internally, transition status in Overview or dispatch an Expert.')}
              </p>
              {linkedProject && (
                <Link
                  to={`/org/${org.slug}/collaboration/${linkedProject.id}`}
                  className="inline-block text-emerald-600 font-bold underline"
                >
                  {t('رفتن به اتاق همکاری ←', 'Open Collaboration Room →')}
                </Link>
              )}
            </div>
          ) : (
            <div className="space-y-3">
              <div>
                <span className="font-bold block">{t('علت ریشه‌ای:', 'Root Cause')}</span>
                <p className="text-[var(--text-secondary)]">{linkedReport.rootCauseSummary}</p>
              </div>
              <div>
                <span className="font-bold block">{t('مراحل اصلاح:', 'Remediation Steps')}</span>
                <pre className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] whitespace-pre-wrap">
                  {linkedReport.remediationSteps}
                </pre>
              </div>
              {linkedReport.status === 'submitted' && can('org:approve_resolution', org) && (
                <div className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
                  <input
                    value={reviewComment}
                    onChange={(e) => setReviewComment(e.target.value)}
                    placeholder={t('یادداشت بررسی (اختیاری)', 'Review note (optional)')}
                    className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  />
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => setConfirmApproveReport(true)}
                      className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer"
                    >
                      {t('تایید و ذخیره در پایگاه دانش', 'Approve & Save to Knowledge Base')}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        reviewResolutionReport(linkedReport.id, 'changes_requested', currentAccount?.name || 'Org Admin', reviewComment);
                        pushToast(t('درخواست بازبینی مجدد برای متخصص ارسال شد.', 'Requested revision from expert.'), 'warning');
                      }}
                      className="px-4 py-2 rounded-xl border border-amber-500/40 text-amber-700 dark:text-amber-300 font-bold cursor-pointer"
                    >
                      {t('نیاز به اصلاح', 'Request Changes')}
                    </button>
                  </div>
                </div>
              )}
              {linkedReport.knowledgeArticleId && (
                <Link
                  to={`/org/${org.slug}/knowledge-base`}
                  className="inline-flex items-center gap-1.5 text-emerald-600 dark:text-emerald-400 font-bold hover:underline"
                >
                  <BookOpen className="w-3.5 h-3.5" />
                  <span>{t('مشاهده مقاله ثبت‌شده در پایگاه دانش →', 'View Archived Knowledge Runbook →')}</span>
                </Link>
              )}
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={!!confirmProposalId}
        onClose={() => setConfirmProposalId(null)}
        onConfirm={handleAcceptProposal}
        title={t('تایید انتخاب تک‌متخصص', 'Confirm Single-Selection Proposal Acceptance')}
        description={t(
          'با پذیرش این پیشنهاد، سایر پیشنهادهای دریافتی به صورت خودکار رد می‌شوند و اتاق همکاری سازمان با دسترسی محدود به شواهد پالایش‌شده باز می‌گردد.',
          'Accepting this proposal automatically declines competing bids for this request and opens a scoped Organization Collaboration Room.'
        )}
        confirmLabel={t('تایید و شروع همکاری', 'Accept & Start Collaboration')}
        cancelLabel={t('انصراف', 'Cancel')}
      />

      <ConfirmDialog
        open={confirmApproveReport}
        onClose={() => setConfirmApproveReport(false)}
        onConfirm={handleApproveReport}
        title={t('تایید گزارش حل نهایی و بستن رخداد', 'Approve Resolution & Close Incident?')}
        description={t(
          'با تایید این گزارش، رخداد به وضعیت RESOLVED تغییر می‌یابد و دستورالعمل رفع خطا در پایگاه دانش سازمان ثبت می‌شود.',
          'Approving marks the incident RESOLVED, completes the collaboration project, and publishes the root-cause runbook to your Knowledge Base.'
        )}
        confirmLabel={t('تایید و ثبت در پایگاه دانش', 'Approve & Publish Runbook')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
      <IncidentGovernancePanel orgSlug={org.slug} incidentId={incident.id} isLiveMode={false} />
    </div>
  );
};

export const OrgPoliciesPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const { lang, t, pushToast } = useUiPreferences();
  const { can, canEnterModule, apiBearerToken } = useAuthSession();
  const { organizations, policies, togglePolicy, evaluatePolicy, createPolicy } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const rawTab = searchParams.get('tab');
  const activeApiTab: 'alert_rules' | 'engine' | 'exceptions' =
    rawTab === 'engine' ? 'engine' : rawTab === 'exceptions' ? 'exceptions' : 'alert_rules';
  const setActiveApiTab = (tab: 'alert_rules' | 'engine' | 'exceptions') => {
    const next = new URLSearchParams(searchParams);
    if (tab === 'engine' || tab === 'exceptions') {
      next.set('tab', tab);
    } else {
      next.delete('tab');
    }
    setSearchParams(next, { replace: true });
  };
  const [createOpen, setCreateOpen] = useState(false);
  const [polName, setPolName] = useState('');
  const [polModule, setPolModule] = useState<MonitoringModuleId>('software');
  const [polCond, setPolCond] = useState('5xx_error_rate > 1.0%');
  const [lastEvalMsg, setLastEvalMsg] = useState<string | null>(null);

  const orgPolicies = policies.filter((p) => p.organizationId === org.id && canEnterModule(org.id, p.moduleId));

  const handleEvaluate = (policyId: string) => {
    const res = evaluatePolicy(policyId, org.id);
    if (!res) return;
    setLastEvalMsg(`[${res.policyId}] ${res.message[lang]} — ${res.actionResult[lang]}`);
    const toastTone =
      res.enabled && (res.evaluationState === 'MET' || res.evaluationState === 'INSUFFICIENT_DATA')
        ? 'warning'
        : 'info';
    pushToast(res.message[lang], toastTone);
  };

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault();
    if (!polName.trim()) return;
    createPolicy({
      organizationId: org.id,
      moduleId: polModule,
      name: { fa: polName, en: polName },
      description: { fa: 'قانون آستانه‌ای سفارشی', en: 'Custom operational threshold rule' },
      targetComponent: `${polModule}-service`,
      triggerCondition: polCond,
      configuredThreshold: polCond,
      evaluationInterval: '60s',
      action: { fa: 'صدور هشدار به مرکز عملیات', en: 'Emit alert to Operations Center' },
      notificationDestination: '#ops-alerts',
      severity: 'high',
      enabled: true,
      whyExists: { fa: 'پایش خودکار آستانه', en: 'Automated threshold enforcement' },
      whatItMonitors: { fa: polCond, en: polCond },
    });
    setCreateOpen(false);
    setPolName('');
    pushToast(t('سیاست جدید ایجاد شد.', 'Policy rule created.'), 'success');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('موتور سیاست', 'Policy Rules')}
        title={t('سیاست‌ها و قوانین هشدار', 'Policies & Alert Rules')}
        subtitle={t(
          'قوانین آستانه‌ای برای هر ماژول؛ قوانین غیرفعال هشدار صادر نمی‌کنند و از تکرار هشدار باز جلوگیری می‌شود.',
          'Configure module alert thresholds. Disabled rules do not trigger alerts and duplicate open alerts are suppressed.'
        )}
        actions={
          dataSourceMode === 'demo' && can('org:manage_policies', org) ? (
            <button
              type="button"
              onClick={() => setCreateOpen(true)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              <span>{t('افزودن قانون جدید', 'New Policy Rule')}</span>
            </button>
          ) : undefined
        }
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 border-b border-[var(--border-subtle)] pb-2" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={activeApiTab === 'alert_rules'}
              onClick={() => setActiveApiTab('alert_rules')}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-bold border cursor-pointer ${
                activeApiTab === 'alert_rules'
                  ? 'border-emerald-500/50 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)]'
              }`}
            >
              {t('قوانین هشدار', 'Alert Rules')}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeApiTab === 'engine'}
              onClick={() => setActiveApiTab('engine')}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-bold border cursor-pointer ${
                activeApiTab === 'engine'
                  ? 'border-emerald-500/50 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)]'
              }`}
            >
              {t('موتور سیاست عملیاتی (L8)', 'Operational Policy Engine (L8)')}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeApiTab === 'exceptions'}
              onClick={() => setActiveApiTab('exceptions')}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-bold border cursor-pointer ${
                activeApiTab === 'exceptions'
                  ? 'border-emerald-500/50 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)]'
              }`}
            >
              {t('استثنائات سیاست', 'Policy Exceptions')}
            </button>
          </div>
          {activeApiTab === 'engine' ? (
            <PolicyEngineConsole
              orgSlug={orgSlug || org.slug}
              onSwitchToDemo={() => setDataSourceMode('demo')}
            />
          ) : activeApiTab === 'exceptions' ? (
            <PolicyExceptionsPanel
              orgSlug={orgSlug || org.slug}
              onSwitchToDemo={() => setDataSourceMode('demo')}
            />
          ) : (
            <LiveOrgPoliciesPanel
              orgSlug={orgSlug || org.slug}
              onSwitchToDemo={() => setDataSourceMode('demo')}
            />
          )}
        </div>
      ) : (
        <>
      {!isDemoOrg && (
        <DemoNotice
          text={t(
            'موتور قوانین هشدار در این نما در حالت شبیه‌ساز مرورگر اجرا می‌شود.',
            'Policy rule evaluation in this tab operates in the isolated browser Demo Sandbox.'
          )}
        />
      )}

      {lastEvalMsg && (
        <div className="p-3.5 rounded-2xl border border-emerald-500/40 bg-emerald-500/10 text-xs font-mono">
          {lastEvalMsg}
        </div>
      )}

      <div className="space-y-3">
        {orgPolicies.map((pol) => (
          <div
            key={pol.id}
            className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col md:flex-row md:items-center justify-between gap-4"
          >
            <div className="space-y-1">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">{pol.id}</span>
                <StatusBadge label={pol.moduleId} tone="neutral" />
                <StatusBadge label={pol.enabled ? 'ENABLED' : 'DISABLED'} tone={pol.enabled ? 'success' : 'neutral'} />
                <StatusBadge label={pol.severity.toUpperCase()} tone={toneFromSeverity(pol.severity)} />
              </div>
              <h3 className="text-sm font-extrabold">{pol.name[lang]}</h3>
              <p className="text-xs text-[var(--text-secondary)]">{pol.description[lang]}</p>
              <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                Rule: {pol.triggerCondition} · Runs: {pol.executionCount} · Last: {pol.lastExecutionResult || 'n/a'}
              </p>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              {can('org:manage_policies', org) && (
                <button
                  type="button"
                  onClick={() => togglePolicy(pol.id)}
                  className="px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold cursor-pointer"
                >
                  {pol.enabled ? t('غیرفعال‌سازی', 'Disable') : t('فعال‌سازی', 'Enable')}
                </button>
              )}
              <button
                type="button"
                onClick={() => handleEvaluate(pol.id)}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                <Play className="w-3.5 h-3.5" />
                <span>{t('ارزیابی اکنون', 'Evaluate Now')}</span>
              </button>
            </div>
          </div>
        ))}
      </div>

      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title={t('ایجاد سیاست پایش', 'Create Policy Rule')} maxWidth="md">
        <form onSubmit={handleCreate} className="space-y-3 text-xs">
          <label className="space-y-1 block">
            <span className="font-bold">{t('نام سیاست', 'Policy Name')}</span>
            <input
              value={polName}
              onChange={(e) => setPolName(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('ماژول', 'Module')}</span>
            <select
              value={polModule}
              onChange={(e) => setPolModule(e.target.value as MonitoringModuleId)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              {CANONICAL_MODULES.map((m) => (
                <option key={m.id} value={m.id}>{m.shortTitle[lang]}</option>
              ))}
            </select>
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('شرط آستانه', 'Trigger Condition')}</span>
            <input
              value={polCond}
              onChange={(e) => setPolCond(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
          <button type="submit" className="w-full py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">
            {t('ذخیره سیاست', 'Save Policy')}
          </button>
        </form>
      </Modal>
        </>
      )}
    </div>
  );
};
