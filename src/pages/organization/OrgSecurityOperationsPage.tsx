/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  Ban,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Pause,
  Play,
  RotateCcw,
  Search,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  HYPERSHOP_DEMO_EVENTS,
  HYPERSHOP_EXPERT_COLLAB_SNAPSHOT,
  HYPERSHOP_ORG_META,
  HYPERSHOP_POLICY_TRACE_RECORDS,
  HYPERSHOP_REMEDIATION_ACTIONS,
  HYPERSHOP_SCENARIO_STAGES,
  HYPERSHOP_SERVICES,
  type SocDemoEvent,
  type SocSeverity,
} from '../../data/socDemoScenarioData';
import {
  CANONICAL_FRAMEWORK_REGISTRY,
  CSF_2_FUNCTION_ALIGNMENT,
} from '../../data/socRegulatoryRegistryData';
import {
  INITIAL_SOC_DEMO_STATE,
  TOTAL_SOC_DEMO_STEPS,
  advanceSocStep,
  approveDemoAction,
  computeSocOverviewMetrics,
  getServiceHealthAtStep,
  getVisibleEventsAtStep,
  jumpToSocStep,
  resetSocDemoState,
  runSimulatedRemediation,
  stepBackSoc,
  verifySimulatedAction,
  type SocDemoRunnerState,
} from '../../services/socDemoRunnerService';

type SocTab =
  | 'overview'
  | 'events'
  | 'investigation'
  | 'policy'
  | 'response'
  | 'collaboration';

const SEVERITY_TEXT: Record<SocSeverity, string> = {
  info: 'text-[var(--text-secondary)]',
  low: 'text-emerald-700 dark:text-emerald-400',
  medium: 'text-amber-700 dark:text-amber-400',
  high: 'text-amber-800 dark:text-amber-300 font-semibold',
  critical: 'text-rose-700 dark:text-rose-400 font-semibold',
};

const RESULT_TEXT: Record<'MET' | 'NOT_MET' | 'INSUFFICIENT_DATA', string> = {
  MET: 'text-emerald-700 dark:text-emerald-400 font-semibold',
  NOT_MET: 'text-rose-700 dark:text-rose-400 font-semibold',
  INSUFFICIENT_DATA: 'text-amber-700 dark:text-amber-400 font-semibold',
};

const HEALTH_TEXT: Record<'healthy' | 'warning' | 'critical', string> = {
  healthy: 'text-emerald-700 dark:text-emerald-400',
  warning: 'text-amber-700 dark:text-amber-400',
  critical: 'text-rose-700 dark:text-rose-400 font-semibold',
};

interface SecurityOperationsConsoleProps {
  orgSlug?: string;
  isPublicDemo?: boolean;
}

