/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  Link2,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Server,
} from 'lucide-react';
import { useParams } from 'react-router-dom';
import { DataModeToggle, LiveBackendErrorGate } from '../../components/common/LiveBackendControls';
import { ConfirmDialog } from '../../components/ui/ConfirmDialog';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { EmptyState } from '../../components/ui/EmptyState';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge, type BadgeTone } from '../../components/ui/StatusBadge';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';
import {
  type AssetCreatePayload,
  type AssetCriticality,
  type AssetDataClassification,
  type AssetDto,
  type AssetLifecycleStatus,
  type AssetRelationshipDto,
  createAsset,
  createAssetRelationship,
  listAssetRelationships,
  listAssets,
  transitionAssetLifecycle,
  updateAsset,
} from '../../services/assetsApiService';
import {
  CANONICAL_MODULE_LABELS,
  CANONICAL_MODULES,
  type CanonicalModuleId,
  EnterpriseApiError,
} from '../../services/enterpriseApiClient';

const ASSET_TYPES = [
  'application',
  'service_component',
  'server',
  'vm',
  'container',
  'hardware',
  'database_instance',
  'network_device',
  'firewall',
  'load_balancer',
  'storage_array',
  'backup_system',
  'security_appliance',
  'endpoint',
  'other',
] as const;

const LIFECYCLE_STATUSES: AssetLifecycleStatus[] = [
  'planned',
  'active',
  'maintenance',
  'deprecated',
  'retired',
  'decommissioned',
];

const CRITICALITY_TONE: Record<AssetCriticality, BadgeTone> = {
  tier_1_critical: 'critical',
  tier_2_core: 'warning',
  tier_3_supporting: 'neutral',
};

const CLASSIFICATION_TONE: Record<AssetDataClassification, BadgeTone> = {
  public: 'neutral',
  internal: 'info',
  confidential: 'warning',
  restricted: 'critical',
};

const LIFECYCLE_TONE: Record<AssetLifecycleStatus, BadgeTone> = {
  planned: 'info',
  active: 'success',
  maintenance: 'warning',
  deprecated: 'warning',
  retired: 'neutral',
  decommissioned: 'critical',
};

const RELATION_TYPES = [
  'depends_on',
  'runs_on',
  'hosted_in',
  'connects_to',
  'backed_up_by',
  'protected_by',
  'manages',
] as const;

interface DemoAssetRow {
  id: string;
  name: string;
  asset_type: string;
  canonical_module: CanonicalModuleId;
  hostname: string;
  primary_ip: string;
  criticality: AssetCriticality;
  data_classification: AssetDataClassification;
  contains_personal_data: boolean;
  lifecycle_status: AssetLifecycleStatus;
}

const DEMO_SAMPLE_ASSETS: DemoAssetRow[] = [
  {
    id: 'demo-asset-1',
    name: 'payments-api-prod-01',
    asset_type: 'application',
    canonical_module: 'software',
    hostname: 'pay-api-01.demo.internal',
    primary_ip: '10.10.2.14',
    criticality: 'tier_1_critical',
    data_classification: 'restricted',
    contains_personal_data: true,
    lifecycle_status: 'active',
  },
  {
    id: 'demo-asset-2',
    name: 'rack-a3-chassis-node-04',
    asset_type: 'hardware',
    canonical_module: 'infrastructure',
    hostname: 'hw-a3-04.demo.internal',
    primary_ip: '10.10.10.4',
    criticality: 'tier_2_core',
    data_classification: 'internal',
    contains_personal_data: false,
    lifecycle_status: 'active',
  },
  {
    id: 'demo-asset-3',
    name: 'pg-primary-orders',
    asset_type: 'database_instance',
    canonical_module: 'database',
    hostname: 'pg-orders-01.demo.internal',
    primary_ip: '10.10.20.8',
    criticality: 'tier_1_critical',
    data_classification: 'restricted',
    contains_personal_data: true,
    lifecycle_status: 'active',
  },
  {
    id: 'demo-asset-4',
    name: 'edge-waf-gateway-01',
    asset_type: 'firewall',
    canonical_module: 'security',
    hostname: 'waf-01.demo.internal',
    primary_ip: '10.10.1.2',
    criticality: 'tier_1_critical',
    data_classification: 'confidential',
    contains_personal_data: false,
    lifecycle_status: 'active',
  },
];

