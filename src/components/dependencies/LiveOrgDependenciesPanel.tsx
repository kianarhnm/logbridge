/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Archive,
  CheckCircle2,
  Edit3,
  Eye,
  GitBranch,
  History,
  Maximize2,
  Minimize2,
  Plus,
  Radar,
  RefreshCw,
  Search,
  ShieldAlert,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';
import { ConfirmDialog } from '../ui/ConfirmDialog';
import { EmptyState } from '../ui/EmptyState';
import { Modal } from '../ui/Modal';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  getAuthorizationMe,
  type AuthorizationMeDto,
} from '../../services/incidentApiService';
import {
  archiveOrgDependency,
  createOrgDependency,
  getDependencyTopology,
  inspectObservedDependencies,
  listDependencyHistory,
  listOrgDependencies,
  runDependencyImpactAnalysis,
  syncObservedDependencies,
  updateOrgDependency,
  DependencyApiError,
  type DependencyImpactAnalysisDto,
  type DependencyProtocol,
  type DependencyStatus,
  type DependencyTopologyDto,
  type DependencyType,
  type ObservedScanResultDto,
  type ServiceDependencyDto,
  type ServiceDependencyHistoryDto,
  type ServiceHealthStatus,
  type TopologyEdgeDto,
  type TopologyNodeDto,
} from '../../services/dependencyApiService';
import {
  listOrganizationServices,
  type ApiServiceSummary,
} from '../../services/otelApiService';

interface LiveOrgDependenciesPanelProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

const HEALTH_META: Record<
  ServiceHealthStatus,
  { label: string; borderClass: string; textClass: string; fillHex: string; strokeHex: string }
> = {
  healthy: {
    label: 'HEALTHY',
    borderClass: 'border-emerald-500/40',
    textClass: 'text-emerald-700 dark:text-emerald-300',
    fillHex: '#10b981',
    strokeHex: '#059669',
  },
  warning: {
    label: 'WARNING',
    borderClass: 'border-amber-500/45',
    textClass: 'text-amber-700 dark:text-amber-300',
    fillHex: '#f59e0b',
    strokeHex: '#d97706',
  },
  degraded: {
    label: 'DEGRADED',
    borderClass: 'border-rose-500/50',
    textClass: 'text-rose-700 dark:text-rose-300',
    fillHex: '#f43f5e',
    strokeHex: '#e11d48',
  },
  maintenance: {
    label: 'MAINT',
    borderClass: 'border-sky-500/45',
    textClass: 'text-sky-700 dark:text-sky-300',
    fillHex: '#0ea5e9',
    strokeHex: '#0284c7',
  },
  archived: {
    label: 'ARCHIVED',
    borderClass: 'border-slate-500/40',
    textClass: 'text-slate-500',
    fillHex: '#64748b',
    strokeHex: '#475569',
  },
  unknown: {
    label: 'UNKNOWN',
    borderClass: 'border-slate-400/50',
    textClass: 'text-slate-600 dark:text-slate-300',
    fillHex: '#94a3b8',
    strokeHex: '#64748b',
  },
};

const PROTOCOL_OPTIONS: DependencyProtocol[] = [
  'unspecified',
  'http',
  'https',
  'grpc',
  'sql',
  'redis',
  'kafka',
  'amqp',
  'dns',
  'webhook',
  'other',
];

function computeLayeredPositions(
  nodes: TopologyNodeDto[],
  edges: TopologyEdgeDto[]
): {
  positions: Map<string, { x: number; y: number }>;
  width: number;
  height: number;
} {
  const nodeIds = new Set(nodes.map((n) => n.service_id));
  const outgoing = new Map<string, string[]>();
  const inDegree = new Map<string, number>();
  nodes.forEach((n) => {
    outgoing.set(n.service_id, []);
    inDegree.set(n.service_id, 0);
  });

  edges.forEach((e) => {
    if (!nodeIds.has(e.source_service_id) || !nodeIds.has(e.target_service_id)) return;
    outgoing.get(e.source_service_id)?.push(e.target_service_id);
    inDegree.set(e.target_service_id, (inDegree.get(e.target_service_id) ?? 0) + 1);
  });

  // Topological longest-path layer assignment (cycle-safe fallback)
  const layer = new Map<string, number>();
  nodes.forEach((n) => layer.set(n.service_id, 0));

  const queue: string[] = [];
  nodes.forEach((n) => {
    if ((inDegree.get(n.service_id) ?? 0) === 0) queue.push(n.service_id);
  });

  const visited = new Set<string>();
  let steps = 0;
  while (queue.length > 0 && steps < nodes.length * 4) {
    steps += 1;
    const cur = queue.shift()!;
    visited.add(cur);
    const curLayer = layer.get(cur) ?? 0;
    for (const nxt of outgoing.get(cur) ?? []) {
      const nextLayer = Math.max(layer.get(nxt) ?? 0, curLayer + 1);
      layer.set(nxt, Math.min(nextLayer, 10));
      const rem = (inDegree.get(nxt) ?? 1) - 1;
      inDegree.set(nxt, rem);
      if (rem <= 0 && !visited.has(nxt)) {
        queue.push(nxt);
      }
    }
  }

  const columns = new Map<number, TopologyNodeDto[]>();
  nodes.forEach((n) => {
    const col = layer.get(n.service_id) ?? 0;
    const list = columns.get(col) ?? [];
    list.push(n);
    columns.set(col, list);
  });

  const sortedCols = Array.from(columns.keys()).sort((a, b) => a - b);
  const colSpacing = 240;
  const rowSpacing = 96;
  const maxRows = Math.max(1, ...sortedCols.map((c) => columns.get(c)?.length ?? 1));
  const width = Math.max(680, sortedCols.length * colSpacing + 120);
  const height = Math.max(300, maxRows * rowSpacing + 90);

  const positions = new Map<string, { x: number; y: number }>();
  sortedCols.forEach((colIdx, colPosition) => {
    const colNodes = (columns.get(colIdx) ?? []).slice().sort((a, b) => a.name.localeCompare(b.name));
    const totalColHeight = colNodes.length * rowSpacing;
    const startY = (height - totalColHeight) / 2 + rowSpacing / 2;
    colNodes.forEach((node, rowIdx) => {
      positions.set(node.service_id, {
        x: 130 + colPosition * colSpacing,
        y: startY + rowIdx * rowSpacing,
      });
    });
  });

  return { positions, width, height };
}

