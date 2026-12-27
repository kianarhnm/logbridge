/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowUpRight,
  Clock,
  Eye,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  UserPlus,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  acknowledgeAlert,
  AlertDto,
  AlertGroupDto,
  ApiAlertGroupBy,
  assignAlert,
  escalateAlert,
  evaluateAlertRules,
  listAlertGroups,
  listAlerts,
  OperationsApiError,
  reopenAlert,
  resolveAlert,
  snoozeAlert,
  unsnoozeAlert,
} from '../../services/operationsApiService';
import { ApiServiceSummary, listOrganizationServices } from '../../services/otelApiService';
import {
  AuthorizationMeDto,
  createIncident,
  getAuthorizationMe,
  IncidentPriority,
} from '../../services/incidentApiService';
import {
  listOrganizationMembers,
  listTeams,
  OrganizationMembershipDto,
  TeamDto,
} from '../../services/governanceApiService';
import { EmptyState } from '../ui/EmptyState';
import { FilterBar } from '../ui/FilterBar';
import { Modal } from '../ui/Modal';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';
import { AlertDetailModal } from '../alerts/AlertDetailModal';
import { AlertIntelligenceDashboard } from '../alerts/AlertIntelligenceDashboard';
import { AlertSuppressionsPanel } from '../alerts/AlertSuppressionsPanel';

interface LiveOrgAlertsPanelProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

type AlertGroupingMode = 'flat' | ApiAlertGroupBy;
type PanelTab = 'queue' | 'intelligence' | 'suppressions';

const PRIORITY_OPTIONS: IncidentPriority[] = ['P1', 'P2', 'P3', 'P4'];

function defaultPriorityForSeverity(severity: string): IncidentPriority {
  const s = severity.toLowerCase();
  if (s === 'critical') return 'P1';
  if (s === 'error') return 'P2';
  if (s === 'warning') return 'P3';
  return 'P4';
}

function severityTextTone(severity: string): string {
  if (severity === 'critical' || severity === 'error') return 'text-rose-600 dark:text-rose-400';
  if (severity === 'warning') return 'text-amber-600 dark:text-amber-400';
  return 'text-slate-600 dark:text-slate-300';
}