export const OrgAssetsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { organizations } = usePlatformStore();
  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const activeOrgSlug = orgSlug || org.slug;

  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const seqRef = useRef(0);
  const [assets, setAssets] = useState<AssetDto[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [search, setSearch] = useState('');
  const [moduleFilter, setModuleFilter] = useState('');
  const [lifecycleFilter, setLifecycleFilter] = useState('');
  const [piiOnly, setPiiOnly] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [editingAsset, setEditingAsset] = useState<AssetDto | null>(null);
  const [selectedAsset, setSelectedAsset] = useState<AssetDto | null>(null);
  const [relationships, setRelationships] = useState<AssetRelationshipDto[]>([]);
  const [relLoading, setRelLoading] = useState(false);
  const [relTargetId, setRelTargetId] = useState('');
  const [relType, setRelType] = useState<string>('depends_on');
  const [pendingLifecycle, setPendingLifecycle] = useState<{
    asset: AssetDto;
    status: AssetLifecycleStatus;
  } | null>(null);

  const [formName, setFormName] = useState('');
  const [formType, setFormType] = useState('server');
  const [formModule, setFormModule] = useState<CanonicalModuleId>('infrastructure');
  const [formHostname, setFormHostname] = useState('');
  const [formIp, setFormIp] = useState('');
  const [formCriticality, setFormCriticality] = useState<AssetCriticality>('tier_2_core');
  const [formClassification, setFormClassification] =
    useState<AssetDataClassification>('internal');
  const [formPii, setFormPii] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const loadAssets = useCallback(async () => {
    if (dataSourceMode !== 'api') return;
    const seq = ++seqRef.current;
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const res = await listAssets(
        activeOrgSlug,
        {
          page,
          page_size: 20,
          search: search.trim() || undefined,
          canonical_module: moduleFilter || undefined,
          lifecycle_status: lifecycleFilter || undefined,
          contains_personal_data: piiOnly ? true : undefined,
        },
        clientOptions
      );
      if (seq !== seqRef.current) return;
      setAssets(res.results || []);
      setTotalCount(res.count ?? (res.results?.length || 0));
    } catch (err) {
      if (seq !== seqRef.current) return;
      if (err instanceof EnterpriseApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorStatus(0);
        setErrorMessage(err instanceof Error ? err.message : 'Failed to load assets.');
      }
      setAssets([]);
      setTotalCount(0);
    } finally {
      if (seq === seqRef.current) setLoading(false);
    }
  }, [clientOptions, dataSourceMode, lifecycleFilter, moduleFilter, activeOrgSlug, page, piiOnly, search]);

  useEffect(() => {
    void loadAssets();
  }, [loadAssets]);

  const loadRelationships = useCallback(
    async (assetId: string) => {
      if (dataSourceMode !== 'api') return;
      setRelLoading(true);
      try {
        const res = await listAssetRelationships(activeOrgSlug, assetId, clientOptions);
        setRelationships(res.results || []);
      } catch (err) {
        pushToast(
          err instanceof Error ? err.message : t('خطا در دریافت روابط دارایی.', 'Failed to load asset relationships.'),
          'error'
        );
      } finally {
        setRelLoading(false);
      }
    },
    [clientOptions, dataSourceMode, activeOrgSlug, pushToast, t]
  );

  useEffect(() => {
    if (selectedAsset) {
      void loadRelationships(selectedAsset.id);
    } else {
      setRelationships([]);
    }
  }, [loadRelationships, selectedAsset]);

  const openCreateModal = () => {
    setEditingAsset(null);
    setFormName('');
    setFormType('server');
    setFormModule('infrastructure');
    setFormHostname('');
    setFormIp('');
    setFormCriticality('tier_2_core');
    setFormClassification('internal');
    setFormPii(false);
    setFormError(null);
    setCreateOpen(true);
  };

  const openEditModal = (asset: AssetDto) => {
    setEditingAsset(asset);
    setFormName(asset.name);
    setFormType(asset.asset_type);
    setFormModule(asset.canonical_module);
    setFormHostname(asset.hostname || '');
    setFormIp(asset.primary_ip || '');
    setFormCriticality(asset.criticality);
    setFormClassification(asset.data_classification);
    setFormPii(asset.contains_personal_data);
    setFormError(null);
    setCreateOpen(true);
  };

  const handleSaveAsset = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formName.trim()) {
      setFormError(t('نام دارایی الزامی است.', 'Asset name is required.'));
      return;
    }
    setSubmitting(true);
    setFormError(null);
    try {
      if (editingAsset) {
        const updated = await updateAsset(
          activeOrgSlug,
          editingAsset.id,
          {
            name: formName.trim(),
            hostname: formHostname.trim(),
            primary_ip: formIp.trim() || null,
            criticality: formCriticality,
            data_classification: formClassification,
            contains_personal_data: formPii,
          },
          clientOptions
        );
        pushToast(t('دارایی به‌روزرسانی شد.', 'Asset updated.'), 'success');
        if (selectedAsset?.id === updated.id) setSelectedAsset(updated);
      } else {
        const payload: AssetCreatePayload = {
          name: formName.trim(),
          asset_type: formType,
          canonical_module: formModule,
          hostname: formHostname.trim(),
          primary_ip: formIp.trim() || null,
          criticality: formCriticality,
          data_classification: formClassification,
          contains_personal_data: formPii,
        };
        await createAsset(activeOrgSlug, payload, clientOptions);
        pushToast(t('دارایی جدید ثبت شد.', 'Asset created.'), 'success');
      }
      setCreateOpen(false);
      await loadAssets();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Failed to save asset.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmLifecycle = async () => {
    if (!pendingLifecycle) return;
    try {
      const updated = await transitionAssetLifecycle(
        activeOrgSlug,
        pendingLifecycle.asset.id,
        pendingLifecycle.status,
        clientOptions
      );
      pushToast(
        t('وضعیت چرخه عمر دارایی به‌روزرسانی شد.', 'Asset lifecycle status updated.'),
        'success'
      );
      if (selectedAsset?.id === updated.id) setSelectedAsset(updated);
      await loadAssets();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Lifecycle transition failed.', 'error');
    } finally {
      setPendingLifecycle(null);
    }
  };

  const handleAddRelationship = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedAsset || !relTargetId) return;
    try {
      await createAssetRelationship(
        activeOrgSlug,
        selectedAsset.id,
        { target_asset_id: relTargetId, relation_type: relType },
        clientOptions
      );
      setRelTargetId('');
      pushToast(t('رابطه دارایی ثبت شد.', 'Asset relationship created.'), 'success');
      await loadRelationships(selectedAsset.id);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to add relationship.', 'error');
    }
  };

  const filteredDemoAssets = useMemo(
    () =>
      DEMO_SAMPLE_ASSETS.filter((a) => {
        if (moduleFilter && a.canonical_module !== moduleFilter) return false;
        if (lifecycleFilter && a.lifecycle_status !== lifecycleFilter) return false;
        if (piiOnly && !a.contains_personal_data) return false;
        if (search.trim()) {
          const q = search.toLowerCase();
          return (
            a.name.toLowerCase().includes(q) ||
            a.hostname.toLowerCase().includes(q) ||
            a.asset_type.toLowerCase().includes(q)
          );
        }
        return true;
      }),
    [lifecycleFilter, moduleFilter, piiOnly, search]
  );

  const totalPages = Math.max(1, Math.ceil(totalCount / 20));

  return (
    <div className="space-y-6 animate-fadeIn">
      <PageHeader
        eyebrow={t('موجودی پیکربندی و دارایی‌ها', 'Configuration & Asset Inventory')}
        title={t('مدیریت دارایی‌ها (CMDB)', 'Asset Management')}
        subtitle={t(
          'دارایی‌ها فقط در ۶ ماژول رسمی دسته‌بندی می‌شوند. سخت‌افزار زیرمجموعه Infrastructure است.',
          'Assets strictly map to the 6 canonical monitoring modules. Hardware belongs under Infrastructure.'
        )}
        actions={
          <>
            <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />
            {dataSourceMode === 'api' && (
              <>
                <button
                  type="button"
                  onClick={() => void loadAssets()}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold hover:border-emerald-500 transition cursor-pointer"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  <span>{t('بروزرسانی', 'Refresh')}</span>
                </button>
                <button
                  type="button"
                  onClick={openCreateModal}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold transition cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>{t('ثبت دارایی', 'Register Asset')}</span>
                </button>
              </>
            )}
          </>
        }
      />

      {dataSourceMode === 'demo' && (
        <DemoNotice
          text={t(
            'حالت محیط دمو فعال است. داده‌های زیر فقط نمونه نمایشی هستند و به API واقعی بکند متصل نیستند.',
            'Demo Sandbox active. Entries below are illustrative fixtures only and are isolated from the live backend API.'
          )}
        />
      )}

      {/* Filter Bar */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 text-[var(--text-muted)] absolute top-1/2 -translate-y-1/2 start-3" />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder={t('جستجوی نام، هاست یا IP...', 'Search name, hostname, or IP...')}
            className="w-full ps-9 pe-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs focus:outline-none focus:border-emerald-500"
          />
        </div>
        <select
          aria-label={t('فیلتر ماژول', 'Filter canonical module')}
          value={moduleFilter}
          onChange={(e) => {
            setModuleFilter(e.target.value);
            setPage(1);
          }}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
        >
          <option value="">{t('همه ۶ ماژول رسمی', 'All 6 Canonical Modules')}</option>
          {CANONICAL_MODULES.map((mod) => (
            <option key={mod} value={mod}>
              {CANONICAL_MODULE_LABELS[mod][lang]}
            </option>
          ))}
        </select>
        <select
          aria-label={t('فیلتر چرخه عمر', 'Filter lifecycle status')}
          value={lifecycleFilter}
          onChange={(e) => {
            setLifecycleFilter(e.target.value);
            setPage(1);
          }}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
        >
          <option value="">{t('همه وضعیت‌ها', 'All Lifecycle States')}</option>
          {LIFECYCLE_STATUSES.map((st) => (
            <option key={st} value={st}>
              {st}
            </option>
          ))}
        </select>
        <label className="inline-flex items-center gap-2 text-xs text-[var(--text-secondary)] cursor-pointer select-none">
          <input
            type="checkbox"
            checked={piiOnly}
            onChange={(e) => {
              setPiiOnly(e.target.checked);
              setPage(1);
            }}
            className="accent-emerald-600"
          />
          <span>{t('فقط حاوی داده شخصی', 'Personal Data Only')}</span>
        </label>
      </div>

      {/* Live Error Gate */}
      {dataSourceMode === 'api' && errorMessage && (
        <LiveBackendErrorGate
          errorStatus={errorStatus}
          errorMessage={errorMessage}
          onAuthenticated={() => void loadAssets()}
          onRetry={() => void loadAssets()}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      )}

      {/* Demo Table */}
      {dataSourceMode === 'demo' && (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-[var(--bg-surface)] border-b border-[var(--border-subtle)] text-[var(--text-muted)] text-[11px] uppercase">
                <tr>
                  <th className="text-start px-4 py-3">{t('نام دارایی', 'Asset')}</th>
                  <th className="text-start px-4 py-3">{t('ماژول', 'Canonical Module')}</th>
                  <th className="text-start px-4 py-3">{t('نوع', 'Type')}</th>
                  <th className="text-start px-4 py-3">{t('حساسیت', 'Criticality')}</th>
                  <th className="text-start px-4 py-3">{t('طبقه‌بندی', 'Classification')}</th>
                  <th className="text-start px-4 py-3">{t('وضعیت', 'Lifecycle')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {filteredDemoAssets.map((row) => (
                  <tr key={row.id} className="hover:bg-[var(--bg-surface)]/60">
                    <td className="px-4 py-3">
                      <div className="font-bold text-[var(--text-primary)]">{row.name}</div>
                      <div className="font-mono text-[11px] text-[var(--text-muted)]">
                        {row.hostname} · {row.primary_ip}
                      </div>
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px]">
                      {CANONICAL_MODULE_LABELS[row.canonical_module][lang]}
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px]">{row.asset_type}</td>
                    <td className="px-4 py-3">
                      <StatusBadge label={row.criticality} tone={CRITICALITY_TONE[row.criticality]} mono />
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <StatusBadge
                          label={row.data_classification}
                          tone={CLASSIFICATION_TONE[row.data_classification]}
                          mono
                        />
                        {row.contains_personal_data && (
                          <StatusBadge label="PII" tone="critical" mono />
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge
                        label={row.lifecycle_status}
                        tone={LIFECYCLE_TONE[row.lifecycle_status]}
                        mono
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Live API Content */}
      {dataSourceMode === 'api' && !errorMessage && (
        <>
          {loading ? (
            <div className="p-10 text-center text-xs text-[var(--text-muted)] font-mono">
              {t('در حال بارگذاری دارایی‌ها...', 'Loading assets...')}
            </div>
          ) : assets.length === 0 ? (
            <EmptyState
              icon={Server}
              title={t('دارایی ثبت نشده است', 'No assets found')}
              description={t(
                'با ثبت اولین دارایی، آن را به سرویس، محیط و رخدادهای عملیاتی یا امنیتی متصل کنید.',
                'Register your first asset to link it with services, environments, and operational or security incidents.'
              )}
              action={
                <button
                  type="button"
                  onClick={openCreateModal}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" />
                  {t('ثبت دارایی', 'Register Asset')}
                </button>
              }
            />
          ) : (
            <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
              <div className="xl:col-span-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead className="bg-[var(--bg-surface)] border-b border-[var(--border-subtle)] text-[var(--text-muted)] text-[11px] uppercase">
                      <tr>
                        <th className="text-start px-4 py-3">{t('دارایی', 'Asset')}</th>
                        <th className="text-start px-4 py-3">{t('ماژول', 'Module')}</th>
                        <th className="text-start px-4 py-3">{t('حساسیت', 'Criticality')}</th>
                        <th className="text-start px-4 py-3">{t('وضعیت', 'Lifecycle')}</th>
                        <th className="text-end px-4 py-3">{t('اقدام', 'Action')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)]">
                      {assets.map((asset) => (
                        <tr
                          key={asset.id}
                          onClick={() => setSelectedAsset(asset)}
                          className={`cursor-pointer transition ${
                            selectedAsset?.id === asset.id
                              ? 'bg-emerald-500/10'
                              : 'hover:bg-[var(--bg-surface)]/70'
                          }`}
                        >
                          <td className="px-4 py-3">
                            <div className="font-bold text-[var(--text-primary)]">{asset.name}</div>
                            <div className="text-[11px] text-[var(--text-muted)] font-mono">
                              {asset.asset_type}
                              {asset.hostname ? ` · ${asset.hostname}` : ''}
                            </div>
                          </td>
                          <td className="px-4 py-3 font-mono text-[11px]">
                            {CANONICAL_MODULE_LABELS[asset.canonical_module]?.[lang] ||
                              asset.canonical_module}
                          </td>
                          <td className="px-4 py-3">
                            <StatusBadge
                              label={asset.criticality}
                              tone={CRITICALITY_TONE[asset.criticality] || 'neutral'}
                              mono
                            />
                          </td>
                          <td className="px-4 py-3">
                            <StatusBadge
                              label={asset.lifecycle_status}
                              tone={LIFECYCLE_TONE[asset.lifecycle_status] || 'neutral'}
                              mono
                            />
                          </td>
                          <td className="px-4 py-3 text-end">
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                openEditModal(asset);
                              }}
                              className="p-1.5 rounded-lg border border-[var(--border-subtle)] hover:border-emerald-500 cursor-pointer"
                              aria-label={t('ویرایش دارایی', 'Edit asset')}
                            >
                              <Pencil className="w-3.5 h-3.5" />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {/* Pagination */}
                <div className="px-4 py-3 border-t border-[var(--border-subtle)] flex items-center justify-between text-xs text-[var(--text-secondary)]">
                  <span className="font-mono">
                    {t('مجموع:', 'Total:')} {totalCount} · {t('صفحه', 'Page')} {page}/{totalPages}
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={page <= 1}
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                      className="p-1.5 rounded-lg border border-[var(--border-subtle)] disabled:opacity-40 cursor-pointer"
                      aria-label="Previous page"
                    >
                      <ChevronLeft className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      disabled={page >= totalPages}
                      onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                      className="p-1.5 rounded-lg border border-[var(--border-subtle)] disabled:opacity-40 cursor-pointer"
                      aria-label="Next page"
                    >
                      <ChevronRight className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              </div>

              {/* Detail & Relationships Panel */}
              <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-5 space-y-4">
                {!selectedAsset ? (
                  <p className="text-xs text-[var(--text-muted)]">
                    {t(
                      'یک دارایی را از جدول انتخاب کنید تا جزئیات، چرخه عمر و روابط آن نمایش داده شود.',
                      'Select an asset from the table to inspect details, lifecycle transitions, and relationships.'
                    )}
                  </p>
                ) : (
                  <>
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-extrabold">{selectedAsset.name}</h3>
                        <p className="text-[11px] font-mono text-[var(--text-muted)]">
                          {selectedAsset.canonical_module} / {selectedAsset.asset_type}
                        </p>
                      </div>
                      <StatusBadge
                        label={selectedAsset.lifecycle_status}
                        tone={LIFECYCLE_TONE[selectedAsset.lifecycle_status]}
                        mono
                      />
                    </div>

                    <dl className="grid grid-cols-2 gap-2 text-[11px]">
                      <div className="p-2.5 rounded-xl bg-[var(--bg-surface)]">
                        <dt className="text-[var(--text-muted)]">{t('هاست', 'Hostname')}</dt>
                        <dd className="font-mono font-bold truncate">
                          {selectedAsset.hostname || '—'}
                        </dd>
                      </div>
                      <div className="p-2.5 rounded-xl bg-[var(--bg-surface)]">
                        <dt className="text-[var(--text-muted)]">IP</dt>
                        <dd className="font-mono font-bold">{selectedAsset.primary_ip || '—'}</dd>
                      </div>
                      <div className="p-2.5 rounded-xl bg-[var(--bg-surface)]">
                        <dt className="text-[var(--text-muted)]">{t('طبقه‌بندی', 'Classification')}</dt>
                        <dd className="font-mono font-bold">{selectedAsset.data_classification}</dd>
                      </div>
                      <div className="p-2.5 rounded-xl bg-[var(--bg-surface)]">
                        <dt className="text-[var(--text-muted)]">{t('داده شخصی', 'Personal Data')}</dt>
                        <dd className="font-bold">
                          {selectedAsset.contains_personal_data ? t('بله (PII)', 'Yes (PII)') : t('خیر', 'No')}
                        </dd>
                      </div>
                    </dl>

                    <div className="space-y-2 border-t border-[var(--border-subtle)] pt-3">
                      <label className="text-[11px] font-bold block">
                        {t('انتقال وضعیت چرخه عمر', 'Lifecycle Transition')}
                      </label>
                      <div className="flex flex-wrap gap-1.5">
                        {LIFECYCLE_STATUSES.filter((s) => s !== selectedAsset.lifecycle_status).map(
                          (st) => (
                            <button
                              key={st}
                              type="button"
                              onClick={() => setPendingLifecycle({ asset: selectedAsset, status: st })}
                              className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500 font-mono text-[10px] cursor-pointer"
                            >
                              {st}
                            </button>
                          )
                        )}
                      </div>
                    </div>

                    <div className="space-y-2 border-t border-[var(--border-subtle)] pt-3">
                      <div className="flex items-center gap-1.5 text-[11px] font-bold">
                        <Link2 className="w-3.5 h-3.5 text-emerald-600" />
                        <span>{t('روابط دارایی', 'Relationships')}</span>
                      </div>
                      {relLoading ? (
                        <p className="text-[11px] text-[var(--text-muted)] font-mono">Loading...</p>
                      ) : relationships.length === 0 ? (
                        <p className="text-[11px] text-[var(--text-muted)]">
                          {t('رابطه‌ای ثبت نشده است.', 'No relationships linked yet.')}
                        </p>
                      ) : (
                        <ul className="space-y-1.5 text-[11px]">
                          {relationships.map((r) => (
                            <li
                              key={r.id}
                              className="p-2 rounded-lg bg-[var(--bg-surface)] flex items-center justify-between gap-2"
                            >
                              <span className="truncate font-medium">
                                {r.source_asset_name} → {r.target_asset_name}
                              </span>
                              <StatusBadge label={r.relation_type} tone="info" mono />
                            </li>
                          ))}
                        </ul>
                      )}
                      <form onSubmit={handleAddRelationship} className="space-y-2 pt-2">
                        <select
                          aria-label="Target asset"
                          value={relTargetId}
                          onChange={(e) => setRelTargetId(e.target.value)}
                          className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px]"
                        >
                          <option value="">{t('انتخاب دارایی مقصد...', 'Select target asset...')}</option>
                          {assets
                            .filter((a) => a.id !== selectedAsset.id)
                            .map((a) => (
                              <option key={a.id} value={a.id}>
                                {a.name}
                              </option>
                            ))}
                        </select>
                        <div className="flex gap-2">
                          <select
                            aria-label="Relation type"
                            value={relType}
                            onChange={(e) => setRelType(e.target.value)}
                            className="flex-1 px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px]"
                          >
                            {RELATION_TYPES.map((rt) => (
                              <option key={rt} value={rt}>
                                {rt}
                              </option>
                            ))}
                          </select>
                          <button
                            type="submit"
                            disabled={!relTargetId}
                            className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-[11px] font-bold disabled:opacity-40 cursor-pointer"
                          >
                            {t('افزودن', 'Link')}
                          </button>
                        </div>
                      </form>
                    </div>
                  </>
                )}
              </div>
            </div>
          )}
        </>
      )}

      {/* Create/Edit Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={editingAsset ? t('ویرایش دارایی', 'Edit Asset') : t('ثبت دارایی جدید', 'Register New Asset')}
      >
        <form onSubmit={handleSaveAsset} className="space-y-3">
          {formError && (
            <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300 text-xs">
              {formError}
            </div>
          )}
          <div>
            <label className="block font-bold mb-1">{t('نام دارایی *', 'Asset Name *')}</label>
            <input
              type="text"
              value={formName}
              onChange={(e) => setFormName(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              required
            />
          </div>
          {!editingAsset && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block font-bold mb-1">{t('ماژول رسمی *', 'Canonical Module *')}</label>
                <select
                  value={formModule}
                  onChange={(e) => setFormModule(e.target.value as CanonicalModuleId)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                >
                  {CANONICAL_MODULES.map((m) => (
                    <option key={m} value={m}>
                      {CANONICAL_MODULE_LABELS[m][lang]}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-bold mb-1">{t('نوع دارایی *', 'Asset Type *')}</label>
                <select
                  value={formType}
                  onChange={(e) => setFormType(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                >
                  {ASSET_TYPES.map((tp) => (
                    <option key={tp} value={tp}>
                      {tp}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block font-bold mb-1">{t('نام میزبان', 'Hostname')}</label>
              <input
                type="text"
                value={formHostname}
                onChange={(e) => setFormHostname(e.target.value)}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </div>
            <div>
              <label className="block font-bold mb-1">Primary IP</label>
              <input
                type="text"
                value={formIp}
                onChange={(e) => setFormIp(e.target.value)}
                placeholder="10.0.1.12"
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </div>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block font-bold mb-1">{t('حساسیت سرویس', 'Criticality')}</label>
              <select
                value={formCriticality}
                onChange={(e) => setFormCriticality(e.target.value as AssetCriticality)}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="tier_1_critical">tier_1_critical</option>
                <option value="tier_2_core">tier_2_core</option>
                <option value="tier_3_supporting">tier_3_supporting</option>
              </select>
            </div>
            <div>
              <label className="block font-bold mb-1">{t('طبقه‌بندی داده', 'Data Classification')}</label>
              <select
                value={formClassification}
                onChange={(e) => setFormClassification(e.target.value as AssetDataClassification)}
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="public">public</option>
                <option value="internal">internal</option>
                <option value="confidential">confidential</option>
                <option value="restricted">restricted</option>
              </select>
            </div>
          </div>
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={formPii}
              onChange={(e) => setFormPii(e.target.checked)}
              className="accent-emerald-600"
            />
            <span>{t('شامل داده‌های شخصی (PII / GDPR Scope)', 'Contains personal data (PII / GDPR scope)')}</span>
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold disabled:opacity-50 cursor-pointer"
            >
              {submitting ? t('در حال ذخیره...', 'Saving...') : t('ذخیره', 'Save')}
            </button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(pendingLifecycle)}
        onClose={() => setPendingLifecycle(null)}
        onConfirm={() => void handleConfirmLifecycle()}
        tone="amber"
        title={t('تغییر وضعیت چرخه عمر دارایی', 'Confirm Lifecycle Transition')}
        description={
          pendingLifecycle
            ? t(
                `آیا وضعیت دارایی «${pendingLifecycle.asset.name}» به «${pendingLifecycle.status}» تغییر یابد؟`,
                `Transition asset "${pendingLifecycle.asset.name}" to lifecycle status "${pendingLifecycle.status}"?`
              )
            : ''
        }
        confirmLabel={t('تایید انتقال', 'Confirm Transition')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
    </div>
  );
};
