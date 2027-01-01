/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  ClipboardCheck,
  Download,
  FileCheck2,
  Plus,
  RefreshCw,
  Scale,
  ShieldAlert,
} from 'lucide-react';
import { useParams, useSearchParams } from 'react-router-dom';
import { DataModeToggle, LiveBackendErrorGate } from '../../components/common/LiveBackendControls';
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
  type ComplianceControlDto,
  type ComplianceFrameworkDto,
  type ControlEvidenceLinkDto,
  type ControlReviewRecordDto,
  createBreachRecord,
  createRegulatorySource,
  createRiskAssessment,
  createRiskTreatmentPlan,
  createSoAEntry,
  createSoAEvidenceLink,
  createSoAReview,
  listBreachRecords,
  listComplianceControls,
  listComplianceFrameworks,
  listRegulatorySources,
  listRiskAssessments,
  listRiskTreatmentPlans,
  listSoAEntries,
  listSoAEvidenceLinks,
  listSoAReviews,
  type PersonalDataBreachRecordDto,
  type RegulatorySourceDto,
  type RegulatoryVerificationStatus,
  type RiskAssessmentDto,
  type RiskTreatmentPlanDto,
  type SoAEntryDto,
  type SoAImplementationStatus,
  updateSoAEntry,
  verifyRegulatorySource,
} from '../../services/complianceApiService';
import { EnterpriseApiError, isValidSha256Hex } from '../../services/enterpriseApiClient';
import { CANONICAL_FRAMEWORK_REGISTRY } from '../../data/socRegulatoryRegistryData';

type ComplianceTab = 'frameworks' | 'sources' | 'soa' | 'risks' | 'breaches';

const VERIFY_TONE: Record<RegulatoryVerificationStatus, BadgeTone> = {
  unverified: 'warning',
  under_review: 'info',
  verified: 'success',
  superseded: 'neutral',
  rejected: 'critical',
};

