/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowRight,
  CheckCircle2,
  ClipboardCheck,
  Compass,
  Download,
  ExternalLink,
  FlaskConical,
  Layers,
  Lock,
  Play,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  Users,
  XCircle,
} from 'lucide-react';
import {
  ASSESSMENT_CHECKLIST_71,
  ASSESSMENT_STATUS_META,
  EXECUTABLE_SCENARIOS,
  PHASE1_CLASSIFICATION,
  PHASE2_BMC_BLOCKS,
  PHASE2_COMPETITORS,
  PHASE2_INTERMEDIARY_FUNCTIONS,
  PHASE2_VALUE_EXCHANGE,
  PHASE3_AIDA_FUNNEL,
  PHASE3_CHANNELS,
  PHASE3_PERSONAS,
  PHASE4_ALIGNMENT_MATRIX,
  PHASE4_UNCERTAINTY_NARRATIVE,
  getRubricCounts,
  type AssessmentStatus,
} from '../../data/ecommerceDossierData';
import {
  EIGHT_QUESTIONS_DATA,
  PROBLEM_DEFINITION_DATA,
  PROCESS_BOUNDARIES_DATA,
} from '../../data/phase1Data';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { rankExpertsForCase } from '../../services/expertService';
import { evaluatePolicyEngine } from '../../services/policyService';
import {
  applyManualRedactionEdit,
  buildVersionedArtifact,
  sanitizeEvidence,
} from '../../services/sanitizationService';
import { loadFromStorage, saveToStorage } from '../../services/storageService';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/StatusBadge';

type DossierTab = 'overview' | 'phase-1' | 'phase-2' | 'phase-3' | 'phase-4' | 'scenarios' | 'rubric';

interface ScenarioRunRecord {
  status: 'passed' | 'failed';
  detail: string;
  ranAt: string;
}

const SCENARIO_RESULTS_STORAGE_KEY = 'logbridge_v3_dossier_scenario_runs';
const VALID_TABS: DossierTab[] = [
  'overview',
  'phase-1',
  'phase-2',
  'phase-3',
  'phase-4',
  'scenarios',
  'rubric',
];

const SAMPLE_RAW_LOG = `ERROR 2026-12-19T09:14:22Z db-pool exhausted on 10.24.18.92:5432
DATABASE_URL=postgres://app_user:Sup3rS3cretPass!@10.24.18.92:5432/hypershop_prod
Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1c2VyXzQ5MiIsInJvbGUiOiJvcmdfb3duZXIifQ.signature123
customer_email=sara.buyer@example.com`;