export const LiveOrgAlertsPanel: React.FC<LiveOrgAlertsPanelProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const navigate = useNavigate();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [activeTab, setActiveTab] = useState<PanelTab>('queue');
  const [alerts, setAlerts] = useState<AlertDto[]>([]);
  const [backendGroups, setBackendGroups] = useState<AlertGroupDto[] | null>(null);
  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);
  const [statusFilter, setStatusFilter] = useState('');
  const [serviceFilter, setServiceFilter] = useState('');
  const [severityFilter, setSeverityFilter] = useState('');
  const [groupBy, setGroupBy] = useState<AlertGroupingMode>('flat');
  const [loading, setLoading] = useState(true);
  const [evaluating, setEvaluating] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Detail modal
  const [detailAlert, setDetailAlert] = useState<AlertDto | null>(null);

  // Open Incident from Alert modal state
  const [incidentAlert, setIncidentAlert] = useState<AlertDto | null>(null);
  const [incidentTitle, setIncidentTitle] = useState('');
  const [incidentDescription, setIncidentDescription] = useState('');
  const [incidentPriority, setIncidentPriority] = useState<IncidentPriority>('P2');
  const [creatingIncident, setCreatingIncident] = useState(false);

  // Snooze modal state
  const [snoozeTarget, setSnoozeTarget] = useState<AlertDto | null>(null);
  const [snoozeMinutes, setSnoozeMinutes] = useState<number>(60);
  const [snoozeReason, setSnoozeReason] = useState('');
  const [snoozing, setSnoozing] = useState(false);

  // Assign modal state
  const [assignTarget, setAssignTarget] = useState<AlertDto | null>(null);
  const [assignTeamId, setAssignTeamId] = useState<string>('');
  const [assignMembershipId, setAssignMembershipId] = useState<string>('');
  const [teams, setTeams] = useState<TeamDto[]>([]);
  const [members, setMembers] = useState<OrganizationMembershipDto[]>([]);
  const [assigning, setAssigning] = useState(false);

  const canManageAlerts = authMe
    ? authMe.is_owner ||
      (Array.isArray(authMe.effective_permissions) &&
        (authMe.effective_permissions.includes('alerts.manage') ||
          authMe.effective_permissions.includes('alert.acknowledge') ||
          authMe.effective_permissions.includes('alert.resolve')))
    : true;

  const canManageRules = authMe
    ? authMe.is_owner ||
      (Array.isArray(authMe.effective_permissions) &&
        authMe.effective_permissions.includes('alert_rules.manage'))
    : true;

  const canCreateIncident = authMe
    ? authMe.is_owner ||
      (Array.isArray(authMe.effective_permissions) &&
        authMe.effective_permissions.includes('incident.create'))
    : true;

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const filters = {
        status: statusFilter || undefined,
        service_id: serviceFilter || undefined,
        severity: severityFilter || undefined,
      };
      const [alertList, svcRes, meRes, groupsRes] = await Promise.all([
        listAlerts(orgSlug, filters, clientOptions),
        listOrganizationServices(orgSlug, clientOptions).catch(() => []),
        getAuthorizationMe(orgSlug, clientOptions).catch(() => null),
        groupBy !== 'flat'
          ? listAlertGroups(
              orgSlug,
              { group_by: groupBy, ...filters },
              clientOptions
            ).catch(() => null)
          : Promise.resolve(null),
      ]);
      setAlerts(alertList);
      setServices(svcRes);
      setAuthMe(meRes);
      setBackendGroups(groupsRes);
    } catch (err) {
      setAlerts([]);
      setBackendGroups(null);
      if (err instanceof OperationsApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, statusFilter, serviceFilter, severityFilter, groupBy, clientOptions]);

  useEffect(() => {
    if (activeTab === 'queue') {
      void fetchAll();
    }
  }, [activeTab, fetchAll]);

  const applyAlertUpdate = (updated: AlertDto) => {
    setAlerts((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
    setBackendGroups((prev) =>
      prev
        ? prev.map((grp) => ({
            ...grp,
            alerts: Array.isArray(grp.alerts)
              ? grp.alerts.map((a) => (a.id === updated.id ? updated : a))
              : [],
          }))
        : null
    );
    if (detailAlert && detailAlert.id === updated.id) {
      setDetailAlert(updated);
    }
  };

  const handleTransition = async (
    alertId: string,
    action: 'acknowledge' | 'resolve' | 'reopen' | 'unsnooze'
  ) => {
    setBusyId(alertId);
    try {
      const updated =
        action === 'acknowledge'
          ? await acknowledgeAlert(orgSlug, alertId, clientOptions)
          : action === 'resolve'
          ? await resolveAlert(orgSlug, alertId, clientOptions)
          : action === 'unsnooze'
          ? await unsnoozeAlert(orgSlug, alertId, clientOptions)
          : await reopenAlert(orgSlug, alertId, clientOptions);
      applyAlertUpdate(updated);
      pushToast(
        t(`وضعیت هشدار به ${updated.status} تغییر یافت.`, `Alert updated to ${updated.status}.`),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleEscalate = async (alertId: string) => {
    setBusyId(alertId);
    try {
      const updated = await escalateAlert(orgSlug, alertId, 'Manual escalation from UI', clientOptions);
      applyAlertUpdate(updated);
      pushToast(
        t(
          `هشدار به سطح L${updated.escalation_level ?? 1} ارجاع شد.`,
          `Alert escalated to L${updated.escalation_level ?? 1}.`
        ),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleRunEvaluation = async () => {
    setEvaluating(true);
    try {
      const res = await evaluateAlertRules(
        orgSlug,
        { service_id: serviceFilter || null },
        clientOptions
      );
      pushToast(
        t(
          `${res.rules_evaluated} قانون ارزیابی و ${res.escalated_alerts_count} هشدار ارجاع شد.`,
          `Evaluated ${res.rules_evaluated} rules (${res.evaluations_count} records, ${res.escalated_alerts_count} escalated).`
        ),
        'success'
      );
      await fetchAll();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setEvaluating(false);
    }
  };

  const openSnoozeModal = (alt: AlertDto) => {
    setSnoozeTarget(alt);
    setSnoozeMinutes(60);
    setSnoozeReason('');
  };

  const handleConfirmSnooze = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!snoozeTarget) return;
    setSnoozing(true);
    try {
      const updated = await snoozeAlert(
        orgSlug,
        snoozeTarget.id,
        { duration_minutes: snoozeMinutes, reason: snoozeReason.trim() },
        clientOptions
      );
      applyAlertUpdate(updated);
      setSnoozeTarget(null);
      pushToast(
        t(`هشدار به مدت ${snoozeMinutes} دقیقه به تعویق افتاد.`, `Alert snoozed for ${snoozeMinutes}m.`),
        'info'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setSnoozing(false);
    }
  };

  const openAssignModal = (alt: AlertDto) => {
    setAssignTarget(alt);
    setAssignTeamId(alt.assigned_team || '');
    setAssignMembershipId(alt.assigned_membership || '');
    void Promise.all([
      listTeams(orgSlug, clientOptions).catch(() => []),
      listOrganizationMembers(orgSlug, clientOptions).catch(() => []),
    ]).then(([tRes, mRes]) => {
      setTeams(tRes);
      setMembers(mRes.filter((m) => m.status === 'active'));
    });
  };

  const handleConfirmAssign = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!assignTarget) return;
    setAssigning(true);
    try {
      const updated = await assignAlert(
        orgSlug,
        assignTarget.id,
        {
          team_id: assignTeamId || null,
          membership_id: assignMembershipId || null,
        },
        clientOptions
      );
      applyAlertUpdate(updated);
      setAssignTarget(null);
      pushToast(t('مسئولیت هشدار بروزرسانی شد.', 'Alert assignment updated.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setAssigning(false);
    }
  };

  const openCreateIncidentModal = (alt: AlertDto) => {
    setIncidentAlert(alt);
    setIncidentTitle(alt.title);
    setIncidentDescription(
      alt.description ||
        `Created from alert ${alt.rule_name} on ${alt.service_slug} (occurrences: ${alt.occurrence_count}).`
    );
    setIncidentPriority(defaultPriorityForSeverity(alt.severity));
  };

  const handleCreateIncidentFromAlert = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incidentAlert) return;
    if (incidentTitle.trim().length < 3) {
      pushToast(
        t('عنوان رخداد باید حداقل ۳ کاراکتر باشد.', 'Incident title must be at least 3 characters.'),
        'error'
      );
      return;
    }
    setCreatingIncident(true);
    try {
      const created = await createIncident(
        orgSlug,
        {
          service_id: incidentAlert.service,
          environment_id: incidentAlert.environment,
          monitoring_module: incidentAlert.monitoring_module,
          title: incidentTitle.trim(),
          description: incidentDescription.trim(),
          severity: incidentAlert.severity,
          priority: incidentPriority,
          source_alert_id: incidentAlert.id,
        },
        clientOptions
      );
      setIncidentAlert(null);
      pushToast(
        t('رخداد از روی هشدار ایجاد و متصل شد.', 'Incident created and linked to alert.'),
        'success'
      );
      navigate(`/org/${orgSlug}/incidents/${created.id}`);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setCreatingIncident(false);
    }
  };

  const resolvedGroups = useMemo(() => {
    if (groupBy === 'flat') {
      return [];
    }
    const hasValidBackendGroups =
      Array.isArray(backendGroups) &&
      backendGroups.every((grp) => Boolean(grp) && Array.isArray(grp.alerts)) &&
      !(backendGroups.length === 0 && alerts.length > 0);
    if (hasValidBackendGroups) {
      return backendGroups.map((grp) => ({
        key: grp.group_key,
        title: grp.title,
        summaryLine: `${grp.total_alerts} alerts · ${grp.open_count} open · ×${grp.total_occurrences} occurrences`,
        items: grp.alerts,
        correlatedIncidents: grp.correlated_incidents ?? [],
      }));
    }
    const groups = new Map<
      string,
      { key: string; title: string; items: AlertDto[] }
    >();
    for (const alt of alerts) {
      const key =
        groupBy === 'rule'
          ? alt.rule
          : groupBy === 'group_key'
          ? alt.group_key || alt.service
          : alt.service;
      const title =
        groupBy === 'rule'
          ? `${alt.rule_name} (${alt.rule_type})`
          : groupBy === 'group_key'
          ? alt.group_key || alt.service_slug
          : `${alt.service_slug}${alt.environment_slug ? ` / ${alt.environment_slug}` : ''}`;
      const existing = groups.get(key);
      if (existing) {
        existing.items.push(alt);
      } else {
        groups.set(key, { key, title, items: [alt] });
      }
    }
    return Array.from(groups.values()).map((g) => ({
      key: g.key,
      title: g.title,
      summaryLine: `${g.items.length} alerts`,
      items: g.items,
      correlatedIncidents: [] as Array<{ id: string; title: string; status: string; priority: string }>,
    }));
  }, [alerts, backendGroups, groupBy]);

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchAll}
        onRetry={fetchAll}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  const renderAlertCard = (alt: AlertDto) => {
    const correlated = alt.correlated_incidents ?? [];
    const escLevel = alt.escalation_level ?? 0;
    return (
      <div
        key={alt.id}
        className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col lg:flex-row lg:items-center justify-between gap-4"
      >
        <div className="space-y-1.5 min-w-0">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className={`font-mono font-bold uppercase ${severityTextTone(alt.severity)}`}>
              {alt.severity}
            </span>
            <span aria-hidden="true">·</span>
            <span className="font-mono font-semibold text-[var(--text-primary)]">{alt.status}</span>
            <span aria-hidden="true">·</span>
            <span className="font-mono text-[var(--text-muted)] tabular-nums">
              {alt.service_slug}
              {alt.environment_slug ? `/${alt.environment_slug}` : ''} · {alt.monitoring_module} · ×
              {alt.occurrence_count}
            </span>
            {escLevel > 0 && (
              <>
                <span aria-hidden="true">·</span>
                <span className="font-mono font-bold text-amber-600 dark:text-amber-400 tabular-nums">
                  L{escLevel}
                </span>
              </>
            )}
            {(alt.assigned_team_name || alt.assigned_membership_email) && (
              <>
                <span aria-hidden="true">·</span>
                <span className="font-mono text-[var(--text-secondary)]">
                  {[alt.assigned_team_name, alt.assigned_membership_email].filter(Boolean).join(' / ')}
                </span>
              </>
            )}
          </div>

          <h3 className="text-sm font-extrabold truncate">{alt.title}</h3>
          {alt.description && (
            <p className="text-xs text-[var(--text-secondary)]">{alt.description}</p>
          )}
          <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
            {alt.rule_name} · Last detected: {alt.last_detected_at}
            {alt.status === 'snoozed' && alt.snoozed_until
              ? ` · Snoozed until ${alt.snoozed_until}`
              : ''}
          </p>
          {correlated.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 pt-0.5 text-[11px] font-mono">
              {correlated.map((inc) => (
                <Link
                  key={inc.link_id}
                  to={`/org/${orgSlug}/incidents/${inc.id}`}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-emerald-500/35 text-emerald-700 dark:text-emerald-300 font-bold hover:border-emerald-500"
                >
                  <AlertTriangle className="w-3 h-3 shrink-0" />
                  <span>
                    {inc.priority} · {inc.title} ({inc.status})
                  </span>
                </Link>
              ))}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => setDetailAlert(alt)}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer"
          >
            <Eye className="w-3.5 h-3.5" />
            <span>{t('جزئیات', 'Details')}</span>
          </button>

          {canCreateIncident && (
            <button
              type="button"
              disabled={busyId === alt.id}
              onClick={() => openCreateIncidentModal(alt)}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{t('ثبت رخداد', 'Open Incident')}</span>
            </button>
          )}

          {canManageAlerts && (
            <>
              {(alt.status === 'open' || alt.status === 'reopened' || alt.status === 'snoozed') && (
                <button
                  type="button"
                  disabled={busyId === alt.id}
                  onClick={() => void handleTransition(alt.id, 'acknowledge')}
                  className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                >
                  {t('تایید (Ack)', 'Acknowledge')}
                </button>
              )}
              {(alt.status === 'open' || alt.status === 'reopened' || alt.status === 'acknowledged') && (
                <button
                  type="button"
                  disabled={busyId === alt.id}
                  onClick={() => openSnoozeModal(alt)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                >
                  <Clock className="w-3.5 h-3.5" />
                  <span>{t('تعویق', 'Snooze')}</span>
                </button>
              )}
              {alt.status === 'snoozed' && (
                <button
                  type="button"
                  disabled={busyId === alt.id}
                  onClick={() => void handleTransition(alt.id, 'unsnooze')}
                  className="px-2.5 py-1.5 rounded-lg border border-amber-500/40 text-amber-700 dark:text-amber-300 text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                >
                  {t('لغو تعویق', 'Unsnooze')}
                </button>
              )}
              <button
                type="button"
                disabled={busyId === alt.id}
                onClick={() => openAssignModal(alt)}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
              >
                <UserPlus className="w-3.5 h-3.5" />
                <span>{t('واگذاری', 'Assign')}</span>
              </button>
              {alt.status !== 'resolved' && (
                <>
                  <button
                    type="button"
                    disabled={busyId === alt.id}
                    onClick={() => void handleEscalate(alt.id)}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                  >
                    <ArrowUpRight className="w-3.5 h-3.5" />
                    <span>{t('ارجاع', 'Escalate')}</span>
                  </button>
                  <button
                    type="button"
                    disabled={busyId === alt.id}
                    onClick={() => void handleTransition(alt.id, 'resolve')}
                    className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                  >
                    {t('حل‌شده', 'Resolve')}
                  </button>
                </>
              )}
              {alt.status === 'resolved' && (
                <button
                  type="button"
                  disabled={busyId === alt.id}
                  onClick={() => void handleTransition(alt.id, 'reopen')}
                  className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                >
                  {t('بازگشایی', 'Reopen')}
                </button>
              )}
            </>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <div className="inline-flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
        <button
          type="button"
          onClick={() => setActiveTab('queue')}
          className={`px-3 py-1.5 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer transition-colors ${
            activeTab === 'queue'
              ? 'bg-emerald-600 text-white'
              : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
          }`}
        >
          {t('صف و خوشه‌های هشدار', 'Alert Queue & Groups')}
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('intelligence')}
          className={`px-3 py-1.5 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer transition-colors ${
            activeTab === 'intelligence'
              ? 'bg-emerald-600 text-white'
              : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
          }`}
        >
          {t('هوش هشدار و تحلیل نویز', 'Alert Intelligence & Groups')}
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('suppressions')}
          className={`px-3 py-1.5 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer transition-colors ${
            activeTab === 'suppressions'
              ? 'bg-emerald-600 text-white'
              : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
          }`}
        >
          {t('پنجره‌های نگهداری و سرکوب', 'Maintenance Windows')}
        </button>
      </div>

      {activeTab === 'suppressions' ? (
        <AlertSuppressionsPanel
          orgSlug={orgSlug}
          services={services}
          clientOptions={clientOptions}
          canManageRules={canManageRules}
        />
      ) : activeTab === 'intelligence' ? (
        <AlertIntelligenceDashboard
          orgSlug={orgSlug}
          clientOptions={clientOptions}
          canManageAlerts={canManageAlerts}
        />
      ) : (
        <>
          <FilterBar>
            <select
              aria-label={t('فیلتر وضعیت هشدار', 'Filter by alert status')}
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
            >
              <option value="">{t('همه وضعیت‌ها', 'All Statuses')}</option>
              <option value="open">open</option>
              <option value="acknowledged">acknowledged</option>
              <option value="snoozed">snoozed</option>
              <option value="reopened">reopened</option>
              <option value="resolved">resolved</option>
            </select>

            <select
              aria-label={t('فیلتر شدت هشدار', 'Filter by alert severity')}
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
            >
              <option value="">{t('همه سطوح شدت', 'All Severities')}</option>
              <option value="critical">critical</option>
              <option value="error">error</option>
              <option value="warning">warning</option>
              <option value="info">info</option>
            </select>

            <select
              aria-label={t('فیلتر سرویس', 'Filter by service')}
              value={serviceFilter}
              onChange={(e) => setServiceFilter(e.target.value)}
              className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
            >
              <option value="">{t('همه سرویس‌ها', 'All Services')}</option>
              {services.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>

            <select
              aria-label={t('نحوه گروه‌بندی هشدارها', 'Group alerts by')}
              value={groupBy}
              onChange={(e) => setGroupBy(e.target.value as AlertGroupingMode)}
              className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
            >
              <option value="flat">{t('نمایش خطی', 'Flat List')}</option>
              <option value="service">{t('گروه‌بندی بر اساس سرویس', 'Group by Service')}</option>
              <option value="dependency_cluster">{t('خوشه وابستگی سرویس‌ها', 'Dependency Clusters')}</option>
              <option value="incident">{t('رخداد مرتبط', 'Linked Incidents')}</option>
              <option value="rule">{t('گروه‌بندی بر اساس قانون', 'Group by Rule')}</option>
              <option value="group_key">{t('کلید همبستگی (Group Key)', 'Correlation Group Key')}</option>
            </select>

            {(canManageAlerts || canManageRules) && (
              <button
                type="button"
                disabled={evaluating}
                onClick={() => void handleRunEvaluation()}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
              >
                <Play className="w-3.5 h-3.5" />
                <span>{evaluating ? t('در حال ارزیابی...', 'Evaluating...') : t('ارزیابی قوانین', 'Evaluate Rules')}</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => void fetchAll()}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
              <span>{t('بروزرسانی', 'Refresh')}</span>
            </button>
          </FilterBar>

          {loading ? (
            <div className="space-y-2.5">
              {[1, 2, 3].map((idx) => (
                <div
                  key={idx}
                  className="h-20 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
                />
              ))}
            </div>
          ) : alerts.length === 0 ? (
            <EmptyState
              icon={ShieldAlert}
              title={t('هشدار زنده فعالی با این فیلتر نیست', 'No Live Alerts Match Filter')}
              description={t(
                'هشدارهای واقعی بکند بر اساس قوانین AlertRule، ارزیابی SLO و سلامت سرویس ایجاد می‌شوند.',
                'Live backend alerts appear here as AlertRules evaluate telemetry, SLOs, and service health.'
              )}
            />
          ) : groupBy === 'flat' ? (
            <div className="space-y-3">{alerts.map(renderAlertCard)}</div>
          ) : (
            <div className="space-y-5">
              {resolvedGroups.map((grp) => (
                <div key={grp.key} className="space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 px-1 pb-1 border-b border-[var(--border-subtle)]">
                    <h2 className="text-xs font-extrabold font-mono text-[var(--text-primary)]">
                      {grp.title}
                    </h2>
                    <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                      {grp.summaryLine}
                    </span>
                  </div>
                  <div className="space-y-2.5">{grp.items.map(renderAlertCard)}</div>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      <AlertDetailModal
        orgSlug={orgSlug}
        alert={detailAlert}
        clientOptions={clientOptions}
        onClose={() => setDetailAlert(null)}
      />

      <Modal
        open={Boolean(snoozeTarget)}
        onClose={() => setSnoozeTarget(null)}
        title={t('تعویق موقت هشدار', 'Snooze Alert')}
        maxWidth="md"
      >
        <form onSubmit={handleConfirmSnooze} className="space-y-3 text-xs">
          {snoozeTarget && (
            <p className="font-mono text-[11px] text-[var(--text-muted)]">
              {snoozeTarget.title}
            </p>
          )}
          <label className="block space-y-1">
            <span className="font-bold">{t('مدت تعویق', 'Snooze Duration')}</span>
            <select
              aria-label={t('مدت تعویق هشدار', 'Snooze duration')}
              value={snoozeMinutes}
              onChange={(e) => setSnoozeMinutes(Number(e.target.value) || 60)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            >
              <option value={15}>15 minutes</option>
              <option value={60}>1 hour</option>
              <option value={240}>4 hours</option>
              <option value={1440}>24 hours</option>
            </select>
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('دلیل تعویق (اختیاری)', 'Snooze Reason (optional)')}</span>
            <textarea
              rows={2}
              value={snoozeReason}
              onChange={(e) => setSnoozeReason(e.target.value)}
              placeholder="Known deploy noise while rolling back release"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => setSnoozeTarget(null)}
              className="px-4 py-2 rounded-lg border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={snoozing}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {snoozing ? t('در حال ثبت...', 'Snoozing...') : t('تایید تعویق', 'Confirm Snooze')}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(assignTarget)}
        onClose={() => setAssignTarget(null)}
        title={t('واگذاری تیم و مسئول هشدار', 'Assign Alert Owner')}
        maxWidth="md"
      >
        <form onSubmit={handleConfirmAssign} className="space-y-3 text-xs">
          {assignTarget && (
            <p className="font-mono text-[11px] text-[var(--text-muted)]">
              {assignTarget.title}
            </p>
          )}
          <label className="block space-y-1">
            <span className="font-bold">{t('تیم مسئول', 'Assigned Team')}</span>
            <select
              aria-label={t('انتخاب تیم مسئول هشدار', 'Select assigned team')}
              value={assignTeamId}
              onChange={(e) => setAssignTeamId(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              <option value="">{t('بدون تیم (پاک کردن)', 'Unassigned (Clear Team)')}</option>
              {teams.map((tm) => (
                <option key={tm.id} value={tm.id}>
                  {tm.name}
                </option>
              ))}
            </select>
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('عضو پاسخگو', 'Assigned Responder')}</span>
            <select
              aria-label={t('انتخاب عضو پاسخگو', 'Select assigned responder')}
              value={assignMembershipId}
              onChange={(e) => setAssignMembershipId(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              <option value="">{t('بدون عضو (پاک کردن)', 'Unassigned (Clear Responder)')}</option>
              {members.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.email}
                </option>
              ))}
            </select>
          </label>
          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => setAssignTarget(null)}
              className="px-4 py-2 rounded-lg border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={assigning}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {assigning ? t('در حال ذخیره...', 'Saving...') : t('ذخیره واگذاری', 'Save Assignment')}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(incidentAlert)}
        onClose={() => setIncidentAlert(null)}
        title={t('ایجاد رخداد از روی هشدار', 'Create Incident from Alert')}
        maxWidth="md"
      >
        <form onSubmit={handleCreateIncidentFromAlert} className="space-y-3 text-xs">
          {incidentAlert && (
            <p className="font-mono text-[11px] text-[var(--text-muted)]">
              {incidentAlert.service_slug} · {incidentAlert.rule_name} · {incidentAlert.severity}
            </p>
          )}
          <label className="space-y-1 block">
            <span className="font-bold">{t('عنوان رخداد *', 'Incident Title *')}</span>
            <input
              value={incidentTitle}
              onChange={(e) => setIncidentTitle(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('اولویت عملیاتی', 'Priority')}</span>
            <select
              aria-label={t('اولویت رخداد جدید', 'New incident priority')}
              value={incidentPriority}
              onChange={(e) => setIncidentPriority(e.target.value as IncidentPriority)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono font-bold"
            >
              {PRIORITY_OPTIONS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('شرح رخداد', 'Description')}</span>
            <textarea
              rows={3}
              value={incidentDescription}
              onChange={(e) => setIncidentDescription(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => setIncidentAlert(null)}
              className="px-4 py-2 rounded-lg border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={creatingIncident}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {creatingIncident
                ? t('در حال ثبت...', 'Creating...')
                : t('ایجاد و اتصال رخداد', 'Create Linked Incident')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
