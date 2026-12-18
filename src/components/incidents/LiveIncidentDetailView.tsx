/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Edit3,
  FileText,
  GitBranch,
  KeyRound,
  Layers,
  Link2,
  Lock,
  MessageSquarePlus,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import {
  AuthorizationMeDto,
  IncidentAlertDto,
  IncidentApiError,
  IncidentAuditLogDto,
  IncidentCorrelationResponseDto,
  IncidentDto,
  IncidentEvidenceResponseDto,
  IncidentPriority,
  IncidentSeverity,
  IncidentTimelineEventDto,
  IntegrationHealthState,
  OrgMemberSummaryDto,
  RecordCorrelationDecisionPayload,
  acknowledgeIncident,
  addIncidentAffectedService,
  addIncidentNote,
  assignIncident,
  changeIncidentPriority,
  changeIncidentSeverity,
  closeIncident,
  getAuthorizationMe,
  getIncident,
  getIncidentCorrelation,
  getIncidentEvidence,
  investigateIncident,
  linkAlertToIncident,
  listIncidentAlerts,
  listIncidentAuditLogs,
  listIncidentTimeline,
  listOrganizationMembers,
  recordIncidentCorrelationDecision,
  reevaluateIncidentCorrelation,
  removeIncidentAffectedService,
  reopenIncident,
  resolveIncident,
  updateIncident,
} from '../../services/incidentApiService';
import { AlertDto, listAlerts } from '../../services/operationsApiService';
import { ApiServiceSummary, listOrganizationServices } from '../../services/otelApiService';
import { PageHeader } from '../ui/PageHeader';
import { Modal } from '../ui/Modal';
import { LiveIncidentCollaborationTab } from '../collaboration/LiveIncidentCollaborationTab';
import { LiveIncidentRelatedChangesPanel } from '../changes/LiveIncidentRelatedChangesPanel';
import { LiveIncidentCorrelationPanel } from './LiveIncidentCorrelationPanel';
import { LiveIncidentPostmortemTab } from './LiveIncidentPostmortemTab';

interface LiveIncidentDetailViewProps {
  orgSlug: string;
  incidentId: string;
}

type DetailTab =
  | 'overview'
  | 'correlation'
  | 'alerts'
  | 'evidence'
  | 'timeline'
  | 'collaboration'
  | 'postmortem';

const VALID_DETAIL_TABS: DetailTab[] = [
  'overview',
  'correlation',
  'alerts',
  'evidence',
  'timeline',
  'collaboration',
  'postmortem',
];

const SEVERITY_CHOICES: IncidentSeverity[] = [
  'critical',
  'error',
  'warning',
  'info',
  'debug',
];

const PRIORITY_CHOICES: IncidentPriority[] = ['P1', 'P2', 'P3', 'P4'];

function priorityBadgeTone(priority?: string): string {
  switch ((priority || '').toUpperCase()) {
    case 'P1':
      return 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/35';
    case 'P2':
      return 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/35';
    case 'P3':
      return 'bg-sky-500/15 text-sky-700 dark:text-sky-300 border-sky-500/35';
    default:
      return 'bg-[var(--bg-surface)] text-[var(--text-secondary)] border-[var(--border-subtle)]';
  }
}

function formatTimestamp(iso?: string | null): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toISOString().replace('T', ' ').slice(0, 19) + 'Z';
}

function severityToneClass(severity: string): string {
  switch (severity.toLowerCase()) {
    case 'critical':
    case 'error':
      return 'text-rose-700 dark:text-rose-300 font-bold';
    case 'warning':
      return 'text-amber-700 dark:text-amber-300 font-bold';
    case 'info':
      return 'text-sky-700 dark:text-sky-300 font-semibold';
    default:
      return 'text-[var(--text-secondary)] font-semibold';
  }
}

function statusToneClass(status: string): string {
  switch (status.toLowerCase()) {
    case 'open':
      return 'text-rose-700 dark:text-rose-300 font-bold';
    case 'acknowledged':
    case 'investigating':
      return 'text-sky-700 dark:text-sky-300 font-bold';
    case 'resolved':
      return 'text-emerald-700 dark:text-emerald-300 font-bold';
    case 'closed':
      return 'text-[var(--text-muted)] font-bold';
    default:
      return 'text-[var(--text-secondary)] font-semibold';
  }
}

function resolveIntegrationHealthState(
  it: IncidentEvidenceResponseDto['service_health']['integrations'][number]
): IntegrationHealthState {
  if (it.health_state) return it.health_state;
  const st = (it.status || '').toLowerCase();
  if (st === 'disabled') return 'disabled';
  if (st === 'error') return 'failing';
  if (
    it.last_failure_at &&
    (!it.last_success_at || it.last_failure_at >= it.last_success_at)
  ) {
    return 'failing';
  }
  if (it.last_success_at) return 'healthy';
  return 'configured_no_telemetry';
}

function integrationHealthToneClass(state: IntegrationHealthState): string {
  switch (state) {
    case 'healthy':
      return 'text-emerald-700 dark:text-emerald-300 font-bold';
    case 'configured_no_telemetry':
      return 'text-sky-700 dark:text-sky-300 font-bold';
    case 'failing':
      return 'text-rose-700 dark:text-rose-300 font-bold';
    case 'disabled':
    default:
      return 'text-[var(--text-muted)] font-bold';
  }
}

function integrationHealthLabel(
  state: IntegrationHealthState,
  t: (fa: string, en: string) => string
): string {
  switch (state) {
    case 'healthy':
      return t('سالم (healthy)', 'HEALTHY');
    case 'configured_no_telemetry':
      return t('پیکربندی‌شده / بدون تله‌متری', 'CONFIGURED_NO_TELEMETRY');
    case 'failing':
      return t('دارای خطا (failing)', 'FAILING');
    case 'disabled':
    default:
      return t('غیرفعال (disabled)', 'DISABLED');
  }
}