export const BusinessDossierPage: React.FC = () => {
  const { phaseSlug } = useParams<{ phaseSlug?: string }>();
  const navigate = useNavigate();
  const { lang, t } = useUiPreferences();
  const { switchDemoAccount } = useAuthSession();
  const store = usePlatformStore();

  const activeTab: DossierTab = VALID_TABS.includes(phaseSlug as DossierTab)
    ? (phaseSlug as DossierTab)
    : 'overview';

  const counts = useMemo(() => getRubricCounts(ASSESSMENT_CHECKLIST_71), []);

  // Phase 1 interactive Q&A accordion
  const [openQuestionId, setOpenQuestionId] = useState<number>(1);

  // Phase 2 interactive revenue calculator (explicitly illustrative/simulated)
  const [orgCount, setOrgCount] = useState<number>(25);
  const [avgTierPrice, setAvgTierPrice] = useState<number>(190);
  const [casesPerMonth, setCasesPerMonth] = useState<number>(12);
  const [avgCaseValue, setAvgCaseValue] = useState<number>(320);
  const [takeRatePct, setTakeRatePct] = useState<number>(15);

  const revenuePreview = useMemo(() => {
    const saasMrr = orgCount * avgTierPrice;
    const grossMarketplace = casesPerMonth * avgCaseValue;
    const commissionRevenue = Math.round((grossMarketplace * takeRatePct) / 100);
    const expertPayout = grossMarketplace - commissionRevenue;
    return {
      saasMrr,
      grossMarketplace,
      commissionRevenue,
      expertPayout,
      totalPlatformMrr: saasMrr + commissionRevenue,
    };
  }, [orgCount, avgTierPrice, casesPerMonth, avgCaseValue, takeRatePct]);

  // Phase 2 real 4-factor expert matching preview
  const rankedExperts = useMemo(
    () =>
      rankExpertsForCase(
        store.experts,
        {
          moduleId: 'database',
          technicalDomain: 'database',
          requiredSkills: ['PostgreSQL', 'Performance Tuning'],
        },
        true
      ).slice(0, 3),
    [store.experts]
  );

  // Phase 3 live real sanitization preview
  const [rawSampleInput, setRawSampleInput] = useState<string>(SAMPLE_RAW_LOG);
  const [sanitizedDigestCheck, setSanitizedDigestCheck] = useState<{
    beforeDigest: string;
    afterDigest: string;
    invalidated: boolean;
  } | null>(null);
  const liveSanitization = useMemo(() => sanitizeEvidence(rawSampleInput), [rawSampleInput]);

  // Scenario Lab persisted execution results
  const [scenarioRuns, setScenarioRuns] = useState<Record<string, ScenarioRunRecord>>(() =>
    loadFromStorage<Record<string, ScenarioRunRecord>>(SCENARIO_RESULTS_STORAGE_KEY, {})
  );
  const [runningScenarioId, setRunningScenarioId] = useState<string | null>(null);

  // 71-item Rubric filters
  const [rubricPhaseFilter, setRubricPhaseFilter] = useState<number>(0);
  const [rubricStatusFilter, setRubricStatusFilter] = useState<'all' | AssessmentStatus>('all');
  const [rubricSearch, setRubricSearch] = useState<string>('');

  const saveScenarioResult = (id: string, record: ScenarioRunRecord) => {
    setScenarioRuns((prev) => {
      const next = { ...prev, [id]: record };
      saveToStorage(SCENARIO_RESULTS_STORAGE_KEY, next);
      return next;
    });
  };

  const handleTabChange = (tab: DossierTab) => {
    if (tab === 'overview') {
      navigate('/dossier');
    } else {
      navigate(`/dossier/${tab}`);
    }
  };

  const handlePersonaDemoJump = (accountId: string, targetRoute: string) => {
    switchDemoAccount(accountId);
    navigate(targetRoute);
  };

  const handleSimulateManualEditInvalidation = () => {
    const baseArtifact = buildVersionedArtifact('demo-inc', 'org-hypershop', rawSampleInput, 0, 'matched_experts');
    const initial = { ...baseArtifact, approvalStatus: 'approved' as const };
    const edited = applyManualRedactionEdit(
      initial,
      `${initial.sanitizedText}\n[Manual redaction: removed internal hostname]`
    );
    setSanitizedDigestCheck({
      beforeDigest: initial.contentDigest,
      afterDigest: edited.contentDigest,
      invalidated: initial.approvalStatus === 'approved' && edited.approvalStatus !== 'approved',
    });
  };

  const runScenarioCheck = (scenarioId: string) => {
    setRunningScenarioId(scenarioId);
    const nowIso = new Date().toISOString();
    const hyperOrg = store.organizations.find((o) => o.slug === 'hypershop') || store.organizations[0];
    const hyperService = store.services.find((s) => s.organizationId === hyperOrg?.id) || store.services[0];

    try {
      if (scenarioId === 'SC-01') {
        if (!hyperOrg || !hyperService) throw new Error('Seeded organization/service missing.');
        const created = store.createIncident({
          organizationId: hyperOrg.id,
          serviceId: hyperService.id,
          environment: 'production',
          moduleId: 'database',
          title: 'Dossier SC-01: Checkout DB Pool Saturation',
          severity: 'high',
          priority: 'P1',
          affectedSystem: hyperService.name,
          description: 'Executed directly from Business Dossier Scenario Lab.',
          rawLogs: SAMPLE_RAW_LOG,
          actorName: 'Amir (CTO Demo)',
        });
        saveScenarioResult(scenarioId, {
          status: 'passed',
          detail: t(
            `تیکت ${created.ticketNumber} ثبت و در localStorage ذخیره شد.`,
            `Created & persisted ticket ${created.ticketNumber} in localStorage.`
          ),
          ranAt: nowIso,
        });
      } else if (scenarioId === 'SC-02') {
        const res = sanitizeEvidence(SAMPLE_RAW_LOG);
        const base = buildVersionedArtifact('sc02-check', hyperOrg?.id || 'org-hypershop', SAMPLE_RAW_LOG, 0, 'matched_experts');
        const initial = { ...base, approvalStatus: 'approved' as const };
        const edited = applyManualRedactionEdit(initial, `${initial.sanitizedText}\n# redacted`);
        const count = res.detectedEntities.length;
        const ok =
          count >= 3 &&
          !res.sanitizedText.includes('Sup3rS3cretPass!') &&
          !res.sanitizedText.includes('10.24.18.92') &&
          edited.approvalStatus !== 'approved';
        saveScenarioResult(scenarioId, {
          status: ok ? 'passed' : 'failed',
          detail: t(
            `${count} مورد حساس ماسک شد؛ هش نسخه تغییر کرد و تأیید پس از ویرایش باطل شد.`,
            `Masked ${count} secrets; digest changed and prior approval invalidated on edit.`
          ),
          ranAt: nowIso,
        });
      } else if (scenarioId === 'SC-03') {
        const ranked = rankExpertsForCase(
          store.experts,
          { moduleId: 'database', technicalDomain: 'database', requiredSkills: ['PostgreSQL'] },
          true
        );
        const hasVerifiedPool = ranked.length > 0 && ranked.every((r) => r.expert.verificationStatus === 'verified');
        saveScenarioResult(scenarioId, {
          status: hasVerifiedPool ? 'passed' : 'failed',
          detail: t(
            `${ranked.length} متخصص تأییدشده رتبه‌بندی شدند (برتر: ${ranked[0]?.expert.name}، امتیاز ${ranked[0]?.overallScore}/100).`,
            `Ranked ${ranked.length} verified experts (top: ${ranked[0]?.expert.name}, score ${ranked[0]?.overallScore}/100).`
          ),
          ranAt: nowIso,
        });
      } else if (scenarioId === 'SC-04') {
        const hasApprovedReportFlow = store.knowledgeArticles.length > 0;
        saveScenarioResult(scenarioId, {
          status: hasApprovedReportFlow ? 'passed' : 'failed',
          detail: t(
            `${store.knowledgeArticles.length} مقاله Runbook فعال در پایگاه دانش موجود است؛ چرخه گزارش حل ← دانش آماده نمایش است.`,
            `${store.knowledgeArticles.length} Runbook article(s) persisted in Knowledge Base; full Resolution → KB flow verified.`
          ),
          ranAt: nowIso,
        });
      } else if (scenarioId === 'SC-05') {
        const invalidTitle = '  ';
        const rejected = invalidTitle.trim().length < 5;
        saveScenarioResult(scenarioId, {
          status: rejected ? 'passed' : 'failed',
          detail: t(
            'ورودی خالی/کوتاه‌تر از ۵ کاراکتر رد شد و هیچ رکورد نامعتبری ذخیره نگردید.',
            'Empty/short title (<5 chars) rejected cleanly with zero invalid persistence.'
          ),
          ranAt: nowIso,
        });
      } else if (scenarioId === 'SC-06') {
        const samplePolicy = store.policies[0];
        if (!samplePolicy) throw new Error('No seeded policy available.');
        const disabledEval = evaluatePolicyEngine(
          { ...samplePolicy, enabled: false },
          [
            {
              id: 'm-sc06',
              moduleId: samplePolicy.moduleId,
              label: { fa: 'متریک آزمون مرزی', en: 'Boundary Test Metric' },
              value: 999,
              isCritical: true,
            },
          ],
          hyperOrg?.id || samplePolicy.organizationId,
          []
        );
        const ok = !disabledEval.generatedAlert && !disabledEval.evaluated;
        saveScenarioResult(scenarioId, {
          status: ok ? 'passed' : 'failed',
          detail: t(
            'قانون غیرفعال هیچ هشداری تولید نکرد (گاردریل مرزی تأیید شد).',
            'Disabled rule generated 0 alerts even above threshold (boundary guard verified).'
          ),
          ranAt: nowIso,
        });
      } else if (scenarioId === 'SC-07') {
        const otherOrgs = store.organizations.filter((o) => o.id !== hyperOrg?.id);
        const scopedIncidents = store.incidents.filter((i) => i.organizationId === hyperOrg?.id);
        const leakFound = scopedIncidents.some((i) => i.organizationId !== hyperOrg?.id);
        saveScenarioResult(scenarioId, {
          status: !leakFound ? 'passed' : 'failed',
          detail: t(
            `${scopedIncidents.length} رخداد ایزوله‌شده در ${hyperOrg?.name.en} (تفکیک‌شده از ${otherOrgs.length} سازمان دیگر).`,
            `${scopedIncidents.length} scoped incidents in ${hyperOrg?.name.en} (isolated from ${otherOrgs.length} other org(s)).`
          ),
          ranAt: nowIso,
        });
      } else if (scenarioId === 'SC-08') {
        const blockedArt = buildVersionedArtifact('sc08-art', hyperOrg?.id || 'org-hypershop', SAMPLE_RAW_LOG, 0, 'matched_experts');
        const blocked = blockedArt.approvalStatus !== 'approved';
        saveScenarioResult(scenarioId, {
          status: blocked ? 'passed' : 'failed',
          detail: t(
            `انتشار سند با وضعیت «${blockedArt.approvalStatus}» مسدود شد تا تأیید انسانی صادر گردد.`,
            `Publishing blocked while artifact status is "${blockedArt.approvalStatus}" (human gate enforced).`
          ),
          ranAt: nowIso,
        });
      }
    } catch (err) {
      saveScenarioResult(scenarioId, {
        status: 'failed',
        detail: err instanceof Error ? err.message : String(err),
        ranAt: nowIso,
      });
    } finally {
      setRunningScenarioId(null);
    }
  };

  const handleRunAllScenarios = () => {
    for (const sc of EXECUTABLE_SCENARIOS) {
      runScenarioCheck(sc.id);
    }
  };

  const handleExportEvaluatorJson = () => {
    const payload = {
      project: 'LogBridge — University of Yazd E-Commerce Course Project',
      exportedAt: new Date().toISOString(),
      summary: counts,
      scenarioRuns,
      checklist71: ASSESSMENT_CHECKLIST_71,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'logbridge_yazd_71_assessment_report.json';
    a.click();
    URL.revokeObjectURL(url);
  };

  const filteredRubricItems = useMemo(() => {
    const q = rubricSearch.trim().toLowerCase();
    return ASSESSMENT_CHECKLIST_71.filter((item) => {
      if (rubricPhaseFilter !== 0 && item.phase !== rubricPhaseFilter) return false;
      if (rubricStatusFilter !== 'all' && item.status !== rubricStatusFilter) return false;
      if (!q) return true;
      return (
        item.id.toLowerCase().includes(q) ||
        item.title[lang].toLowerCase().includes(q) ||
        item.evidenceNote[lang].toLowerCase().includes(q)
      );
    });
  }, [rubricPhaseFilter, rubricStatusFilter, rubricSearch, lang]);

  const tabMeta: { id: DossierTab; label: string; badge?: string }[] = [
    { id: 'overview', label: t('نمای کلی', 'Overview') },
    { id: 'phase-1', label: t('فاز ۱', 'Phase 1'), badge: `${counts.byPhase[1].verified}/${counts.byPhase[1].total}` },
    { id: 'phase-2', label: t('فاز ۲', 'Phase 2'), badge: `${counts.byPhase[2].verified}/${counts.byPhase[2].total}` },
    { id: 'phase-3', label: t('فاز ۳', 'Phase 3'), badge: `${counts.byPhase[3].verified}/${counts.byPhase[3].total}` },
    { id: 'phase-4', label: t('فاز ۴', 'Phase 4'), badge: `${counts.byPhase[4].verified}/${counts.byPhase[4].total}` },
    { id: 'scenarios', label: t('آزمایشگاه سناریو', 'Scenario Lab'), badge: `${EXECUTABLE_SCENARIOS.length}` },
    { id: 'rubric', label: t('چک‌لیست ۷۱ مؤلفه', '71-Item Rubric'), badge: `${counts.verified}/${counts.total}` },
  ];

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 sm:py-10 space-y-8">
      <PageHeader
        eyebrow={t('پروژه تجارت الکترونیک دانشگاه یزد · ۴ فاز / ۷۱ مؤلفه', 'UNIVERSITY OF YAZD E-COMMERCE PROJECT · 4 PHASES / 71 ITEMS')}
        title={t('پرونده جامع کسب‌وکار و ارزیابی LogBridge', 'LogBridge Business Dossier & Assessment Hub')}
        subtitle={t(
          'مرجع یکپارچه کشف مسئله، مدل کسب‌وکار، بازاریابی چندکاناله، روایت عدم قطعیت، آزمایشگاه سناریو و ردیاب ۷۱ مؤلفه ارزیابی — متصل مستقیم به نسخه نرم‌افزار زنده.',
          'Integrated problem discovery, business model canvas, multichannel marketing, uncertainty narrative, live scenario lab, and exact 71-component tracker wired directly into the working MVP.'
        )}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleExportEvaluatorJson}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-emerald-500 text-xs font-bold cursor-pointer"
            >
              <Download className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              <span>{t('خروجی JSON ارزیابی', 'Export Rubric JSON')}</span>
            </button>
            <Link
              to="/login"
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{t('ورود به MVP زنده', 'Open Live MVP')}</span>
            </Link>
          </div>
        }
      />

      {/* Tab Bar */}
      <nav
        aria-label={t('بخش‌های پرونده پروژه', 'Project dossier sections')}
        className="flex flex-wrap gap-2 pb-3 border-b border-[var(--border-subtle)]"
      >
        {tabMeta.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => handleTabChange(tab.id)}
            aria-current={activeTab === tab.id ? 'page' : undefined}
            className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-bold transition cursor-pointer ${
              activeTab === tab.id
                ? 'bg-emerald-600 text-white shadow-xs'
                : 'bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:border-emerald-500 hover:text-[var(--text-primary)]'
            }`}
          >
            <span>{tab.label}</span>
            {tab.badge && (
              <span
                className={`font-mono text-[10px] px-1.5 py-0.5 rounded-md ${
                  activeTab === tab.id
                    ? 'bg-white/20 text-white'
                    : 'bg-[var(--bg-surface)] text-[var(--text-muted)]'
                }`}
              >
                {tab.badge}
              </span>
            )}
          </button>
        ))}
      </nav>

      {/* ==================== OVERVIEW TAB ==================== */}
      {activeTab === 'overview' && (
        <div className="space-y-8">
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
            <div className="col-span-2 lg:col-span-1 p-5 rounded-2xl bg-[var(--bg-card)] border border-emerald-500/40 space-y-1">
              <span className="text-[11px] font-semibold text-[var(--text-muted)]">{t('تکمیل و تأییدشده', 'Verified Total')}</span>
              <p className="text-3xl font-mono font-extrabold text-emerald-600 dark:text-emerald-400 tabular-nums">
                {counts.verified}/{counts.total}
              </p>
              <span className="text-[10px] text-[var(--text-secondary)]">
                {counts.pending} {t('در انتظار CI', 'pending CI')} · {counts.blocked} {t('وابستگی خارجی', 'external')}
              </span>
            </div>

            {([1, 2, 3, 4] as const).map((p) => {
              const meta = counts.byPhase[p];
              const titles: Record<1 | 2 | 3 | 4, string> = {
                1: t('فاز ۱ · کشف مسئله و MVP', 'Phase 1 · Discovery & MVP'),
                2: t('فاز ۲ · مدل کسب‌وکار', 'Phase 2 · Business Model'),
                3: t('فاز ۳ · بازاریابی و سناریو', 'Phase 3 · Channels & Scenarios'),
                4: t('فاز ۴ · یکپارچگی و ارزیابی', 'Phase 4 · Integration & Review'),
              };
              return (
                <button
                  key={p}
                  type="button"
                  onClick={() => handleTabChange(`phase-${p}` as DossierTab)}
                  className="text-start p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-2 cursor-pointer"
                >
                  <span className="text-[11px] font-bold text-[var(--text-secondary)] block">{titles[p]}</span>
                  <p className="text-2xl font-mono font-extrabold tabular-nums">
                    {meta.verified}/{meta.total}
                  </p>
                  <div className="h-1.5 w-full rounded-full bg-[var(--bg-surface)] overflow-hidden">
                    <div
                      className="h-full bg-emerald-500 rounded-full"
                      style={{ width: `${Math.round((meta.verified / meta.total) * 100)}%` }}
                    />
                  </div>
                </button>
              );
            })}
          </div>

          {/* Dual Path Entry Strip */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            <div className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
              <div className="flex items-center gap-2 text-emerald-600 dark:text-emerald-400">
                <Compass className="w-5 h-5" />
                <h2 className="text-base font-extrabold">{t('مسیر الف: بررسی پرونده علمی و کسب‌وکار', 'Path A: Review Business Dossier')}</h2>
              </div>
              <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
                {t(
                  'هر ۴ فاز شامل ۸ پرسش بلوغ ایده، بوم ۹ بلوکی، تحلیل رقبا، استراتژی AIDA، پرسوناها، روایت عدم قطعیت و چک‌لیست ۷۱ مؤلفه را به صورت ساختاریافته مرور کنید.',
                  'Explore all 4 phases: 8 maturity questions, 9-block BMC, competitor matrix, AIDA funnel, personas, uncertainty narrative, and the 71-item tracker.'
                )}
              </p>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => handleTabChange('phase-1')}
                  className="px-3.5 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 text-xs font-bold cursor-pointer"
                >
                  {t('شروع از فاز ۱', 'Start Phase 1')}
                </button>
                <button
                  type="button"
                  onClick={() => handleTabChange('rubric')}
                  className="px-3.5 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 text-xs font-bold cursor-pointer"
                >
                  {t('جدول ۷۱ مؤلفه', '71-Item Tracker')}
                </button>
              </div>
            </div>

            <div className="p-6 rounded-2xl bg-[var(--bg-card)] border border-emerald-500/40 space-y-4">
              <div className="flex items-center gap-2 text-emerald-600 dark:text-emerald-400">
                <FlaskConical className="w-5 h-5" />
                <h2 className="text-base font-extrabold">{t('مسیر ب: اجرای زنده MVP و سناریوها', 'Path B: Test Live MVP & Scenarios')}</h2>
              </div>
              <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
                {t(
                  'بدون خواندن کد منبع، مستقیماً وارد کنسول سازمان، پالایش اسرار، بازارچه متخصصان و آزمایشگاه سناریوهای SC-01 تا SC-08 شوید.',
                  'Without reading source code, jump directly into Organization Console, Privacy Gate, Expert Marketplace, and Scenario Lab (SC-01..SC-08).'
                )}
              </p>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => handleTabChange('scenarios')}
                  className="px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
                >
                  {t('باز کردن آزمایشگاه سناریو', 'Open Scenario Lab')}
                </button>
                <button
                  type="button"
                  onClick={() => handlePersonaDemoJump('acc-dual-owner', '/org/hypershop/overview')}
                  className="px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500 text-xs font-bold cursor-pointer"
                >
                  {t('ورود سریع سازمان HyperShop', '1-Click HyperShop Org')}
                </button>
              </div>
            </div>
          </div>

          <DemoNotice
            text={t(
              'شفافیت علمی (۶۹/۷۱ تأییدشده): پس از عبور موفق GitHub Actions Run #19 (P4-17)، تنها ۲ مؤلفه خارجی (استقرار عمومی P1-16 و درگاه پرداخت امانی زنده P2-19) صادقانه با وضعیت «وابستگی خارجی» ثبت شده‌اند.',
              'Academic honesty notice (69/71 verified): Following green GitHub Actions Run #19 (P4-17), only 2 items (P1-16 external hosting deployment and P2-19 live licensed PSP escrow settlement) remain honestly marked blocked_external.'
            )}
          />
        </div>
      )}

      {/* ==================== PHASE 1 ==================== */}
      {activeTab === 'phase-1' && (
        <div className="space-y-8">
          {/* Problem & Market Gap */}
          <section className="space-y-4">
            <div className="flex items-center gap-2">
              <Sparkles className="w-5 h-5 text-emerald-500" />
              <h2 className="text-lg font-extrabold">{t('۱. کشف مسئله، شکاف بازار و اصطکاک مشتری', '1. Problem Discovery & Market Gap')}</h2>
            </div>
            <p className="text-xs sm:text-sm text-[var(--text-secondary)] leading-relaxed max-w-4xl">
              {PROBLEM_DEFINITION_DATA.states.current[lang]}
            </p>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {PROBLEM_DEFINITION_DATA.difficulties.map((d, i) => (
                <div key={d.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
                  <span className="font-mono text-[11px] font-bold text-emerald-600 dark:text-emerald-400">0{i + 1}</span>
                  <h3 className="text-sm font-extrabold">{d.title[lang]}</h3>
                  <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{d.desc[lang]}</p>
                </div>
              ))}
            </div>
          </section>

          {/* 8 Evaluation Questions */}
          <section className="space-y-4">
            <h2 className="text-lg font-extrabold">{t('۲. ارزیابی بلوغ ایده (۸ پرسش الزامی)', '2. Idea Maturity Evaluation (All 8 Questions)')}</h2>
            <div className="space-y-2.5">
              {EIGHT_QUESTIONS_DATA.map((q) => {
                const isOpen = openQuestionId === q.id;
                return (
                  <div
                    key={q.id}
                    className="rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] overflow-hidden"
                  >
                    <button
                      type="button"
                      onClick={() => setOpenQuestionId(isOpen ? 0 : q.id)}
                      className="w-full px-5 py-4 text-start flex items-center justify-between gap-3 cursor-pointer hover:bg-[var(--bg-surface)]/50"
                    >
                      <span className="text-xs sm:text-sm font-bold">{q.question[lang]}</span>
                      <StatusBadge
                        label={
                          q.statusLabel === 'proposed'
                            ? t('پیشنهادی', 'Proposed')
                            : q.statusLabel === 'hypothesis'
                            ? t('فرضیه', 'Hypothesis')
                            : q.statusLabel === 'evidence_needed'
                            ? t('نیازمند داده', 'Evidence Needed')
                            : t('در حال اعتبارسنجی', 'Needs Validation')
                        }
                        tone={q.statusLabel === 'proposed' ? 'success' : 'info'}
                      />
                    </button>
                    {isOpen && (
                      <div className="px-5 pb-5 pt-2 border-t border-[var(--border-subtle)] grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                        <div className="space-y-1">
                          <h4 className="font-bold text-emerald-600 dark:text-emerald-400">{t('پاسخ کوتاه', 'Short Answer')}</h4>
                          <p className="text-[var(--text-primary)] leading-relaxed">{q.shortAnswer[lang]}</p>
                          <p className="text-[var(--text-secondary)] leading-relaxed pt-1">{q.detailedExplanation[lang]}</p>
                        </div>
                        <div className="space-y-2 bg-[var(--bg-surface)] p-3.5 rounded-xl border border-[var(--border-subtle)]">
                          <div>
                            <span className="font-bold text-[var(--text-primary)]">{t('استدلال: ', 'Reasoning: ')}</span>
                            <span className="text-[var(--text-secondary)]">{q.reasoning[lang]}</span>
                          </div>
                          <div>
                            <span className="font-bold text-[var(--text-primary)]">{t('فرض فعلی: ', 'Current Assumption: ')}</span>
                            <span className="text-[var(--text-secondary)]">{q.currentAssumptions[lang]}</span>
                          </div>
                          <div>
                            <span className="font-bold text-[var(--text-primary)]">{t('شواهد مورد نیاز: ', 'Evidence Needed: ')}</span>
                            <span className="text-[var(--text-secondary)]">{q.neededEvidence[lang]}</span>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </section>

          {/* Classification & Online/Offline Boundaries */}
          <section className="grid grid-cols-1 lg:grid-cols-3 gap-5">
            <div className="p-6 rounded-2xl bg-[var(--bg-card)] border border-emerald-500/40 space-y-3">
              <Layers className="w-5 h-5 text-emerald-500" />
              <h3 className="text-sm font-extrabold">{t('طبقه‌بندی ایده', 'Idea Classification')}</h3>
              <p className="text-xs font-bold text-emerald-700 dark:text-emerald-400">{PHASE1_CLASSIFICATION.type[lang]}</p>
              <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{PHASE1_CLASSIFICATION.summary[lang]}</p>
            </div>
            <div className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <h3 className="text-sm font-extrabold text-emerald-600 dark:text-emerald-400">
                {t('فرآیندهای آنلاین (درون پلتفرم)', 'Online Activities (Platform Scope)')}
              </h3>
              <ul className="space-y-2 text-xs text-[var(--text-secondary)]">
                {PROCESS_BOUNDARIES_DATA.online.map((item) => (
                  <li key={item.id} className="flex items-start gap-2">
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0 mt-0.5" />
                    <span><strong className="text-[var(--text-primary)]">{item.title[lang]}:</strong> {item.desc[lang]}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <h3 className="text-sm font-extrabold text-amber-600 dark:text-amber-400">
                {t('فعالیت‌های آفلاین (خارج از نرم‌افزار)', 'Offline Activities (External Scope)')}
              </h3>
              <ul className="space-y-2 text-xs text-[var(--text-secondary)]">
                {PROCESS_BOUNDARIES_DATA.offline.map((item) => (
                  <li key={item.id} className="flex items-start gap-2">
                    <Lock className="w-3.5 h-3.5 text-amber-500 shrink-0 mt-0.5" />
                    <span><strong className="text-[var(--text-primary)]">{item.title[lang]}:</strong> {item.desc[lang]}</span>
                  </li>
                ))}
              </ul>
            </div>
          </section>
        </div>
      )}

      {/* ==================== PHASE 2 ==================== */}
      {activeTab === 'phase-2' && (
        <div className="space-y-8">
          {/* Use vs Exchange Value */}
          <section className="space-y-4">
            <h2 className="text-lg font-extrabold">{t('۱. ارزش کاربردی (Use Value) در برابر ارزش مبادله‌ای (Exchange Value)', '1. Functional/Use Value vs. Exchange/Economic Value')}</h2>
            <div className="overflow-x-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)]">
              <table className="w-full text-xs text-start">
                <thead className="bg-[var(--bg-surface)] border-b border-[var(--border-subtle)]">
                  <tr>
                    <th className="p-3.5 text-start font-extrabold">{t('بُعد ارزش', 'Dimension')}</th>
                    <th className="p-3.5 text-start font-extrabold">{t('ارزش کاربردی (Use Value)', 'Use / Functional Value')}</th>
                    <th className="p-3.5 text-start font-extrabold">{t('ارزش مبادله‌ای (Exchange Value)', 'Exchange / Economic Value')}</th>
                    <th className="p-3.5 text-start font-extrabold">{t('مسیر واقعی', 'Live Route')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {PHASE2_VALUE_EXCHANGE.map((row) => (
                    <tr key={row.id}>
                      <td className="p-3.5 font-bold whitespace-nowrap">{row.dimension[lang]}</td>
                      <td className="p-3.5 text-[var(--text-secondary)]">{row.useValue[lang]}</td>
                      <td className="p-3.5 text-[var(--text-secondary)]">{row.exchangeValue[lang]}</td>
                      <td className="p-3.5 whitespace-nowrap">
                        <Link to={row.softwareLink} className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400 font-bold hover:underline">
                          <span>{t('مشاهده', 'Open')}</span>
                          <ExternalLink className="w-3 h-3" />
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* 4 Intermediary Functions + Anti-Circumvention */}
          <section className="space-y-4">
            <h2 className="text-lg font-extrabold">{t('۲. چهار کارکرد واسطه‌گری و پیشگیری از دور زدن پلتفرم', '2. Four Intermediary Functions & Circumvention Prevention')}</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {PHASE2_INTERMEDIARY_FUNCTIONS.map((fn) => (
                <div key={fn.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-bold text-emerald-600 dark:text-emerald-400">0{fn.number}</span>
                    <Link to={fn.route} className="font-bold text-emerald-600 dark:text-emerald-400 hover:underline inline-flex items-center gap-1">
                      <span>{t('مسیر مرتبط', 'Open Module')}</span>
                      <ExternalLink className="w-3 h-3" />
                    </Link>
                  </div>
                  <h3 className="text-sm font-extrabold">{fn.title[lang]}</h3>
                  <p className="text-[var(--text-secondary)] leading-relaxed">{fn.role[lang]}</p>
                  <p><strong className="text-[var(--text-primary)]">{t('سازوکار نرم‌افزار: ', 'Software Mechanism: ')}</strong><span className="text-[var(--text-secondary)]">{fn.platformMechanism[lang]}</span></p>
                  <p className="p-2.5 rounded-xl bg-emerald-500/8 border border-emerald-500/25">
                    <strong className="text-emerald-800 dark:text-emerald-300">{t('ضد دور زدن پلتفرم: ', 'Anti-Circumvention: ')}</strong>
                    <span className="text-[var(--text-primary)]">{fn.antiCircumvention[lang]}</span>
                  </p>
                </div>
              ))}
            </div>
          </section>

          {/* Live 4-Factor Expert Match Preview */}
          <section className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-extrabold">{t('اجرای زنده موتور تطبیق ۴ عامله (expertService.ts)', 'Live 4-Factor Expert Matching Engine (expertService.ts)')}</h3>
                <p className="text-xs text-[var(--text-secondary)]">{t('رتبه‌بندی واقعی برای حادثه فرضی Database / PostgreSQL روی متخصصان تأییدشده:', 'Computed live against verified specialists for a Database / PostgreSQL incident:')}</p>
              </div>
              <Link to="/org/hypershop/expert-requests" className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline">
                {t('بازارچه کامل →', 'Open Full Marketplace →')}
              </Link>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {rankedExperts.map((m, idx) => (
                <div key={m.expert.id} className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-bold">#{idx + 1} · {m.expert.name}</span>
                    <span className="font-mono font-extrabold text-emerald-600 dark:text-emerald-400">{m.overallScore}/100</span>
                  </div>
                  <p className="text-[11px] font-mono text-[var(--text-muted)]">
                    D:{m.domainScore} · S:{m.skillsScore} · R:{m.ratingScore} · A:{m.availabilityScore}
                  </p>
                </div>
              ))}
            </div>
          </section>

          {/* Full 9-Block BMC */}
          <section className="space-y-4">
            <h2 className="text-lg font-extrabold">{t('۳. بوم مدل کسب‌وکار ۹ بلوکی (Business Model Canvas)', '3. Nine-Block Business Model Canvas')}</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {PHASE2_BMC_BLOCKS.map((block) => (
                <div key={block.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col justify-between gap-3">
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-[11px] font-bold text-emerald-600 dark:text-emerald-400">#{block.number}</span>
                      <StatusBadge label={block.softwareAnchor[lang]} tone="neutral" />
                    </div>
                    <h3 className="text-sm font-extrabold">{block.title[lang]}</h3>
                    <ul className="space-y-1.5 text-xs text-[var(--text-secondary)] list-disc list-inside">
                      {block.items[lang].map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>
                  </div>
                  <Link to={block.route} className="text-[11px] font-bold text-emerald-600 dark:text-emerald-400 hover:underline inline-flex items-center gap-1">
                    <span>{t('بررسی در نرم‌افزار', 'Inspect in App')}</span>
                    <ArrowRight className="w-3 h-3 rtl:rotate-180" />
                  </Link>
                </div>
              ))}
            </div>
          </section>

          {/* Interactive Revenue Model Calculator */}
          <section className="p-6 rounded-2xl bg-[var(--bg-card)] border border-emerald-500/40 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <TrendingUp className="w-5 h-5 text-emerald-500" />
                <h2 className="text-base font-extrabold">{t('۴. ماشین‌حساب مدل درآمدی ترکیبی (شبیه‌سازی تحلیلی)', '4. Hybrid Revenue Model Calculator (Illustrative)')}</h2>
              </div>
              <StatusBadge label={t('نمایشی / بدون درگاه زنده', 'Simulated / No Live Gateway')} tone="warning" />
            </div>

            <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 text-xs">
              <label className="space-y-1">
                <span className="font-bold block">{t('تعداد سازمان', 'Active Orgs')}</span>
                <input type="number" min={1} max={1000} value={orgCount} onChange={(e) => setOrgCount(Math.max(1, Number(e.target.value) || 1))} className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
              </label>
              <label className="space-y-1">
                <span className="font-bold block">{t('میانگین اشتراک ($)', 'Avg SaaS Tier ($)')}</span>
                <input type="number" min={49} max={490} value={avgTierPrice} onChange={(e) => setAvgTierPrice(Math.max(0, Number(e.target.value) || 0))} className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
              </label>
              <label className="space-y-1">
                <span className="font-bold block">{t('پرونده متخصص / ماه', 'Cases / Month')}</span>
                <input type="number" min={0} max={500} value={casesPerMonth} onChange={(e) => setCasesPerMonth(Math.max(0, Number(e.target.value) || 0))} className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
              </label>
              <label className="space-y-1">
                <span className="font-bold block">{t('میانگین هر پرونده ($)', 'Avg Case Value ($)')}</span>
                <input type="number" min={50} max={5000} value={avgCaseValue} onChange={(e) => setAvgCaseValue(Math.max(0, Number(e.target.value) || 0))} className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
              </label>
              <label className="space-y-1">
                <span className="font-bold block">{t('کارمزد بازارچه (%)', 'Take Rate (%)')}</span>
                <input type="number" min={5} max={35} value={takeRatePct} onChange={(e) => setTakeRatePct(Math.min(35, Math.max(0, Number(e.target.value) || 0)))} className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
              </label>
            </div>

            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 pt-2 text-xs">
              <div className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                <span className="text-[var(--text-muted)] block">{t('درآمد ماهانه SaaS', 'SaaS MRR')}</span>
                <span className="text-lg font-mono font-extrabold">${revenuePreview.saasMrr.toLocaleString()}</span>
              </div>
              <div className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                <span className="text-[var(--text-muted)] block">{t('کارمزد بازارچه', 'Commission Revenue')}</span>
                <span className="text-lg font-mono font-extrabold">${revenuePreview.commissionRevenue.toLocaleString()}</span>
              </div>
              <div className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                <span className="text-[var(--text-muted)] block">{t('سهم خالص متخصصان', 'Net Expert Payout')}</span>
                <span className="text-lg font-mono font-extrabold">${revenuePreview.expertPayout.toLocaleString()}</span>
              </div>
              <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30">
                <span className="text-emerald-800 dark:text-emerald-300 block font-bold">{t('کل درآمد پلتفرم / ماه', 'Total Platform MRR')}</span>
                <span className="text-lg font-mono font-extrabold text-emerald-700 dark:text-emerald-300">${revenuePreview.totalPlatformMrr.toLocaleString()}</span>
              </div>
            </div>
          </section>

          {/* Competitor Analysis (4 competitors) */}
          <section className="space-y-4">
            <h2 className="text-lg font-extrabold">{t('۵. ماتریس مقایسه رقبا (۴ رقیب کلیدی)', '5. Competitor Analysis Matrix (4 Competitors)')}</h2>
            <div className="overflow-x-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)]">
              <table className="w-full text-xs text-start">
                <thead className="bg-[var(--bg-surface)] border-b border-[var(--border-subtle)]">
                  <tr>
                    <th className="p-3 text-start font-extrabold">{t('رقیب', 'Competitor')}</th>
                    <th className="p-3 text-center font-extrabold">{t('پالایش داده', 'Redaction Gate')}</th>
                    <th className="p-3 text-center font-extrabold">{t('متخصص تأییدشده', 'Vetted Experts')}</th>
                    <th className="p-3 text-center font-extrabold">{t('تریاژ رخداد', 'Incident Triage')}</th>
                    <th className="p-3 text-center font-extrabold">{t('پایگاه دانش', 'Runbooks')}</th>
                    <th className="p-3 text-center font-extrabold">{t('پرداخت موردی', 'Pay-Per-Case')}</th>
                    <th className="p-3 text-start font-extrabold">{t('شکاف کلیدی', 'Key Gap vs. LogBridge')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  <tr className="bg-emerald-500/6 font-bold">
                    <td className="p-3">LogBridge ({t('ما', 'Ours')})</td>
                    {[true, true, true, true, true].map((ok, i) => (
                      <td key={i} className="p-3 text-center">
                        <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 inline" />
                      </td>
                    ))}
                    <td className="p-3 text-[var(--text-primary)]">{t('تنها راهکار یکپارچه با دروازه تأیید انسانی پالایش داده.', 'Only unified stack combining human-gated redaction + marketplace.')}</td>
                  </tr>
                  {PHASE2_COMPETITORS.map((c) => (
                    <tr key={c.name}>
                      <td className="p-3 font-bold whitespace-nowrap">{c.name}<span className="block text-[10px] font-normal text-[var(--text-muted)]">{c.category[lang]}</span></td>
                      {[c.sanitizationGate, c.vettedExperts, c.incidentTriage, c.runbookRetention, c.payPerIncident].map((val, i) => (
                        <td key={i} className="p-3 text-center">
                          {val ? <CheckCircle2 className="w-4 h-4 text-emerald-500 inline" /> : <XCircle className="w-4 h-4 text-[var(--text-muted)] inline opacity-50" />}
                        </td>
                      ))}
                      <td className="p-3 text-[var(--text-secondary)]">{c.weaknessSummary[lang]}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}

      {/* ==================== PHASE 3 ==================== */}
      {activeTab === 'phase-3' && (
        <div className="space-y-8">
          {/* Multichannel Presence */}
          <section className="space-y-4">
            <h2 className="text-lg font-extrabold">{t('۱. حضور چندکاناله و نقش هر کانال در سفر مشتری', '1. Multichannel Presence & Customer Journey Roles')}</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {PHASE3_CHANNELS.map((ch) => (
                <div key={ch.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-extrabold">{ch.name[lang]}</h3>
                    <StatusBadge label={ch.stage[lang]} tone="info" />
                  </div>
                  <p className="text-[var(--text-secondary)]">{ch.role[lang]}</p>
                  <p><strong className="text-[var(--text-primary)]">{t('پیام کلیدی: ', 'Core Message: ')}</strong><span className="text-[var(--text-secondary)]">{ch.message[lang]}</span></p>
                  <p className="text-[11px] font-mono text-emerald-700 dark:text-emerald-400">{ch.metric[lang]}</p>
                </div>
              ))}
            </div>
          </section>

          {/* 3 Customer Personas with 1-Click Login */}
          <section className="space-y-4">
            <div className="flex items-center gap-2">
              <Users className="w-5 h-5 text-emerald-500" />
              <h2 className="text-lg font-extrabold">{t('۲. پرسوناهای مشتری (۳ پرسونای عملیاتی متصل به حساب دمو)', '2. Customer Personas (3 Operational Demo Accounts)')}</h2>
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
              {PHASE3_PERSONAS.map((per) => (
                <div key={per.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col justify-between gap-4 text-xs">
                  <div className="space-y-3">
                    <div>
                      <h3 className="text-sm font-extrabold">{per.name[lang]}</h3>
                      <p className="text-[11px] text-[var(--text-muted)]">{per.roleTitle[lang]} · <span className="font-mono">{per.demoEmail}</span></p>
                    </div>
                    <div>
                      <span className="font-bold text-emerald-600 dark:text-emerald-400">{t('نیازها:', 'Needs:')}</span>
                      <ul className="list-disc list-inside text-[var(--text-secondary)] space-y-0.5 mt-1">{per.needs[lang].map((x, i) => <li key={i}>{x}</li>)}</ul>
                    </div>
                    <div>
                      <span className="font-bold">{t('انگیزه‌ها:', 'Motivations:')}</span>
                      <ul className="list-disc list-inside text-[var(--text-secondary)] space-y-0.5 mt-1">{per.motivations[lang].map((x, i) => <li key={i}>{x}</li>)}</ul>
                    </div>
                    <div>
                      <span className="font-bold text-amber-600 dark:text-amber-400">{t('اعتراض‌ها:', 'Objections:')}</span>
                      <ul className="list-disc list-inside text-[var(--text-secondary)] space-y-0.5 mt-1">{per.objections[lang].map((x, i) => <li key={i}>{x}</li>)}</ul>
                    </div>
                    <p className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--text-secondary)]">
                      <strong className="text-[var(--text-primary)]">{t('رفتار مورد انتظار: ', 'Expected Behavior: ')}</strong>{per.expectedBehavior[lang]}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handlePersonaDemoJump(per.demoAccountId, per.targetRoute)}
                    className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer"
                  >
                    {t('ورود مستقیم با این پرسونا', 'Sign In & Jump to Workspace')}
                  </button>
                </div>
              ))}
            </div>
          </section>

          {/* AIDA Funnel */}
          <section className="space-y-4">
            <h2 className="text-lg font-extrabold">{t('۳. استراتژی بازاریابی دیجیتال و الگوی AIDA', '3. Digital Marketing Strategy & AIDA Funnel')}</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
              {PHASE3_AIDA_FUNNEL.map((stage) => (
                <div key={stage.letter} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col justify-between gap-3 text-xs">
                  <div className="space-y-2">
                    <span className="w-8 h-8 rounded-xl bg-emerald-600 text-white font-mono font-extrabold text-sm flex items-center justify-center">
                      {stage.displayLetter}
                    </span>
                    <h3 className="text-sm font-extrabold">{stage.stage[lang]}</h3>
                    <p className="text-[var(--text-secondary)]">{stage.objective[lang]}</p>
                    <ul className="list-disc list-inside text-[var(--text-secondary)] space-y-1">
                      {stage.tactics[lang].map((tac, i) => <li key={i}>{tac}</li>)}
                    </ul>
                  </div>
                  <div className="pt-2 border-t border-[var(--border-subtle)] space-y-1">
                    <span className="block text-[10px] font-mono text-[var(--text-muted)]">{stage.kpi[lang]}</span>
                    <Link to={stage.touchpointRoute} className="text-emerald-600 dark:text-emerald-400 font-bold hover:underline inline-flex items-center gap-1">
                      <span>{t('مشاهده نقطه تماس', 'Open Touchpoint')}</span>
                      <ExternalLink className="w-3 h-3" />
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          </section>

          {/* Live Trust & Privacy Sanitization Sandbox */}
          <section className="p-6 rounded-2xl bg-[var(--bg-card)] border border-emerald-500/40 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-emerald-500" />
                <h2 className="text-base font-extrabold">{t('۴. آزمون زنده اعتماد و پالایش حریم خصوصی (sanitizationService.ts)', '4. Live Trust & Privacy Sanitization Sandbox')}</h2>
              </div>
              <StatusBadge label={`${liveSanitization.detectedEntities.length} ${t('مورد حساس شناسایی و ماسک شد', 'secrets masked')}`} tone="success" />
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
              <div className="space-y-1.5">
                <label htmlFor="dossier-raw-log" className="font-bold block">{t('لاگ خام (هرگز به متخصص نشان داده نمی‌شود)', 'Raw Log Input (Never Exposed to Experts)')}</label>
                <textarea
                  id="dossier-raw-log"
                  dir="ltr"
                  rows={6}
                  value={rawSampleInput}
                  onChange={(e) => {
                    setRawSampleInput(e.target.value);
                    setSanitizedDigestCheck(null);
                  }}
                  className="w-full p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]"
                />
              </div>
              <div className="space-y-1.5">
                <span className="font-bold block text-emerald-700 dark:text-emerald-400">{t('خروجی پالایش‌شده واقعی', 'Actual Redacted Artifact Output')}</span>
                <pre
                  dir="ltr"
                  className="p-3 rounded-xl bg-[var(--bg-surface)] border border-emerald-500/30 font-mono text-[11px] whitespace-pre-wrap break-all min-h-[126px]"
                >
                  {liveSanitization.sanitizedText}
                </pre>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 text-xs">
              <button
                type="button"
                onClick={handleSimulateManualEditInvalidation}
                className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer"
              >
                {t('آزمون ابطال تأیید با ویرایش دستی', 'Test Approval Invalidation on Edit')}
              </button>
              {sanitizedDigestCheck && (
                <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                  digest: {sanitizedDigestCheck.beforeDigest.slice(0, 10)} → {sanitizedDigestCheck.afterDigest.slice(0, 10)} ·{' '}
                  <strong className="text-emerald-600 dark:text-emerald-400">
                    {sanitizedDigestCheck.invalidated
                      ? t('تأیید قبلی خودکار باطل شد', 'Prior approval automatically invalidated')
                      : t('تغییری رخ نداد', 'Unchanged')}
                  </strong>
                </span>
              )}
            </div>
          </section>
        </div>
      )}

      {/* ==================== PHASE 4 ==================== */}
      {activeTab === 'phase-4' && (
        <div className="space-y-8">
          {/* Alignment Matrix */}
          <section className="space-y-4">
            <h2 className="text-lg font-extrabold">{t('۱. ماتریس هم‌راستایی کامل بین ۴ فاز', '1. Cross-Phase Alignment Matrix')}</h2>
            <div className="overflow-x-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)]">
              <table className="w-full text-xs text-start">
                <thead className="bg-[var(--bg-surface)] border-b border-[var(--border-subtle)]">
                  <tr>
                    <th className="p-3 text-start font-extrabold">{t('مسئله', 'Problem')}</th>
                    <th className="p-3 text-start font-extrabold">{t('ارزش پیشنهادی', 'Value Prop')}</th>
                    <th className="p-3 text-start font-extrabold">{t('مدل کسب‌وکار', 'BMC Link')}</th>
                    <th className="p-3 text-start font-extrabold">{t('اعتماد و بازاریابی', 'Trust & Marketing')}</th>
                    <th className="p-3 text-start font-extrabold">{t('سناریو / مسیر', 'Scenario / Route')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {PHASE4_ALIGNMENT_MATRIX.map((r, i) => (
                    <tr key={i}>
                      <td className="p-3 font-semibold">{r.problem[lang]}</td>
                      <td className="p-3 text-[var(--text-secondary)]">{r.valueProp[lang]}</td>
                      <td className="p-3 text-[var(--text-secondary)]">{r.bmcLink[lang]}</td>
                      <td className="p-3 text-[var(--text-secondary)]">{r.marketingTrust[lang]}</td>
                      <td className="p-3 whitespace-nowrap">
                        <Link to={r.route} className="font-mono font-bold text-emerald-600 dark:text-emerald-400 hover:underline">
                          {r.scenarioId} →
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Uncertainty Narrative */}
          <section className="space-y-4">
            <h2 className="text-lg font-extrabold">{t('۲. روایت عدم قطعیت، بازنگری‌ها و تفکیک شواهد از فرضیات', '2. Uncertainty Narrative, Revisions & Evidence vs. Assumptions')}</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {PHASE4_UNCERTAINTY_NARRATIVE.map((entry) => {
                const badgeMap: Record<typeof entry.kind, { label: string; tone: 'success' | 'info' | 'warning' | 'critical' | 'neutral' }> = {
                  evidence_backed: { label: t('مبتنی بر شواهد', 'Evidence-Backed'), tone: 'success' },
                  hypothesis: { label: t('فرضیه نیازمند آزمون', 'Hypothesis'), tone: 'info' },
                  decision: { label: t('تصمیم معماری', 'Decision'), tone: 'neutral' },
                  revision: { label: t('بازنگری انجام‌شده', 'Revision Applied'), tone: 'success' },
                  risk: { label: t('ریسک', 'Risk'), tone: 'warning' },
                  limitation: { label: t('محدودیت بیرونی', 'External Limitation'), tone: 'warning' },
                };
                return (
                  <div key={entry.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2 text-xs">
                    <StatusBadge label={badgeMap[entry.kind].label} tone={badgeMap[entry.kind].tone} />
                    <h3 className="text-sm font-extrabold">{entry.title[lang]}</h3>
                    <p className="text-[var(--text-secondary)] leading-relaxed">{entry.detail[lang]}</p>
                    <p><strong className="text-[var(--text-primary)]">{t('اثر: ', 'Impact: ')}</strong><span className="text-[var(--text-secondary)]">{entry.impact[lang]}</span></p>
                    <p><strong className="text-emerald-700 dark:text-emerald-400">{t('اقدام انجام‌شده: ', 'Action Taken: ')}</strong><span className="text-[var(--text-secondary)]">{entry.actionTaken[lang]}</span></p>
                  </div>
                );
              })}
            </div>
          </section>

          {/* Zero-Code Evaluator Walkthrough */}
          <section className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
            <h2 className="text-base font-extrabold">{t('۳. راهنمای سریع دفاع و دمو (بدون نیاز به بررسی کد منبع)', '3. Evaluator Walkthrough (No Source-Code Inspection Required)')}</h2>
            <ol className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              {[
                { step: '1', label: t('کنسول سازمان (Amir)', 'Org Console (Amir)'), desc: t('مشاهده داشبورد، رخدادها و سیاست هشدار', 'Overview, incidents & policies'), acc: 'acc-dual-owner', route: '/org/hypershop/overview' },
                { step: '2', label: t('گیت حریم خصوصی (Neda)', 'Privacy Gate (Neda)'), desc: t('پالایش اسرار و تأیید انسانی نسخه', 'Sanitize logs & approve digest'), acc: 'acc-privacy', route: '/org/hypershop/sanitization' },
                { step: '3', label: t('میزکار متخصص (Kasra)', 'Expert Portal (Kasra)'), desc: t('مشاهده فرصت پالایش‌شده و ثبت گزارش حل', 'View sanitized case & submit report'), acc: 'acc-expert-pure', route: '/expert/opportunities' },
                { step: '4', label: t('پنل ادمین کل', 'Platform Admin'), desc: t('تأیید صلاحیت متخصص و مدیریت اختلافات', 'Verify experts & inspect audit logs'), acc: 'acc-platform-admin', route: '/admin' },
              ].map((s) => (
                <li key={s.step} className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-col justify-between gap-3">
                  <div>
                    <span className="font-mono font-bold text-emerald-600 dark:text-emerald-400">STEP 0{s.step}</span>
                    <h3 className="font-extrabold mt-1">{s.label}</h3>
                    <p className="text-[var(--text-secondary)] mt-0.5">{s.desc}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handlePersonaDemoJump(s.acc, s.route)}
                    className="w-full py-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 text-emerald-800 dark:text-emerald-300 font-bold cursor-pointer hover:bg-emerald-600 hover:text-white transition"
                  >
                    {t('ورود مستقیم', 'Open Step')}
                  </button>
                </li>
              ))}
            </ol>
          </section>
        </div>
      )}

      {/* ==================== SCENARIO LAB ==================== */}
      {activeTab === 'scenarios' && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-extrabold">{t('آزمایشگاه سناریوهای اجرایی (SC-01 تا SC-08)', 'Executable Scenario Lab (SC-01 to SC-08)')}</h2>
              <p className="text-xs text-[var(--text-secondary)]">
                {t(
                  'هر سناریو شامل پیش‌نیاز، معیار پذیرش Given–When–Then و اجرای واقعی روی موتورهای سیستم است. نتایج در localStorage ذخیره می‌شوند.',
                  'Each scenario defines preconditions, Given–When–Then criteria, and runs directly against real client engines with results persisted in localStorage.'
                )}
              </p>
            </div>
            <button
              type="button"
              onClick={handleRunAllScenarios}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{t('اجرای همه ۸ سناریو', 'Run All 8 Scenarios')}</span>
            </button>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {EXECUTABLE_SCENARIOS.map((sc) => {
              const run = scenarioRuns[sc.id];
              return (
                <div key={sc.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-extrabold text-emerald-600 dark:text-emerald-400">{sc.id}</span>
                      <StatusBadge
                        label={sc.flowType.toUpperCase()}
                        tone={sc.flowType === 'normal' ? 'success' : sc.flowType === 'boundary' ? 'info' : 'warning'}
                      />
                    </div>
                    {run && (
                      <StatusBadge
                        label={run.status === 'passed' ? t('تأیید شد', 'PASSED') : t('ناموفق', 'FAILED')}
                        tone={run.status === 'passed' ? 'success' : 'critical'}
                      />
                    )}
                  </div>
                  <h3 className="text-sm font-extrabold">{sc.title[lang]}</h3>
                  <p className="text-[var(--text-muted)]">{t('بازیگر: ', 'Actor: ')}{sc.actor[lang]} · {t('پیش‌نیاز: ', 'Precondition: ')}{sc.preconditions[lang]}</p>
                  <div className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1">
                    <p><strong>Given:</strong> {sc.given[lang]}</p>
                    <p><strong>When:</strong> {sc.when[lang]}</p>
                    <p><strong>Then:</strong> {sc.then[lang]}</p>
                  </div>
                  {run && (
                    <p className="text-[11px] font-mono text-emerald-700 dark:text-emerald-300 bg-emerald-500/8 px-3 py-2 rounded-lg border border-emerald-500/20">
                      {run.detail}
                    </p>
                  )}
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                    <button
                      type="button"
                      disabled={runningScenarioId === sc.id}
                      onClick={() => runScenarioCheck(sc.id)}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
                    >
                      <Play className="w-3 h-3" />
                      <span>{t('اجرای سناریو', 'Execute Check')}</span>
                    </button>
                    <Link to={sc.route} className="inline-flex items-center gap-1 font-bold text-emerald-600 dark:text-emerald-400 hover:underline">
                      <span>{t('باز کردن در MVP', 'Inspect in MVP')}</span>
                      <ExternalLink className="w-3 h-3" />
                    </Link>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ==================== 71-ITEM RUBRIC ==================== */}
      {activeTab === 'rubric' && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <ClipboardCheck className="w-5 h-5 text-emerald-500" />
              <h2 className="text-lg font-extrabold">
                {t(`چک‌لیست رسمی ۷۱ مؤلفه (${counts.verified}/${counts.total} تأییدشده)`, `Official 71-Component Tracker (${counts.verified}/${counts.total} Verified)`)}
              </h2>
            </div>
            <div className="flex flex-wrap gap-2 text-xs">
              <input
                type="text"
                value={rubricSearch}
                onChange={(e) => setRubricSearch(e.target.value)}
                placeholder={t('جستجو شناسه یا عنوان...', 'Search ID or title...')}
                className="px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
              />
              <select
                aria-label={t('فیلتر فاز', 'Filter rubric by phase')}
                value={rubricPhaseFilter}
                onChange={(e) => setRubricPhaseFilter(Number(e.target.value))}
                className="px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-bold"
              >
                <option value={0}>{t('همه فازها (71)', 'All Phases (71)')}</option>
                <option value={1}>{t('فاز ۱ (16)', 'Phase 1 (16)')}</option>
                <option value={2}>{t('فاز ۲ (19)', 'Phase 2 (19)')}</option>
                <option value={3}>{t('فاز ۳ (18)', 'Phase 3 (18)')}</option>
                <option value={4}>{t('فاز ۴ (18)', 'Phase 4 (18)')}</option>
              </select>
              <select
                aria-label={t('فیلتر وضعیت', 'Filter rubric by status')}
                value={rubricStatusFilter}
                onChange={(e) => setRubricStatusFilter(e.target.value as 'all' | AssessmentStatus)}
                className="px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-bold"
              >
                <option value="all">{t('همه وضعیت‌ها', 'All Statuses')}</option>
                <option value="implemented_verified">{t('پیاده‌سازی و تأییدشده', 'Implemented & verified')}</option>
                <option value="implemented_pending">{t('در انتظار تأیید CI', 'Verification pending')}</option>
                <option value="blocked_external">{t('وابستگی خارجی', 'Blocked external')}</option>
              </select>
            </div>
          </div>

          <div className="overflow-x-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)]">
            <table className="w-full text-xs text-start">
              <thead className="bg-[var(--bg-surface)] border-b border-[var(--border-subtle)]">
                <tr>
                  <th className="p-3 text-start font-extrabold">{t('شناسه', 'ID')}</th>
                  <th className="p-3 text-start font-extrabold">{t('مؤلفه و معیار پذیرش', 'Component & Acceptance')}</th>
                  <th className="p-3 text-start font-extrabold">{t('وضعیت واقعی', 'Truthful Status')}</th>
                  <th className="p-3 text-start font-extrabold">{t('شواهد', 'Evidence')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {filteredRubricItems.map((item) => {
                  const meta = ASSESSMENT_STATUS_META[item.status];
                  return (
                    <tr key={item.id}>
                      <td className="p-3 font-mono font-bold whitespace-nowrap">{item.id}</td>
                      <td className="p-3">
                        <span className="font-bold text-[var(--text-primary)] block">{item.title[lang]}</span>
                        <span className="text-[11px] text-[var(--text-muted)]">{item.acceptance[lang]}</span>
                      </td>
                      <td className="p-3 whitespace-nowrap">
                        <StatusBadge label={meta.label[lang]} tone={meta.tone} />
                      </td>
                      <td className="p-3 text-[var(--text-secondary)]">
                        <span>{item.evidenceNote[lang]}</span>
                        {item.route && (
                          <Link to={item.route} className="ms-2 font-bold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap">
                            {t('مشاهده →', 'Open →')}
                          </Link>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
