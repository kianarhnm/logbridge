/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  GitBranch,
  Radar,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { EnterpriseApiError } from '../../services/enterpriseApiClient';
import {
  getIncidentOperationalIntelligence,
  getIncidentSocWorkflow,
  verifyIncidentAction,
  type OperationalIntelligenceDto,
  type SocWorkflowDto,
} from '../../services/incidentGovernanceApiService';
import { StatusBadge } from '../ui/StatusBadge';

interface IncidentOperationalIntelligencePanelProps {
  orgSlug: string;
  incidentId: string;
  isLiveMode: boolean;
}

function formatError(err: unknown, fallback: string): string {
  if (err instanceof EnterpriseApiError) {
    if (err.status === 401) return `401 Unauthorized: ${err.message}`;
    if (err.status === 403) return `403 Forbidden: ${err.message}`;
    if (err.status >= 500) return `${err.status} Server Error: ${err.message}`;
    return err.message;
  }
  return err instanceof Error ? err.message : fallback;
}

function stageTone(status: string): 'success' | 'warning' | 'critical' | 'info' {
  if (status === 'completed') return 'success';
  if (status === 'blocked') return 'critical';
  if (status === 'insufficient_data' || status === 'simulated_only') return 'warning';
  return 'info';
}

export const IncidentOperationalIntelligencePanel: React.FC<
  IncidentOperationalIntelligencePanelProps