export const LiveOrgDependenciesPanel: React.FC<LiveOrgDependenciesPanelProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const [searchParams] = useSearchParams();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const initialServiceId = searchParams.get('serviceId') || '';
  const initialIncidentId = searchParams.get('incidentId') || '';

  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);
  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [topology, setTopology] = useState<DependencyTopologyDto | null>(null);
  const [dependencies, setDependencies] = useState<ServiceDependencyDto[]>([]);
  const [impact, setImpact] = useState<DependencyImpactAnalysisDto | null>(null);
  const [observedScan, setObservedScan] = useState<ObservedScanResultDto | null>(null);

  const [selectedServiceId, setSelectedServiceId] = useState<string>(initialServiceId);
  const [activeIncidentId, setActiveIncidentId] = useState<string>(initialIncidentId);
  const [activeTab, setActiveTab] = useState<'impact' | 'inspector' | 'observed' | 'edges'>(
    initialServiceId || initialIncidentId ? 'impact' : 'impact'
  );

  // Filters & graph controls
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [includeArchived, setIncludeArchived] = useState<boolean>(false);
  const [statusFilter, setStatusFilter] = useState<DependencyStatus | ''>('');
  const [sourceFilter, setSourceFilter] = useState<'manual' | 'observed' | ''>('');
  const [typeFilter, setTypeFilter] = useState<DependencyType | ''>('');
  const [focusNeighborhood, setFocusNeighborhood] = useState<boolean>(true);
  const [zoom, setZoom] = useState<number>(1);
  const [maxDepth, setMaxDepth] = useState<number>(8);

  // Loading & error states
  const [loading, setLoading] = useState<boolean>(true);
  const [impactLoading, setImpactLoading] = useState<boolean>(false);
  const [observedLoading, setObservedLoading] = useState<boolean>(false);
  const [busyAction, setBusyAction] = useState<boolean>(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [actionFeedback, setActionFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);

  // Create/Edit dependency modal
  const [createOpen, setCreateOpen] = useState<boolean>(false);
  const [editTarget, setEditTarget] = useState<ServiceDependencyDto | null>(null);
  const [formSourceId, setFormSourceId] = useState<string>('');
  const [formTargetId, setFormTargetId] = useState<string>('');
  const [formType, setFormType] = useState<DependencyType>('hard');
  const [formProtocol, setFormProtocol] = useState<DependencyProtocol>('http');
  const [formStatus, setFormStatus] = useState<'active' | 'inactive'>('active');
  const [formDescription, setFormDescription] = useState<string>('');
  const [formMetadataText, setFormMetadataText] = useState<string>('{}');

  // Archive & History modals
  const [archiveTarget, setArchiveTarget] = useState<ServiceDependencyDto | null>(null);
  const [historyTarget, setHistoryTarget] = useState<ServiceDependencyDto | null>(null);
  const [historyEntries, setHistoryEntries] = useState<ServiceDependencyHistoryDto[]>([]);
  const [historyLoading, setHistoryLoading] = useState<boolean>(false);

  const hasPerm = useCallback(
    (code: string): boolean => {
      if (!authMe) return false;
      return (
        authMe.is_owner ||
        (Array.isArray(authMe.effective_permissions) &&
          authMe.effective_permissions.includes(code))
      );
    },
    [authMe]
  );

  const canCreate = hasPerm('dependency.create');
  const canUpdate = hasPerm('dependency.update');
  const canArchive = hasPerm('dependency.archive');
  const canAnalyze = hasPerm('dependency.analyze');

  const fetchCoreData = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [meRes, topoRes, depsRes, svcRes] = await Promise.allSettled([
        getAuthorizationMe(orgSlug, clientOptions),
        getDependencyTopology(
          orgSlug,
          { include_archived: includeArchived, search: searchQuery },
          clientOptions
        ),
        listOrgDependencies(
          orgSlug,
          {
            include_archived: includeArchived,
            status: statusFilter,
            source_mode: sourceFilter,
            dependency_type: typeFilter,
          },
          clientOptions
        ),
        listOrganizationServices(orgSlug, clientOptions),
      ]);

      if (topoRes.status === 'rejected') {
        throw topoRes.reason;
      }
      if (depsRes.status === 'rejected') {
        throw depsRes.reason;
      }

      if (meRes.status === 'fulfilled') setAuthMe(meRes.value);
      setTopology(topoRes.value);
      setDependencies(depsRes.value);
      if (svcRes.status === 'fulfilled') {
        setServices(svcRes.value);
      }

      const nodes = topoRes.value.nodes;
      if (nodes.length > 0) {
        if (!selectedServiceId || !nodes.some((n) => n.service_id === selectedServiceId)) {
          setSelectedServiceId(nodes[0].service_id);
        }
        if (nodes.length <= 24) {
          setFocusNeighborhood(false);
        }
      }
    } catch (err) {
      if (err instanceof DependencyApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : 'Failed to load service dependencies.');
      }
    } finally {
      setLoading(false);
    }
  }, [
    orgSlug,
    clientOptions,
    includeArchived,
    searchQuery,
    statusFilter,
    sourceFilter,
    typeFilter,
    selectedServiceId,
  ]);

  useEffect(() => {
    void fetchCoreData();
  }, [fetchCoreData]);

  const fetchImpact = useCallback(async () => {
    if (!canAnalyze || (!selectedServiceId && !activeIncidentId)) {
      setImpact(null);
      return;
    }
    setImpactLoading(true);
    try {
      const result = await runDependencyImpactAnalysis(
        orgSlug,
        {
          service_id: activeIncidentId ? undefined : selectedServiceId,
          incident_id: activeIncidentId || undefined,
          max_depth: maxDepth,
        },
        clientOptions
      );
      setImpact(result);
    } catch {
      setImpact(null);
    } finally {
      setImpactLoading(false);
    }
  }, [orgSlug, clientOptions, canAnalyze, selectedServiceId, activeIncidentId, maxDepth]);

  useEffect(() => {
    void fetchImpact();
  }, [fetchImpact]);

  const handleScanObserved = useCallback(async () => {
    setObservedLoading(true);
    try {
      const scan = await inspectObservedDependencies(
        orgSlug,
        { lookback_days: 7, min_evidence_count: 3 },
        clientOptions
      );
      setObservedScan(scan);
    } catch (err) {
      setActionFeedback({
        tone: 'error',
        text: err instanceof Error ? err.message : 'Observed telemetry scan failed.',
      });
    } finally {
      setObservedLoading(false);
    }
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    if (activeTab === 'observed' && observedScan === null) {
      void handleScanObserved();
    }
  }, [activeTab, observedScan, handleScanObserved]);

  const handleSyncObserved = async (
    pairs: Array<{ source_service_id: string; target_service_id: string }> | null = null
  ) => {
    setBusyAction(true);
    setActionFeedback(null);
    try {
      const res = await syncObservedDependencies(
        orgSlug,
        { lookback_days: 7, min_evidence_count: 3, pairs },
        clientOptions
      );
      setActionFeedback({
        tone: 'success',
        text: t(
          `همگام‌سازی انجام شد: ${res.created.length} ایجاد، ${res.refreshed.length} به‌روزرسانی، ${res.skipped_manual.length} مورد دستی حفظ شد.`,
          `Observed sync complete: ${res.created.length} created, ${res.refreshed.length} refreshed, ${res.skipped_manual.length} manual preserved.`
        ),
      });
      await Promise.all([fetchCoreData(), handleScanObserved(), fetchImpact()]);
    } catch (err) {
      setActionFeedback({
        tone: 'error',
        text: err instanceof Error ? err.message : 'Observed sync failed.',
      });
    } finally {
      setBusyAction(false);
    }
  };

  const openCreateModal = () => {
    const activeSvcs = services.filter((s) => s.lifecycle_status !== 'archived');
    const first = selectedServiceId || activeSvcs[0]?.id || '';
    const second = activeSvcs.find((s) => s.id !== first)?.id || '';
    setFormSourceId(first);
    setFormTargetId(second);
    setFormType('hard');
    setFormProtocol('http');
    setFormStatus('active');
    setFormDescription('');
    setFormMetadataText('{}');
    setEditTarget(null);
    setCreateOpen(true);
  };

  const openEditModal = (dep: ServiceDependencyDto) => {
    setEditTarget(dep);
    setFormSourceId(dep.source_service);
    setFormTargetId(dep.target_service);
    setFormType(dep.dependency_type);
    setFormProtocol(dep.protocol);
    setFormStatus(dep.status === 'inactive' ? 'inactive' : 'active');
    setFormDescription(dep.description || '');
    setFormMetadataText(JSON.stringify(dep.metadata || {}, null, 2));
    setCreateOpen(true);
  };

  const handleSaveDependency = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusyAction(true);
    setActionFeedback(null);
    let parsedMeta: Record<string, unknown> = {};
    try {
      const raw = JSON.parse(formMetadataText.trim() || '{}');
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
        throw new Error('Metadata must be a valid JSON object.');
      }
      parsedMeta = raw as Record<string, unknown>;
    } catch (err) {
      setActionFeedback({
        tone: 'error',
        text: err instanceof Error ? err.message : 'Invalid JSON metadata.',
      });
      setBusyAction(false);
      return;
    }

    try {
      if (editTarget) {
        await updateOrgDependency(
          orgSlug,
          editTarget.id,
          {
            dependency_type: formType,
            protocol: formProtocol,
            status: formStatus,
            description: formDescription.trim(),
            metadata: parsedMeta,
          },
          clientOptions
        );
        setActionFeedback({
          tone: 'success',
          text: t('وابستگی سرویس به‌روزرسانی شد.', 'Service dependency updated.'),
        });
      } else {
        await createOrgDependency(
          orgSlug,
          {
            source_service_id: formSourceId,
            target_service_id: formTargetId,
            dependency_type: formType,
            protocol: formProtocol,
            status: formStatus,
            description: formDescription.trim(),
            metadata: parsedMeta,
          },
          clientOptions
        );
        setActionFeedback({
          tone: 'success',
          text: t('وابستگی جدید با موفقیت ثبت شد.', 'Service dependency created.'),
        });
      }
      setCreateOpen(false);
      await Promise.all([fetchCoreData(), fetchImpact()]);
    } catch (err) {
      setActionFeedback({
        tone: 'error',
        text: err instanceof Error ? err.message : 'Failed to save dependency.',
      });
    } finally {
      setBusyAction(false);
    }
  };

  const handleToggleEdgeStatus = async (dep: ServiceDependencyDto) => {
    setBusyAction(true);
    setActionFeedback(null);
    const nextStatus = dep.status === 'active' ? 'inactive' : 'active';
    try {
      await updateOrgDependency(orgSlug, dep.id, { status: nextStatus }, clientOptions);
      setActionFeedback({
        tone: 'success',
        text:
          nextStatus === 'active'
            ? t('وابستگی فعال شد.', 'Dependency activated.')
            : t('وابستگی غیرفعال شد.', 'Dependency deactivated.'),
      });
      await Promise.all([fetchCoreData(), fetchImpact()]);
    } catch (err) {
      setActionFeedback({
        tone: 'error',
        text: err instanceof Error ? err.message : 'Failed to update status.',
      });
    } finally {
      setBusyAction(false);
    }
  };

  const handleArchiveDependency = async () => {
    if (!archiveTarget) return;
    setBusyAction(true);
    setActionFeedback(null);
    try {
      await archiveOrgDependency(orgSlug, archiveTarget.id, clientOptions);
      setArchiveTarget(null);
      setActionFeedback({
        tone: 'success',
        text: t('وابستگی بایگانی شد و تاریخچه آن حفظ گردید.', 'Dependency archived with history preserved.'),
      });
      await Promise.all([fetchCoreData(), fetchImpact()]);
    } catch (err) {
      setActionFeedback({
        tone: 'error',
        text: err instanceof Error ? err.message : 'Failed to archive dependency.',
      });
    } finally {
      setBusyAction(false);
    }
  };

  const handleOpenHistory = async (dep: ServiceDependencyDto) => {
    setHistoryTarget(dep);
    setHistoryLoading(true);
    setHistoryEntries([]);
    try {
      const items = await listDependencyHistory(orgSlug, dep.id, clientOptions);
      setHistoryEntries(items);
    } catch {
      setHistoryEntries([]);
    } finally {
      setHistoryLoading(false);
    }
  };

  // Graph neighborhood filtering for large topologies
  const renderedGraph = useMemo(() => {
    if (!topology) return { nodes: [], edges: [], truncated: false };
    let nodes = topology.nodes;
    let edges = topology.edges;
    let truncated = false;

    if (focusNeighborhood && selectedServiceId) {
      const neighborhoodIds = new Set<string>([selectedServiceId]);
      // Include 1-hop and 2-hop neighbors around selectedServiceId
      for (let hop = 0; hop < 2; hop += 1) {
        const frontier = new Set(neighborhoodIds);
        edges.forEach((e) => {
          if (frontier.has(e.source_service_id) || frontier.has(e.target_service_id)) {
            neighborhoodIds.add(e.source_service_id);
            neighborhoodIds.add(e.target_service_id);
          }
        });
      }
      nodes = nodes.filter((n) => neighborhoodIds.has(n.service_id));
      edges = edges.filter(
        (e) => neighborhoodIds.has(e.source_service_id) && neighborhoodIds.has(e.target_service_id)
      );
    }

    if (nodes.length > 48) {
      truncated = true;
      nodes = nodes.slice(0, 48);
      const allowed = new Set(nodes.map((n) => n.service_id));
      edges = edges.filter(
        (e) => allowed.has(e.source_service_id) && allowed.has(e.target_service_id)
      );
    }

    return { nodes, edges, truncated };
  }, [topology, focusNeighborhood, selectedServiceId]);

  const layout = useMemo(
    () => computeLayeredPositions(renderedGraph.nodes, renderedGraph.edges),
    [renderedGraph]
  );

  const selectedNode = useMemo(
    () => topology?.nodes.find((n) => n.service_id === selectedServiceId) || null,
    [topology, selectedServiceId]
  );

  const selectedOutgoing = useMemo(
    () => dependencies.filter((d) => d.source_service === selectedServiceId && d.status !== 'archived'),
    [dependencies, selectedServiceId]
  );
  const selectedIncoming = useMemo(
    () => dependencies.filter((d) => d.target_service === selectedServiceId && d.status !== 'archived'),
    [dependencies, selectedServiceId]
  );

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={() => void fetchCoreData()}
        onRetry={() => void fetchCoreData()}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  return (
    <div className="space-y-6">
      {/* KPI Summary Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-[11px] text-[var(--text-secondary)]">
            {t('سرویس‌های قابل مشاهده', 'Visible Services')}
          </span>
          <p className="text-2xl font-mono font-bold mt-1 tabular-nums">
            {topology?.summary.total_services ?? 0}
          </p>
        </div>
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-[11px] text-[var(--text-secondary)]">
            {t('یال‌های فعال', 'Active Edges')}
          </span>
          <p className="text-2xl font-mono font-bold mt-1 tabular-nums">
            {topology?.summary.active_edges ?? 0}
          </p>
        </div>
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-[11px] text-[var(--text-secondary)]">
            {t('کشف‌شده از تله‌متری', 'Telemetry Observed')}
          </span>
          <p className="text-2xl font-mono font-bold mt-1 tabular-nums text-sky-600 dark:text-sky-400">
            {topology?.summary.observed_edges ?? 0}
          </p>
        </div>
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-[11px] text-[var(--text-secondary)]">
            {t('سرویس‌های دارای اختلال', 'Degraded Services')}
          </span>
          <p className="text-2xl font-mono font-bold mt-1 tabular-nums text-rose-600 dark:text-rose-400">
            {topology?.summary.degraded_services ?? 0}
          </p>
        </div>
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-[11px] text-[var(--text-secondary)]">
            {t('سلامت نامشخص (بدون پایش)', 'Unknown Health')}
          </span>
          <p className="text-2xl font-mono font-bold mt-1 tabular-nums text-slate-600 dark:text-slate-300">
            {topology?.summary.unknown_health_services ?? 0}
          </p>
        </div>
      </div>

      {/* Feedback Banner */}
      {actionFeedback && (
        <div
          className={`p-3 rounded-xl border text-xs flex items-center justify-between gap-3 ${
            actionFeedback.tone === 'success'
              ? 'bg-emerald-500/10 border-emerald-500/35 text-emerald-800 dark:text-emerald-200'
              : 'bg-rose-500/10 border-rose-500/35 text-rose-800 dark:text-rose-200'
          }`}
        >
          <span>{actionFeedback.text}</span>
          <button
            type="button"
            onClick={() => setActionFeedback(null)}
            className="text-[11px] font-semibold underline cursor-pointer shrink-0"
          >
            {t('بستن', 'Dismiss')}
          </button>
        </div>
      )}

      {/* Main Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="relative">
            <Search className="w-3.5 h-3.5 absolute top-2.5 start-2.5 text-[var(--text-muted)]" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={t('جستجوی سرویس...', 'Filter service graph...')}
              className="ps-8 pe-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs w-48"
            />
          </div>

          <select
            aria-label="Filter dependency source"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value as 'manual' | 'observed' | '')}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
          >
            <option value="">{t('همه منابع', 'All Sources')}</option>
            <option value="manual">{t('پیکربندی دستی', 'Manual')}</option>
            <option value="observed">{t('تله‌متری مشاهده‌شده', 'Observed')}</option>
          </select>

          <select
            aria-label="Filter dependency type"
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value as DependencyType | '')}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
          >
            <option value="">{t('همه انواع', 'All Types')}</option>
            <option value="hard">Hard</option>
            <option value="soft">Soft</option>
            <option value="async">Async</option>
          </select>

          <label className="inline-flex items-center gap-1.5 px-2 py-1 text-xs cursor-pointer">
            <input
              type="checkbox"
              checked={includeArchived}
              onChange={(e) => setIncludeArchived(e.target.checked)}
            />
            <span>{t('نمایش بایگانی‌شده‌ها', 'Include Archived')}</span>
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void fetchCoreData()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>

          {canCreate && (
            <button
              type="button"
              onClick={openCreateModal}
              disabled={services.length < 2}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{t('ثبت وابستگی', 'Add Dependency')}</span>
            </button>
          )}
        </div>
      </div>

      {/* Topology Interactive Graph */}
      <div className="rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
          <div className="flex items-center gap-2 text-xs">
            <GitBranch className="w-4 h-4 text-emerald-600" />
            <span className="font-bold">
              {t('نقشه توپولوژی وابستگی سرویس‌ها', 'Service Dependency Topology')}
            </span>
            <span className="text-[11px] text-[var(--text-muted)]">
              {t('(جهت پیکان: مصرف‌کننده → وابستگی)', '(Direction: Consumer → Target Dependency)')}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <button
              type="button"
              onClick={() => setFocusNeighborhood((v) => !v)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-card)] text-[11px] font-semibold cursor-pointer whitespace-nowrap"
            >
              {focusNeighborhood ? <Maximize2 className="w-3 h-3" /> : <Minimize2 className="w-3 h-3" />}
              <span>
                {focusNeighborhood
                  ? t('نمایش کل گراف', 'Show Full Graph')
                  : t('تمرکز روی همسایگی', 'Focus Neighborhood')}
              </span>
            </button>
            <button
              type="button"
              aria-label="Zoom out graph"
              onClick={() => setZoom((z) => Math.max(0.6, Number((z - 0.15).toFixed(2))))}
              className="p-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-card)] cursor-pointer"
            >
              <ZoomOut className="w-3.5 h-3.5" />
            </button>
            <span className="font-mono text-[11px] tabular-nums w-10 text-center">
              {Math.round(zoom * 100)}%
            </span>
            <button
              type="button"
              aria-label="Zoom in graph"
              onClick={() => setZoom((z) => Math.min(1.6, Number((z + 0.15).toFixed(2))))}
              className="p-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-card)] cursor-pointer"
            >
              <ZoomIn className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {loading && !topology ? (
          <div className="p-12 text-center text-xs text-[var(--text-muted)]">
            {t('در حال بارگذاری توپولوژی...', 'Loading dependency topology...')}
          </div>
        ) : !topology || topology.nodes.length === 0 ? (
          <div className="p-8">
            <EmptyState
              icon={GitBranch}
              title={t('سرویسی در محدوده دسترسی یافت نشد', 'No Visible Services Found')}
              description={t(
                'برای ترسیم توپولوژی وابستگی، ابتدا سرویس‌ها را در رجیستری ثبت کنید یا دسترسی مشاهده وابستگی دریافت نمایید.',
                'Register organization services or request dependency.view permission to inspect topology.'
              )}
            />
          </div>
        ) : (
          <div className="p-3 overflow-auto bg-[var(--bg-app)]/40">
            {renderedGraph.truncated && (
              <div className="mb-2 px-3 py-1.5 rounded-lg border border-amber-500/35 bg-amber-500/10 text-[11px] text-amber-800 dark:text-amber-200">
                {t(
                  'به دلیل بزرگی گراف، ۴۸ سرویس اول نمایش داده شده‌اند. از فیلتر جستجو یا تمرکز همسایگی استفاده کنید.',
                  'Showing top 48 services to keep topology responsive. Use search or Focus Neighborhood to inspect subsets.'
                )}
              </div>
            )}

            <svg
              role="img"
              aria-label="Service Dependency Topology Graph"
              viewBox={`0 0 ${layout.width} ${layout.height}`}
              style={{
                width: `${Math.round(layout.width * zoom)}px`,
                minWidth: '100%',
                height: `${Math.round(layout.height * zoom)}px`,
              }}
              className="select-none"
            >
              <defs>
                <marker
                  id="dep-arrow-active"
                  viewBox="0 0 10 10"
                  refX="9"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#64748b" />
                </marker>
                <marker
                  id="dep-arrow-highlight"
                  viewBox="0 0 10 10"
                  refX="9"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981" />
                </marker>
              </defs>

              {/* Edges */}
              {renderedGraph.edges.map((edge) => {
                const srcPos = layout.positions.get(edge.source_service_id);
                const tgtPos = layout.positions.get(edge.target_service_id);
                if (!srcPos || !tgtPos) return null;
                const isConnectedToSelected =
                  selectedServiceId &&
                  (edge.source_service_id === selectedServiceId ||
                    edge.target_service_id === selectedServiceId);

                const x1 = srcPos.x + 88;
                const y1 = srcPos.y;
                const x2 = tgtPos.x - 94;
                const y2 = tgtPos.y;
                const midX = (x1 + x2) / 2;

                const dashArray =
                  edge.dependency_type === 'soft'
                    ? '6 4'
                    : edge.dependency_type === 'async'
                    ? '2 4'
                    : undefined;

                const strokeColor =
                  edge.status === 'archived'
                    ? '#94a3b8'
                    : edge.status === 'inactive'
                    ? '#cbd5e1'
                    : isConnectedToSelected
                    ? '#10b981'
                    : '#64748b';

                return (
                  <g key={edge.id}>
                    <path
                      d={`M ${x1} ${y1} C ${midX} ${y1}, ${midX} ${y2}, ${x2} ${y2}`}
                      fill="none"
                      stroke={strokeColor}
                      strokeWidth={isConnectedToSelected ? 2.2 : 1.5}
                      strokeDasharray={dashArray}
                      opacity={edge.status === 'inactive' ? 0.55 : 0.9}
                      markerEnd={
                        isConnectedToSelected
                          ? 'url(#dep-arrow-highlight)'
                          : 'url(#dep-arrow-active)'
                      }
                    />
                    <text
                      x={midX}
                      y={(y1 + y2) / 2 - 6}
                      textAnchor="middle"
                      fontSize="9"
                      fill="#64748b"
                      className="font-mono"
                    >
                      {edge.dependency_type}
                      {edge.protocol !== 'unspecified' ? `/${edge.protocol}` : ''}
                      {edge.source_mode === 'observed' ? ' · obs' : ''}
                    </text>
                  </g>
                );
              })}

              {/* Nodes */}
              {renderedGraph.nodes.map((node) => {
                const pos = layout.positions.get(node.service_id);
                if (!pos) return null;
                const isSelected = node.service_id === selectedServiceId;
                const hm = HEALTH_META[node.health_status];
                return (
                  <g
                    key={node.service_id}
                    transform={`translate(${pos.x - 88}, ${pos.y - 31})`}
                    onClick={() => {
                      setSelectedServiceId(node.service_id);
                      setActiveIncidentId('');
                    }}
                    className="cursor-pointer"
                  >
                    <rect
                      width="176"
                      height="62"
                      rx="10"
                      fill="var(--bg-card)"
                      stroke={isSelected ? '#10b981' : hm.strokeHex}
                      strokeWidth={isSelected ? 2.5 : 1.4}
                    />
                    <circle cx="15" cy="18" r="5" fill={hm.fillHex} />
                    <text
                      x="27"
                      y="22"
                      fontSize="11"
                      fontWeight="700"
                      fill="currentColor"
                      className="text-[var(--text-primary)]"
                    >
                      {node.name.length > 19 ? `${node.name.slice(0, 18)}…` : node.name}
                    </text>
                    <text
                      x="12"
                      y="40"
                      fontSize="9"
                      fontWeight="700"
                      fill={hm.strokeHex}
                      className="font-mono"
                    >
                      {hm.label}
                      {node.active_incidents_count > 0
                        ? ` · ${node.active_incidents_count} INC`
                        : ''}
                    </text>
                    <text
                      x="12"
                      y="53"
                      fontSize="9"
                      fill="#64748b"
                      className="font-mono"
                    >
                      up:{node.upstream_count} · down:{node.downstream_count}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
        )}
      </div>

      {/* Workspace Tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-[var(--border-subtle)] pb-2">
        {(
          [
            { id: 'impact', icon: ShieldAlert, label: t('تحلیل اثرگذاری و زنجیره خطا', 'Impact Analysis') },
            { id: 'inspector', icon: Eye, label: t('بازرس سرویس و یال‌ها', 'Service Inspector') },
            { id: 'observed', icon: Radar, label: t('کشف وابستگی از تله‌متری', 'Observed Telemetry') },
            { id: 'edges', icon: GitBranch, label: t('فهرست کامل وابستگی‌ها', 'All Dependencies') },
          ] as const
        ).map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold cursor-pointer whitespace-nowrap shrink-0 transition-colors ${
                active
                  ? 'bg-emerald-600 text-white'
                  : 'bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* TAB 1: IMPACT ANALYSIS */}
      {activeTab === 'impact' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs">
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-2">
                <span className="font-bold">{t('سرویس هدف:', 'Target Service:')}</span>
                <select
                  aria-label="Impact target service"
                  value={selectedServiceId}
                  onChange={(e) => {
                    setSelectedServiceId(e.target.value);
                    setActiveIncidentId('');
                  }}
                  className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
                >
                  {topology?.nodes.map((n) => (
                    <option key={n.service_id} value={n.service_id}>
                      {n.name} ({HEALTH_META[n.health_status].label})
                    </option>
                  ))}
                </select>
              </label>

              <label className="flex items-center gap-2">
                <span className="font-bold">{t('حداکثر عمق:', 'Max Depth:')}</span>
                <select
                  aria-label="Impact analysis depth"
                  value={maxDepth}
                  onChange={(e) => setMaxDepth(Number(e.target.value))}
                  className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-mono"
                >
                  <option value={2}>2 hops</option>
                  <option value={4}>4 hops</option>
                  <option value={8}>8 hops</option>
                  <option value={12}>12 hops</option>
                </select>
              </label>
            </div>

            {activeIncidentId && (
              <div className="flex items-center gap-2 font-mono text-[11px] text-amber-700 dark:text-amber-300">
                <span>Incident Context: {activeIncidentId.slice(0, 8)}</span>
                <button
                  type="button"
                  onClick={() => setActiveIncidentId('')}
                  className="underline cursor-pointer"
                >
                  Clear
                </button>
              </div>
            )}
          </div>

          {!canAnalyze ? (
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)]">
              {t(
                'برای اجرای تحلیل اثرگذاری، مجوز dependency.analyze مورد نیاز است.',
                'You need the dependency.analyze permission to run operational impact analysis.'
              )}
            </div>
          ) : impactLoading ? (
            <div className="p-8 text-center text-xs text-[var(--text-muted)]">
              {t('در حال محاسبه زنجیره اثرگذاری...', 'Calculating multi-hop dependency impact...')}
            </div>
          ) : !impact ? (
            <EmptyState
              icon={ShieldAlert}
              title={t('سرویسی انتخاب نشده است', 'Select a Service')}
              description={t(
                'یک سرویس را از گراف بالا یا لیست انتخاب کنید تا تحلیل اثرگذاری نمایش داده شود.',
                'Choose a service to inspect direct dependents, inferred transitive impact, related incidents, and SLO exposure.'
              )}
            />
          ) : (
            <div className="space-y-4">
              {/* Target Health & Impact Metrics */}
              <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
                <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[var(--text-muted)]">{t('سلامت واقعی سرویس هدف', 'Target Observed Health')}</span>
                    <Link
                      to={`/org/${orgSlug}/observability/${impact.target_service.service_id}`}
                      className="font-mono text-[10px] font-bold text-emerald-600 dark:text-emerald-400 hover:underline"
                    >
                      {t('مشاهده‌پذیری →', 'Observe →')}
                    </Link>
                  </div>
                  <p className={`text-base font-mono font-bold ${HEALTH_META[impact.target_service.observed_health_status].textClass}`}>
                    {HEALTH_META[impact.target_service.observed_health_status].label}
                  </p>
                  <p className="text-[11px] text-[var(--text-secondary)]">
                    {impact.target_service.health_reasons[0] || '—'}
                  </p>
                </div>
                <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
                  <span className="text-[var(--text-muted)]">{t('وابستگان مستقیم', 'Direct Dependents (1 hop)')}</span>
                  <p className="text-xl font-mono font-bold mt-1 tabular-nums">
                    {impact.summary.direct_dependent_count}
                  </p>
                </div>
                <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
                  <span className="text-[var(--text-muted)]">{t('اثر احتمالی غیرمستقیم', 'Inferred Potential Downstream')}</span>
                  <p className="text-xl font-mono font-bold mt-1 tabular-nums">
                    {impact.summary.inferred_potential_count}
                  </p>
                  <span className="text-[11px] text-[var(--text-muted)] font-mono">
                    Confirmed degraded: {impact.summary.confirmed_degraded_downstream_count}
                  </span>
                </div>
                <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
                  <span className="text-[var(--text-muted)]">{t('SLOهای در معرض ریسک', 'Potentially At-Risk SLOs')}</span>
                  <p className="text-xl font-mono font-bold mt-1 tabular-nums">
                    {impact.summary.potentially_at_risk_slos_count} / {impact.summary.associated_slos_count}
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
                {/* Direct & Inferred Downstream */}
                <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
                  <div className="space-y-1">
                    <h3 className="text-sm font-bold">
                      {t('سرویس‌های مصرف‌کننده (مستقیم در برابر استنتاج‌شده)', 'Downstream Blast Radius')}
                    </h3>
                    <p className="text-[11px] text-[var(--text-muted)]">
                      {t(
                        'وضعیت سلامت هر سرویس مصرف‌کننده تنها بر اساس پایش واقعی خود آن سرویس نمایش داده می‌شود و هرگز به صورت خودکار خراب فرض نمی‌شود.',
                        'Each downstream service reports its own real observed health alongside topological dependency risk.'
                      )}
                    </p>
                  </div>

                  <div className="space-y-2">
                    <h4 className="font-bold text-[11px] uppercase tracking-wider text-[var(--text-muted)]">
                      {t('وابستگان مستقیم (Direct)', 'Direct Dependents')} ({impact.direct_dependents.length})
                    </h4>
                    {impact.direct_dependents.length === 0 ? (
                      <p className="text-[var(--text-muted)]">{t('وابسته مستقیمی وجود ندارد.', 'No direct dependents.')}</p>
                    ) : (
                      <div className="space-y-2">
                        {impact.direct_dependents.map((item) => (
                          <div
                            key={item.service_id}
                            className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <button
                                type="button"
                                onClick={() => setSelectedServiceId(item.service_id)}
                                className="font-bold hover:underline cursor-pointer text-start"
                              >
                                {item.service_name}
                              </button>
                              <span className={`font-mono font-bold text-[11px] ${HEALTH_META[item.observed_health_status].textClass}`}>
                                {HEALTH_META[item.observed_health_status].label}
                              </span>
                            </div>
                            <p className="text-[11px] text-[var(--text-secondary)]">
                              {item.dependency_type} · {item.protocol} ·{' '}
                              {item.confirmed_degraded
                                ? t('اختلال تاییدشده در پایش', 'Confirmed telemetry degradation')
                                : t('در معرض ریسک وابستگی (پایش خود سرویس)', 'Exposed via dependency (own monitoring status)')}
                            </p>
                            {item.paths[0] && (
                              <p className="font-mono text-[10px] text-[var(--text-muted)]">
                                {item.paths[0].map((p) => p.service_slug).join(' → ')}
                              </p>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
                    <h4 className="font-bold text-[11px] uppercase tracking-wider text-[var(--text-muted)]">
                      {t('مصرف‌کنندگان غیرمستقیم استنتاج‌شده (Inferred Potential)', 'Inferred Potential Transitive Downstream')} ({impact.inferred_potential_downstream.length})
                    </h4>
                    {impact.inferred_potential_downstream.length === 0 ? (
                      <p className="text-[var(--text-muted)]">{t('مصرف‌کننده چندمرحله‌ای یافت نشد.', 'No transitive downstream dependents.')}</p>
                    ) : (
                      <div className="space-y-2">
                        {impact.inferred_potential_downstream.map((item) => (
                          <div
                            key={item.service_id}
                            className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <button
                                type="button"
                                onClick={() => setSelectedServiceId(item.service_id)}
                                className="font-bold hover:underline cursor-pointer text-start"
                              >
                                {item.service_name} ({item.hop_distance} hops)
                              </button>
                              <span className={`font-mono font-bold text-[11px] ${HEALTH_META[item.observed_health_status].textClass}`}>
                                {HEALTH_META[item.observed_health_status].label}
                              </span>
                            </div>
                            <p className="text-[11px] text-[var(--text-secondary)]">
                              {item.potential_impact_reason}
                            </p>
                            {item.paths[0] && (
                              <p className="font-mono text-[10px] text-[var(--text-muted)]">
                                {item.paths[0].map((p) => p.service_slug).join(' → ')}
                              </p>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>

                {/* Upstream, Related Incidents & Associated SLOs */}
                <div className="space-y-4">
                  <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                    <h3 className="text-sm font-bold">
                      {t('وابستگی‌های بالادستی (علل ریشه‌ای احتمالی)', 'Upstream Dependencies')} ({impact.upstream_dependencies.length})
                    </h3>
                    {impact.upstream_dependencies.length === 0 ? (
                      <p className="text-[var(--text-muted)]">{t('وابستگی بالادستی ثبت نشده است.', 'No upstream dependencies.')}</p>
                    ) : (
                      <div className="space-y-2">
                        {impact.upstream_dependencies.map((up) => (
                          <div
                            key={up.service_id}
                            className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2"
                          >
                            <div>
                              <button
                                type="button"
                                onClick={() => setSelectedServiceId(up.service_id)}
                                className="font-bold hover:underline cursor-pointer"
                              >
                                {up.service_name}
                              </button>
                              <p className="text-[11px] text-[var(--text-muted)] font-mono">
                                {up.relationship_tier} · {up.dependency_type}/{up.protocol}
                              </p>
                            </div>
                            <span className={`font-mono font-bold text-[11px] ${HEALTH_META[up.observed_health_status].textClass}`}>
                              {HEALTH_META[up.observed_health_status].label}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                    <h3 className="text-sm font-bold">
                      {t('رخدادهای فعال مرتبط و SLOهای متاثر', 'Related Active Incidents & Associated SLOs')}
                    </h3>
                    {impact.related_incidents.length > 0 && (
                      <div className="space-y-1.5">
                        <span className="font-bold text-[11px] text-[var(--text-muted)] block">
                          {t('رخدادهای فعال:', 'Active Incidents:')}
                        </span>
                        {impact.related_incidents.map((inc) => (
                          <div
                            key={inc.id}
                            className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2"
                          >
                            <div className="min-w-0">
                              <p className="font-semibold truncate">{inc.title}</p>
                              <p className="text-[11px] font-mono text-[var(--text-muted)]">
                                {inc.service_name} · {inc.severity.toUpperCase()} · {inc.impact_role}
                              </p>
                            </div>
                            <Link
                              to={`/org/${orgSlug}/incidents/${inc.id}`}
                              className="text-[11px] font-semibold underline whitespace-nowrap"
                            >
                              {t('مشاهده', 'Open')}
                            </Link>
                          </div>
                        ))}
                      </div>
                    )}

                    {impact.associated_slos.length > 0 ? (
                      <div className="space-y-1.5 pt-2 border-t border-[var(--border-subtle)]">
                        <span className="font-bold text-[11px] text-[var(--text-muted)] block">
                          {t('SLOهای مرتبط:', 'Associated SLOs:')}
                        </span>
                        {impact.associated_slos.map((slo) => (
                          <div
                            key={slo.id}
                            className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2"
                          >
                            <div className="min-w-0">
                              <p className="font-semibold truncate">{slo.name}</p>
                              <p className="text-[11px] font-mono text-[var(--text-muted)]">
                                {slo.service_name} · {slo.current_data_status}
                                {slo.potentially_at_risk ? ' · POTENTIALLY AT RISK' : ''}
                              </p>
                            </div>
                            <Link
                              to={`/org/${orgSlug}/slos`}
                              className="text-[11px] font-semibold underline whitespace-nowrap"
                            >
                              SLOs
                            </Link>
                          </div>
                        ))}
                      </div>
                    ) : (
                      impact.related_incidents.length === 0 && (
                        <p className="text-[var(--text-muted)]">
                          {t('رخداد فعال یا SLO مرتبطی در این زنجیره ثبت نشده است.', 'No active incidents or SLOs found in this impact scope.')}
                        </p>
                      )
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 2: SERVICE INSPECTOR */}
      {activeTab === 'inspector' && (
        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 text-xs">
          {!selectedNode ? (
            <p className="text-[var(--text-muted)]">
              {t('روی یکی از سرویس‌ها در گراف کلیک کنید.', 'Click a service node in the topology graph to inspect its edges.')}
            </p>
          ) : (
            <>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="text-base font-bold">{selectedNode.name}</h3>
                  <p className="font-mono text-[11px] text-[var(--text-muted)]">
                    {selectedNode.slug} · {selectedNode.service_type} · {selectedNode.criticality}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <span className={`font-mono font-bold ${HEALTH_META[selectedNode.health_status].textClass}`}>
                    {HEALTH_META[selectedNode.health_status].label}
                  </span>
                  <Link
                    to={`/org/${orgSlug}/services`}
                    className="px-2.5 py-1 rounded border border-[var(--border-subtle)] font-semibold"
                  >
                    {t('مدیریت سرویس', 'Services')}
                  </Link>
                </div>
              </div>

              <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                <span className="font-bold block mb-1">{t('دلایل وضعیت سلامت:', 'Observed Health Signals:')}</span>
                <ul className="list-disc list-inside space-y-0.5 text-[var(--text-secondary)]">
                  {selectedNode.health_reasons.map((reason, idx) => (
                    <li key={idx}>{reason}</li>
                  ))}
                </ul>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="space-y-2">
                  <h4 className="font-bold">
                    {t('وابستگی‌های خروجی (Upstream)', 'Depends On (Upstream)')} ({selectedOutgoing.length})
                  </h4>
                  {selectedOutgoing.length === 0 ? (
                    <p className="text-[var(--text-muted)]">—</p>
                  ) : (
                    selectedOutgoing.map((dep) => (
                      <div
                        key={dep.id}
                        className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2"
                      >
                        <div>
                          <p className="font-semibold">{dep.target_service_name}</p>
                          <p className="text-[11px] font-mono text-[var(--text-muted)]">
                            {dep.dependency_type} · {dep.protocol} · {dep.source_mode} · {dep.status}
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => void handleOpenHistory(dep)}
                          className="text-[11px] underline cursor-pointer"
                        >
                          History
                        </button>
                      </div>
                    ))
                  )}
                </div>

                <div className="space-y-2">
                  <h4 className="font-bold">
                    {t('سرویس‌های مصرف‌کننده (Downstream)', 'Consumed By (Downstream)')} ({selectedIncoming.length})
                  </h4>
                  {selectedIncoming.length === 0 ? (
                    <p className="text-[var(--text-muted)]">—</p>
                  ) : (
                    selectedIncoming.map((dep) => (
                      <div
                        key={dep.id}
                        className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2"
                      >
                        <div>
                          <p className="font-semibold">{dep.source_service_name}</p>
                          <p className="text-[11px] font-mono text-[var(--text-muted)]">
                            {dep.dependency_type} · {dep.protocol} · {dep.source_mode} · {dep.status}
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => void handleOpenHistory(dep)}
                          className="text-[11px] underline cursor-pointer"
                        >
                          History
                        </button>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 3: OBSERVED TELEMETRY DISCOVERY */}
      {activeTab === 'observed' && (
        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-bold">
                {t('کشف وابستگی‌های واقعی از تله‌متری', 'Telemetry-Observed Dependency Discovery')}
              </h3>
              <p className="text-[11px] text-[var(--text-muted)]">
                {t(
                  'تنها یال‌هایی که با کلیدهای تله‌متری واقعی و حداقل ۳ رویداد تایید شده‌اند پیشنهاد می‌شوند؛ هیچ وابستگی فرضی ساخته نمی‌شود و تنظیمات دستی هرگز بازنویسی نمی‌گردند.',
                  'Only pairs backed by real ingested telemetry attributes (min 3 events) qualify. Unverified traffic is kept separate and manual configuration is never overwritten.'
                )}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={observedLoading}
                onClick={() => void handleScanObserved()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold cursor-pointer"
              >
                <Radar className="w-3.5 h-3.5" />
                <span>{t('اسکن مجدد تله‌متری', 'Rescan Telemetry')}</span>
              </button>
              {canCreate && observedScan && observedScan.candidates.length > 0 && (
                <button
                  type="button"
                  disabled={busyAction}
                  onClick={() => void handleSyncObserved(null)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  <span>{t('ثبت همه موارد تاییدشده', 'Promote All Verified')}</span>
                </button>
              )}
            </div>
          </div>

          {observedLoading ? (
            <p className="text-[var(--text-muted)]">{t('در حال تحلیل رویدادهای تله‌متری...', 'Scanning telemetry logs...')}</p>
          ) : !observedScan ? null : (
            <div className="space-y-4">
              <div className="flex flex-wrap gap-4 font-mono text-[11px] text-[var(--text-secondary)]">
                <span>Events Scanned: {observedScan.telemetry_events_scanned}</span>
                <span>Verified Candidates: {observedScan.candidates.length}</span>
                <span>Insufficient Evidence: {observedScan.insufficient_evidence.length}</span>
              </div>

              {observedScan.candidates.length === 0 ? (
                <div className="p-4 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--text-muted)]">
                  {t(
                    'در بازه ۷ روز گذشته هیچ شواهد کافی تله‌متری (با ویژگی‌های peer.service / target_service / rpc.service) برای کشف یال جدید یافت نشد.',
                    'No telemetry pairs with sufficient verified evidence were detected in the last 7 days.'
                  )}
                </div>
              ) : (
                <div className="space-y-2">
                  {observedScan.candidates.map((cand) => (
                    <div
                      key={`${cand.source_service_id}-${cand.target_service_id}`}
                      className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3"
                    >
                      <div className="space-y-1">
                        <p className="font-bold">
                          {cand.source_service_name} → {cand.target_service_name}
                        </p>
                        <p className="font-mono text-[11px] text-[var(--text-muted)]">
                          Samples: {cand.sample_count} · Confidence: {Math.round(cand.confidence * 100)}% ·
                          Protocol: {cand.inferred_protocol} · Keys: {cand.matched_attribute_keys.join(', ')}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        {cand.existing_source_mode === 'manual' ? (
                          <span className="font-mono text-[11px] text-amber-600">
                            Manual config preserved
                          </span>
                        ) : cand.would_create_cycle ? (
                          <span className="font-mono text-[11px] text-rose-600">
                            Blocked (cycle)
                          </span>
                        ) : canCreate ? (
                          <button
                            type="button"
                            disabled={busyAction}
                            onClick={() =>
                              void handleSyncObserved([
                                {
                                  source_service_id: cand.source_service_id,
                                  target_service_id: cand.target_service_id,
                                },
                              ])
                            }
                            className="px-3 py-1 rounded-lg bg-emerald-600 text-white font-semibold cursor-pointer disabled:opacity-50"
                          >
                            {cand.existing_dependency_id
                              ? t('بروزرسانی شواهد', 'Refresh Observed')
                              : t('تایید و ثبت یال', 'Promote Edge')}
                          </button>
                        ) : null}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {observedScan.insufficient_evidence.length > 0 && (
                <div className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
                  <h4 className="font-bold text-[11px] text-[var(--text-muted)]">
                    {t('موارد با شواهد ناکافی (زیر آستانه حداقل نمونه):', 'Insufficient Evidence (Not Promoted):')}
                  </h4>
                  {observedScan.insufficient_evidence.map((cand) => (
                    <div
                      key={`insuf-${cand.source_service_id}-${cand.target_service_id}`}
                      className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-secondary)]"
                    >
                      {cand.source_service_slug} → {cand.target_service_slug} ({cand.sample_count}/
                      {observedScan.min_evidence_count} samples)
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* TAB 4: ALL DEPENDENCIES TABLE */}
      {activeTab === 'edges' && (
        <div className="rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] overflow-hidden text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            <span className="font-bold">
              {t('فهرست وابستگی‌های سازمان', 'Organization Dependencies')} ({dependencies.length})
            </span>
            <select
              aria-label="Filter status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as DependencyStatus | '')}
              className="px-2.5 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs"
            >
              <option value="">{t('همه وضعیت‌ها', 'All Statuses')}</option>
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
              {includeArchived && <option value="archived">Archived</option>}
            </select>
          </div>

          {dependencies.length === 0 ? (
            <div className="p-8 text-center text-[var(--text-muted)]">
              {t('وابستگی مطابقی یافت نشد.', 'No dependencies match current filters.')}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-[var(--bg-surface)] text-[11px] text-[var(--text-muted)] border-b border-[var(--border-subtle)]">
                  <tr>
                    <th className="text-start px-3 py-2.5 font-semibold">Consumer → Target</th>
                    <th className="text-start px-3 py-2.5 font-semibold">Type / Protocol</th>
                    <th className="text-start px-3 py-2.5 font-semibold">Source</th>
                    <th className="text-start px-3 py-2.5 font-semibold">Status</th>
                    <th className="text-end px-3 py-2.5 font-semibold">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {dependencies.map((dep) => (
                    <tr key={dep.id}>
                      <td className="px-3 py-2.5">
                        <p className="font-bold">
                          {dep.source_service_name} → {dep.target_service_name}
                        </p>
                        {dep.description && (
                          <p className="text-[11px] text-[var(--text-muted)]">{dep.description}</p>
                        )}
                      </td>
                      <td className="px-3 py-2.5 font-mono">
                        {dep.dependency_type} · {dep.protocol}
                      </td>
                      <td className="px-3 py-2.5 font-mono">
                        {dep.source_mode}
                        {dep.observed_confidence !== null
                          ? ` (${Math.round(dep.observed_confidence * 100)}%)`
                          : ''}
                      </td>
                      <td className="px-3 py-2.5 font-mono font-semibold">{dep.status.toUpperCase()}</td>
                      <td className="px-3 py-2.5 text-end">
                        <div className="inline-flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => void handleOpenHistory(dep)}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded border border-[var(--border-subtle)] cursor-pointer"
                          >
                            <History className="w-3 h-3" />
                            <span>History</span>
                          </button>
                          {canUpdate && dep.status !== 'archived' && (
                            <>
                              <button
                                type="button"
                                onClick={() => openEditModal(dep)}
                                className="inline-flex items-center gap-1 px-2 py-1 rounded border border-[var(--border-subtle)] cursor-pointer"
                              >
                                <Edit3 className="w-3 h-3" />
                                <span>Edit</span>
                              </button>
                              <button
                                type="button"
                                disabled={busyAction}
                                onClick={() => void handleToggleEdgeStatus(dep)}
                                className="px-2 py-1 rounded border border-[var(--border-subtle)] cursor-pointer"
                              >
                                {dep.status === 'active' ? 'Deactivate' : 'Activate'}
                              </button>
                            </>
                          )}
                          {canArchive && dep.status !== 'archived' && (
                            <button
                              type="button"
                              onClick={() => setArchiveTarget(dep)}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded border border-rose-500/40 text-rose-700 dark:text-rose-300 cursor-pointer"
                            >
                              <Archive className="w-3 h-3" />
                              <span>Archive</span>
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Create / Edit Dependency Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={
          editTarget
            ? t('ویرایش وابستگی سرویس', 'Edit Service Dependency')
            : t('ثبت وابستگی دستی جدید', 'Create Manual Service Dependency')
        }
        maxWidth="md"
      >
        <form onSubmit={handleSaveDependency} className="space-y-3 text-xs">
          {!editTarget && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <label className="space-y-1 block">
                <span className="font-bold">{t('سرویس مصرف‌کننده (Source)', 'Consumer Service (Source)')}</span>
                <select
                  required
                  value={formSourceId}
                  onChange={(e) => setFormSourceId(e.target.value)}
                  className="w-full px-2.5 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
                >
                  {services
                    .filter((s) => s.lifecycle_status !== 'archived')
                    .map((svc) => (
                      <option key={svc.id} value={svc.id}>
                        {svc.name}
                      </option>
                    ))}
                </select>
              </label>

              <label className="space-y-1 block">
                <span className="font-bold">{t('سرویس وابسته‌شده (Target)', 'Upstream Target Service')}</span>
                <select
                  required
                  value={formTargetId}
                  onChange={(e) => setFormTargetId(e.target.value)}
                  className="w-full px-2.5 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
                >
                  {services
                    .filter((s) => s.lifecycle_status !== 'archived' && s.id !== formSourceId)
                    .map((svc) => (
                      <option key={svc.id} value={svc.id}>
                        {svc.name}
                      </option>
                    ))}
                </select>
              </label>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <label className="space-y-1 block">
              <span className="font-bold">{t('نوع وابستگی', 'Dependency Type')}</span>
              <select
                value={formType}
                onChange={(e) => setFormType(e.target.value as DependencyType)}
                className="w-full px-2.5 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
              >
                <option value="hard">Hard (Blocking)</option>
                <option value="soft">Soft (Graceful)</option>
                <option value="async">Async (Queue/Event)</option>
              </select>
            </label>

            <label className="space-y-1 block">
              <span className="font-bold">{t('پروتکل', 'Protocol')}</span>
              <select
                value={formProtocol}
                onChange={(e) => setFormProtocol(e.target.value as DependencyProtocol)}
                className="w-full px-2.5 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
              >
                {PROTOCOL_OPTIONS.map((p) => (
                  <option key={p} value={p}>
                    {p.toUpperCase()}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 block">
              <span className="font-bold">{t('وضعیت', 'Status')}</span>
              <select
                value={formStatus}
                onChange={(e) => setFormStatus(e.target.value as 'active' | 'inactive')}
                className="w-full px-2.5 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
              >
                <option value="active">Active</option>
                <option value="inactive">Inactive</option>
              </select>
            </label>
          </div>

          <label className="space-y-1 block">
            <span className="font-bold">{t('توضیحات', 'Description')}</span>
            <input
              type="text"
              value={formDescription}
              onChange={(e) => setFormDescription(e.target.value)}
              placeholder={t('مثلاً: فراخوانی پردازش پرداخت با timeout سه ثانیه', 'e.g., Synchronous payment capture RPC with 3s timeout')}
              className="w-full px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
            />
          </label>

          <label className="space-y-1 block">
            <span className="font-bold">{t('فراداده فنی (JSON بدون محرمانه‌ها)', 'Technical Metadata (Non-secret JSON)')}</span>
            <textarea
              rows={3}
              value={formMetadataText}
              onChange={(e) => setFormMetadataText(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-mono text-[11px]"
            />
          </label>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="px-4 py-2 rounded-lg border border-[var(--border-subtle)] font-semibold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={busyAction}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {editTarget ? t('ذخیره تغییرات', 'Save Changes') : t('ثبت وابستگی', 'Create Dependency')}
            </button>
          </div>
        </form>
      </Modal>

      {/* Dependency History Modal */}
      <Modal
        open={Boolean(historyTarget)}
        onClose={() => setHistoryTarget(null)}
        title={
          historyTarget
            ? `${historyTarget.source_service_name} → ${historyTarget.target_service_name}`
            : 'Dependency History'
        }
        maxWidth="lg"
      >
        <div className="space-y-3 text-xs">
          {historyLoading ? (
            <p className="text-[var(--text-muted)]">{t('در حال بارگذاری تاریخچه...', 'Loading dependency history...')}</p>
          ) : historyEntries.length === 0 ? (
            <p className="text-[var(--text-muted)]">{t('تاریخچه‌ای یافت نشد.', 'No history entries recorded.')}</p>
          ) : (
            <div className="space-y-2 max-h-96 overflow-y-auto">
              {historyEntries.map((entry) => (
                <div
                  key={entry.id}
                  className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-bold text-emerald-700 dark:text-emerald-300">
                      {entry.action.toUpperCase()}
                    </span>
                    <span className="font-mono text-[11px] text-[var(--text-muted)]">
                      {new Date(entry.created_at).toLocaleString()}
                    </span>
                  </div>
                  <p>{entry.summary}</p>
                  {entry.actor_email && (
                    <span className="font-mono text-[10px] text-[var(--text-muted)] block">
                      {entry.actor_email}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </Modal>

      {/* Archive Confirmation */}
      <ConfirmDialog
        open={Boolean(archiveTarget)}
        onClose={() => setArchiveTarget(null)}
        onConfirm={() => void handleArchiveDependency()}
        tone="danger"
        title={t('بایگانی وابستگی سرویس', 'Archive Service Dependency?')}
        description={
          archiveTarget
            ? t(
                `وابستگی ${archiveTarget.source_service_name} به ${archiveTarget.target_service_name} بایگانی می‌شود و در محاسبات اثرگذاری لحاظ نخواهد شد، اما تاریخچه آن حفظ می‌گردد.`,
                `Archiving ${archiveTarget.source_service_name} -> ${archiveTarget.target_service_name} removes it from active impact analysis while preserving full append-only history.`
              )
            : ''
        }
        confirmLabel={t('بایگانی', 'Archive')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
    </div>
  );
};