export const SecurityOperationsConsole: React.FC<SecurityOperationsConsoleProps> = ({
  orgSlug,
  isPublicDemo = false,
}) => {
  const { lang, t } = useUiPreferences();
  const effectiveOrgSlug = orgSlug || HYPERSHOP_ORG_META.slug;
  const orgBase = `/org/${effectiveOrgSlug}`;

  const [activeTab, setActiveTab] = useState<SocTab>('overview');
  const [state, setState] = useState<SocDemoRunnerState>(INITIAL_SOC_DEMO_STATE);
  const [actionFeedback, setActionFeedback] = useState<{
    tone: 'ok' | 'blocked';
    text: string;
  } | null>(null);

  // Event Explorer filters
  const [searchQuery, setSearchQuery] = useState('');
  const [severityFilter, setSeverityFilter] = useState<string>('all');
  const [serviceFilter, setServiceFilter] = useState<string>('all');
  const [sourceFilter, setSourceFilter] = useState<string>('all');
  const [timeRange, setTimeRange] = useState<'all' | '15m' | '30m'>('all');
  const [selectedEventId, setSelectedEventId] = useState<string>('EVT-HS-0001');

  // Policy Center framework filter
  const [selectedFrameworkCode, setSelectedFrameworkCode] = useState<string>('ISO_27001_2022');

  // Playback timer
  useEffect(() => {
    if (!state.isPlaying) return;
    const timer = window.setInterval(() => {
      setState((prev) => advanceSocStep(prev));
    }, 2400);
    return () => window.clearInterval(timer);
  }, [state.isPlaying]);

  const visibleEvents = useMemo(
    () => getVisibleEventsAtStep(state.currentStep),
    [state.currentStep]
  );

  const uniqueSources = useMemo(
    () => Array.from(new Set(HYPERSHOP_DEMO_EVENTS.map((e) => e.source))),
    []
  );

  const filteredEvents = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return visibleEvents.filter((ev) => {
      if (severityFilter !== 'all' && ev.severity !== severityFilter) return false;
      if (serviceFilter !== 'all' && ev.affectedServiceId !== serviceFilter) return false;
      if (sourceFilter !== 'all' && ev.source !== sourceFilter) return false;
      if (timeRange === '15m' && ev.step < 6) return false;
      if (timeRange === '30m' && ev.step < 1) return false;
      if (!q) return true;
      return (
        ev.eventId.toLowerCase().includes(q) ||
        ev.title.toLowerCase().includes(q) ||
        ev.eventType.toLowerCase().includes(q) ||
        ev.source.toLowerCase().includes(q) ||
        ev.affectedServiceName.toLowerCase().includes(q)
      );
    });
  }, [searchQuery, severityFilter, serviceFilter, sourceFilter, timeRange, visibleEvents]);

  const selectedEvent: SocDemoEvent | undefined = useMemo(
    () =>
      filteredEvents.find((e) => e.eventId === selectedEventId) ||
      visibleEvents.find((e) => e.eventId === selectedEventId) ||
      filteredEvents[filteredEvents.length - 1] ||
      visibleEvents[visibleEvents.length - 1],
    [filteredEvents, selectedEventId, visibleEvents]
  );

  const metrics = useMemo(() => computeSocOverviewMetrics(state), [state]);
  const currentStage = HYPERSHOP_SCENARIO_STAGES[state.currentStep - 1];
  const selectedFramework =
    CANONICAL_FRAMEWORK_REGISTRY.find((f) => f.frameworkCode === selectedFrameworkCode) ||
    CANONICAL_FRAMEWORK_REGISTRY[0];
  const frameworkTraces = useMemo(
    () =>
      HYPERSHOP_POLICY_TRACE_RECORDS.filter(
        (tr) => tr.frameworkCode === selectedFrameworkCode
      ),
    [selectedFrameworkCode]
  );

  const tabs: Array<{ id: SocTab; label: string }> = [
    { id: 'overview', label: t('نمای کلی', 'Overview') },
    { id: 'events', label: t('کاوشگر رویدادها', 'Event Explorer') },
    { id: 'investigation', label: t('بررسی رخداد', 'Investigation') },
    { id: 'policy', label: t('سیاست و انطباق', 'Policy & Compliance') },
    { id: 'response', label: t('حاکمیت پاسخ', 'Response Governance') },
    { id: 'collaboration', label: t('همکاری متخصص', 'Expert Collaboration') },
  ];

  const handleTogglePlay = () => {
    setState((prev) => {
      if (prev.currentStep >= TOTAL_SOC_DEMO_STEPS && !prev.isPlaying) {
        return { ...resetSocDemoState(), isPlaying: true };
      }
      return { ...prev, isPlaying: !prev.isPlaying };
    });
  };

  const handleReset = () => {
    setState(resetSocDemoState());
    setSelectedEventId('EVT-HS-0001');
    setActionFeedback(null);
  };

  const handleTestSelfApproval = (actionId: string) => {
    const act = HYPERSHOP_REMEDIATION_ACTIONS.find((a) => a.id === actionId);
    if (!act) return;
    const res = approveDemoAction(state, act, act.requesterId, act.requesterName);
    setState(res.state);
    setActionFeedback({ tone: res.ok ? 'ok' : 'blocked', text: res.message });
  };

  const handleIndependentApproval = (actionId: string) => {
    const act = HYPERSHOP_REMEDIATION_ACTIONS.find((a) => a.id === actionId);
    if (!act) return;
    const res = approveDemoAction(
      state,
      act,
      'usr-sec-lead',
      'Sara Rahimi (Independent SecOps Lead)'
    );
    setState(res.state);
    setActionFeedback({ tone: res.ok ? 'ok' : 'blocked', text: res.message });
  };

  const handleRunDryRun = (actionId: string) => {
    const act = HYPERSHOP_REMEDIATION_ACTIONS.find((a) => a.id === actionId);
    if (!act) return;
    const res = runSimulatedRemediation(state, act, 'L3 Operator (Dry-Run Simulator)');
    setState(res.state);
    setActionFeedback({ tone: res.ok ? 'ok' : 'blocked', text: res.message });
  };

  const handleVerifyAction = (actionId: string) => {
    const act = HYPERSHOP_REMEDIATION_ACTIONS.find((a) => a.id === actionId);
    if (!act) return;
    const res = verifySimulatedAction(
      state,
      act,
      'Amirhossein Kiani (Independent Verifier)'
    );
    setState(res.state);
    setActionFeedback({ tone: res.ok ? 'ok' : 'blocked', text: res.message });
  };

  return (
    <div className={isPublicDemo ? 'max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6' : 'space-y-6'}>
      {/* Header & Honest Simulation Disclosure */}
      <header className="flex flex-col lg:flex-row lg:items-end justify-between gap-4 pb-5 border-b border-[var(--border-subtle)]">
        <div className="space-y-1.5 max-w-3xl">
          <div
            role="note"
            className="inline-flex flex-wrap items-center gap-2 rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-1.5 text-xs font-semibold text-amber-900 dark:text-amber-200"
          >
            <span>HyperShop Interactive SOC Simulation — Synthetic Data / No Production Access</span>
          </div>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--text-secondary)]">
            <span className="font-semibold text-amber-800 dark:text-amber-300">
              SIMULATED LIVE
            </span>
            <span aria-hidden="true">·</span>
            <span>{HYPERSHOP_ORG_META.name}</span>
            <span aria-hidden="true">·</span>
            <span className="font-mono tabular-nums">{HYPERSHOP_ORG_META.incidentId}</span>
            <span aria-hidden="true">·</span>
            <span>{t('سناریوی قطعی و ایزوله از دیتابیس تولید', 'Deterministic Demo Sandbox')}</span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-[var(--text-primary)]">
            {t('مرکز عملیات امنیت و حاکمیت مقرراتی', 'Security Operations & Regulatory Governance')}
          </h1>
          <p className="text-sm text-[var(--text-secondary)] leading-relaxed">
            {t(
              'نمایش تعاملی کامل چرخه ۱۴ مرحله‌ای LogBridge: از دریافت رویداد مصنوعی تا همبسته‌سازی، ارزیابی ۷ مرحله‌ای سیاست‌ها، تایید انسانی (SoD)، شبیه‌سازی اصلاح ایمن و راستی‌آزمایی مستقل.',
              'Interactive 14-step walkthrough of LogBridge: synthetic event ingestion, correlation, Incident triage, 7-stage policy evaluation, SoD approval, dry-run simulation, and independent verification.'
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3 shrink-0 text-xs">
          {isPublicDemo ? (
            <>
              <Link
                to="/login"
                className="px-4 py-2 rounded-lg bg-[var(--bg-card)] border border-[var(--border-strong)] font-semibold text-[var(--text-primary)] hover:border-emerald-600 transition whitespace-nowrap shrink-0 focus-visible:outline-2 focus-visible:outline-emerald-600"
              >
                {t('ورود به بکند زنده', 'Open Live Backend')}
              </Link>
              <Link
                to="/docs"
                className="px-4 py-2 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] font-semibold transition whitespace-nowrap shrink-0"
              >
                {t('مستندات فنی', 'Documentation')}
              </Link>
            </>
          ) : (
            <>
              <Link
                to={`${orgBase}/compliance`}
                className="px-4 py-2 rounded-lg bg-[var(--bg-card)] border border-[var(--border-strong)] font-semibold text-[var(--text-primary)] hover:border-emerald-600 transition whitespace-nowrap shrink-0"
              >
                {t('انطباق زنده', 'Live Compliance')}
              </Link>
              <Link
                to={`${orgBase}/remediation`}
                className="px-4 py-2 rounded-lg bg-[var(--bg-card)] border border-[var(--border-strong)] font-semibold text-[var(--text-primary)] hover:border-emerald-600 transition whitespace-nowrap shrink-0"
              >
                {t('اصلاح کنترل‌شده زنده', 'Live Remediation')}
              </Link>
            </>
          )}
        </div>
      </header>

      {/* Deterministic Scenario Playback Toolbar */}
      <section
        aria-label="Scenario Playback Controls"
        className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 space-y-3"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-0.5 min-w-0">
            <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-secondary)]">
              <span className="font-mono font-semibold text-[var(--text-primary)] tabular-nums">
                Step {state.currentStep} / {TOTAL_SOC_DEMO_STEPS}
              </span>
              <span aria-hidden="true">·</span>
              <span>ISO 27035: {currentStage.iso27035Phase}</span>
              <span aria-hidden="true">·</span>
              <span>NIST CSF 2.0: {currentStage.nistCsfFunction}</span>
              <span aria-hidden="true">·</span>
              <span>Owner: SOC {currentStage.socOwnerTier}</span>
            </div>
            <p className="text-sm font-semibold text-[var(--text-primary)]">
              {lang === 'fa' ? currentStage.titleFa : currentStage.title}
            </p>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => setState((prev) => stepBackSoc(prev))}
              disabled={state.currentStep <= 1}
              aria-label="Previous step"
              className="px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold disabled:opacity-40 cursor-pointer whitespace-nowrap shrink-0 focus-visible:outline-2 focus-visible:outline-emerald-600"
            >
              <ChevronLeft className="w-4 h-4 inline" />
              <span className="ms-1 hidden sm:inline">{t('قبلی', 'Prev')}</span>
            </button>
            <button
              type="button"
              onClick={handleTogglePlay}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer whitespace-nowrap shrink-0 focus-visible:outline-2 focus-visible:outline-emerald-600"
            >
              {state.isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
              <span>
                {state.isPlaying
                  ? t('توقف', 'Pause')
                  : state.currentStep >= TOTAL_SOC_DEMO_STEPS
                  ? t('پخش مجدد', 'Replay')
                  : state.currentStep === 1
                  ? t('شروع پخش', 'Play Scenario')
                  : t('ادامه', 'Resume')}
              </span>
            </button>
            <button
              type="button"
              onClick={() => setState((prev) => advanceSocStep(prev))}
              disabled={state.currentStep >= TOTAL_SOC_DEMO_STEPS}
              aria-label="Next step"
              className="px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold disabled:opacity-40 cursor-pointer whitespace-nowrap shrink-0 focus-visible:outline-2 focus-visible:outline-emerald-600"
            >
              <span className="me-1 hidden sm:inline">{t('بعدی', 'Next')}</span>
              <ChevronRight className="w-4 h-4 inline" />
            </button>
            <button
              type="button"
              onClick={handleReset}
              aria-label="Reset scenario"
              className="px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer whitespace-nowrap shrink-0 focus-visible:outline-2 focus-visible:outline-emerald-600"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>{t('بازنشانی', 'Reset')}</span>
            </button>
          </div>
        </div>

        {/* 14-step clickable timeline strip */}
        <div
          className="grid grid-cols-7 sm:grid-cols-14 gap-1"
          role="group"
          aria-label="Jump to scenario step"
        >
          {HYPERSHOP_SCENARIO_STAGES.map((stage) => {
            const active = stage.step === state.currentStep;
            const reached = stage.step <= state.currentStep;
            return (
              <button
                key={stage.step}
                type="button"
                aria-pressed={active}
                title={`Step ${stage.step}: ${stage.title}`}
                onClick={() => {
                  setState((prev) => jumpToSocStep(prev, stage.step));
                  setSelectedEventId(stage.eventId);
                }}
                className={`h-7 rounded text-[11px] font-mono tabular-nums transition cursor-pointer focus-visible:outline-2 focus-visible:outline-emerald-600 ${
                  active
                    ? 'bg-emerald-600 text-white font-semibold'
                    : reached
                    ? 'bg-emerald-600/20 text-emerald-900 dark:text-emerald-200'
                    : 'bg-[var(--bg-surface)] text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                }`}
              >
                {stage.step}
              </button>
            );
          })}
        </div>
      </section>

      {/* Primary Section Tabs */}
      <nav
        aria-label="Security Operations Sections"
        className="flex items-center gap-1 overflow-x-auto border-b border-[var(--border-subtle)]"
      >
        {tabs.map((tab) => {
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`px-4 py-2.5 text-xs font-semibold whitespace-nowrap shrink-0 border-b-2 transition cursor-pointer focus-visible:outline-2 focus-visible:outline-emerald-600 ${
                isActive
                  ? 'border-emerald-600 text-emerald-800 dark:text-emerald-300'
                  : 'border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </nav>

      {/* Non-certification & isolation disclaimer line (quiet, crisp, honest) */}
      <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
        {t(
          'اعلان مهم: تمامی داده‌های این صفحه مصنوعی (SIMULATED LIVE) هستند و به هیچ دیتابیس تولیدی متصل نیستند. LogBridge ادعای گواهینامه ISO/IEC 27001، NIST یا انطباق کامل AFTA ندارد.',
          'Boundary note: All events and metrics in this view are synthetic (SIMULATED LIVE) with zero production database connection. LogBridge does not claim ISO/IEC 27001 certification, NIST certification, or AFTA compliance.'
        )}
      </p>

      {/* Section A: Overview */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-5 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] overflow-hidden divide-x divide-y rtl:divide-x-reverse divide-[var(--border-subtle)]">
            <div className="p-4 space-y-1">
              <div className="text-xs text-[var(--text-secondary)]">{t('وضعیت امنیتی', 'Security Posture')}</div>
              <div className="text-sm font-semibold text-[var(--text-primary)]">{metrics.securityPosture}</div>
            </div>
            <div className="p-4 space-y-1">
              <div className="text-xs text-[var(--text-secondary)]">{t('رخدادهای فعال', 'Active Incidents')}</div>
              <div className="text-2xl font-mono font-semibold tabular-nums text-[var(--text-primary)]">
                {metrics.activeIncidents}
              </div>
            </div>
            <div className="p-4 space-y-1">
              <div className="text-xs text-[var(--text-secondary)]">{t('هشدارهای بحرانی', 'Critical Alerts')}</div>
              <div className={`text-2xl font-mono font-semibold tabular-nums ${metrics.criticalAlerts > 0 ? 'text-rose-700 dark:text-rose-400' : 'text-[var(--text-primary)]'}`}>
                {metrics.criticalAlerts}
              </div>
            </div>
            <div className="p-4 space-y-1">
              <div className="text-xs text-[var(--text-secondary)]">{t('رویدادهای دریافتی', 'Events Received')}</div>
              <div className="text-2xl font-mono font-semibold tabular-nums text-[var(--text-primary)]">
                {metrics.eventsReceived}
              </div>
            </div>
            <div className="p-4 space-y-1">
              <div className="text-xs text-[var(--text-secondary)]">{t('در حال بررسی', 'Under Investigation')}</div>
              <div className="text-2xl font-mono font-semibold tabular-nums text-[var(--text-primary)]">
                {metrics.eventsUnderInvestigation}
              </div>
            </div>
            <div className="p-4 space-y-1">
              <div className="text-xs text-[var(--text-secondary)]">{t('نقض سیاست', 'Policy Violations')}</div>
              <div className={`text-2xl font-mono font-semibold tabular-nums ${metrics.policyViolations > 0 ? 'text-rose-700 dark:text-rose-400' : 'text-[var(--text-primary)]'}`}>
                {metrics.policyViolations}
              </div>
            </div>
            <div className="p-4 space-y-1">
              <div className="text-xs text-[var(--text-secondary)]">{t('کنترل نیازمند شاهد', 'Controls Needing Evidence')}</div>
              <div className="text-2xl font-mono font-semibold tabular-nums text-amber-700 dark:text-amber-400">
                {metrics.controlsRequiringEvidence}
              </div>
            </div>
            <div className="p-4 space-y-1">
              <div className="text-xs text-[var(--text-secondary)]">{t('در انتظار تایید', 'Pending Approvals')}</div>
              <div className="text-2xl font-mono font-semibold tabular-nums text-[var(--text-primary)]">
                {metrics.pendingApprovals}
              </div>
            </div>
            <div className="p-4 space-y-1">
              <div className="text-xs text-[var(--text-secondary)]">{t('در انتظار راستی‌آزمایی', 'Awaiting Verification')}</div>
              <div className="text-2xl font-mono font-semibold tabular-nums text-[var(--text-primary)]">
                {metrics.awaitingVerification}
              </div>
            </div>
            <div className="p-4 space-y-1">
              <div className="text-xs text-[var(--text-secondary)]">{t('سرویس‌های تحت پوشش', 'Services Monitored')}</div>
              <div className="text-2xl font-mono font-semibold tabular-nums text-[var(--text-primary)]">
                {HYPERSHOP_SERVICES.length}
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            {/* 7 Enterprise Service Health Table */}
            <section className="lg:col-span-7 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
              <div className="px-4 py-3 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                  {t('سلامت سرویس‌های سازمانی هایپرشاپ', 'HyperShop Enterprise Service Health')}
                </h2>
                <span className="text-xs text-[var(--text-secondary)]">SIMULATED LIVE</span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="bg-[var(--bg-surface)] text-[var(--text-secondary)]">
                    <tr>
                      <th className="text-start font-semibold px-4 py-2.5">{t('سرویس', 'Service')}</th>
                      <th className="text-start font-semibold px-4 py-2.5">{t('ماژول', 'Module')}</th>
                      <th className="text-start font-semibold px-4 py-2.5">{t('تیم مالک', 'Owner')}</th>
                      <th className="text-start font-semibold px-4 py-2.5">{t('وضعیت', 'Health')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-subtle)]">
                    {HYPERSHOP_SERVICES.map((srv) => {
                      const health = getServiceHealthAtStep(srv.baseHealth, srv.id, state.currentStep);
                      return (
                        <tr key={srv.id} className="hover:bg-[var(--bg-surface)]/60">
                          <td className="px-4 py-2.5">
                            <div className="font-semibold text-[var(--text-primary)]">{srv.name}</div>
                            <div className="text-[11px] text-[var(--text-secondary)]">{srv.description}</div>
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[var(--text-secondary)] whitespace-nowrap">
                            {srv.moduleId}
                          </td>
                          <td className="px-4 py-2.5 text-[var(--text-secondary)] whitespace-nowrap">
                            {srv.ownerTeam}
                          </td>
                          <td className={`px-4 py-2.5 capitalize whitespace-nowrap ${HEALTH_TEXT[health]}`}>
                            {health}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>

            {/* Recent Security Activity */}
            <section className="lg:col-span-5 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
              <div className="px-4 py-3 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                  {t('فعالیت‌های اخیر سناریو', 'Recent Security Activity')}
                </h2>
                <button
                  type="button"
                  onClick={() => setActiveTab('events')}
                  className="text-xs font-semibold text-emerald-700 dark:text-emerald-400 hover:underline cursor-pointer"
                >
                  {t('مشاهده همه رویدادها', 'Open Event Explorer')}
                </button>
              </div>
              <ul className="divide-y divide-[var(--border-subtle)] max-h-96 overflow-y-auto">
                {[...visibleEvents].reverse().slice(0, 6).map((ev) => (
                  <li key={ev.eventId} className="px-4 py-3 space-y-1">
                    <div className="flex items-center justify-between gap-2 text-[11px] text-[var(--text-secondary)] font-mono tabular-nums">
                      <span>{ev.eventId} · {ev.affectedServiceName}</span>
                      <span className={SEVERITY_TEXT[ev.severity]}>{ev.severity}</span>
                    </div>
                    <p className="text-xs font-semibold text-[var(--text-primary)]">{ev.title}</p>
                    <p className="text-[11px] text-[var(--text-secondary)]">
                      {ev.processingState} · {ev.timestamp}
                    </p>
                  </li>
                ))}
              </ul>
            </section>
          </div>
        </div>
      )}

      {/* Section B: Event Explorer */}
      {activeTab === 'events' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3 p-4 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)]">
            <div className="relative flex-1 min-w-[200px]">
              <Search className="w-4 h-4 text-[var(--text-muted)] absolute top-2.5 start-3 pointer-events-none" />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={t('جستجو بر اساس شناسه، سرویس یا نوع رویداد...', 'Search event ID, service, source, or type...')}
                aria-label="Search events"
                className="w-full ps-9 pe-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)] focus-visible:outline-2 focus-visible:outline-emerald-600"
              />
            </div>
            <select
              aria-label="Filter by severity"
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)]"
            >
              <option value="all">{t('همه شدت‌ها', 'All severities')}</option>
              <option value="critical">critical</option>
              <option value="high">high</option>
              <option value="medium">medium</option>
              <option value="low">low</option>
              <option value="info">info</option>
            </select>
            <select
              aria-label="Filter by service"
              value={serviceFilter}
              onChange={(e) => setServiceFilter(e.target.value)}
              className="px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)]"
            >
              <option value="all">{t('همه سرویس‌ها', 'All services')}</option>
              {HYPERSHOP_SERVICES.map((srv) => (
                <option key={srv.id} value={srv.id}>
                  {srv.name}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter by source"
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value)}
              className="px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)]"
            >
              <option value="all">{t('همه منابع', 'All sources')}</option>
              {uniqueSources.map((src) => (
                <option key={src} value={src}>
                  {src}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter by time range"
              value={timeRange}
              onChange={(e) => setTimeRange(e.target.value as 'all' | '15m' | '30m')}
              className="px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)]"
            >
              <option value="all">{t('کل بازه سناریو', 'Full scenario')}</option>
              <option value="30m">{t('۳۰ دقیقه اخیر', 'Last 30m')}</option>
              <option value="15m">{t('از مرحله رخداد (۱۵ دقیقه اخیر)', 'Last 15m (Incident+)')}</option>
            </select>
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
            <div className="xl:col-span-8 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="bg-[var(--bg-surface)] text-[var(--text-secondary)]">
                    <tr>
                      <th className="text-start font-semibold px-4 py-2.5">Event ID</th>
                      <th className="text-start font-semibold px-4 py-2.5">{t('زمان (UTC)', 'Timestamp')}</th>
                      <th className="text-start font-semibold px-4 py-2.5">{t('سرویس', 'Service')}</th>
                      <th className="text-start font-semibold px-4 py-2.5">{t('شدت', 'Severity')}</th>
                      <th className="text-start font-semibold px-4 py-2.5">{t('وضعیت', 'State')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-subtle)]">
                    {filteredEvents.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="px-4 py-8 text-center text-[var(--text-secondary)]">
                          {t('رویدادی مطابق فیلترها یافت نشد.', 'No simulated events match the selected filters.')}
                        </td>
                      </tr>
                    ) : (
                      filteredEvents.map((ev) => {
                        const isSelected = selectedEvent?.eventId === ev.eventId;
                        return (
                          <tr
                            key={ev.eventId}
                            tabIndex={0}
                            aria-selected={isSelected}
                            onClick={() => setSelectedEventId(ev.eventId)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter' || e.key === ' ') {
                                e.preventDefault();
                                setSelectedEventId(ev.eventId);
                              }
                            }}
                            className={`cursor-pointer transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-emerald-600 ${
                              isSelected ? 'bg-emerald-600/10' : 'hover:bg-[var(--bg-surface)]/70'
                            }`}
                          >
                            <td className="px-4 py-2.5 font-mono font-semibold text-[var(--text-primary)] whitespace-nowrap">
                              {ev.eventId}
                            </td>
                            <td className="px-4 py-2.5 font-mono tabular-nums text-[var(--text-secondary)] whitespace-nowrap">
                              {ev.timestamp.slice(11, 19)}
                            </td>
                            <td className="px-4 py-2.5">
                              <div className="font-semibold text-[var(--text-primary)]">{ev.affectedServiceName}</div>
                              <div className="text-[11px] text-[var(--text-secondary)] truncate max-w-xs">{ev.title}</div>
                            </td>
                            <td className={`px-4 py-2.5 whitespace-nowrap ${SEVERITY_TEXT[ev.severity]}`}>
                              {ev.severity}
                            </td>
                            <td className="px-4 py-2.5 font-mono text-[11px] text-[var(--text-secondary)] whitespace-nowrap">
                              {ev.processingState}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            <aside className="xl:col-span-4 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] p-5 space-y-3">
              {selectedEvent ? (
                <>
                  <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-secondary)]">
                    <span className="font-mono font-semibold text-[var(--text-primary)]">
                      {selectedEvent.eventId}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span className="text-amber-800 dark:text-amber-300 font-semibold">
                      {selectedEvent.dataMode}
                    </span>
                  </div>
                  <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                    {selectedEvent.title}
                  </h3>
                  <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
                    {selectedEvent.summary}
                  </p>
                  <dl className="divide-y divide-[var(--border-subtle)] text-xs pt-2 border-t border-[var(--border-subtle)]">
                    <div className="py-2 flex justify-between gap-2">
                      <dt className="text-[var(--text-secondary)]">Timestamp</dt>
                      <dd className="font-mono tabular-nums text-[var(--text-primary)]">{selectedEvent.timestamp}</dd>
                    </div>
                    <div className="py-2 flex justify-between gap-2">
                      <dt className="text-[var(--text-secondary)]">Source</dt>
                      <dd className="font-mono text-[var(--text-primary)]">{selectedEvent.source}</dd>
                    </div>
                    <div className="py-2 flex justify-between gap-2">
                      <dt className="text-[var(--text-secondary)]">Service</dt>
                      <dd className="text-[var(--text-primary)]">{selectedEvent.affectedServiceName}</dd>
                    </div>
                    <div className="py-2 flex justify-between gap-2">
                      <dt className="text-[var(--text-secondary)]">Module</dt>
                      <dd className="font-mono text-[var(--text-primary)]">{selectedEvent.moduleId}</dd>
                    </div>
                    <div className="py-2 flex justify-between gap-2">
                      <dt className="text-[var(--text-secondary)]">Event Type</dt>
                      <dd className="font-mono text-[var(--text-primary)]">{selectedEvent.eventType}</dd>
                    </div>
                    <div className="py-2 flex justify-between gap-2">
                      <dt className="text-[var(--text-secondary)]">Severity</dt>
                      <dd className={SEVERITY_TEXT[selectedEvent.severity]}>{selectedEvent.severity}</dd>
                    </div>
                    <div className="py-2 flex justify-between gap-2">
                      <dt className="text-[var(--text-secondary)]">State</dt>
                      <dd className="font-mono text-[var(--text-primary)]">{selectedEvent.processingState}</dd>
                    </div>
                    <div className="py-2 flex justify-between gap-2">
                      <dt className="text-[var(--text-secondary)]">Related Alert</dt>
                      <dd className="font-mono text-[var(--text-primary)]">
                        {selectedEvent.relatedAlertId || '—'}
                      </dd>
                    </div>
                    <div className="py-2 flex justify-between gap-2">
                      <dt className="text-[var(--text-secondary)]">Related Incident</dt>
                      <dd className="font-mono text-[var(--text-primary)]">
                        {selectedEvent.relatedIncidentId || '—'}
                      </dd>
                    </div>
                    {selectedEvent.evidenceSha256 && (
                      <div className="py-2 space-y-1">
                        <dt className="text-[var(--text-secondary)]">Evidence SHA-256</dt>
                        <dd className="font-mono text-[11px] break-all text-[var(--text-primary)]">
                          {selectedEvent.evidenceSha256}
                        </dd>
                      </div>
                    )}
                  </dl>
                </>
              ) : (
                <p className="text-xs text-[var(--text-secondary)]">Select an event to inspect details.</p>
              )}
            </aside>
          </div>
        </div>
      )}

      {/* Section C: Incident Investigation */}
      {activeTab === 'investigation' && (
        <div className="space-y-5">
          <div className="p-4 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] space-y-1.5">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              {HYPERSHOP_ORG_META.incidentId} — {HYPERSHOP_ORG_META.incidentTitle}
            </h2>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
              {t(
                'همبستگی رویدادها نشان‌دهنده تقارن زمانی و مسیر وابستگی سرویس است، نه علیت اثبات‌شده. هیچ امتیاز اولویت‌دهی در این صفحه به عنوان احتمال عددی کالیبره‌شده ارائه نمی‌شود. سطح SOC (L1/L2/L3) صرفاً مالکیت عملیاتی را نشان می‌دهد و مجوز اجرای اقدام نیست.',
                'Event correlation reflects temporal proximity and dependency paths, NOT proven causation. Operational priority indicators are heuristics, never calibrated probabilities. SOC Tier (L1/L2/L3) indicates triage ownership only and grants zero action authorization.'
              )}
            </p>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            <section className="lg:col-span-8 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
              <div className="px-4 py-3 border-b border-[var(--border-subtle)] text-sm font-semibold text-[var(--text-primary)]">
                {t('گاه‌شمار ۱۴ مرحله‌ای رخداد و تاریخچه ارجاع', '14-Stage Incident Timeline & Escalation History')}
              </div>
              <ol className="divide-y divide-[var(--border-subtle)]">
                {HYPERSHOP_SCENARIO_STAGES.map((stage) => {
                  const reached = stage.step <= state.currentStep;
                  return (
                    <li
                      key={stage.step}
                      className={`p-4 space-y-1 ${reached ? '' : 'opacity-50'}`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--text-secondary)]">
                        <span className="font-mono font-semibold tabular-nums text-[var(--text-primary)]">
                          {String(stage.step).padStart(2, '0')}. {stage.eventId}
                        </span>
                        <span>
                          ISO 27035: {stage.iso27035Phase} · CSF 2.0: {stage.nistCsfFunction} · SOC {stage.socOwnerTier}
                        </span>
                      </div>
                      <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                        {lang === 'fa' ? stage.titleFa : stage.title}
                      </h3>
                      <p className="text-xs text-[var(--text-secondary)]">{stage.summary}</p>
                      {stage.investigationNote && (
                        <p className="text-[11px] text-[var(--text-primary)]">
                          Note: {stage.investigationNote}
                        </p>
                      )}
                      {stage.escalationNote && (
                        <p className="text-[11px] font-semibold text-amber-800 dark:text-amber-300">
                          Escalation: {stage.escalationNote}
                        </p>
                      )}
                      {stage.evidenceRef && (
                        <p className="text-[11px] font-mono text-[var(--text-secondary)] break-all">
                          Evidence: {stage.evidenceRef.id} — {stage.evidenceRef.label} ({stage.evidenceRef.sha256.slice(0, 16)}...)
                        </p>
                      )}
                    </li>
                  );
                })}
              </ol>
            </section>

            <aside className="lg:col-span-4 space-y-4">
              <div className="border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] p-4 space-y-2.5">
                <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                  {t('وابستگی سرویس‌ها و اثرگذاری', 'Dependency Impact Graph')}
                </h3>
                <ul className="divide-y divide-[var(--border-subtle)] text-xs">
                  {HYPERSHOP_SERVICES.map((srv) => (
                    <li key={srv.id} className="py-2 space-y-0.5">
                      <div className="font-semibold text-[var(--text-primary)]">{srv.name}</div>
                      <div className="text-[11px] text-[var(--text-secondary)] font-mono">
                        depends on:{' '}
                        {srv.dependsOn.length > 0
                          ? srv.dependsOn
                              .map((d) => HYPERSHOP_SERVICES.find((s) => s.id === d)?.name || d)
                              .join(', ')
                          : 'none (root infrastructure)'}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
              <div className="border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] p-4 space-y-2">
                <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                  {t('خلاصه نتایج ارزیابی سیاست', 'Linked Policy Evaluation Snapshot')}
                </h3>
                <ul className="divide-y divide-[var(--border-subtle)] text-xs">
                  {HYPERSHOP_POLICY_TRACE_RECORDS.map((tr) => (
                    <li key={tr.id} className="py-2 flex items-start justify-between gap-2">
                      <span className="text-[var(--text-primary)]">{tr.frameworkName}</span>
                      <span className={`font-mono whitespace-nowrap ${RESULT_TEXT[tr.result]}`}>
                        {tr.result}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            </aside>
          </div>
        </div>
      )}

      {/* Section D: Policy & Compliance Center */}
      {activeTab === 'policy' && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-1.5" role="tablist" aria-label="Regulatory frameworks">
            {CANONICAL_FRAMEWORK_REGISTRY.map((fw) => {
              const active = fw.frameworkCode === selectedFrameworkCode;
              return (
                <button
                  key={fw.frameworkCode}
                  role="tab"
                  aria-selected={active}
                  type="button"
                  onClick={() => setSelectedFrameworkCode(fw.frameworkCode)}
                  className={`px-3.5 py-2 rounded-lg text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer transition focus-visible:outline-2 focus-visible:outline-emerald-600 ${
                    active
                      ? 'bg-emerald-600 text-white'
                      : 'border border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  {fw.frameworkName}
                  {fw.verificationStatus === 'unverified' ? ' (UNVERIFIED)' : ''}
                </button>
              );
            })}
          </div>

          <section className="border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-1 max-w-3xl">
                <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-secondary)]">
                  <span className={selectedFramework.verificationStatus === 'verified' ? 'text-emerald-700 dark:text-emerald-400 font-semibold' : 'text-amber-800 dark:text-amber-300 font-semibold'}>
                    {selectedFramework.verificationStatus.toUpperCase()}
                  </span>
                  <span aria-hidden="true">·</span>
                  <span>{selectedFramework.issuingAuthority}</span>
                  <span aria-hidden="true">·</span>
                  <span className="font-mono">{selectedFramework.version}</span>
                  <span aria-hidden="true">·</span>
                  <span className="font-mono tabular-nums">{selectedFramework.publicationDate}</span>
                </div>
                <h2 className="text-base font-semibold text-[var(--text-primary)]">
                  {selectedFramework.officialDocumentTitle}
                </h2>
              </div>
              <a
                href={selectedFramework.officialSourceUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-700 dark:text-emerald-400 hover:underline whitespace-nowrap"
              >
                <span>{t('منبع رسمی', 'Official Source')}</span>
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            </div>

            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
              <strong className="text-[var(--text-primary)]">{t('شرایط کاربرد:', 'Applicability:')}</strong>{' '}
              {selectedFramework.applicabilityConditions}
            </p>
            <p className="text-xs text-amber-800 dark:text-amber-300 leading-relaxed">
              <strong>{t('محدودیت و عدم ادعای گواهینامه:', 'Limitation & Non-Certification:')}</strong>{' '}
              {selectedFramework.limitations}
            </p>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-3 border-t border-[var(--border-subtle)] text-xs">
              <div className="space-y-1.5">
                <h3 className="font-semibold text-[var(--text-primary)]">
                  {t('الزامات شواهد', 'Evidence Requirements')}
                </h3>
                <ul className="space-y-1 text-[var(--text-secondary)] list-disc ps-4">
                  {selectedFramework.evidenceRequirements.map((req) => (
                    <li key={req}>{req}</li>
                  ))}
                </ul>
              </div>
              <div className="space-y-1.5">
                <h3 className="font-semibold text-[var(--text-primary)]">
                  {t('قابلیت‌های نگاشت‌شده در LogBridge', 'Mapped Platform Capabilities')}
                </h3>
                <ul className="space-y-1 text-[var(--text-secondary)] list-disc ps-4">
                  {selectedFramework.mappedPlatformCapabilities.map((cap) => (
                    <li key={cap}>{cap}</li>
                  ))}
                </ul>
              </div>
            </div>
          </section>

          {/* 9-Stage Policy Traceability Table */}
          <section className="border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
            <div className="px-4 py-3 border-b border-[var(--border-subtle)] text-sm font-semibold text-[var(--text-primary)]">
              {t(
                'زنجیره ردیابی ۹ مرحله‌ای: چارچوب → الزام → کنترل → سیاست سازمان → رخداد → اقدام → شاهد → راستی‌آزمایی → ممیزی',
                '9-Stage Traceability: Framework → Requirement → Control → Organization Policy → Incident → Action → Evidence → Verification → Audit'
              )}
            </div>
            <div className="divide-y divide-[var(--border-subtle)]">
              {frameworkTraces.map((tr) => (
                <div key={tr.id} className="p-4 space-y-2 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="space-x-2 rtl:space-x-reverse">
                      <span className="font-mono font-semibold text-[var(--text-primary)]">{tr.controlCode}</span>
                      <span className="text-[var(--text-secondary)]">· {tr.requirementRef}</span>
                    </div>
                    <span className={`font-mono ${RESULT_TEXT[tr.result]}`}>{tr.result}</span>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-1 text-[11px] text-[var(--text-secondary)]">
                    <div><strong className="text-[var(--text-primary)]">Policy:</strong> {tr.policyId} ({tr.policyDomain})</div>
                    <div><strong className="text-[var(--text-primary)]">Source Verification:</strong> {tr.sourceVerificationStatus}</div>
                    <div><strong className="text-[var(--text-primary)]">Incident / Action:</strong> {tr.incidentId} / {tr.relatedActionCode}</div>
                    <div><strong className="text-[var(--text-primary)]">Applicability:</strong> {tr.controlApplicable ? 'Applicable' : 'Not Applicable'} — {tr.applicabilityJustification}</div>
                    <div><strong className="text-[var(--text-primary)]">Required Evidence:</strong> {tr.requiredEvidence}</div>
                    <div><strong className="text-[var(--text-primary)]">Available Evidence:</strong> {tr.availableEvidence}</div>
                    <div><strong className="text-[var(--text-primary)]">Owner:</strong> {tr.owner}</div>
                    <div><strong className="text-[var(--text-primary)]">Reviewed:</strong> <span className="font-mono tabular-nums">{tr.reviewedAt}</span></div>
                  </div>
                  <p className="text-xs text-[var(--text-primary)]">{tr.rationale}</p>
                  {tr.gapNote && (
                    <p className="text-[11px] text-amber-800 dark:text-amber-300">Gap / Action Needed: {tr.gapNote}</p>
                  )}
                  {tr.exceptionRef && (
                    <p className="text-[11px] text-[var(--text-secondary)]">Exception: {tr.exceptionRef}</p>
                  )}
                  <p className="text-[11px] text-[var(--text-muted)]">Limitation: {tr.confidenceLimitation}</p>
                </div>
              ))}
            </div>
          </section>

          {/* NIST CSF 2.0 6-Function Summary */}
          {selectedFrameworkCode === 'NIST_SP_800_61_R3' && (
            <section className="border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
              <div className="px-4 py-3 border-b border-[var(--border-subtle)] text-sm font-semibold text-[var(--text-primary)]">
                NIST CSF 2.0 Function Alignment (SP 800-61 Rev. 3)
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 divide-x divide-y rtl:divide-x-reverse divide-[var(--border-subtle)]">
                {CSF_2_FUNCTION_ALIGNMENT.map((row) => (
                  <div key={row.fn} className="p-4 space-y-1 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-[var(--text-primary)]">
                        {lang === 'fa' ? row.labelFa : row.fn}
                      </span>
                      <span className="text-[11px] font-mono text-[var(--text-secondary)]">{row.status}</span>
                    </div>
                    <p className="text-[var(--text-secondary)] leading-relaxed">{row.description}</p>
                    <p className="text-[11px] text-[var(--text-muted)] font-mono">{row.capability}</p>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      )}

      {/* Section E: Response Governance */}
      {activeTab === 'response' && (
        <div className="space-y-5">
          {actionFeedback && (
            <div
              role="status"
              className={`rounded-xl border px-4 py-3 text-xs font-semibold flex items-center gap-2 ${
                actionFeedback.tone === 'ok'
                  ? 'border-emerald-600/35 bg-emerald-600/10 text-emerald-900 dark:text-emerald-200'
                  : 'border-rose-600/35 bg-rose-600/10 text-rose-900 dark:text-rose-200'
              }`}
            >
              {actionFeedback.tone === 'ok' ? (
                <CheckCircle2 className="w-4 h-4 shrink-0" />
              ) : (
                <ShieldAlert className="w-4 h-4 shrink-0" />
              )}
              <span>{actionFeedback.text}</span>
            </div>
          )}

          <div className="space-y-3">
            {HYPERSHOP_REMEDIATION_ACTIONS.map((act) => {
              const isApproved = state.approvedActionIds.includes(act.id);
              const isSimulated = state.simulatedActionIds.includes(act.id);
              const isVerified = state.verifiedActionIds.includes(act.id);
              const isProhibited = act.actionTier === 5;
              const statusLabel = isProhibited
                ? 'Blocked (Tier 5 Prohibited)'
                : isVerified
                ? 'Verified'
                : isSimulated
                ? 'dry_run_completed'
                : isApproved
                ? 'Approved (SoD Verified)'
                : act.actionTier === 1
                ? 'Advisory Only'
                : 'Pending Independent Approval';

              return (
                <section
                  key={act.id}
                  className="border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] p-5 space-y-3 text-xs"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-secondary)] font-mono">
                        <span className="font-semibold text-[var(--text-primary)]">{act.code}</span>
                        <span aria-hidden="true">·</span>
                        <span>{act.tierLabel}</span>
                        <span aria-hidden="true">·</span>
                        <span>Live Connector: Disabled</span>
                      </div>
                      <h3 className="text-sm font-semibold text-[var(--text-primary)]">{act.name}</h3>
                    </div>
                    <span
                      className={`font-mono font-semibold whitespace-nowrap ${
                        isProhibited
                          ? 'text-rose-700 dark:text-rose-400'
                          : isVerified
                          ? 'text-emerald-700 dark:text-emerald-400'
                          : 'text-amber-800 dark:text-amber-300'
                      }`}
                    >
                      {statusLabel}
                    </span>
                  </div>

                  <p className="text-[var(--text-secondary)]">{act.description}</p>
                  <dl className="grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-1 text-[11px] text-[var(--text-secondary)]">
                    <div><strong className="text-[var(--text-primary)]">Approvals Required:</strong> {act.requiredApprovals}</div>
                    <div><strong className="text-[var(--text-primary)]">SoD Status:</strong> Requester ({act.requesterName}) {isApproved ? `≠ Approver (${state.approverByActionId[act.id]})` : 'cannot self-approve'}</div>
                    <div><strong className="text-[var(--text-primary)]">Business Impact:</strong> {act.businessImpact}</div>
                    <div><strong className="text-[var(--text-primary)]">Rollback Requirement:</strong> {act.rollbackRequirement}</div>
                  </dl>

                  <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-[var(--border-subtle)]">
                    {isProhibited ? (
                      <button
                        type="button"
                        onClick={() => handleTestSelfApproval(act.id)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-rose-600/40 text-rose-700 dark:text-rose-400 font-semibold cursor-pointer whitespace-nowrap shrink-0"
                      >
                        <Ban className="w-3.5 h-3.5" />
                        <span>{t('آزمایش مسدودسازی Tier 5', 'Verify Tier 5 Block')}</span>
                      </button>
                    ) : (
                      <>
                        {(act.actionTier === 3 || act.actionTier === 4) && !isApproved && (
                          <>
                            <button
                              type="button"
                              onClick={() => handleTestSelfApproval(act.id)}
                              className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-primary)] font-semibold cursor-pointer whitespace-nowrap shrink-0"
                            >
                              {t('آزمایش تایید خودکار (رد SoD)', 'Test Self-Approval (SoD Check)')}
                            </button>
                            <button
                              type="button"
                              onClick={() => handleIndependentApproval(act.id)}
                              className="px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white font-semibold cursor-pointer whitespace-nowrap shrink-0"
                            >
                              {t('تایید مستقل (SecOps Lead)', 'Approve Independently')}
                            </button>
                          </>
                        )}
                        {!isSimulated && act.actionTier !== 1 && (
                          <button
                            type="button"
                            onClick={() => handleRunDryRun(act.id)}
                            className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold cursor-pointer whitespace-nowrap shrink-0"
                          >
                            {t('اجرای شبیه‌سازی Dry-Run', 'Run Dry-Run Simulation')}
                          </button>
                        )}
                        {isSimulated && !isVerified && (
                          <button
                            type="button"
                            onClick={() => handleVerifyAction(act.id)}
                            className="px-3 py-1.5 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white font-semibold inline-flex items-center gap-1.5 cursor-pointer whitespace-nowrap shrink-0"
                          >
                            <ShieldCheck className="w-3.5 h-3.5" />
                            <span>{t('ثبت راستی‌آزمایی مستقل', 'Record Independent Verification')}</span>
                          </button>
                        )}
                      </>
                    )}
                  </div>
                </section>
              );
            })}
          </div>

          <section className="border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
            <div className="px-4 py-3 border-b border-[var(--border-subtle)] text-sm font-semibold text-[var(--text-primary)]">
              {t('تاریخچه ممیزی تغییرناپذیر (نشست شبیه‌سازی)', 'Immutable Audit History (Simulation Session)')}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-[var(--bg-surface)] text-[var(--text-secondary)]">
                  <tr>
                    <th className="text-start font-semibold px-4 py-2">{t('زمان', 'Timestamp')}</th>
                    <th className="text-start font-semibold px-4 py-2">{t('کنشگر', 'Actor')}</th>
                    <th className="text-start font-semibold px-4 py-2">{t('اقدام', 'Action')}</th>
                    <th className="text-start font-semibold px-4 py-2">{t('نتیجه', 'Outcome')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {state.auditLog.slice(0, 12).map((row) => (
                    <tr key={row.id}>
                      <td className="px-4 py-2 font-mono tabular-nums text-[var(--text-secondary)] whitespace-nowrap">
                        {row.timestamp}
                      </td>
                      <td className="px-4 py-2 text-[var(--text-primary)] whitespace-nowrap">{row.actor}</td>
                      <td className="px-4 py-2">
                        <div className="font-mono text-[var(--text-primary)]">{row.action}</div>
                        <div className="text-[11px] text-[var(--text-secondary)]">{row.detail}</div>
                      </td>
                      <td className={`px-4 py-2 font-mono whitespace-nowrap ${row.outcome === 'BLOCKED' ? 'text-rose-700 dark:text-rose-400 font-semibold' : row.outcome === 'SUCCESS' ? 'text-emerald-700 dark:text-emerald-400 font-semibold' : 'text-amber-800 dark:text-amber-300'}`}>
                        {row.outcome}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}

      {/* Section F: Expert Collaboration */}
      {activeTab === 'collaboration' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 text-xs">
          <section className="lg:col-span-7 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] p-5 space-y-3">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              {t('پرونده فنی، پالایش اسرار و اشتراک تغییرناپذیر', 'TechnicalCase, Sanitization & EvidenceShare')}
            </h2>
            <dl className="divide-y divide-[var(--border-subtle)]">
              <div className="py-2 flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">TechnicalCase</dt>
                <dd className="font-mono font-semibold text-[var(--text-primary)]">{HYPERSHOP_EXPERT_COLLAB_SNAPSHOT.technicalCaseId}</dd>
              </div>
              <div className="py-2 flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">Sanitization Status</dt>
                <dd className="font-mono text-emerald-700 dark:text-emerald-400 font-semibold">{HYPERSHOP_EXPERT_COLLAB_SNAPSHOT.sanitizationStatus}</dd>
              </div>
              <div className="py-2 flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">Raw Secrets Redacted</dt>
                <dd className="font-mono tabular-nums text-[var(--text-primary)]">{HYPERSHOP_EXPERT_COLLAB_SNAPSHOT.rawSecretsRedacted}</dd>
              </div>
              <div className="py-2 flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">EvidenceShare Snapshot</dt>
                <dd className="font-mono text-[var(--text-primary)]">{HYPERSHOP_EXPERT_COLLAB_SNAPSHOT.evidenceShareId}</dd>
              </div>
              <div className="py-2 space-y-1">
                <dt className="text-[var(--text-secondary)]">SHA-256 Digest</dt>
                <dd className="font-mono text-[11px] break-all text-[var(--text-primary)]">
                  {HYPERSHOP_EXPERT_COLLAB_SNAPSHOT.evidenceDigestSha256}
                </dd>
              </div>
            </dl>
            <p className="text-[var(--text-secondary)] leading-relaxed">
              {HYPERSHOP_EXPERT_COLLAB_SNAPSHOT.immutabilityNote}
            </p>
            {!isPublicDemo && (
              <div className="flex flex-wrap gap-3 pt-2 border-t border-[var(--border-subtle)]">
                <Link to={`${orgBase}/technical-cases`} className="font-semibold text-emerald-700 dark:text-emerald-400 hover:underline">
                  {t('باز کردن پرونده‌های فنی', 'Open Technical Cases')}
                </Link>
                <Link to={`${orgBase}/sanitization`} className="font-semibold text-emerald-700 dark:text-emerald-400 hover:underline">
                  {t('صف پالایش اسرار', 'Sanitization Gate')}
                </Link>
                <Link to={`${orgBase}/knowledge-base`} className="font-semibold text-emerald-700 dark:text-emerald-400 hover:underline">
                  {t('پایگاه دانش', 'Knowledge Base')}
                </Link>
              </div>
            )}
          </section>

          <section className="lg:col-span-5 border border-[var(--border-subtle)] rounded-xl bg-[var(--bg-card)] p-5 space-y-3">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              {t('متخصصان منطبق‌شده و حفظ دانش', 'Matched Specialists & Knowledge Retention')}
            </h2>
            <ul className="divide-y divide-[var(--border-subtle)]">
              {HYPERSHOP_EXPERT_COLLAB_SNAPSHOT.matchedExperts.map((exp) => (
                <li key={exp.name} className="py-3 space-y-1">
                  <div className="font-semibold text-[var(--text-primary)]">{exp.name}</div>
                  <div className="text-[var(--text-secondary)]">{exp.specialty}</div>
                  <div className="text-[11px] font-mono text-emerald-700 dark:text-emerald-400">
                    {exp.verificationStatus} · {exp.accessScope}
                  </div>
                </li>
              ))}
            </ul>
            <div className="pt-3 border-t border-[var(--border-subtle)] space-y-1">
              <div className="text-[11px] text-[var(--text-secondary)]">{t('خروجی پایگاه دانش', 'Archived Runbook')}</div>
              <div className="font-semibold text-[var(--text-primary)]">
                {HYPERSHOP_EXPERT_COLLAB_SNAPSHOT.runbookTitle}
              </div>
            </div>
          </section>
        </div>
      )}
    </div>
  );
};

export const OrgSecurityOperationsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  return <SecurityOperationsConsole orgSlug={orgSlug} isPublicDemo={false} />;
};

export const PublicSecurityDemoPage: React.FC = () => {
  return <SecurityOperationsConsole isPublicDemo />;
};