> = ({ orgSlug, incidentId, isLiveMode }) => {
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [workflow, setWorkflow] = useState<SocWorkflowDto | null>(null);
  const [workflowError, setWorkflowError] = useState<string | null>(null);
  const [intel, setIntel] = useState<OperationalIntelligenceDto | null>(null);
  const [intelError, setIntelError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [verifyingActionId, setVerifyingActionId] = useState<string | null>(null);
  const [verifyRationale, setVerifyRationale] = useState('');
  const [verifyEvidenceRef, setVerifyEvidenceRef] = useState('');
  const [verifySubmitting, setVerifySubmitting] = useState(false);
  const [verifyError, setVerifyError] = useState<string | null>(null);
  const [verifySuccess, setVerifySuccess] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    if (!isLiveMode) return;
    setLoading(true);
    setWorkflowError(null);
    setIntelError(null);

    const [wfResult, intelResult] = await Promise.allSettled([
      getIncidentSocWorkflow(orgSlug, incidentId, clientOptions),
      getIncidentOperationalIntelligence(orgSlug, incidentId, clientOptions),
    ]);

    if (wfResult.status === 'fulfilled') {
      const val = wfResult.value;
      if (val && val.workflow && Array.isArray(val.workflow.stages) && val.closure_readiness) {
        setWorkflow(val);
      } else {
        setWorkflow(null);
      }
    } else {
      setWorkflow(null);
      setWorkflowError(formatError(wfResult.reason, 'Unable to load SOC workflow state.'));
    }

    if (intelResult.status === 'fulfilled') {
      const val = intelResult.value;
      if (val && val.prioritization && Array.isArray(val.related_incidents) && val.dependency_impact) {
        setIntel(val);
      } else {
        setIntel(null);
      }
    } else {
      setIntel(null);
      setIntelError(formatError(intelResult.reason, 'Unable to load operational intelligence.'));
    }

    setLoading(false);
  }, [clientOptions, incidentId, isLiveMode, orgSlug]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleVerifySubmit = useCallback(
    async (executionId: string) => {
      const cleanedRationale = verifyRationale.trim();
      if (cleanedRationale.length < 5) {
        setVerifyError('Verification rationale must be at least 5 characters.');
        return;
      }
      setVerifySubmitting(true);
      setVerifyError(null);
      setVerifySuccess(null);
      try {
        await verifyIncidentAction(
          orgSlug,
          incidentId,
          executionId,
          {
            rationale: cleanedRationale,
            ...(verifyEvidenceRef.trim() ? { evidence_reference: verifyEvidenceRef.trim() } : {}),
          },
          clientOptions
        );
        setVerifyingActionId(null);
        setVerifyRationale('');
        setVerifyEvidenceRef('');
        setVerifySuccess('Live action verification recorded on the server.');
        await loadAll();
      } catch (err) {
        setVerifyError(formatError(err, 'Unable to verify remediation action.'));
      } finally {
        setVerifySubmitting(false);
      }
    },
    [clientOptions, incidentId, loadAll, orgSlug, verifyEvidenceRef, verifyRationale]
  );

  if (!isLiveMode || (!loading && !workflow && !workflowError && !intel && !intelError)) {
    return null;
  }

  return (
    <div className="space-y-5 border-t border-[var(--border-subtle)] pt-5">
      {/* SOC Operational Workflow & Closure Readiness */}
      {(workflowError || workflow) && (
        <section aria-label="SOC Operational Workflow" className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-extrabold">
              <Activity className="w-3.5 h-3.5 text-emerald-600" />
              <span>SOC Operational Workflow &amp; 7-Gate Closure Readiness</span>
            </div>
            {workflow && (
              <StatusBadge
                label={workflow.closure_readiness.ready_to_close ? 'Ready to Close' : 'Closure Blocked'}
                tone={workflow.closure_readiness.ready_to_close ? 'success' : 'warning'}
                mono
              />
            )}
          </div>

          {workflowError ? (
            <div
              role="alert"
              className="p-3 rounded-xl border border-rose-500/30 bg-rose-500/10 text-[11px] text-rose-800 dark:text-rose-200 flex items-center gap-2"
            >
              <ShieldAlert className="w-4 h-4 shrink-0" />
              <span>{workflowError}</span>
            </div>
          ) : workflow ? (
            <div className="space-y-3">
              {/* 14-Stage Strip */}
              <div className="flex flex-wrap gap-1.5">
                {workflow.workflow.stages.map((st) => (
                  <StatusBadge
                    key={st.stage}
                    label={`${st.stage}: ${st.status}`}
                    tone={stageTone(st.status)}
                    mono
                  />
                ))}
              </div>

              {/* Ownership Gaps */}
              {workflow.workflow.ownership_status.ownership_gaps.length > 0 && (
                <div className="p-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 text-[11px] text-amber-900 dark:text-amber-200 space-y-1">
                  <div className="flex items-center gap-1.5 font-bold">
                    <AlertTriangle className="w-3.5 h-3.5" />
                    <span>Ownership / Escalation Gaps</span>
                  </div>
                  <ul className="list-disc ps-5">
                    {workflow.workflow.ownership_status.ownership_gaps.map((gap) => (
                      <li key={gap}>{gap}</li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Risk Calibration Disclaimer */}
              {workflow.incident_risk.is_calibrated === false && (
                <div className="p-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 text-[11px] text-amber-900 dark:text-amber-200 flex items-start gap-2">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                  <span>
                    Risk rating ({workflow.incident_risk.calibration_status ?? 'UNVALIDATED_HEURISTIC'}):{' '}
                    {workflow.incident_risk.limitations}
                  </span>
                </div>
              )}

              {/* Persisted Action Lifecycle & Verification Status */}
              {workflow.action_lifecycle.length > 0 && (
                <div className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-2 text-[11px]">
                  <div className="flex items-center justify-between text-xs font-bold">
                    <span>Controlled Action Lifecycle &amp; Verification</span>
                    <span className="text-[10px] font-mono text-[var(--text-muted)]">
                      Dry-Run ≠ Verified Live
                    </span>
                  </div>
                  <ul className="space-y-1.5">
                    {workflow.action_lifecycle.map((act) => {
                      const isVerified = Boolean(act.verification?.verified && act.is_executed && !act.is_simulated);
                      const canRequestVerify =
                        act.is_executed && !act.is_simulated && !isVerified && act.action_tier !== 5;
                      const isFormOpen = verifyingActionId === act.id;
                      const verificationLabel = isVerified
                        ? 'VERIFIED'
                        : act.is_simulated
                          ? 'SIMULATED ONLY'
                          : act.is_executed
                            ? 'PENDING VERIFICATION'
                            : act.lifecycle_state;
                      const verificationTone: 'success' | 'warning' | 'info' = isVerified
                        ? 'success'
                        : act.is_executed || act.is_simulated
                          ? 'warning'
                          : 'info';
                      return (
                        <li
                          key={act.id}
                          className="space-y-2 border-t border-[var(--border-subtle)] first:border-t-0 pt-1.5 first:pt-0"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="min-w-0">
                              <span className="font-bold">{act.action_name}</span>
                              <span className="ms-2 text-[10px] font-mono text-[var(--text-muted)]">
                                Tier {act.action_tier} · {act.action_code}
                              </span>
                              {isVerified && act.verification?.verified_by_email && (
                                <span className="ms-2 text-[10px] text-emerald-700 dark:text-emerald-300">
                                  Verified by {act.verification.verified_by_email}
                                </span>
                              )}
                            </div>
                            <div className="flex items-center gap-1.5">
                              <StatusBadge label={verificationLabel} tone={verificationTone} mono />
                              {canRequestVerify && !isFormOpen && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setVerifyingActionId(act.id);
                                    setVerifyRationale('');
                                    setVerifyEvidenceRef('');
                                    setVerifyError(null);
                                    setVerifySuccess(null);
                                  }}
                                  className="px-2 py-0.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 text-[10px] font-bold text-emerald-800 dark:text-emerald-200 hover:bg-emerald-500/20 cursor-pointer"
                                >
                                  Verify Action
                                </button>
                              )}
                            </div>
                          </div>
                          {canRequestVerify && isFormOpen && (
                            <div className="p-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated,transparent)] space-y-2">
                              <p className="text-[10px] text-[var(--text-muted)]">
                                Independent verification enforced server-side (requires{' '}
                                <span className="font-mono">incident.verify_closure</span>; requester and
                                approver cannot self-verify).
                              </p>
                              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                                <input
                                  type="text"
                                  value={verifyRationale}
                                  onChange={(e) => setVerifyRationale(e.target.value)}
                                  placeholder="Verification rationale (min 5 chars)"
                                  aria-label={`Verification rationale for ${act.action_name}`}
                                  className="w-full px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[11px]"
                                />
                                <input
                                  type="text"
                                  value={verifyEvidenceRef}
                                  onChange={(e) => setVerifyEvidenceRef(e.target.value)}
                                  placeholder="Evidence reference (optional)"
                                  aria-label={`Evidence reference for ${act.action_name}`}
                                  className="w-full px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[11px]"
                                />
                              </div>
                              <div className="flex items-center gap-2">
                                <button
                                  type="button"
                                  disabled={verifySubmitting}
                                  onClick={() => void handleVerifySubmit(act.id)}
                                  className="px-2.5 py-1 rounded-lg bg-emerald-600 text-white text-[10px] font-bold disabled:opacity-50 cursor-pointer"
                                >
                                  {verifySubmitting ? 'Verifying…' : 'Confirm Verification'}
                                </button>
                                <button
                                  type="button"
                                  disabled={verifySubmitting}
                                  onClick={() => {
                                    setVerifyingActionId(null);
                                    setVerifyError(null);
                                  }}
                                  className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] text-[10px] font-bold cursor-pointer"
                                >
                                  Cancel
                                </button>
                              </div>
                            </div>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                  {verifyError && (
                    <div
                      role="alert"
                      className="p-2 rounded-lg border border-rose-500/30 bg-rose-500/10 text-[10px] text-rose-800 dark:text-rose-200 flex items-center gap-1.5"
                    >
                      <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
                      <span>{verifyError}</span>
                    </div>
                  )}
                  {verifySuccess && (
                    <div
                      role="status"
                      className="p-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 text-[10px] text-emerald-800 dark:text-emerald-200 flex items-center gap-1.5"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                      <span>{verifySuccess}</span>
                    </div>
                  )}
                </div>
              )}

              {/* 7-Gate Closure Checklist + GDPR Separation */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                <div className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-2">
                  <div className="flex items-center justify-between text-xs font-bold">
                    <span>Closure Readiness Gates</span>
                    <span className="text-[10px] font-mono text-[var(--text-muted)]">
                      RESOLVED ≠ Verified
                    </span>
                  </div>
                  <ul className="space-y-1.5 text-[11px]">
                    {workflow.closure_readiness.checks.map((gate) => (
                      <li key={gate.key} className="flex items-start justify-between gap-2">
                        <span className="flex items-center gap-1.5">
                          {gate.passed ? (
                            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                          ) : (
                            <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                          )}
                          <span>{gate.label}</span>
                        </span>
                        <StatusBadge label={gate.passed ? 'PASS' : 'PENDING'} tone={gate.passed ? 'success' : 'warning'} mono />
                      </li>
                    ))}
                  </ul>
                </div>

                <div className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-2 text-[11px]">
                  <div className="flex items-center gap-1.5 text-xs font-bold">
                    <ShieldCheck className="w-3.5 h-3.5 text-violet-600" />
                    <span>GDPR Breach Record &amp; Assessment Separation</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span>Art. 33(5) Internal Record</span>
                    <StatusBadge
                      label={workflow.gdpr_assessment.internal_breach_record_art33_5.status}
                      tone="info"
                      mono
                    />
                  </div>
                  <div className="flex items-center justify-between">
                    <span>Art. 33 Supervisory Notice</span>
                    <StatusBadge
                      label={workflow.gdpr_assessment.art_33_notification_assessment.supervisory_notice_status}
                      tone={workflow.gdpr_assessment.art_33_notification_assessment.clock_active ? 'warning' : 'info'}
                      mono
                    />
                  </div>
                  <div className="flex items-center justify-between">
                    <span>Art. 34 Data-Subject Notice</span>
                    <StatusBadge
                      label={workflow.gdpr_assessment.art_34_communication_assessment.status}
                      tone="info"
                      mono
                    />
                  </div>
                  <p className="text-[10px] text-[var(--text-muted)]">
                    {workflow.gdpr_assessment.note}
                  </p>
                </div>
              </div>
            </div>
          ) : null}
        </section>
      )}

      {/* Unified Operational Intelligence */}
      {(intelError || intel) && (
        <section aria-label="Operational Intelligence" className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-extrabold">
              <Radar className="w-3.5 h-3.5 text-cyan-600" />
              <span>Unified Operational Intelligence</span>
            </div>
            {intel && (
              <div className="flex items-center gap-1.5 flex-wrap">
                <StatusBadge
                  label={`Priority: ${intel.prioritization.recommended_priority.toUpperCase()} (${intel.prioritization.priority_score}/100)`}
                  tone={intel.prioritization.recommended_priority === 'p1' ? 'critical' : 'info'}
                  mono
                />
                <StatusBadge
                  label={`Confidence: ${intel.prioritization.evidence_confidence}`}
                  tone={intel.prioritization.evidence_confidence === 'HIGH' ? 'success' : 'warning'}
                  mono
                />
                <StatusBadge label="Intelligence ≠ Authorization" tone="purple" mono />
              </div>
            )}
          </div>

          {intelError ? (
            <div
              role="alert"
              className="p-3 rounded-xl border border-rose-500/30 bg-rose-500/10 text-[11px] text-rose-800 dark:text-rose-200 flex items-center gap-2"
            >
              <ShieldAlert className="w-4 h-4 shrink-0" />
              <span>{intelError}</span>
            </div>
          ) : intel ? (
            <div className="space-y-3 text-[11px]">
              <p className="text-[var(--text-secondary)]">{intel.prioritization.reasoning}</p>

              {intel.prioritization.confidence_is_probability === false && (
                <p className="text-[10px] text-[var(--text-muted)] font-mono">
                  {intel.prioritization.confidence_note ??
                    'Evidence confidence and correlation scores reflect structured input completeness only, not calibrated probabilities.'}
                </p>
              )}

              {intel.prioritization.l3_review_recommended && (
                <div className="p-2.5 rounded-xl border border-violet-500/30 bg-violet-500/10 text-violet-900 dark:text-violet-200 font-medium">
                  L3 Review Recommended — escalation oversight only; never auto-grants Tier 4 execution.
                </div>
              )}

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                {/* Dependency Blast Radius */}
                <div className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-1.5">
                  <div className="flex items-center justify-between font-bold">
                    <span className="inline-flex items-center gap-1">
                      <GitBranch className="w-3.5 h-3.5 text-cyan-600" />
                      Dependency Blast Radius
                    </span>
                    <StatusBadge
                      label={
                        intel.dependency_impact.status === 'INSUFFICIENT_DATA'
                          ? 'INSUFFICIENT_DATA'
                          : intel.dependency_impact.blast_radius_band
                      }
                      tone={intel.dependency_impact.status === 'INSUFFICIENT_DATA' ? 'warning' : 'info'}
                      mono
                    />
                  </div>
                  <p className="text-[var(--text-muted)]">
                    Upstream: {intel.dependency_impact.upstream_count} · Downstream:{' '}
                    {intel.dependency_impact.downstream_count}
                    {typeof intel.dependency_impact.max_depth_reached === 'number' &&
                    intel.dependency_impact.max_depth_reached > 0
                      ? ` · Depth: ${intel.dependency_impact.max_depth_reached}`
                      : ''}
                  </p>
                  {intel.dependency_impact.cycle_detected && (
                    <div className="flex items-center gap-1.5 text-[10px] text-amber-800 dark:text-amber-200 font-medium">
                      <AlertTriangle className="w-3 h-3 shrink-0" />
                      <span>Dependency cycle detected; traversal bounded safely.</span>
                    </div>
                  )}
                  {intel.dependency_impact.missing_data_warning && (
                    <p className="text-[10px] text-amber-800 dark:text-amber-200">
                      {intel.dependency_impact.missing_data_warning}
                    </p>
                  )}
                </div>

                {/* Recurrence & Change Correlation */}
                <div className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-1.5">
                  <div className="flex items-center justify-between font-bold">
                    <span>Recurrence &amp; Change Correlation</span>
                    <StatusBadge label="CORRELATION ≠ CAUSATION" tone="purple" mono />
                  </div>
                  <p className="text-[var(--text-muted)]">
                    Recurrence links: {intel.recurrence_summary.count} · Correlated changes:{' '}
                    {intel.change_correlation.count}
                  </p>
                  <p className="text-[10px] text-[var(--text-muted)]">
                    {intel.change_correlation.note}
                  </p>
                </div>
              </div>

              {/* Related Incidents */}
              <div className="space-y-1.5">
                <div className="font-bold">Related Incidents (Structured Signal Correlation)</div>
                {intel.related_incidents.length === 0 ? (
                  <p className="text-[var(--text-muted)]">
                    No correlated incidents identified from current structured signals.
                  </p>
                ) : (
                  <ul className="space-y-1.5">
                    {intel.related_incidents.map((rel) => (
                      <li
                        key={rel.incident_id}
                        className="p-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] flex flex-wrap items-center justify-between gap-2"
                      >
                        <div className="min-w-0">
                          <span className="font-bold">{rel.title}</span>
                          <span className="ms-2 text-[10px] font-mono text-[var(--text-muted)]">
                            {rel.reasons.map((r) => r.type).join(', ')}
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <StatusBadge label={rel.knowledge_tag} tone="purple" mono />
                          <StatusBadge label={`Score ${rel.correlation_score}`} tone="info" mono />
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              {/* Missing Information Warnings */}
              {intel.prioritization.missing_information.length > 0 && (
                <div className="p-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 text-amber-900 dark:text-amber-200 space-y-1">
                  <div className="font-bold flex items-center gap-1.5">
                    <AlertTriangle className="w-3.5 h-3.5" />
                    <span>Missing Data Warnings</span>
                  </div>
                  <ul className="list-disc ps-5">
                    {intel.prioritization.missing_information.map((msg) => (
                      <li key={msg}>{msg}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ) : null}
        </section>
      )}
    </div>
  );
};