export const LiveIncidentDetailView: React.FC<LiveIncidentDetailViewProps> = ({
  orgSlug,
  incidentId,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken, setApiBearerToken } = useAuthSession();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [incident, setIncident] = useState<IncidentDto | null>(null);
  const [timeline, setTimeline] = useState<IncidentTimelineEventDto[]>([]);
  const [alerts, setAlerts] = useState<IncidentAlertDto[]>([]);
  const [orgServiceAlerts, setOrgServiceAlerts] = useState<AlertDto[]>([]);
  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [auditLogs, setAuditLogs] = useState<IncidentAuditLogDto[]>([]);
  const [auditLogsDenied, setAuditLogsDenied] = useState<boolean>(false);
  const [evidence, setEvidence] = useState<IncidentEvidenceResponseDto | null>(null);
  const [members, setMembers] = useState<OrgMemberSummaryDto[]>([]);
  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);
  const [correlation, setCorrelation] = useState<IncidentCorrelationResponseDto | null>(null);
  const [correlationLoading, setCorrelationLoading] = useState<boolean>(false);
  const [correlationError, setCorrelationError] = useState<string | null>(null);
  const [correlationErrorStatus, setCorrelationErrorStatus] = useState<number | null>(null);
  const [correlationWindowMinutes, setCorrelationWindowMinutes] = useState<number>(30);
  const correlationWindowRef = useRef<number>(30);
  correlationWindowRef.current = correlationWindowMinutes;

  const [loading, setLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadErrorStatus, setLoadErrorStatus] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionBusy, setActionBusy] = useState<boolean>(false);
  const [changesRefreshNonce, setChangesRefreshNonce] = useState<number>(0);

  const initialTabParam = searchParams.get('tab');
  const [activeTab, setActiveTabState] = useState<DetailTab>(
    initialTabParam && (VALID_DETAIL_TABS as string[]).includes(initialTabParam)
      ? (initialTabParam as DetailTab)
      : 'overview'
  );
  const [showTokenBar, setShowTokenBar] = useState<boolean>(false);

  useEffect(() => {
    const param = searchParams.get('tab');
    if (param && (VALID_DETAIL_TABS as string[]).includes(param)) {
      setActiveTabState(param as DetailTab);
    }
  }, [searchParams]);

  const setActiveTab = useCallback(
    (nextTab: DetailTab) => {
      setActiveTabState(nextTab);
      const nextParams = new URLSearchParams(searchParams);
      if (nextTab === 'overview') {
        nextParams.delete('tab');
      } else {
        nextParams.set('tab', nextTab);
      }
      setSearchParams(nextParams, { replace: true });
    },
    [searchParams, setSearchParams]
  );

  // Metadata edit form
  const [editingMetadata, setEditingMetadata] = useState<boolean>(false);
  const [editTitle, setEditTitle] = useState<string>('');
  const [editDescription, setEditDescription] = useState<string>('');

  // Resolve modal
  const [resolveOpen, setResolveOpen] = useState<boolean>(false);
  const [resolutionSummary, setResolutionSummary] = useState<string>('');

  // Reopen modal
  const [reopenOpen, setReopenOpen] = useState<boolean>(false);
  const [reopenReason, setReopenReason] = useState<string>('');
  const [reopenTargetStatus, setReopenTargetStatus] = useState<'open' | 'investigating'>('open');

  // Transition optional note, severity & priority selectors
  const [transitionNote, setTransitionNote] = useState<string>('');
  const [selectedSeverity, setSelectedSeverity] = useState<IncidentSeverity>('error');
  const [severityReason, setSeverityReason] = useState<string>('');
  const [selectedPriority, setSelectedPriority] = useState<IncidentPriority>('P2');
  const [priorityReason, setPriorityReason] = useState<string>('');

  // Secondary affected services & manual alert linking
  const [affectedServiceId, setAffectedServiceId] = useState<string>('');
  const [affectedImpactRole, setAffectedImpactRole] = useState<'upstream' | 'downstream' | 'impacted'>('impacted');
  const [affectedNotes, setAffectedNotes] = useState<string>('');
  const [linkAlertId, setLinkAlertId] = useState<string>('');

  // Investigation note form
  const [noteInput, setNoteInput] = useState<string>('');

  const hasPerm = useCallback(
    (code: string) => {
      if (!authMe) return true;
      return (
        authMe.is_owner ||
        (Array.isArray(authMe.effective_permissions) &&
          authMe.effective_permissions.includes(code))
      );
    },
    [authMe]
  );

  const loadAll = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    setLoadErrorStatus(null);
    try {
      const inc = await getIncident(orgSlug, incidentId, clientOptions);
      setIncident(inc);
      setEditTitle(inc.title);
      setEditDescription(inc.description || '');
      setSelectedSeverity(inc.severity);
      setSelectedPriority(inc.priority || 'P2');

      const [tlRes, alertsRes, evRes, memRes, meRes, corrRes, svcRes, svcAlertsRes, auditRes] =
        await Promise.allSettled([
          listIncidentTimeline(orgSlug, incidentId, clientOptions),
          listIncidentAlerts(orgSlug, incidentId, clientOptions),
          getIncidentEvidence(orgSlug, incidentId, clientOptions),
          listOrganizationMembers(orgSlug, clientOptions),
          getAuthorizationMe(orgSlug, clientOptions),
          getIncidentCorrelation(orgSlug, incidentId, correlationWindowRef.current, clientOptions),
          listOrganizationServices(orgSlug, clientOptions),
          listAlerts(orgSlug, { service_id: inc.service }, clientOptions),
          listIncidentAuditLogs(orgSlug, incidentId, clientOptions),
        ]);

      setTimeline(tlRes.status === 'fulfilled' ? tlRes.value : []);
      setAlerts(alertsRes.status === 'fulfilled' ? alertsRes.value : []);
      setEvidence(evRes.status === 'fulfilled' ? evRes.value : null);
      setMembers(
        memRes.status === 'fulfilled'
          ? memRes.value.filter((m) => m.status === 'active')
          : []
      );
      setAuthMe(meRes.status === 'fulfilled' ? meRes.value : null);
      setServices(svcRes.status === 'fulfilled' ? svcRes.value : []);
      setOrgServiceAlerts(svcAlertsRes.status === 'fulfilled' ? svcAlertsRes.value : []);

      if (auditRes.status === 'fulfilled') {
        setAuditLogs(auditRes.value);
        setAuditLogsDenied(false);
      } else {
        setAuditLogs([]);
        const reason = auditRes.reason;
        setAuditLogsDenied(reason instanceof IncidentApiError && reason.status === 403);
      }

      if (corrRes.status === 'fulfilled') {
        setCorrelation(corrRes.value);
        setCorrelationError(null);
        setCorrelationErrorStatus(null);
      } else {
        setCorrelation(null);
        const err = corrRes.reason;
        if (err instanceof IncidentApiError) {
          setCorrelationErrorStatus(err.status);
          setCorrelationError(err.message);
        } else {
          setCorrelationErrorStatus(null);
          setCorrelationError(err instanceof Error ? err.message : String(err));
        }
      }
    } catch (err) {
      setIncident(null);
      if (err instanceof IncidentApiError) {
        setLoadErrorStatus(err.status);
        setLoadError(err.message);
      } else {
        setLoadError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, incidentId, clientOptions]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const refreshTimelineAndEvidence = useCallback(async () => {
    const [tlRes, evRes, alertsRes, corrRes, auditRes] = await Promise.allSettled([
      listIncidentTimeline(orgSlug, incidentId, clientOptions),
      getIncidentEvidence(orgSlug, incidentId, clientOptions),
      listIncidentAlerts(orgSlug, incidentId, clientOptions),
      getIncidentCorrelation(orgSlug, incidentId, correlationWindowMinutes, clientOptions),
      listIncidentAuditLogs(orgSlug, incidentId, clientOptions),
    ]);
    if (tlRes.status === 'fulfilled') setTimeline(tlRes.value);
    if (evRes.status === 'fulfilled') setEvidence(evRes.value);
    if (alertsRes.status === 'fulfilled') setAlerts(alertsRes.value);
    if (corrRes.status === 'fulfilled') {
      setCorrelation(corrRes.value);
      setCorrelationError(null);
      setCorrelationErrorStatus(null);
    }
    if (auditRes.status === 'fulfilled') {
      setAuditLogs(auditRes.value);
      setAuditLogsDenied(false);
    }
  }, [orgSlug, incidentId, clientOptions, correlationWindowMinutes]);

  const refreshAfterPostmortemUpdate = useCallback(async () => {
    try {
      const inc = await getIncident(orgSlug, incidentId, clientOptions);
      setIncident(inc);
    } catch {
      // Preserve active tab UI state if background incident summary refresh fails transiently
    }
    await refreshTimelineAndEvidence();
  }, [orgSlug, incidentId, clientOptions, refreshTimelineAndEvidence]);

  const refreshAfterChangeLink = useCallback(async () => {
    setChangesRefreshNonce((n) => n + 1);
    const [tlRes, auditRes] = await Promise.allSettled([
      listIncidentTimeline(orgSlug, incidentId, clientOptions),
      listIncidentAuditLogs(orgSlug, incidentId, clientOptions),
    ]);
    if (tlRes.status === 'fulfilled') setTimeline(tlRes.value);
    if (auditRes.status === 'fulfilled') {
      setAuditLogs(auditRes.value);
      setAuditLogsDenied(false);
    }
  }, [orgSlug, incidentId, clientOptions]);

  const refreshCorrelation = useCallback(
    async (minutes = correlationWindowMinutes) => {
      setCorrelationLoading(true);
      setCorrelationError(null);
      setCorrelationErrorStatus(null);
      try {
        const res = await getIncidentCorrelation(orgSlug, incidentId, minutes, clientOptions);
        setCorrelation(res);
      } catch (err) {
        if (err instanceof IncidentApiError) {
          setCorrelationErrorStatus(err.status);
          setCorrelationError(err.message);
        } else {
          setCorrelationErrorStatus(null);
          setCorrelationError(err instanceof Error ? err.message : String(err));
        }
      } finally {
        setCorrelationLoading(false);
      }
    },
    [orgSlug, incidentId, clientOptions, correlationWindowMinutes]
  );

  const handleWindowChange = (minutes: number) => {
    setCorrelationWindowMinutes(minutes);
    void refreshCorrelation(minutes);
  };

  const handleReevaluateCorrelation = async (minutes: number) => {
    if (!incident) return;
    await runAction(async () => {
      const updated = await reevaluateIncidentCorrelation(
        orgSlug,
        incident.id,
        minutes,
        clientOptions
      );
      setCorrelation(updated);
      setCorrelationError(null);
      setCorrelationErrorStatus(null);
      const tlRes = await listIncidentTimeline(orgSlug, incident.id, clientOptions).catch(() => null);
      if (tlRes) setTimeline(tlRes);
    }, t('همبستگی و علت ریشه‌ای با موفقیت بازارزیابی شد.', 'Correlation & root cause analysis re-evaluated.'));
  };

  const handleRecordCorrelationDecision = async (payload: RecordCorrelationDecisionPayload) => {
    if (!incident) return;
    await runAction(async () => {
      const updated = await recordIncidentCorrelationDecision(
        orgSlug,
        incident.id,
        payload,
        clientOptions
      );
      setCorrelation(updated);
      setCorrelationError(null);
      setCorrelationErrorStatus(null);
      const tlRes = await listIncidentTimeline(orgSlug, incident.id, clientOptions).catch(() => null);
      if (tlRes) setTimeline(tlRes);
    }, t('تصمیم اپراتور با موفقیت در خط زمانی و سابقه ممیزی ثبت شد.', 'Operator correlation decision recorded.'));
  };

  const runAction = async (fn: () => Promise<void>, successMessage: string) => {
    setActionError(null);
    setActionBusy(true);
    try {
      await fn();
      pushToast(successMessage, 'success');
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      pushToast(msg, 'error');
    } finally {
      setActionBusy(false);
    }
  };

  const handleSaveMetadata = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incident) return;
    await runAction(async () => {
      const updated = await updateIncident(
        orgSlug,
        incident.id,
        { title: editTitle.trim(), description: editDescription },
        clientOptions
      );
      setIncident(updated);
      setEditingMetadata(false);
      await refreshTimelineAndEvidence();
    }, t('اطلاعات رخداد به‌روزرسانی شد.', 'Incident metadata updated.'));
  };

  const handleAcknowledge = async () => {
    if (!incident) return;
    await runAction(async () => {
      const updated = await acknowledgeIncident(orgSlug, incident.id, transitionNote, clientOptions);
      setIncident(updated);
      setTransitionNote('');
      await refreshTimelineAndEvidence();
    }, t('رخداد تایید (Acknowledge) شد.', 'Incident acknowledged.'));
  };

  const handleInvestigate = async () => {
    if (!incident) return;
    await runAction(async () => {
      const updated = await investigateIncident(orgSlug, incident.id, transitionNote, clientOptions);
      setIncident(updated);
      setTransitionNote('');
      await refreshTimelineAndEvidence();
    }, t('بررسی تخصصی (Investigating) آغاز شد.', 'Investigation started.'));
  };

  const handleResolveSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incident) return;
    if (resolutionSummary.trim().length < 3) {
      setActionError(t('خلاصه رفع رخداد باید حداقل ۳ کاراکتر باشد.', 'Resolution summary must be at least 3 characters.'));
      return;
    }
    await runAction(async () => {
      const updated = await resolveIncident(
        orgSlug,
        incident.id,
        resolutionSummary.trim(),
        clientOptions
      );
      setIncident(updated);
      setResolveOpen(false);
      setResolutionSummary('');
      await refreshTimelineAndEvidence();
    }, t('رخداد به وضعیت حل‌شده (Resolved) تغییر یافت.', 'Incident marked resolved.'));
  };

  const handleCloseIncident = async () => {
    if (!incident) return;
    await runAction(async () => {
      const updated = await closeIncident(orgSlug, incident.id, transitionNote, clientOptions);
      setIncident(updated);
      setTransitionNote('');
      await refreshTimelineAndEvidence();
    }, t('رخداد به‌صورت نهایی بسته (Closed) شد.', 'Incident closed permanently.'));
  };

  const handleReopenSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incident) return;
    if (reopenReason.trim().length < 3) {
      setActionError(t('دلیل بازگشایی رخداد باید حداقل ۳ کاراکتر باشد.', 'Reopen reason must be at least 3 characters.'));
      return;
    }
    await runAction(async () => {
      const updated = await reopenIncident(
        orgSlug,
        incident.id,
        { reason: reopenReason.trim(), target_status: reopenTargetStatus },
        clientOptions
      );
      setIncident(updated);
      setReopenOpen(false);
      setReopenReason('');
      await refreshTimelineAndEvidence();
    }, t('رخداد با موفقیت بازگشایی شد.', 'Incident reopened.'));
  };

  const handleAssignChange = async (membershipId: string) => {
    if (!incident) return;
    const targetId = membershipId.trim() ? membershipId.trim() : null;
    await runAction(async () => {
      const updated = await assignIncident(orgSlug, incident.id, targetId, clientOptions);
      setIncident(updated);
      await refreshTimelineAndEvidence();
    }, t('مسئول رخداد به‌روزرسانی شد.', 'Incident assignment updated.'));
  };

  const handleSeverityChange = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incident) return;
    await runAction(async () => {
      const updated = await changeIncidentSeverity(
        orgSlug,
        incident.id,
        selectedSeverity,
        severityReason,
        clientOptions
      );
      setIncident(updated);
      setSeverityReason('');
      await refreshTimelineAndEvidence();
    }, t('شدت رخداد تغییر یافت.', 'Incident severity updated.'));
  };

  const handlePriorityChange = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incident) return;
    await runAction(async () => {
      const updated = await changeIncidentPriority(
        orgSlug,
        incident.id,
        selectedPriority,
        priorityReason,
        clientOptions
      );
      setIncident(updated);
      setPriorityReason('');
      await refreshTimelineAndEvidence();
    }, t('اولویت رخداد تغییر یافت.', 'Incident priority updated.'));
  };

  const handleAddAffectedService = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incident || !affectedServiceId) return;
    await runAction(async () => {
      await addIncidentAffectedService(
        orgSlug,
        incident.id,
        {
          service_id: affectedServiceId,
          impact_role: affectedImpactRole,
          notes: affectedNotes.trim(),
        },
        clientOptions
      );
      const refreshed = await getIncident(orgSlug, incident.id, clientOptions);
      setIncident(refreshed);
      setAffectedServiceId('');
      setAffectedNotes('');
      await refreshTimelineAndEvidence();
    }, t('سرویس متاثر به رخداد اضافه شد.', 'Affected service linked to incident.'));
  };

  const handleRemoveAffectedService = async (serviceId: string) => {
    if (!incident) return;
    await runAction(async () => {
      await removeIncidentAffectedService(orgSlug, incident.id, serviceId, clientOptions);
      const refreshed = await getIncident(orgSlug, incident.id, clientOptions);
      setIncident(refreshed);
      await refreshTimelineAndEvidence();
    }, t('سرویس متاثر حذف شد.', 'Affected service removed.'));
  };

  const handleLinkAlert = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incident || !linkAlertId) return;
    await runAction(async () => {
      const res = await linkAlertToIncident(orgSlug, incident.id, linkAlertId, clientOptions);
      setIncident(res.incident);
      setLinkAlertId('');
      await refreshTimelineAndEvidence();
    }, t('هشدار به رخداد متصل شد.', 'Alert linked to incident.'));
  };

  const handleAddNote = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incident) return;
    if (!noteInput.trim()) {
      setActionError(t('متن یادداشت نمی‌تواند خالی باشد.', 'Investigation note cannot be blank.'));
      return;
    }
    await runAction(async () => {
      const ev = await addIncidentNote(orgSlug, incident.id, noteInput.trim(), clientOptions);
      setTimeline((prev) => [...prev, ev]);
      setNoteInput('');
    }, t('یادداشت بررسی به خط زمانی اضافه شد.', 'Investigation note recorded on timeline.'));
  };

  if (loading) {
    return (
      <div className="space-y-4" aria-label={t('در حال بارگذاری جزئیات رخداد', 'Loading incident details')}>
        <div className="h-24 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
        <div className="h-48 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      </div>
    );
  }

  if (loadError || !incident) {
    return (
      <div className="space-y-4">
        <div
          role="alert"
          className="p-5 rounded-xl border border-rose-500/40 bg-rose-500/10 space-y-3 text-xs"
        >
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="w-5 h-5 text-rose-600 dark:text-rose-400 shrink-0" />
            <div className="space-y-1">
              <p className="font-bold text-sm text-rose-700 dark:text-rose-300">
                {loadErrorStatus === 403
                  ? t('دسترسی به این رخداد یا محیط محدودشده مجاز نیست', 'Access denied to this incident scope')
                  : loadErrorStatus === 404
                  ? t('رخداد در این سازمان یافت نشد', 'Incident not found in this organization')
                  : t('خطا در بارگذاری رخداد', 'Failed to load incident details')}
              </p>
              <p className="font-mono text-[var(--text-secondary)]">{loadError}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 pt-1">
            <button
              type="button"
              onClick={() => void loadAll()}
              className="px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('تلاش مجدد', 'Retry')}
            </button>
            <button
              type="button"
              onClick={() => setShowTokenBar((v) => !v)}
              className="px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-semibold cursor-pointer"
            >
              {t('تنظیم توکن Bearer', 'Set API Bearer Token')}
            </button>
            <Link
              to={`/org/${orgSlug}/incidents`}
              className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold"
            >
              {t('بازگشت به فهرست رخدادها', 'Back to Incidents')}
            </Link>
          </div>
        </div>

        {showTokenBar && (
          <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex gap-2 text-xs">
            <input
              type="password"
              value={apiBearerToken}
              onChange={(e) => setApiBearerToken(e.target.value)}
              placeholder="Bearer JWT token"
              className="flex-1 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
            <button
              type="button"
              onClick={() => void loadAll()}
              className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer"
            >
              {t('اعمال', 'Apply')}
            </button>
          </div>
        )}
      </div>
    );
  }

  const isClosed = incident.status === 'closed';
  const isActive =
    incident.status === 'open' ||
    incident.status === 'acknowledged' ||
    incident.status === 'investigating';

  const canAcknowledge =
    incident.status === 'open' && hasPerm('incident.acknowledge');
  const canInvestigate =
    (incident.status === 'open' || incident.status === 'acknowledged') &&
    hasPerm('incident.investigate');
  const canResolve = isActive && hasPerm('incident.resolve');
  const canClose = incident.status === 'resolved' && hasPerm('incident.close');
  const canReopen =
    (incident.status === 'resolved' || incident.status === 'closed') &&
    hasPerm('incident.reopen');
  const canUpdate = !isClosed && hasPerm('incident.update');
  const canAssign = isActive && hasPerm('incident.assign');
  const canAddNote = !isClosed && hasPerm('incident.timeline.create');
  const canReevaluateCorrelation = !isClosed && hasPerm('incident.investigate');
  const canRecordCorrelationDecision = !isClosed && hasPerm('incident.update');
  const canEditPostmortem = hasPerm('incident.update') || hasPerm('incident.resolve');

  const tabs: Array<{ id: DetailTab; label: string }> = [
    { id: 'overview', label: t('نمای کلی و عملیات', 'Overview & Lifecycle') },
    {
      id: 'correlation',
      label: `${t('همبستگی و علت ریشه‌ای', 'Correlation & RCA')}${
        correlation && Array.isArray(correlation.candidates)
          ? ` (${correlation.candidates.length})`
          : ''
      }`,
    },
    { id: 'alerts', label: `${t('هشدارهای همبسته', 'Correlated Alerts')} (${alerts.length})` },
    { id: 'evidence', label: t('شواهد و سلامت سرویس', 'Evidence & Service Health') },
    { id: 'timeline', label: `${t('خط زمانی، یادداشت و ممیزی', 'Timeline & Notes / Audit')} (${timeline.length})` },
    { id: 'collaboration', label: t('همکاری امن با متخصص', 'Expert Collaboration') },
    {
      id: 'postmortem',
      label: `${t('مرور پس از رخداد', 'Post-Incident Review')}${
        incident.post_incident_review?.status
          ? ` · ${incident.post_incident_review.status.replace('_', ' ').toUpperCase()}`
          : ''
      }`,
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('پرونده رخداد عملیاتی', 'Incident Record')}
        title={incident.title}
        subtitle={`${incident.service_name} (${incident.service_slug}) · ${
          incident.environment_name
            ? `${incident.environment_name} (${incident.environment_slug})`
            : t('سراسر سرویس', 'Service-wide')
        } · ${incident.monitoring_module}`}
        breadcrumbs={[
          { label: t('رخدادها', 'Incidents'), onClick: () => navigate(`/org/${orgSlug}/incidents`) },
          { label: incident.id.slice(0, 8) },
        ]}
        actions={
          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              onClick={() => setShowTokenBar((v) => !v)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-semibold cursor-pointer"
            >
              <KeyRound className="w-3.5 h-3.5" />
              <span>{t('توکن API', 'API Token')}</span>
            </button>
            <button
              type="button"
              onClick={() => void loadAll()}
              disabled={actionBusy}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-semibold cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              <span>{t('بازخوانی', 'Reload')}</span>
            </button>
          </div>
        }
      />

      {showTokenBar && (
        <div className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-col sm:flex-row gap-2 text-xs">
          <input
            type="password"
            value={apiBearerToken}
            onChange={(e) => setApiBearerToken(e.target.value)}
            placeholder={t('توکن JWT در حافظه موقت', 'Bearer JWT token (memory only)')}
            className="flex-1 px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono"
          />
          <button
            type="button"
            onClick={() => void loadAll()}
            className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer whitespace-nowrap"
          >
            {t('اعمال و بازخوانی', 'Apply & Reload')}
          </button>
        </div>
      )}

      {/* Unboxed summary telemetry strip */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs">
        {incident.priority && (
          <>
            <div className="flex items-center gap-1.5">
              <span className="text-[var(--text-muted)]">{t('اولویت:', 'Priority:')}</span>
              <span
                className={`px-2 py-0.5 rounded border font-mono text-[11px] font-bold ${priorityBadgeTone(
                  incident.priority
                )}`}
              >
                {incident.priority}
              </span>
            </div>
            <span aria-hidden="true" className="text-[var(--text-muted)]">·</span>
          </>
        )}
        <div className="flex items-center gap-1.5">
          <span className="text-[var(--text-muted)]">{t('شدت:', 'Severity:')}</span>
          <span className={severityToneClass(incident.severity)}>{incident.severity.toUpperCase()}</span>
        </div>
        <span aria-hidden="true" className="text-[var(--text-muted)]">·</span>
        <div className="flex items-center gap-1.5">
          <span className="text-[var(--text-muted)]">{t('وضعیت:', 'Status:')}</span>
          <span className={statusToneClass(incident.status)}>{incident.status.toUpperCase()}</span>
        </div>
        <span aria-hidden="true" className="text-[var(--text-muted)]">·</span>
        <div className="font-mono tabular-nums text-[var(--text-secondary)]">
          {incident.occurrence_count} {t('رخداد مرتبط', 'occurrences')} · {incident.linked_alert_count}{' '}
          {t('هشدار', 'alerts')}
        </div>
        <span aria-hidden="true" className="text-[var(--text-muted)]">·</span>
        <div className="font-mono tabular-nums text-[var(--text-muted)]">
          {t('اولین تشخیص:', 'First detected:')} {formatTimestamp(incident.first_detected_at)}
        </div>
        <span aria-hidden="true" className="text-[var(--text-muted)]">·</span>
        <div className="text-[var(--text-secondary)]">
          {t('مسئول:', 'Assignee:')} {incident.assigned_to_email || t('تخصیص‌نیافته', 'Unassigned')}
        </div>
      </div>

      {correlation &&
        Array.isArray(correlation.duplicate_incident_candidates) &&
        correlation.duplicate_incident_candidates.length > 0 && (
        <div
          role="status"
          className="p-3.5 rounded-xl border border-amber-500/40 bg-amber-500/10 flex flex-wrap items-center justify-between gap-3 text-xs"
        >
          <div className="flex items-center gap-2 text-amber-800 dark:text-amber-200 font-semibold">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>
              {t(
                `${correlation.duplicate_incident_candidates.length} رخداد تکراری احتمالی برای این حادثه شناسایی شده است.`,
                `${correlation.duplicate_incident_candidates.length} possible duplicate incident(s) detected in this correlation window.`
              )}
            </span>
          </div>
          <button
            type="button"
            onClick={() => setActiveTab('correlation')}
            className="px-3 py-1 rounded-lg bg-[var(--bg-card)] border border-amber-500/40 font-bold text-amber-800 dark:text-amber-200 cursor-pointer whitespace-nowrap"
          >
            {t('بررسی در تحلیل همبستگی', 'Inspect in Correlation & RCA')}
          </button>
        </div>
      )}

      {actionError && (
        <div
          role="alert"
          className="p-3.5 rounded-xl border border-rose-500/40 bg-rose-500/10 flex items-center justify-between gap-3 text-xs text-rose-700 dark:text-rose-300"
        >
          <span className="font-semibold">{actionError}</span>
          <button
            type="button"
            onClick={() => setActionError(null)}
            className="text-[11px] font-bold underline cursor-pointer shrink-0"
          >
            {t('بستن', 'Dismiss')}
          </button>
        </div>
      )}

      {/* Tab Bar */}
      <div className="flex flex-wrap gap-1.5 border-b border-[var(--border-subtle)] pb-3">
        {tabs.map((tb) => (
          <button
            key={tb.id}
            type="button"
            onClick={() => setActiveTab(tb.id)}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-bold transition whitespace-nowrap shrink-0 cursor-pointer ${
              activeTab === tb.id
                ? 'bg-emerald-600 text-white'
                : 'bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
            }`}
          >
            {tb.label}
          </button>
        ))}
      </div>

      {/* TAB 1: Overview & Lifecycle */}
      {activeTab === 'overview' && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <div className="lg:col-span-2 space-y-5">
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-extrabold">{t('شرح رخداد و زمینه فنی', 'Incident Description & Context')}</h2>
                {canUpdate && !editingMetadata && (
                  <button
                    type="button"
                    onClick={() => setEditingMetadata(true)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold cursor-pointer"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                    <span>{t('ویرایش', 'Edit')}</span>
                  </button>
                )}
              </div>

              {editingMetadata ? (
                <form onSubmit={handleSaveMetadata} className="space-y-3 text-xs">
                  <label className="space-y-1 block">
                    <span className="font-bold">{t('عنوان', 'Title')}</span>
                    <input
                      value={editTitle}
                      onChange={(e) => setEditTitle(e.target.value)}
                      className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                    />
                  </label>
                  <label className="space-y-1 block">
                    <span className="font-bold">{t('توضیحات', 'Description')}</span>
                    <textarea
                      rows={4}
                      value={editDescription}
                      onChange={(e) => setEditDescription(e.target.value)}
                      className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                    />
                  </label>
                  <div className="flex items-center gap-2">
                    <button
                      type="submit"
                      disabled={actionBusy}
                      className="px-3.5 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer"
                    >
                      {t('ذخیره تغییرات', 'Save Metadata')}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setEditingMetadata(false);
                        setEditTitle(incident.title);
                        setEditDescription(incident.description || '');
                      }}
                      className="px-3.5 py-1.5 rounded-lg border border-[var(--border-subtle)] font-semibold cursor-pointer"
                    >
                      {t('انصراف', 'Cancel')}
                    </button>
                  </div>
                </form>
              ) : (
                <p className="text-xs text-[var(--text-secondary)] leading-relaxed whitespace-pre-wrap">
                  {incident.description || t('توضیحاتی ثبت نشده است.', 'No description provided.')}
                </p>
              )}

              {(incident.status === 'resolved' || incident.status === 'closed') && (
                <div className="pt-3 border-t border-[var(--border-subtle)] space-y-1.5 text-xs">
                  <div className="flex items-center gap-1.5 font-bold text-emerald-700 dark:text-emerald-300">
                    <CheckCircle2 className="w-4 h-4" />
                    <span>{t('خلاصه رفع رخداد', 'Resolution Summary')}</span>
                  </div>
                  <p className="text-[var(--text-primary)] whitespace-pre-wrap">
                    {incident.resolution_summary || '—'}
                  </p>
                  <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                    {t('زمان رفع:', 'Resolved at:')} {formatTimestamp(incident.resolved_at)}
                    {incident.closed_at ? ` · ${t('بسته‌شده:', 'Closed at:')} ${formatTimestamp(incident.closed_at)}` : ''}
                  </p>
                </div>
              )}

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-3 border-t border-[var(--border-subtle)] text-xs">
                <div>
                  <span className="text-[var(--text-muted)] block">{t('قانون منشاء', 'Source Rule')}</span>
                  <span className="font-semibold">{incident.source_rule_name || t('ایجاد دستی', 'Manual incident')}</span>
                </div>
                <div>
                  <span className="text-[var(--text-muted)] block">{t('کلید همبستگی', 'Correlation Key')}</span>
                  <span className="font-mono text-[11px] break-all">{incident.correlation_key || '—'}</span>
                </div>
                <div>
                  <span className="text-[var(--text-muted)] block">{t('آخرین هشدار', 'Last Alert At')}</span>
                  <span className="font-mono tabular-nums">{formatTimestamp(incident.last_alert_at)}</span>
                </div>
                <div>
                  <span className="text-[var(--text-muted)] block">{t('وضعیت اتصال‌دهنده پایش', 'Integration Health')}</span>
                  {evidence && evidence.service_health.integrations.length > 0 ? (
                    <div className="space-y-0.5">
                      {evidence.service_health.integrations.map((it) => {
                        const state = resolveIntegrationHealthState(it);
                        return (
                          <span
                            key={it.id}
                            className={`block font-mono text-[11px] ${integrationHealthToneClass(state)}`}
                          >
                            {it.definition_code}: {integrationHealthLabel(state, t)}
                          </span>
                        );
                      })}
                    </div>
                  ) : (
                    <span className="text-[var(--text-muted)]">—</span>
                  )}
                </div>
              </div>
            </div>

            {(incident.status === 'resolved' || incident.status === 'closed') && (
              <div className="p-4 rounded-xl border border-emerald-500/35 bg-emerald-500/10 flex flex-wrap items-center justify-between gap-3 text-xs">
                <div className="flex items-center gap-2">
                  <FileText className="w-4 h-4 text-emerald-600 shrink-0" />
                  <div>
                    <p className="font-bold text-emerald-800 dark:text-emerald-200">
                      {t('گزارش مرور پس از رخداد (Postmortem)', 'Post-Incident Review')}
                    </p>
                    <p className="text-[11px] text-[var(--text-secondary)]">
                      {incident.post_incident_review?.status
                        ? t(
                            `وضعیت فعلی: ${incident.post_incident_review.status.toUpperCase()}`,
                            `Current review status: ${incident.post_incident_review.status.toUpperCase()}`
                          )
                        : t(
                            'برای ثبت علت ریشه‌ای، جدول زمانی واکنش و اقدامات اصلاحی کلیک کنید.',
                            'Document verified root cause, timeline milestones, and follow-up action items.'
                          )}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setActiveTab('postmortem')}
                  className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer whitespace-nowrap"
                >
                  {t('بازکردن مرور پس از رخداد', 'Open Post-Incident Review')}
                </button>
              </div>
            )}

            {/* Affected Services Panel (Primary + Secondary Cascade Services) */}
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3 text-xs">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-extrabold flex items-center gap-2">
                  <Layers className="w-4 h-4 text-sky-500" />
                  <span>{t('سرویس‌های متاثر در این رخداد', 'Affected Services')}</span>
                </h3>
                <span className="font-mono text-[11px] text-[var(--text-muted)]">
                  {incident.affected_services?.length ?? 1} {t('سرویس', 'service(s)')}
                </span>
              </div>

              <div className="space-y-2">
                <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2">
                  <div>
                    <span className="font-bold text-[var(--text-primary)]">{incident.service_name}</span>{' '}
                    <span className="font-mono text-[11px] text-[var(--text-muted)]">
                      ({incident.service_slug})
                    </span>
                  </div>
                  <span className="px-2 py-0.5 rounded border border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-mono text-[10px] font-bold">
                    PRIMARY
                  </span>
                </div>

                {(incident.affected_services || [])
                  .filter((asvc) => asvc.impact_role !== 'primary' && asvc.service_id !== incident.service)
                  .map((asvc) => (
                    <div
                      key={asvc.id}
                      className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-bold text-[var(--text-primary)]">{asvc.service_name}</span>
                          <span className="font-mono text-[11px] text-[var(--text-muted)]">
                            ({asvc.service_slug})
                          </span>
                          <span className="px-2 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-card)] font-mono text-[10px] font-bold uppercase">
                            {asvc.impact_role}
                          </span>
                        </div>
                        {asvc.notes && (
                          <p className="text-[11px] text-[var(--text-secondary)]">{asvc.notes}</p>
                        )}
                      </div>
                      {canUpdate && (
                        <button
                          type="button"
                          disabled={actionBusy}
                          onClick={() => void handleRemoveAffectedService(asvc.service_id)}
                          className="text-rose-600 hover:text-rose-700 cursor-pointer shrink-0 disabled:opacity-50"
                          aria-label={t(`حذف ${asvc.service_name}`, `Remove affected service ${asvc.service_name}`)}
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  ))}
              </div>

              {canUpdate && (
                <form
                  onSubmit={handleAddAffectedService}
                  className="grid grid-cols-1 sm:grid-cols-12 gap-2 pt-2 border-t border-[var(--border-subtle)]"
                >
                  <select
                    aria-label={t('انتخاب سرویس متاثر', 'Select affected service')}
                    value={affectedServiceId}
                    onChange={(e) => setAffectedServiceId(e.target.value)}
                    className="sm:col-span-4 px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
                  >
                    <option value="">{t('افزودن سرویس متاثر...', 'Add affected service...')}</option>
                    {services
                      .filter(
                        (s) =>
                          s.id !== incident.service &&
                          !(incident.affected_services || []).some((a) => a.service_id === s.id)
                      )
                      .map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.name} ({s.slug})
                        </option>
                      ))}
                  </select>
                  <select
                    aria-label={t('نقش تاثیرگذاری', 'Impact role')}
                    value={affectedImpactRole}
                    onChange={(e) =>
                      setAffectedImpactRole(e.target.value as 'upstream' | 'downstream' | 'impacted')
                    }
                    className="sm:col-span-3 px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
                  >
                    <option value="impacted">impacted</option>
                    <option value="upstream">upstream</option>
                    <option value="downstream">downstream</option>
                  </select>
                  <input
                    value={affectedNotes}
                    onChange={(e) => setAffectedNotes(e.target.value)}
                    placeholder={t('توضیح اثرگذاری (اختیاری)', 'Impact note (optional)')}
                    className="sm:col-span-3 px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  />
                  <button
                    type="submit"
                    disabled={actionBusy || !affectedServiceId}
                    className="sm:col-span-2 inline-flex items-center justify-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer disabled:opacity-50"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    <span>{t('افزودن', 'Link')}</span>
                  </button>
                </form>
              )}
            </div>

            {/* Related Changes (Change Impact Analysis integration) */}
            <LiveIncidentRelatedChangesPanel
              orgSlug={orgSlug}
              incidentId={incident.id}
              onChanged={refreshAfterChangeLink}
            />
          </div>

          <div className="space-y-4">
            {/* Lifecycle Actions */}
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3 text-xs">
              <h3 className="font-extrabold">{t('مدیریت چرخه عمر رخداد', 'Lifecycle Actions')}</h3>

              {isClosed ? (
                <div className="space-y-3">
                  <div className="flex items-center gap-2 text-[var(--text-muted)]">
                    <Lock className="w-4 h-4 shrink-0" />
                    <span>
                      {t(
                        'این رخداد در وضعیت CLOSED قرار دارد و ویرایش یا ثبت یادداشت روی آن قفل است.',
                        'This incident is CLOSED; direct metadata edits and notes are locked.'
                      )}
                    </span>
                  </div>
                  {canReopen && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() => {
                        setReopenTargetStatus('open');
                        setReopenOpen(true);
                      }}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300 font-bold cursor-pointer disabled:opacity-50 whitespace-nowrap"
                    >
                      <RotateCcw className="w-3.5 h-3.5" />
                      <span>{t('بازگشایی رخداد (Reopen)', 'Reopen Incident')}</span>
                    </button>
                  )}
                </div>
              ) : (
                <>
                  <input
                    aria-label={t('یادداشت تغییر وضعیت', 'Transition note')}
                    value={transitionNote}
                    onChange={(e) => setTransitionNote(e.target.value)}
                    placeholder={t('یادداشت اختیاری برای تغییر وضعیت...', 'Optional note for lifecycle action...')}
                    className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  />

                  <div className="flex flex-wrap gap-2">
                    {canAcknowledge && (
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() => void handleAcknowledge()}
                        className="px-3.5 py-2 rounded-lg bg-sky-600 hover:bg-sky-700 text-white font-bold cursor-pointer disabled:opacity-50 whitespace-nowrap"
                      >
                        {t('تایید دریافت (Acknowledge)', 'Acknowledge')}
                      </button>
                    )}
                    {canInvestigate && (
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() => void handleInvestigate()}
                        className="px-3.5 py-2 rounded-lg bg-neutral-900 dark:bg-neutral-100 text-white dark:text-neutral-900 font-bold cursor-pointer disabled:opacity-50 whitespace-nowrap"
                      >
                        {t('شروع بررسی (Investigate)', 'Start Investigation')}
                      </button>
                    )}
                    {canResolve && (
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() => setResolveOpen(true)}
                        className="px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50 whitespace-nowrap"
                      >
                        {t('ثبت حل رخداد (Resolve)', 'Resolve Incident')}
                      </button>
                    )}
                    {canClose && (
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() => void handleCloseIncident()}
                        className="px-3.5 py-2 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] font-bold cursor-pointer disabled:opacity-50 whitespace-nowrap"
                      >
                        {t('بستن نهایی (Close)', 'Close Incident')}
                      </button>
                    )}
                    {canReopen && (
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() => {
                          setReopenTargetStatus('open');
                          setReopenOpen(true);
                        }}
                        className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300 font-bold cursor-pointer disabled:opacity-50 whitespace-nowrap"
                      >
                        <RotateCcw className="w-3.5 h-3.5" />
                        <span>{t('بازگشایی رخداد (Reopen)', 'Reopen Incident')}</span>
                      </button>
                    )}
                  </div>
                </>
              )}
            </div>

            {/* Assignee Selector */}
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5 text-xs">
              <h3 className="font-extrabold">{t('تخصیص مسئول پیگیری', 'Assignee')}</h3>
              <select
                aria-label={t('انتخاب مسئول رخداد', 'Select incident assignee')}
                value={incident.assigned_membership || ''}
                disabled={!canAssign || actionBusy}
                onChange={(e) => void handleAssignChange(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold disabled:opacity-50"
              >
                <option value="">{t('تخصیص‌نیافته (Unassigned)', 'Unassigned')}</option>
                {members.map((mem) => (
                  <option key={mem.id} value={mem.id}>
                    {mem.email} {mem.is_owner ? '(Owner)' : ''}
                  </option>
                ))}
              </select>
              {members.length === 0 && (
                <p className="text-[11px] text-[var(--text-muted)]">
                  {t(
                    'فهرست اعضا در دسترس نیست (نیازمند مجوز organization.members.view).',
                    'Member directory unavailable (requires organization.members.view).'
                  )}
                </p>
              )}
            </div>

            {/* Severity & Priority Updaters */}
            {isActive && (
              <>
                <form
                  onSubmit={handlePriorityChange}
                  className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5 text-xs"
                >
                  <h3 className="font-extrabold">{t('تغییر اولویت عملیاتی', 'Update Priority')}</h3>
                  <select
                    aria-label={t('اولویت جدید', 'Incident priority selector')}
                    value={selectedPriority}
                    disabled={!canUpdate || actionBusy}
                    onChange={(e) => setSelectedPriority(e.target.value as IncidentPriority)}
                    className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono font-bold disabled:opacity-50"
                  >
                    {PRIORITY_CHOICES.map((pri) => (
                      <option key={pri} value={pri}>
                        {pri}
                      </option>
                    ))}
                  </select>
                  <input
                    value={priorityReason}
                    disabled={!canUpdate || actionBusy}
                    onChange={(e) => setPriorityReason(e.target.value)}
                    placeholder={t('دلیل تغییر اولویت (اختیاری)', 'Priority change reason (optional)')}
                    className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] disabled:opacity-50"
                  />
                  <button
                    type="submit"
                    disabled={!canUpdate || actionBusy}
                    className="w-full py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500 font-bold cursor-pointer disabled:opacity-50"
                  >
                    {t('ذخیره اولویت', 'Apply Priority')}
                  </button>
                </form>

                <form
                  onSubmit={handleSeverityChange}
                  className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5 text-xs"
                >
                  <h3 className="font-extrabold">{t('تغییر شدت رخداد', 'Update Severity')}</h3>
                  <select
                    aria-label={t('شدت جدید', 'Incident severity selector')}
                    value={selectedSeverity}
                    disabled={!canUpdate || actionBusy}
                    onChange={(e) => setSelectedSeverity(e.target.value as IncidentSeverity)}
                    className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold disabled:opacity-50"
                  >
                    {SEVERITY_CHOICES.map((sev) => (
                      <option key={sev} value={sev}>
                        {sev}
                      </option>
                    ))}
                  </select>
                  <input
                    value={severityReason}
                    disabled={!canUpdate || actionBusy}
                    onChange={(e) => setSeverityReason(e.target.value)}
                    placeholder={t('دلیل تغییر شدت (اختیاری)', 'Reason (optional)')}
                    className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] disabled:opacity-50"
                  />
                  <button
                    type="submit"
                    disabled={!canUpdate || actionBusy}
                    className="w-full py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500 font-bold cursor-pointer disabled:opacity-50"
                  >
                    {t('ذخیره شدت', 'Apply Severity')}
                  </button>
                </form>
              </>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: Correlation & Root Cause Analysis */}
      {activeTab === 'correlation' && (
        <LiveIncidentCorrelationPanel
          orgSlug={orgSlug}
          correlation={correlation}
          loading={correlationLoading}
          error={correlationError}
          errorStatus={correlationErrorStatus}
          isClosed={isClosed}
          canReevaluate={canReevaluateCorrelation}
          canRecordDecision={canRecordCorrelationDecision}
          actionBusy={actionBusy}
          windowMinutes={correlationWindowMinutes}
          onWindowChange={handleWindowChange}
          onReevaluate={handleReevaluateCorrelation}
          onRecordDecision={handleRecordCorrelationDecision}
          onRetry={() => refreshCorrelation(correlationWindowMinutes)}
        />
      )}

      {/* TAB 3: Correlated Alerts */}
      {activeTab === 'alerts' && (
        <div className="space-y-4 text-xs">
          {canUpdate && (
            <form
              onSubmit={handleLinkAlert}
              className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center gap-2.5"
            >
              <Link2 className="w-4 h-4 text-emerald-500 shrink-0" />
              <select
                aria-label={t('انتخاب هشدار برای اتصال به رخداد', 'Select alert to link')}
                value={linkAlertId}
                onChange={(e) => setLinkAlertId(e.target.value)}
                className="flex-1 px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
              >
                <option value="">
                  {t('اتصال دستی هشدار از این سرویس...', 'Link an existing alert from this service...')}
                </option>
                {orgServiceAlerts
                  .filter((candidate) => !alerts.some((linked) => linked.id === candidate.id))
                  .map((candidate) => (
                    <option key={candidate.id} value={candidate.id}>
                      [{candidate.severity.toUpperCase()}] {candidate.title} ({candidate.status})
                    </option>
                  ))}
              </select>
              <button
                type="submit"
                disabled={actionBusy || !linkAlertId}
                className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50 whitespace-nowrap"
              >
                {t('اتصال هشدار', 'Link Alert')}
              </button>
            </form>
          )}

          <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-extrabold">
                {t('هشدارهای همبسته‌شده به این رخداد', 'Correlated Alerts')} ({alerts.length})
              </h3>
              <Link
                to={`/org/${orgSlug}/alerts`}
                className="font-bold text-emerald-600 dark:text-emerald-400 hover:underline"
              >
                {t('کنسول هشدارها →', 'Alerts Console →')}
              </Link>
            </div>
            {alerts.length === 0 ? (
              <p className="text-[var(--text-muted)]">
                {t('هشداری به این رخداد متصل نشده است.', 'No alerts correlated to this incident.')}
              </p>
            ) : (
              <div className="divide-y divide-[var(--border-subtle)]">
                {alerts.map((alert) => (
                  <div key={alert.id} className="py-3.5 first:pt-0 last:pb-0 space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-bold text-[var(--text-primary)]">{alert.title}</span>
                      <div className="flex items-center gap-2 font-mono text-[11px]">
                        <span className={severityToneClass(alert.severity)}>{alert.severity.toUpperCase()}</span>
                        <span aria-hidden="true">·</span>
                        <span>{alert.status.toUpperCase()}</span>
                        <span aria-hidden="true">·</span>
                        <span className="tabular-nums">{alert.occurrence_count} hits</span>
                      </div>
                    </div>
                    <p className="text-[var(--text-secondary)]">
                      {alert.rule_name} ({alert.rule_type})
                      {alert.description ? ` — ${alert.description}` : ''}
                    </p>
                    {alert.last_metric_point_summary && (
                      <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                        Metric: {alert.last_metric_point_summary.metric_name} ={' '}
                        {alert.last_metric_point_summary.value} {alert.last_metric_point_summary.unit} @{' '}
                        {formatTimestamp(alert.last_metric_point_summary.timestamp)}
                      </p>
                    )}
                    {alert.last_log_event_summary && (
                      <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                        Log Trigger: {alert.last_log_event_summary.source} · {alert.last_log_event_summary.severity} ·{' '}
                        {formatTimestamp(alert.last_log_event_summary.occurred_at)}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: Evidence & Service Health Context */}
      {activeTab === 'evidence' && (
        <div className="space-y-5 text-xs">
          {evidence ? (
            <>
              {/* Service Health Summary */}
              <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <h3 className="text-sm font-extrabold flex items-center gap-2">
                    <Activity className="w-4 h-4 text-emerald-600" />
                    <span>{t('سلامت سرویس و وابستگی‌ها', 'Service Health & Dependency Context')}</span>
                  </h3>
                  <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                    {evidence.service_health.active_alerts_count} {t('هشدار فعال', 'active alerts')} ·{' '}
                    {evidence.service_health.active_incidents_count} {t('رخداد فعال', 'active incidents')}
                  </span>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div>
                    <span className="text-[var(--text-muted)] block">{t('سرویس', 'Service')}</span>
                    <span className="font-bold">
                      {evidence.service_health.service_name} ({evidence.service_health.service_type})
                    </span>
                  </div>
                  <div>
                    <span className="text-[var(--text-muted)] block">{t('حساسیت / وضعیت', 'Criticality / Lifecycle')}</span>
                    <span className="font-mono">
                      {evidence.service_health.criticality} · {evidence.service_health.lifecycle_status}
                    </span>
                  </div>
                  <div>
                    <span className="text-[var(--text-muted)] block">{t('تیم مالک', 'Owner Team')}</span>
                    <span className="font-semibold">{evidence.service_health.owner_team_name || '—'}</span>
                  </div>
                  <div>
                    <span className="text-[var(--text-muted)] block">{t('محیط', 'Environment')}</span>
                    <span className="font-semibold">
                      {evidence.service_health.environment
                        ? `${evidence.service_health.environment.name} (${evidence.service_health.environment.environment_type})${
                            evidence.service_health.environment.is_restricted ? ' · Restricted' : ''
                          }`
                        : t('سراسر سرویس', 'Service-wide')}
                    </span>
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-3 border-t border-[var(--border-subtle)]">
                  <div>
                    <span className="font-bold block mb-1.5">
                      {t('اتصال‌دهنده‌های پایش سرویس', 'Service Integrations')} ({evidence.service_health.integrations.length})
                    </span>
                    {evidence.service_health.integrations.length === 0 ? (
                      <p className="text-[var(--text-muted)]">{t('اتصال‌دهنده‌ای ثبت نشده است.', 'No configured integrations.')}</p>
                    ) : (
                      <ul className="space-y-2">
                        {evidence.service_health.integrations.map((it) => {
                          const healthState = resolveIntegrationHealthState(it);
                          return (
                            <li
                              key={it.id}
                              className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1 font-mono text-[11px]"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-bold text-[var(--text-primary)]">
                                  {it.name} ({it.definition_code}) · {it.environment_slug}
                                </span>
                                <span className={integrationHealthToneClass(healthState)}>
                                  {integrationHealthLabel(healthState, t)}
                                </span>
                              </div>
                              <div className="text-[var(--text-muted)] tabular-nums flex flex-wrap gap-x-3 gap-y-0.5">
                                <span>config={it.status.toUpperCase()}</span>
                                {it.last_success_at && (
                                  <span>last_ok={formatTimestamp(it.last_success_at)}</span>
                                )}
                                {it.last_failure_at && (
                                  <span className="text-rose-600 dark:text-rose-400">
                                    last_fail={formatTimestamp(it.last_failure_at)}
                                  </span>
                                )}
                                {it.last_error_code && (
                                  <span className="text-rose-600 dark:text-rose-400">
                                    err={it.last_error_code}
                                  </span>
                                )}
                              </div>
                              {it.last_error_summary && (
                                <p className="text-rose-700 dark:text-rose-300 font-sans text-[11px]">
                                  {it.last_error_summary}
                                </p>
                              )}
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>

                  <div className="space-y-2.5">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="font-bold block">{t('وابستگی‌های سرویس و تحلیل اثرگذاری', 'Service Dependencies & Impact Context')}</span>
                      <Link
                        to={`/org/${orgSlug}/dependencies?serviceId=${encodeURIComponent(evidence.service_health.service_id)}&incidentId=${encodeURIComponent(incident.id)}`}
                        className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 dark:text-emerald-300 underline whitespace-nowrap"
                      >
                        <GitBranch className="w-3 h-3" />
                        <span>{t('گراف وابستگی و تحلیل اثرگذاری', 'Open Topology & Impact Graph')}</span>
                      </Link>
                    </div>
                    <p className="text-[11px] text-[var(--text-secondary)]">
                      {t('وابسته به:', 'Depends on:')}{' '}
                      {evidence.service_health.dependencies.depends_on.length > 0
                        ? evidence.service_health.dependencies.depends_on
                            .map((d) => `${d.service_name} (${d.dependency_type}${d.protocol && d.protocol !== 'unspecified' ? `/${d.protocol}` : ''})`)
                            .join(', ')
                        : '—'}
                    </p>
                    <p className="text-[11px] text-[var(--text-secondary)]">
                      {t('مصرف‌کنندگان:', 'Depended on by:')}{' '}
                      {evidence.service_health.dependencies.depended_on_by.length > 0
                        ? evidence.service_health.dependencies.depended_on_by
                            .map((d) => `${d.service_name} (${d.dependency_type}${d.protocol && d.protocol !== 'unspecified' ? `/${d.protocol}` : ''})`)
                            .join(', ')
                        : '—'}
                    </p>
                    {evidence.service_health.dependency_impact && (
                      <div className="pt-2 border-t border-[var(--border-subtle)] space-y-2 text-[11px]">
                        <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono tabular-nums text-[var(--text-secondary)]">
                          <span>
                            {t('اثر مستقیم:', 'Direct dependents:')}{' '}
                            <strong className="text-[var(--text-primary)]">
                              {evidence.service_health.dependency_impact.summary.direct_dependent_count}
                            </strong>
                          </span>
                          <span>
                            {t('اثر احتمالی غیرمستقیم:', 'Inferred downstream:')}{' '}
                            <strong className="text-[var(--text-primary)]">
                              {evidence.service_health.dependency_impact.summary.inferred_potential_count}
                            </strong>
                          </span>
                          <span>
                            {t('SLOهای در معرض ریسک:', 'At-risk SLOs:')}{' '}
                            <strong className="text-[var(--text-primary)]">
                              {evidence.service_health.dependency_impact.summary.potentially_at_risk_slos_count}
                            </strong>
                          </span>
                        </div>
                        {evidence.service_health.dependency_impact.direct_dependents.length > 0 && (
                          <div className="space-y-1">
                            <span className="font-semibold text-[var(--text-muted)] block">
                              {t('مصرف‌کنندگان مستقیم و وضعیت واقعی پایش آن‌ها:', 'Direct Dependents (Own Observed Health):')}
                            </span>
                            <div className="flex flex-wrap gap-2">
                              {evidence.service_health.dependency_impact.direct_dependents.map((dep) => (
                                <span
                                  key={dep.service_id}
                                  className="px-2 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                                >
                                  {dep.service_name} · {dep.observed_health_status.toUpperCase()}
                                </span>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Safe Normalized Log Events */}
              <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <h3 className="text-sm font-extrabold">
                    {t('رویدادهای لاگ نرمال‌شده (بدون محرمانه‌های خام)', 'Normalized Log Events (Sanitized Telemetry)')} (
                    {evidence.log_events.length})
                  </h3>
                  <span className="text-[11px] text-[var(--text-muted)]">
                    {t('مقادیر خام و توکن‌ها در این نما حذف شده‌اند', 'Raw payloads & credentials excluded')}
                  </span>
                </div>
                {evidence.log_events.length === 0 ? (
                  <p className="text-[var(--text-muted)]">
                    {t('رویداد لاگ نرمال‌شده‌ای یافت نشد.', 'No normalized log events found for this scope.')}
                  </p>
                ) : (
                  <div className="divide-y divide-[var(--border-subtle)]">
                    {evidence.log_events.map((ev) => (
                      <div key={ev.id} className="py-2.5 first:pt-0 last:pb-0 space-y-1">
                        <div className="flex items-center justify-between gap-2 font-mono text-[11px]">
                          <span className={severityToneClass(ev.severity)}>
                            {ev.severity.toUpperCase()} · {ev.source} · {ev.environment_slug}
                          </span>
                          <span className="text-[var(--text-muted)] tabular-nums">
                            {formatTimestamp(ev.occurred_at)}
                          </span>
                        </div>
                        <p className="font-mono text-[11px] text-[var(--text-primary)] break-words">
                          {ev.message}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Metric Series & Recent Points */}
              <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                <h3 className="text-sm font-extrabold">
                  {t('متریک‌های کاربردی اخیر', 'Recent Application Metric Series')} ({evidence.metric_series.length})
                </h3>
                {evidence.metric_series.length === 0 ? (
                  <p className="text-[var(--text-muted)]">
                    {t('سری متریکی ثبت نشده است.', 'No metric series recorded for this scope.')}
                  </p>
                ) : (
                  <div className="divide-y divide-[var(--border-subtle)]">
                    {evidence.metric_series.map((entry) => (
                      <div key={entry.series.id} className="py-3 first:pt-0 last:pb-0 space-y-1.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-mono font-bold text-[var(--text-primary)]">
                            {entry.series.name} ({entry.series.metric_type}
                            {entry.series.unit ? `, ${entry.series.unit}` : ''})
                          </span>
                          <span className="font-mono tabular-nums text-[var(--text-secondary)]">
                            {t('آخرین مقدار:', 'Latest:')} {entry.series.last_value ?? '—'} @{' '}
                            {formatTimestamp(entry.series.last_point_at)}
                          </span>
                        </div>
                        {entry.recent_points.length > 0 && (
                          <div className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums flex flex-wrap gap-x-3 gap-y-1">
                            {entry.recent_points.map((pt) => (
                              <span key={pt.id}>
                                {formatTimestamp(pt.timestamp)}: {pt.value}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          ) : (
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-muted)]">
              {t('داده‌های شواهد در دسترس نیست.', 'Evidence context is unavailable.')}
            </div>
          )}
        </div>
      )}

      {/* TAB 4: Audit Timeline & Investigation Notes */}
      {activeTab === 'timeline' && (
        <div className="space-y-5 text-xs">
          {canAddNote ? (
            <form
              onSubmit={handleAddNote}
              className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
            >
              <label className="space-y-1.5 block">
                <span className="font-extrabold flex items-center gap-1.5">
                  <MessageSquarePlus className="w-4 h-4 text-emerald-600" />
                  <span>{t('افزودن یادداشت بررسی عملیاتی', 'Add Investigation Note')}</span>
                </span>
                <textarea
                  rows={2}
                  maxLength={500}
                  value={noteInput}
                  onChange={(e) => setNoteInput(e.target.value)}
                  placeholder={t(
                    'یافته‌های تریاژ، تغییرات انجام‌شده یا فرضیه علت ریشه‌ای را ثبت کنید...',
                    'Record triage findings, mitigation steps, or root-cause hypothesis...'
                  )}
                  className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
              </label>
              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={actionBusy}
                  className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
                >
                  {t('ثبت یادداشت در خط زمانی', 'Post Note')}
                </button>
              </div>
            </form>
          ) : (
            isClosed && (
              <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-muted)] flex items-center gap-2">
                <Lock className="w-4 h-4 shrink-0" />
                <span>{t('امکان افزودن یادداشت به رخدادهای بسته‌شده وجود ندارد.', 'Notes are locked for closed incidents.')}</span>
              </div>
            )
          )}

          <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <h3 className="text-sm font-extrabold">{t('خط زمانی ممیزی رخداد', 'Incident Audit Timeline')}</h3>
            {timeline.length === 0 ? (
              <p className="text-[var(--text-muted)]">{t('رویدادی ثبت نشده است.', 'No timeline events recorded.')}</p>
            ) : (
              <div className="space-y-3">
                {timeline.map((ev) => (
                  <div
                    key={ev.id}
                    className="p-3.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono font-bold text-emerald-700 dark:text-emerald-300">
                        {ev.event_type}
                      </span>
                      <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums flex items-center gap-1">
                        <Clock className="w-3 h-3" />
                        {formatTimestamp(ev.occurred_at)}
                      </span>
                    </div>
                    <p className="text-[var(--text-primary)]">{ev.summary}</p>
                    {ev.actor_email && (
                      <span className="font-mono text-[11px] text-[var(--text-muted)] block">
                        {ev.actor_email}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-extrabold flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-sky-500" />
                <span>
                  {t(
                    'سابقه ممیزی عملیات و مجوزهای رخداد',
                    'Incident Operational & Authorization Audit Logs'
                  )}
                </span>
              </h3>
              <span className="font-mono text-[11px] text-[var(--text-muted)]">
                {auditLogs.length} {t('رکورد', 'entry(s)')}
              </span>
            </div>
            {auditLogsDenied || !hasPerm('audit.view') ? (
              <div className="flex items-center gap-2 text-[var(--text-muted)]">
                <Lock className="w-3.5 h-3.5 shrink-0" />
                <span>
                  {t(
                    'مشاهده لاگ‌های ممیزی نیازمند مجوز audit.view است.',
                    'Viewing security audit logs requires audit.view permission.'
                  )}
                </span>
              </div>
            ) : auditLogs.length === 0 ? (
              <p className="text-[var(--text-muted)]">
                {t('رکورد ممیزی برای این رخداد ثبت نشده است.', 'No audit log entries recorded for this incident.')}
              </p>
            ) : (
              <div className="space-y-2">
                {auditLogs.map((log) => (
                  <div
                    key={log.id}
                    className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-2"
                  >
                    <div className="space-y-0.5 min-w-0">
                      <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                        <span className="font-bold text-[var(--text-primary)]">{log.action}</span>
                        <span
                          className={
                            log.outcome === 'allowed'
                              ? 'text-emerald-600 dark:text-emerald-400 font-bold'
                              : 'text-rose-600 dark:text-rose-400 font-bold'
                          }
                        >
                          {log.outcome.toUpperCase()}
                        </span>
                      </div>
                      <p className="font-mono text-[11px] text-[var(--text-muted)] truncate">
                        {log.actor_email || 'system'}
                        {log.correlation_id ? ` · corr:${log.correlation_id}` : ''}
                      </p>
                    </div>
                    <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums shrink-0">
                      {formatTimestamp(log.created_at)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 5: Secure Expert Collaboration */}
      {activeTab === 'collaboration' && (
        <LiveIncidentCollaborationTab
          orgSlug={orgSlug}
          incident={incident}
          hasPerm={hasPerm}
          onIncidentOrTimelineUpdated={refreshTimelineAndEvidence}
        />
      )}

      {/* TAB 6: Post-Incident Review (Postmortem) */}
      {activeTab === 'postmortem' && (
        <LiveIncidentPostmortemTab
          orgSlug={orgSlug}
          incident={incident}
          services={services}
          members={members}
          canEdit={canEditPostmortem}
          onUpdated={refreshAfterPostmortemUpdate}
          changesRefreshNonce={changesRefreshNonce}
        />
      )}

      {/* Resolve Incident Modal */}
      <Modal
        open={resolveOpen}
        onClose={() => setResolveOpen(false)}
        title={t('ثبت حل رخداد (Resolve Incident)', 'Resolve Incident')}
        maxWidth="md"
      >
        <form onSubmit={handleResolveSubmit} className="space-y-3 text-xs">
          <p className="text-[var(--text-secondary)]">
            {t(
              'برای ثبت وضعیت RESOLVED، خلاصه اقدامات انجام‌شده و علت رفع مشکل را وارد کنید.',
              'Provide a clear resolution summary describing what mitigated the incident.'
            )}
          </p>
          <label className="space-y-1 block">
            <span className="font-bold">{t('خلاصه رفع رخداد *', 'Resolution Summary *')}</span>
            <textarea
              rows={4}
              value={resolutionSummary}
              onChange={(e) => setResolutionSummary(e.target.value)}
              placeholder={t('مثلاً: استخر اتصال PostgreSQL به ۱۲۰ افزایش یافت و خطاهای ۵۰۴ برطرف شدند.', 'e.g., Rolled back faulty timeout config and restored healthy latency.')}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => setResolveOpen(false)}
              className="px-4 py-2 rounded-lg border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={actionBusy}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {t('تایید و ثبت حل رخداد', 'Confirm Resolve')}
            </button>
          </div>
        </form>
      </Modal>

      {/* Reopen Incident Modal */}
      <Modal
        open={reopenOpen}
        onClose={() => setReopenOpen(false)}
        title={t('بازگشایی رخداد (Reopen Incident)', 'Reopen Incident')}
        maxWidth="md"
      >
        <form onSubmit={handleReopenSubmit} className="space-y-3 text-xs">
          <p className="text-[var(--text-secondary)]">
            {t(
              'بازگشایی رخداد سابقه قبلی را در خط زمانی ممیزی حفظ می‌کند و چرخه پیگیری را از سر می‌گیرد.',
              'Reopening preserves the prior resolution record in the audit timeline and returns the incident to active triage.'
            )}
          </p>
          <label className="space-y-1 block">
            <span className="font-bold">{t('وضعیت هدف', 'Target Status')}</span>
            <select
              value={reopenTargetStatus}
              onChange={(e) => setReopenTargetStatus(e.target.value as 'open' | 'investigating')}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
            >
              <option value="open">OPEN</option>
              <option value="investigating">INVESTIGATING</option>
            </select>
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('دلیل بازگشایی *', 'Reopen Reason *')}</span>
            <textarea
              rows={3}
              required
              minLength={3}
              value={reopenReason}
              onChange={(e) => setReopenReason(e.target.value)}
              placeholder={t('مثال: خطای ۵۰۴ پس از استقرار مجدد تکرار شد.', 'e.g., Regression observed after canary rollout; latency alerts recurring.')}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => setReopenOpen(false)}
              className="px-4 py-2 rounded-lg border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={actionBusy || reopenReason.trim().length < 3}
              className="px-4 py-2 rounded-lg bg-amber-600 hover:bg-amber-700 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {t('تایید بازگشایی رخداد', 'Confirm Reopen')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