export const OrgCompliancePage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialTab = (searchParams.get('tab') as ComplianceTab) || 'frameworks';
  const initialIncidentId = searchParams.get('incidentId') || '';

  const { t, pushToast } = useUiPreferences();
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

  const [activeTab, setActiveTabState] = useState<ComplianceTab>(
    ['frameworks', 'sources', 'soa', 'risks', 'breaches'].includes(initialTab)
      ? initialTab
      : 'frameworks'
  );
  const setActiveTab = (tab: ComplianceTab) => {
    setActiveTabState(tab);
    const next = new URLSearchParams(searchParams);
    next.set('tab', tab);
    setSearchParams(next, { replace: true });
  };

  const [loading, setLoading] = useState(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [frameworks, setFrameworks] = useState<ComplianceFrameworkDto[]>([]);
  const [controls, setControls] = useState<ComplianceControlDto[]>([]);
  const [sources, setSources] = useState<RegulatorySourceDto[]>([]);
  const [soaEntries, setSoaEntries] = useState<SoAEntryDto[]>([]);
  const [risks, setRisks] = useState<RiskAssessmentDto[]>([]);
  const [rtps, setRtps] = useState<RiskTreatmentPlanDto[]>([]);
  const [breaches, setBreaches] = useState<PersonalDataBreachRecordDto[]>([]);

  // Nested SoA evidence & reviews
  const [selectedSoa, setSelectedSoa] = useState<SoAEntryDto | null>(null);
  const [soaEvidence, setSoaEvidence] = useState<ControlEvidenceLinkDto[]>([]);
  const [soaReviews, setSoaReviews] = useState<ControlReviewRecordDto[]>([]);

  // Modals
  const [sourceModal, setSourceModal] = useState(false);
  const [srcTitle, setSrcTitle] = useState('');
  const [srcAuthority, setSrcAuthority] = useState('');
  const [srcClause, setSrcClause] = useState('');
  const [verifyTarget, setVerifyTarget] = useState<RegulatorySourceDto | null>(null);
  const [verifyHash, setVerifyHash] = useState('');
  const [verifyErr, setVerifyErr] = useState<string | null>(null);

  const [soaModal, setSoaModal] = useState(false);
  const [soaControlId, setSoaControlId] = useState('');
  const [soaApplicable, setSoaApplicable] = useState(true);
  const [soaJustify, setSoaJustify] = useState('');
  const [soaStatus, setSoaStatus] = useState<SoAImplementationStatus>('planned');
  const [soaErr, setSoaErr] = useState<string | null>(null);

  const [evModal, setEvModal] = useState(false);
  const [evType, setEvType] = useState('audit_manifest');
  const [evRefId, setEvRefId] = useState('');
  const [evSummary, setEvSummary] = useState('');

  const [revModal, setRevModal] = useState(false);
  const [revVerdict, setRevVerdict] = useState<
    'effective' | 'partially_effective' | 'ineffective' | 'insufficient_evidence'
  >('insufficient_evidence');
  const [revNotes, setRevNotes] = useState('');

  const [riskModal, setRiskModal] = useState(false);
  const [riskTitle, setRiskTitle] = useState('');
  const [riskLikelihood, setRiskLikelihood] = useState(3);
  const [riskImpact, setRiskImpact] = useState(3);

  const [rtpModal, setRtpModal] = useState(false);
  const [rtpRiskId, setRtpRiskId] = useState('');
  const [rtpStrategy, setRtpStrategy] = useState<'mitigate' | 'avoid' | 'transfer' | 'accept'>('mitigate');
  const [rtpActions, setRtpActions] = useState('');

  const [breachModal, setBreachModal] = useState(Boolean(initialIncidentId && initialTab === 'breaches'));
  const [bIncidentId, setBIncidentId] = useState(initialIncidentId);
  const [bIsPdb, setBIsPdb] = useState<boolean | null>(null);
  const [bGdprScope, setBGdprScope] = useState<boolean | null>(null);
  const [bRiskRights, setBRiskRights] = useState<boolean | null>(null);
  const [bHighRisk, setBHighRisk] = useState<boolean | null>(null);
  const [bAwarenessAt, setBAwarenessAt] = useState('');
  const [bRationale, setBRationale] = useState('');

  const loadData = useCallback(async () => {
    if (dataSourceMode !== 'api') return;
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [fwRes, ctrlRes, srcRes, soaRes, riskRes, rtpRes, brRes] = await Promise.all([
        listComplianceFrameworks(activeOrgSlug, clientOptions),
        listComplianceControls(activeOrgSlug, {}, clientOptions),
        listRegulatorySources(activeOrgSlug, {}, clientOptions),
        listSoAEntries(activeOrgSlug, clientOptions),
        listRiskAssessments(activeOrgSlug, clientOptions),
        listRiskTreatmentPlans(activeOrgSlug, clientOptions),
        listBreachRecords(activeOrgSlug, clientOptions),
      ]);
      setFrameworks(fwRes.results || []);
      setControls(ctrlRes.results || []);
      setSources(srcRes.results || []);
      setSoaEntries(soaRes.results || []);
      setRisks(riskRes.results || []);
      setRtps(rtpRes.results || []);
      setBreaches(brRes.results || []);
    } catch (err) {
      if (err instanceof EnterpriseApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorStatus(0);
        setErrorMessage(err instanceof Error ? err.message : 'Failed to load compliance workspace.');
      }
    } finally {
      setLoading(false);
    }
  }, [clientOptions, dataSourceMode, activeOrgSlug]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const loadSoaDetails = useCallback(
    async (entry: SoAEntryDto) => {
      try {
        const [evRes, revRes] = await Promise.all([
          listSoAEvidenceLinks(activeOrgSlug, entry.id, clientOptions),
          listSoAReviews(activeOrgSlug, entry.id, clientOptions),
        ]);
        setSoaEvidence(evRes.results || []);
        setSoaReviews(revRes.results || []);
      } catch (err) {
        pushToast(err instanceof Error ? err.message : 'Failed to load SoA details.', 'error');
      }
    },
    [clientOptions, activeOrgSlug, pushToast]
  );

  useEffect(() => {
    if (selectedSoa) void loadSoaDetails(selectedSoa);
  }, [loadSoaDetails, selectedSoa]);

  const handleCreateSource = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await createRegulatorySource(
        activeOrgSlug,
        {
          document_title: srcTitle.trim(),
          issuing_authority: srcAuthority.trim(),
          exact_clause: srcClause.trim(),
        },
        clientOptions
      );
      setSourceModal(false);
      setSrcTitle('');
      setSrcAuthority('');
      setSrcClause('');
      pushToast(
        t('منبع مقرراتی با وضعیت unverified ثبت شد.', 'Regulatory source registered as unverified.'),
        'success'
      );
      await loadData();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to register source.', 'error');
    }
  };

  const handleVerifySource = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!verifyTarget) return;
    if (!isValidSha256Hex(verifyHash)) {
      setVerifyErr(t('هش SHA-256 باید دقیقاً ۶۴ کاراکتر هگزادسیمال باشد.', 'SHA-256 must be exactly 64 hex chars.'));
      return;
    }
    setVerifyErr(null);
    try {
      await verifyRegulatorySource(
        activeOrgSlug,
        verifyTarget.id,
        { document_checksum_sha256: verifyHash.trim().toLowerCase() },
        clientOptions
      );
      setVerifyTarget(null);
      setVerifyHash('');
      pushToast(t('منبع رسمی تایید شد.', 'Regulatory source verified.'), 'success');
      await loadData();
    } catch (err) {
      setVerifyErr(err instanceof Error ? err.message : 'Verification failed.');
    }
  };

  const handleCreateSoa = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!soaApplicable && soaJustify.trim().length < 10) {
      setSoaErr(
        t(
          'برای کنترل‌های غیرقابل‌اعمال، ارائه توجیه کتبی حداقل ۱۰ کاراکتر الزامی است.',
          'Non-applicable SoA controls require a written justification (min 10 chars).'
        )
      );
      return;
    }
    setSoaErr(null);
    try {
      await createSoAEntry(
        activeOrgSlug,
        {
          control_id: soaControlId,
          is_applicable: soaApplicable,
          justification: soaJustify.trim(),
          implementation_status: soaApplicable ? soaStatus : 'not_applicable',
        },
        clientOptions
      );
      setSoaModal(false);
      setSoaJustify('');
      pushToast(t('رکورد SoA ثبت شد.', 'SoA entry created.'), 'success');
      await loadData();
    } catch (err) {
      setSoaErr(err instanceof Error ? err.message : 'Failed to save SoA entry.');
    }
  };

  const handleAddEvidence = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSoa) return;
    try {
      await createSoAEvidenceLink(
        activeOrgSlug,
        selectedSoa.id,
        {
          evidence_type: evType.trim(),
          evidence_ref_id: evRefId.trim(),
          summary: evSummary.trim(),
        },
        clientOptions
      );
      setEvModal(false);
      setEvRefId('');
      setEvSummary('');
      pushToast(t('شاهد انطباق متصل شد.', 'Control evidence linked.'), 'success');
      await loadSoaDetails(selectedSoa);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to link evidence.', 'error');
    }
  };

  const handleAddReview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSoa) return;
    try {
      await createSoAReview(
        activeOrgSlug,
        selectedSoa.id,
        { verdict: revVerdict, notes: revNotes.trim() },
        clientOptions
      );
      setRevModal(false);
      setRevNotes('');
      pushToast(t('بازبینی دوره‌ای کنترل ثبت شد.', 'Control review recorded.'), 'success');
      await loadSoaDetails(selectedSoa);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to record review.', 'error');
    }
  };

  const handleToggleSoaStatus = async (entry: SoAEntryDto, status: SoAImplementationStatus) => {
    try {
      const updated = await updateSoAEntry(activeOrgSlug, entry.id, { implementation_status: status }, clientOptions);
      setSelectedSoa(updated);
      pushToast(t('وضعیت کنترل به‌روزرسانی شد.', 'Control status updated.'), 'success');
      await loadData();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to update SoA.', 'error');
    }
  };

  const handleCreateRisk = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await createRiskAssessment(
        activeOrgSlug,
        { title: riskTitle.trim(), likelihood: riskLikelihood, impact: riskImpact },
        clientOptions
      );
      setRiskModal(false);
      setRiskTitle('');
      pushToast(t('ارزیابی ریسک ثبت شد.', 'Risk assessment created.'), 'success');
      await loadData();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to create risk.', 'error');
    }
  };

  const handleCreateRtp = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await createRiskTreatmentPlan(
        activeOrgSlug,
        { risk_id: rtpRiskId, strategy: rtpStrategy, treatment_actions: rtpActions.trim() },
        clientOptions
      );
      setRtpModal(false);
      setRtpActions('');
      pushToast(t('برنامه درمان ریسک (RTP) ثبت شد.', 'Risk Treatment Plan created.'), 'success');
      await loadData();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to create RTP.', 'error');
    }
  };

  const handleCreateBreach = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await createBreachRecord(
        activeOrgSlug,
        {
          incident_id: bIncidentId.trim(),
          is_personal_data_breach: bIsPdb,
          gdpr_scope_applies: bGdprScope,
          risk_to_rights_and_freedoms: bRiskRights,
          high_risk_to_individuals: bHighRisk,
          awareness_at: bAwarenessAt ? new Date(bAwarenessAt).toISOString() : null,
          art33_decision_rationale: bRationale.trim(),
        },
        clientOptions
      );
      setBreachModal(false);
      setBRationale('');
      pushToast(t('رکورد دفتر داخلی نشت ثبت شد.', 'Breach register record saved.'), 'success');
      await loadData();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to create breach record.', 'error');
    }
  };

  const tabs: Array<{ id: ComplianceTab; label: string; icon: React.ComponentType<{ className?: string }> }> = [
    { id: 'frameworks', label: t('چارچوب‌ها و کنترل‌ها', 'Frameworks & Controls'), icon: BookOpen },
    { id: 'sources', label: t('منابع مقرراتی', 'Regulatory Sources'), icon: Scale },
    { id: 'soa', label: t('بیانیه کاربردپذیری (SoA)', 'SoA & Reviews'), icon: ClipboardCheck },
    { id: 'risks', label: t('ریسک و RTP', 'Risks & RTPs'), icon: ShieldAlert },
    { id: 'breaches', label: t('دفتر نشت (GDPR)', 'Breach Register'), icon: AlertTriangle },
  ];

  const handleExportAuditPackage = () => {
    const exportedAt = new Date().toISOString();
    const payload = {
      schemaVersion: '1.0.0',
      exportedAt,
      organizationSlug: activeOrgSlug,
      sourceMode: dataSourceMode === 'api' ? 'LIVE_API' : 'DEMO_ONLY',
      certificationDisclaimer:
        'LogBridge provides workflow tooling supporting ISMS readiness and breach recordkeeping. ' +
        'No ISO/IEC 27001, ISO/IEC 27035, NIST, GDPR, or AFTA certification or legal compliance is claimed.',
      canonicalFrameworks: CANONICAL_FRAMEWORK_REGISTRY.map((fw) => ({
        frameworkCode: fw.frameworkCode,
        frameworkName: fw.frameworkName,
        issuingAuthority: fw.issuingAuthority,
        version: fw.version,
        officialSourceUrl: fw.officialSourceUrl,
        verificationDimensions: fw.verificationDimensions,
        certificationClaimAllowed: fw.certificationClaimAllowed,
        limitations: fw.limitations,
      })),
      tenantRecords:
        dataSourceMode === 'api'
          ? {
              frameworksCount: frameworks.length,
              controlsCount: controls.length,
              regulatorySourcesCount: sources.length,
              soaEntriesCount: soaEntries.length,
              risksCount: risks.length,
              rtpsCount: rtps.length,
              breachRecordsCount: breaches.length,
              regulatorySources: sources.map((s) => ({
                id: s.id,
                documentTitle: s.document_title,
                verificationStatus: s.verification_status,
                sourceReference: s.source_reference,
                exactClause: s.exact_clause,
                checksumSha256: s.document_checksum_sha256,
              })),
            }
          : null,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `logbridge-audit-package-${activeOrgSlug}-${exportedAt.slice(0, 10)}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    pushToast(
      t('بسته ممیزی JSON با برچسب منبع و سلب مسئولیت گواهینامه دریافت شد.', 'Audit package JSON exported with explicit source tag and non-certification disclaimer.'),
      'success'
    );
  };

  return (
    <div className="space-y-6 animate-fadeIn">
      <PageHeader
        eyebrow={t('آمادگی ISMS و حاکمیت مقرراتی', 'ISMS Readiness & Regulatory Governance')}
        title={t('انطباق، ریسک و دفتر نشت', 'Compliance & Risk Governance')}
        subtitle={t(
          'LogBridge از آمادگی سازمانی ISMS (ISO 27001/27035) پشتیبانی می‌کند اما هیچ ادعای گواهینامه یا انطباق حقوقی ندارد. منابع AFTA تا زمان تایید رسمی، unverified باقی می‌مانند.',
          'Supports organizational ISMS readiness without claiming ISO 27001 certification or legal compliance. Unverified sources (including AFTA drafts) cannot activate as mandatory controls.'
        )}
        actions={
          <>
            <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />
            <button
              type="button"
              onClick={handleExportAuditPackage}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer hover:border-emerald-600 transition"
            >
              <Download className="w-3.5 h-3.5" />
              {t('خروجی بسته ممیزی', 'Export Audit Package')}
            </button>
            {dataSourceMode === 'api' && (
              <button
                type="button"
                onClick={() => void loadData()}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                {t('بروزرسانی', 'Refresh')}
              </button>
            )}
          </>
        }
      />

      {/* Non-certification & conditional GDPR banner */}
      <div className="rounded-xl border border-sky-500/30 bg-sky-500/10 p-3.5 text-xs text-sky-900 dark:text-sky-200 flex items-start gap-2.5">
        <FileCheck2 className="w-4 h-4 shrink-0 mt-0.5 text-sky-600 dark:text-sky-300" />
        <span>
          {t(
            'مهلت ۷۲ ساعته ماده ۳۳ GDPR فقط به صورت مشروط (در صورت تایید نشت داده شخصی، شمول GDPR و ریسک برای حقوق افراد) محاسبه می‌شود. ثبت داخلی ماده ۳۳(۵) مستقل از اطلاع‌رسانی به نهاد ناظر و ماده ۳۴ است.',
            'The GDPR Art. 33 72-hour notification deadline is strictly conditional (only populated when personal-data breach, GDPR scope, and risk criteria are confirmed). Art. 33(5) internal recordkeeping is tracked separately from Art. 33 and Art. 34 decisions.'
          )}
        </span>
      </div>

      {/* Tabs */}
      <div className="flex items-center gap-2 overflow-x-auto pb-1">
        {tabs.map((tab) => {
          const Icon = tab.icon;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold whitespace-nowrap transition cursor-pointer ${
                activeTab === tab.id
                  ? 'bg-emerald-600 text-white'
                  : 'border border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)]'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {dataSourceMode === 'demo' && (
        <div className="space-y-4">
          <DemoNotice
            text={t(
              'حالت محیط دمو فعال است. داده‌های عملیاتی انطباق و دفتر نشت تنها در حالت API زنده از بکند واقعی خوانده و ثبت می‌شوند.',
              'Demo Sandbox active. Switch to Live Backend API to manage tenant frameworks, regulatory source verification, SoA, risks, RTPs, and GDPR breach records.'
            )}
          />
          <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] overflow-hidden">
            <div className="px-4 py-3 border-b border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="font-semibold text-[var(--text-primary)]">
                {t('کاتالوگ مرجع چارچوب‌ها (فقط خواندنی)', 'Canonical Regulatory Registry Reference (Read-Only)')}
              </span>
              <span className="text-[var(--text-secondary)]">
                {t('بدون ادعای گواهینامه ISO/NIST/AFTA', 'No certification claims')}
              </span>
            </div>
            <div className="divide-y divide-[var(--border-subtle)] text-xs">
              {CANONICAL_FRAMEWORK_REGISTRY.map((fw) => (
                <div key={fw.frameworkCode} className="p-4 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-[var(--text-primary)]">{fw.frameworkName}</span>
                    <span
                      className={`font-mono text-[11px] font-semibold ${
                        fw.verificationStatus === 'verified'
                          ? 'text-emerald-700 dark:text-emerald-400'
                          : 'text-amber-800 dark:text-amber-300'
                      }`}
                    >
                      {fw.verificationStatus.toUpperCase()}
                    </span>
                  </div>
                  <p className="text-[11px] text-[var(--text-secondary)]">
                    {fw.issuingAuthority} · {fw.version} · {fw.publicationDate}
                  </p>
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2 pt-1 text-[11px]">
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-2">
                      <div className="text-[var(--text-muted)]">
                        {t('مرجع رسمی', 'Reference Verified')}
                      </div>
                      <div className={`font-mono font-semibold ${fw.verificationDimensions.referenceVerified === 'VERIFIED' ? 'text-emerald-700 dark:text-emerald-400' : 'text-amber-800 dark:text-amber-300'}`}>
                        {fw.verificationDimensions.referenceVerified}
                      </div>
                    </div>
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-2">
                      <div className="text-[var(--text-muted)]">
                        {t('نگاشت الزامات', 'Requirement Mapping Reviewed')}
                      </div>
                      <div className="font-mono font-semibold text-[var(--text-primary)]">
                        {fw.verificationDimensions.requirementMappingReviewed}
                      </div>
                    </div>
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-2">
                      <div className="text-[var(--text-muted)]">
                        {t('پیاده‌سازی محصول', 'Product Implementation Verified')}
                      </div>
                      <div className="font-mono font-semibold text-[var(--text-primary)]">
                        {fw.verificationDimensions.productImplementationVerified}
                      </div>
                    </div>
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-2">
                      <div className="text-[var(--text-muted)]">
                        {t('اثربخشی کنترل سازمان', 'Org Control Effectiveness')}
                      </div>
                      <div className="font-mono font-semibold text-amber-800 dark:text-amber-300">
                        {fw.verificationDimensions.orgControlEffectivenessVerified}
                      </div>
                    </div>
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-2">
                      <div className="text-[var(--text-muted)]">
                        {t('گواهینامه خارجی', 'External Certification')}
                      </div>
                      <div className="font-mono font-semibold text-[var(--text-secondary)]">
                        {fw.verificationDimensions.externalCertification}
                      </div>
                    </div>
                  </div>
                  <p className="text-[11px] text-[var(--text-muted)]">{fw.limitations}</p>
                </div>
              ))}
            </div>
          </section>
        </div>
      )}

      {dataSourceMode === 'api' && errorMessage && (
        <LiveBackendErrorGate
          errorStatus={errorStatus}
          errorMessage={errorMessage}
          onAuthenticated={() => void loadData()}
          onRetry={() => void loadData()}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      )}

      {dataSourceMode === 'api' && !errorMessage && (
        <>
          {loading && (
            <div className="p-8 text-center text-xs font-mono text-[var(--text-muted)]">
              Loading compliance data...
            </div>
          )}

          {/* Tab 1: Frameworks & Controls */}
          {!loading && activeTab === 'frameworks' && (
            <div className="space-y-4">
              {frameworks.length === 0 ? (
                <EmptyState
                  icon={BookOpen}
                  title={t('چارچوبی ثبت نشده است', 'No compliance frameworks loaded')}
                  description={t(
                    'چارچوب‌هایی مانند ISO/IEC 27001:2022 پس از seed در دیتابیس PostgreSQL نمایش داده می‌شوند.',
                    'Frameworks such as ISO/IEC 27001:2022 appear here once seeded in PostgreSQL.'
                  )}
                />
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                  {frameworks.map((fw) => (
                    <div key={fw.id} className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-xs font-bold text-emerald-700 dark:text-emerald-400">
                          {fw.code}
                        </span>
                        <StatusBadge label={fw.category} tone="info" mono />
                      </div>
                      <h3 className="text-sm font-extrabold">{fw.name}</h3>
                      <p className="text-[11px] font-mono text-[var(--text-muted)]">{fw.version}</p>
                      <p className="text-xs text-[var(--text-secondary)]">{fw.description}</p>
                    </div>
                  ))}
                </div>
              )}

              <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] overflow-hidden">
                <div className="px-4 py-3 border-b border-[var(--border-subtle)] font-bold text-xs">
                  {t('کاتالوگ کنترل‌ها', 'Control Catalog')} ({controls.length})
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead className="bg-[var(--bg-surface)] text-[var(--text-muted)] text-[11px] uppercase">
                      <tr>
                        <th className="text-start px-4 py-2.5">Code</th>
                        <th className="text-start px-4 py-2.5">{t('عنوان', 'Title')}</th>
                        <th className="text-start px-4 py-2.5">Framework</th>
                        <th className="text-start px-4 py-2.5">{t('وضعیت منبع', 'Source Status')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)]">
                      {controls.map((c) => (
                        <tr key={c.id}>
                          <td className="px-4 py-2.5 font-mono font-bold">{c.control_code}</td>
                          <td className="px-4 py-2.5">{c.title}</td>
                          <td className="px-4 py-2.5 font-mono text-[11px]">{c.framework_code}</td>
                          <td className="px-4 py-2.5">
                            <StatusBadge
                              label={c.regulatory_source_status || 'framework'}
                              tone={
                                c.regulatory_source_status === 'verified'
                                  ? 'success'
                                  : c.regulatory_source_status
                                  ? 'warning'
                                  : 'neutral'
                              }
                              mono
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* Tab 2: Regulatory Sources */}
          {!loading && activeTab === 'sources' && (
            <div className="space-y-4">
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => setSourceModal(true)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" />
                  {t('ثبت پیش‌نویس منبع مقرراتی', 'Register Source (Unverified)')}
                </button>
              </div>
              {sources.length === 0 ? (
                <EmptyState
                  icon={Scale}
                  title={t('منبع مقرراتی ثبت نشده است', 'No regulatory sources registered')}
                  description={t(
                    'همه منابع (مانند اسناد AFTA) با وضعیت unverified ثبت می‌شوند و فقط پس از ارائه هش SHA-256 رسمی تایید می‌گردند.',
                    'All regulatory documents start as unverified and require an exact SHA-256 checksum to verify.'
                  )}
                />
              ) : (
                <div className="space-y-3">
                  {sources.map((src) => (
                    <div key={src.id} className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 flex flex-wrap items-start justify-between gap-3">
                      <div className="space-y-1 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-sm font-extrabold">{src.document_title}</span>
                          <StatusBadge
                            label={src.verification_status}
                            tone={VERIFY_TONE[src.verification_status]}
                            mono
                          />
                          <StatusBadge label={src.mandate_type} tone="neutral" mono />
                        </div>
                        <p className="text-xs text-[var(--text-secondary)]">
                          {src.issuing_authority} {src.exact_clause ? `· ${src.exact_clause}` : ''}
                        </p>
                        {src.document_checksum_sha256 && (
                          <p className="text-[11px] font-mono text-[var(--text-muted)] break-all">
                            SHA-256: {src.document_checksum_sha256}
                          </p>
                        )}
                      </div>
                      {src.verification_status === 'unverified' && (
                        <button
                          type="button"
                          onClick={() => {
                            setVerifyTarget(src);
                            setVerifyHash('');
                            setVerifyErr(null);
                          }}
                          className="px-3 py-1.5 rounded-xl bg-amber-600 text-white text-xs font-bold cursor-pointer"
                        >
                          {t('تایید با SHA-256', 'Verify w/ SHA-256')}
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Tab 3: SoA + Evidence + Reviews */}
          {!loading && activeTab === 'soa' && (
            <div className="space-y-4">
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => setSoaModal(true)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" />
                  {t('افزودن رکورد SoA', 'Add SoA Entry')}
                </button>
              </div>
              {soaEntries.length === 0 ? (
                <EmptyState
                  icon={ClipboardCheck}
                  title={t('بیانیه کاربردپذیری خالی است', 'No SoA entries yet')}
                  description={t(
                    'وضعیت کاربردپذیری کنترل‌ها را مشخص کنید. عدم کاربرد نیازمند توجیه کتبی است.',
                    'Define applicability for controls. Non-applicable exclusions require written justification.'
                  )}
                />
              ) : (
                <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
                  <div className="xl:col-span-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] overflow-hidden">
                    <table className="w-full text-xs">
                      <thead className="bg-[var(--bg-surface)] text-[var(--text-muted)] text-[11px] uppercase">
                        <tr>
                          <th className="text-start px-4 py-2.5">{t('کنترل', 'Control')}</th>
                          <th className="text-start px-4 py-2.5">{t('کاربردپذیر', 'Applicable')}</th>
                          <th className="text-start px-4 py-2.5">{t('وضعیت', 'Status')}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--border-subtle)]">
                        {soaEntries.map((entry) => (
                          <tr
                            key={entry.id}
                            onClick={() => setSelectedSoa(entry)}
                            className={`cursor-pointer ${
                              selectedSoa?.id === entry.id ? 'bg-emerald-500/10' : 'hover:bg-[var(--bg-surface)]/70'
                            }`}
                          >
                            <td className="px-4 py-3">
                              <div className="font-mono font-bold">{entry.control_code}</div>
                              <div className="text-[11px] text-[var(--text-secondary)]">{entry.control_title}</div>
                            </td>
                            <td className="px-4 py-3">
                              <StatusBadge
                                label={entry.is_applicable ? 'Applicable' : 'Excluded'}
                                tone={entry.is_applicable ? 'success' : 'warning'}
                                mono
                              />
                            </td>
                            <td className="px-4 py-3">
                              <StatusBadge label={entry.implementation_status} tone="info" mono />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 space-y-4">
                    {!selectedSoa ? (
                      <p className="text-xs text-[var(--text-muted)]">
                        {t('یک کنترل را برای مشاهده شواهد و بازبینی‌ها انتخاب کنید.', 'Select an SoA entry to manage evidence and periodic reviews.')}
                      </p>
                    ) : (
                      <>
                        <div>
                          <h3 className="text-sm font-extrabold font-mono">{selectedSoa.control_code}</h3>
                          <p className="text-xs text-[var(--text-secondary)]">{selectedSoa.control_title}</p>
                          {selectedSoa.justification && (
                            <p className="text-[11px] mt-1 p-2 rounded-lg bg-[var(--bg-surface)]">
                              <strong>Justification:</strong> {selectedSoa.justification}
                            </p>
                          )}
                        </div>
                        <select
                          aria-label="Update implementation status"
                          value={selectedSoa.implementation_status}
                          onChange={(e) => void handleToggleSoaStatus(selectedSoa, e.target.value as SoAImplementationStatus)}
                          className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
                        >
                          <option value="not_started">not_started</option>
                          <option value="planned">planned</option>
                          <option value="in_progress">in_progress</option>
                          <option value="partial">partial</option>
                          <option value="implemented">implemented</option>
                          <option value="not_applicable">not_applicable</option>
                        </select>
                        <div className="space-y-2 border-t border-[var(--border-subtle)] pt-3">
                          <div className="flex items-center justify-between text-xs font-bold">
                            <span>Evidence ({soaEvidence.length})</span>
                            <button type="button" onClick={() => setEvModal(true)} className="text-emerald-600 cursor-pointer">
                              + Add
                            </button>
                          </div>
                          {soaEvidence.map((ev) => (
                            <div key={ev.id} className="p-2 rounded-lg bg-[var(--bg-surface)] text-[11px]">
                              <div className="font-mono font-bold">{ev.evidence_type} · {ev.evidence_ref_id}</div>
                              <div className="text-[var(--text-muted)]">{ev.summary}</div>
                            </div>
                          ))}
                        </div>
                        <div className="space-y-2 border-t border-[var(--border-subtle)] pt-3">
                          <div className="flex items-center justify-between text-xs font-bold">
                            <span>Reviews ({soaReviews.length})</span>
                            <button type="button" onClick={() => setRevModal(true)} className="text-emerald-600 cursor-pointer">
                              + Record
                            </button>
                          </div>
                          {soaReviews.map((rv) => (
                            <div key={rv.id} className="p-2 rounded-lg bg-[var(--bg-surface)] text-[11px] space-y-1">
                              <StatusBadge label={rv.verdict} tone={rv.verdict === 'effective' ? 'success' : 'warning'} mono />
                              <div>{rv.notes}</div>
                            </div>
                          ))}
                        </div>
                      </>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Tab 4: Risks & RTPs */}
          {!loading && activeTab === 'risks' && (
            <div className="space-y-4">
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setRiskModal(true)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" />
                  {t('ثبت ریسک', 'New Risk')}
                </button>
                <button
                  type="button"
                  onClick={() => setRtpModal(true)}
                  disabled={risks.length === 0}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold disabled:opacity-40 cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" />
                  {t('ثبت RTP', 'New RTP')}
                </button>
              </div>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 space-y-2.5">
                  <h3 className="text-xs font-extrabold">{t('ارزیابی‌های ریسک', 'Risk Assessments')} ({risks.length})</h3>
                  {risks.map((r) => (
                    <div key={r.id} className="p-3 rounded-xl bg-[var(--bg-surface)] flex items-center justify-between gap-2 text-xs">
                      <div>
                        <div className="font-bold">{r.title}</div>
                        <div className="font-mono text-[11px] text-[var(--text-muted)]">
                          L={r.likelihood} × I={r.impact} = {r.inherent_risk_score}
                        </div>
                      </div>
                      <StatusBadge
                        label={`Score ${r.inherent_risk_score}`}
                        tone={r.inherent_risk_score >= 15 ? 'critical' : r.inherent_risk_score >= 8 ? 'warning' : 'info'}
                        mono
                      />
                    </div>
                  ))}
                </div>
                <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 space-y-2.5">
                  <h3 className="text-xs font-extrabold">{t('برنامه‌های درمان ریسک (RTP)', 'Risk Treatment Plans')} ({rtps.length})</h3>
                  {rtps.map((rtp) => (
                    <div key={rtp.id} className="p-3 rounded-xl bg-[var(--bg-surface)] space-y-1 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-bold">{rtp.risk_title}</span>
                        <StatusBadge label={rtp.strategy} tone="info" mono />
                      </div>
                      <p className="text-[11px] text-[var(--text-secondary)]">{rtp.treatment_actions}</p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* Tab 5: Conditional GDPR Breach Register */}
          {!loading && activeTab === 'breaches' && (
            <div className="space-y-4">
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => setBreachModal(true)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" />
                  {t('ثبت ارزیابی نشت', 'New Breach Assessment')}
                </button>
              </div>
              {breaches.length === 0 ? (
                <EmptyState
                  icon={AlertTriangle}
                  title={t('رکوردی در دفتر نشت نیست', 'No breach records logged')}
                  description={t(
                    'اختلالات غیرمرتبط با داده شخصی مهلت ۷۲ ساعته ماده ۳۳ تولید نمی‌کنند.',
                    'Non-PII operational outages do NOT trigger the GDPR Art. 33 72-hour clock.'
                  )}
                />
              ) : (
                <div className="space-y-3">
                  {breaches.map((b) => (
                    <div key={b.id} className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 space-y-2 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-extrabold">{b.incident_title}</span>
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <StatusBadge
                            label={b.art33_notification_deadline ? `Art.33 Due: ${b.art33_notification_deadline}` : 'No 72h Clock'}
                            tone={b.art33_notification_deadline ? 'critical' : 'neutral'}
                            mono
                          />
                          <StatusBadge label={`Art.33: ${b.supervisory_notice_status}`} tone="info" mono />
                          <StatusBadge label={`Art.34: ${b.art34_data_subject_notice_status}`} tone="purple" mono />
                        </div>
                      </div>
                      <p className="text-[11px] font-mono text-[var(--text-muted)]">
                        PII={b.is_personal_data_breach === null ? 'UNASSESSED' : String(b.is_personal_data_breach)}
                        {' · '}GDPR={b.gdpr_scope_applies === null ? 'UNASSESSED' : String(b.gdpr_scope_applies)}
                        {' · '}Risk={b.risk_to_rights_and_freedoms === null ? 'UNASSESSED' : String(b.risk_to_rights_and_freedoms)}
                        {' · '}HighRisk={b.high_risk_to_individuals === null ? 'UNASSESSED' : String(b.high_risk_to_individuals)}
                      </p>
                      {b.obligation_assessment && (
                        <div className="space-y-1 text-[11px] text-[var(--text-secondary)]">
                          <p>
                            Art. 33(5) Register: <strong>{b.obligation_assessment.art33_5_internal_register_required ? 'Required' : 'Not Triggered'}</strong>{' '}
                            · Art. 33 Supervisory: <strong>{b.obligation_assessment.art33_supervisory_notification_state}</strong>{' '}
                            · Art. 34 Data Subject: <strong>{b.obligation_assessment.art34_data_subject_communication_state}</strong>
                          </p>
                          {b.obligation_assessment.missing_fields.length > 0 && (
                            <p className="font-mono text-amber-800 dark:text-amber-300">
                              Missing / Conflict: {b.obligation_assessment.missing_fields.join(', ')}
                            </p>
                          )}
                        </div>
                      )}
                      {b.art33_decision_rationale && <p>{b.art33_decision_rationale}</p>}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      )}

      {/* Modals */}
      <Modal open={sourceModal} onClose={() => setSourceModal(false)} title={t('ثبت منبع مقرراتی (پیش‌نویس)', 'Register Regulatory Source')}>
        <form onSubmit={handleCreateSource} className="space-y-3">
          <input type="text" value={srcTitle} onChange={(e) => setSrcTitle(e.target.value)} placeholder="Document Title *" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" required />
          <input type="text" value={srcAuthority} onChange={(e) => setSrcAuthority(e.target.value)} placeholder="Issuing Authority *" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" required />
          <input type="text" value={srcClause} onChange={(e) => setSrcClause(e.target.value)} placeholder="Exact Clause (never invent)" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setSourceModal(false)} className="px-3 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">{t('انصراف', 'Cancel')}</button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">{t('ثبت', 'Save')}</button>
          </div>
        </form>
      </Modal>

      <Modal open={Boolean(verifyTarget)} onClose={() => setVerifyTarget(null)} title={t('تایید منبع رسمی با SHA-256', 'Verify Official Source')}>
        <form onSubmit={handleVerifySource} className="space-y-3">
          {verifyErr && <div className="p-2 rounded-lg bg-rose-500/10 text-rose-700 text-xs">{verifyErr}</div>}
          <p className="text-xs font-bold">{verifyTarget?.document_title}</p>
          <input type="text" value={verifyHash} onChange={(e) => setVerifyHash(e.target.value)} placeholder="64-character SHA-256 hex digest *" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" required />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setVerifyTarget(null)} className="px-3 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">{t('انصراف', 'Cancel')}</button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-amber-600 text-white font-bold cursor-pointer">{t('تایید', 'Verify')}</button>
          </div>
        </form>
      </Modal>

      <Modal open={soaModal} onClose={() => setSoaModal(false)} title={t('افزودن رکورد SoA', 'Add SoA Entry')}>
        <form onSubmit={handleCreateSoa} className="space-y-3">
          {soaErr && <div className="p-2 rounded-lg bg-rose-500/10 text-rose-700 text-xs">{soaErr}</div>}
          <select value={soaControlId} onChange={(e) => setSoaControlId(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" required>
            <option value="">{t('انتخاب کنترل...', 'Select control...')}</option>
            {controls.map((c) => (
              <option key={c.id} value={c.id}>{c.control_code} — {c.title}</option>
            ))}
          </select>
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input type="checkbox" checked={soaApplicable} onChange={(e) => setSoaApplicable(e.target.checked)} className="accent-emerald-600" />
            <span>{t('قابل اعمال در سازمان', 'Applicable to organization')}</span>
          </label>
          {soaApplicable && (
            <select value={soaStatus} onChange={(e) => setSoaStatus(e.target.value as SoAImplementationStatus)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
              <option value="not_started">not_started</option>
              <option value="planned">planned</option>
              <option value="in_progress">in_progress</option>
              <option value="partial">partial</option>
              <option value="implemented">implemented</option>
            </select>
          )}
          <textarea value={soaJustify} onChange={(e) => setSoaJustify(e.target.value)} rows={3} placeholder={t('توجیه (برای عدم کاربرد حداقل ۱۰ کاراکتر الزامی)', 'Justification (required, min 10 chars when excluded)')} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setSoaModal(false)} className="px-3 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">{t('انصراف', 'Cancel')}</button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">{t('ذخیره', 'Save')}</button>
          </div>
        </form>
      </Modal>

      <Modal open={evModal} onClose={() => setEvModal(false)} title="Link Control Evidence">
        <form onSubmit={handleAddEvidence} className="space-y-3">
          <input type="text" value={evType} onChange={(e) => setEvType(e.target.value)} placeholder="Evidence type" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" required />
          <input type="text" value={evRefId} onChange={(e) => setEvRefId(e.target.value)} placeholder="Evidence Ref ID *" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" required />
          <input type="text" value={evSummary} onChange={(e) => setEvSummary(e.target.value)} placeholder="Summary" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setEvModal(false)} className="px-3 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">Cancel</button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">Link</button>
          </div>
        </form>
      </Modal>

      <Modal open={revModal} onClose={() => setRevModal(false)} title="Record Control Review">
        <form onSubmit={handleAddReview} className="space-y-3">
          <select value={revVerdict} onChange={(e) => setRevVerdict(e.target.value as typeof revVerdict)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
            <option value="effective">effective</option>
            <option value="partially_effective">partially_effective</option>
            <option value="ineffective">ineffective</option>
            <option value="insufficient_evidence">insufficient_evidence</option>
          </select>
          <textarea value={revNotes} onChange={(e) => setRevNotes(e.target.value)} rows={3} minLength={5} placeholder="Review notes *" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" required />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setRevModal(false)} className="px-3 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">Cancel</button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">Save</button>
          </div>
        </form>
      </Modal>

      <Modal open={riskModal} onClose={() => setRiskModal(false)} title={t('ثبت ارزیابی ریسک', 'New Risk Assessment')}>
        <form onSubmit={handleCreateRisk} className="space-y-3">
          <input type="text" value={riskTitle} onChange={(e) => setRiskTitle(e.target.value)} placeholder="Risk title *" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" required />
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="font-bold">Likelihood (1-5)</span>
              <input type="number" min={1} max={5} value={riskLikelihood} onChange={(e) => setRiskLikelihood(Number(e.target.value))} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
            </label>
            <label className="space-y-1">
              <span className="font-bold">Impact (1-5)</span>
              <input type="number" min={1} max={5} value={riskImpact} onChange={(e) => setRiskImpact(Number(e.target.value))} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
            </label>
          </div>
          <p className="font-mono text-xs">Inherent Risk Score: <strong>{riskLikelihood * riskImpact}</strong> / 25</p>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setRiskModal(false)} className="px-3 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">Cancel</button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">Save</button>
          </div>
        </form>
      </Modal>

      <Modal open={rtpModal} onClose={() => setRtpModal(false)} title="Create Risk Treatment Plan (RTP)">
        <form onSubmit={handleCreateRtp} className="space-y-3">
          <select value={rtpRiskId} onChange={(e) => setRtpRiskId(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" required>
            <option value="">Select risk...</option>
            {risks.map((r) => (
              <option key={r.id} value={r.id}>{r.title}</option>
            ))}
          </select>
          <select value={rtpStrategy} onChange={(e) => setRtpStrategy(e.target.value as typeof rtpStrategy)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
            <option value="mitigate">mitigate</option>
            <option value="avoid">avoid</option>
            <option value="transfer">transfer</option>
            <option value="accept">accept</option>
          </select>
          <textarea value={rtpActions} onChange={(e) => setRtpActions(e.target.value)} rows={3} minLength={5} placeholder="Treatment actions *" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" required />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setRtpModal(false)} className="px-3 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">Cancel</button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">Save</button>
          </div>
        </form>
      </Modal>

      <Modal open={breachModal} onClose={() => setBreachModal(false)} title={t('ارزیابی نشت داده شخصی (GDPR)', 'Personal Data Breach Assessment')}>
        <form onSubmit={handleCreateBreach} className="space-y-3">
          <input type="text" value={bIncidentId} onChange={(e) => setBIncidentId(e.target.value)} placeholder="Incident UUID *" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" required />
          {(
            [
              ['Confirmed Personal Data Breach', bIsPdb, setBIsPdb],
              ['GDPR Scope Applies', bGdprScope, setBGdprScope],
              ['Risk to Rights & Freedoms (Art. 33)', bRiskRights, setBRiskRights],
              ['High Risk to Individuals (Art. 34)', bHighRisk, setBHighRisk],
            ] as Array<[string, boolean | null, React.Dispatch<React.SetStateAction<boolean | null>>]>
          ).map(([labelText, val, setter]) => (
            <label key={labelText} className="flex items-center justify-between gap-3 text-xs">
              <span>{labelText}</span>
              <select
                aria-label={labelText}
                value={val === null ? 'unknown' : val ? 'yes' : 'no'}
                onChange={(e) => setter(e.target.value === 'unknown' ? null : e.target.value === 'yes')}
                className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono"
              >
                <option value="unknown">Unassessed (null)</option>
                <option value="yes">Yes (true)</option>
                <option value="no">No (false)</option>
              </select>
            </label>
          ))}
          <input type="datetime-local" value={bAwarenessAt} onChange={(e) => setBAwarenessAt(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
          <textarea value={bRationale} onChange={(e) => setBRationale(e.target.value)} rows={2} placeholder="Decision rationale" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setBreachModal(false)} className="px-3 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">Cancel</button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">Save</button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
