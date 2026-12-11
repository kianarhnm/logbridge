/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Ban,
  BookOpen,
  CheckCircle2,
  Eye,
  Lock,
  MessageSquare,
  Send,
  ShieldCheck,
  UserPlus,
  XCircle,
} from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import type { IncidentDto } from '../../services/incidentApiService';
import {
  CollaborationApiError,
  CollaborationMessageDto,
  CollaborationProposalOrgDto,
  CollaborationRequestOrgDto,
  EvidenceCategory,
  EvidencePreviewDto,
  EvidenceShareSummaryDto,
  ExpertAvailabilityStatus,
  ExpertDiscoveryDto,
  ExpertMatchResponseDto,
  KnowledgeArticleOrgDto,
  KnowledgeArticleVisibility,
  acceptCollaborationProposal,
  approveCollaborationEvidenceShare,
  approveOrgKnowledgeArticle,
  cancelCollaborationRequest,
  completeCollaborationRequest,
  createOrganizationCollaboration,
  createOrgKnowledgeArticle,
  declineCollaborationProposal,
  discoverOrganizationExperts,
  getOrganizationCollaboration,
  inviteExpertToCollaboration,
  listCollaborationEvidenceShares,
  listCollaborationProposals,
  listOrganizationCollaborations,
  listOrgCollaborationMessages,
  listOrgKnowledgeArticles,
  matchExpertsForCollaboration,
  matchExpertsForIncident,
  postOrgCollaborationMessage,
  previewCollaborationEvidence,
  publishCollaborationToMarketplace,
  publishOrgKnowledgeArticle,
  reviewCollaborationResolution,
  revokeCollaborationAccess,
} from '../../services/collaborationApiService';

interface LiveIncidentCollaborationTabProps {
  orgSlug: string;
  incident: IncidentDto;
  hasPerm?: (code: string) => boolean;
  onIncidentOrTimelineUpdated?: () => Promise<void> | void;
}

const ALL_EVIDENCE_CATEGORIES: Array<{ id: EvidenceCategory; fa: string; en: string }> = [
  { id: 'incident_summary', fa: 'خلاصه رخداد', en: 'Incident Summary' },
  { id: 'alerts', fa: 'هشدارها', en: 'Alerts' },
  { id: 'log_events', fa: 'رویدادهای لاگ', en: 'Log Events' },
  { id: 'metric_series', fa: 'سری‌های متریک', en: 'Metric Series' },
  { id: 'service_health', fa: 'سلامت سرویس', en: 'Service Health' },
  { id: 'timeline_events', fa: 'خط زمانی', en: 'Timeline Events' },
];

function formatTs(iso?: string | null): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toISOString().replace('T', ' ').slice(0, 19) + 'Z';
}

function statusTone(status: string): string {
  switch (status.toLowerCase()) {
    case 'active':
    case 'approved':
    case 'published':
    case 'completed':
      return 'text-emerald-700 dark:text-emerald-300 font-bold';
    case 'invited':
    case 'accepted':
    case 'submitted':
      return 'text-sky-700 dark:text-sky-300 font-bold';
    case 'rejected':
    case 'revoked':
    case 'cancelled':
    case 'expired':
    case 'changes_requested':
      return 'text-rose-700 dark:text-rose-300 font-bold';
    default:
      return 'text-[var(--text-secondary)] font-bold';
  }
}

export const LiveIncidentCollaborationTab: React.FC<LiveIncidentCollaborationTabProps> = ({
  orgSlug,
  incident,
  hasPerm = () => true,
  onIncidentOrTimelineUpdated,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [collabs, setCollabs] = useState<CollaborationRequestOrgDto[]>([]);
  const [selectedCollabId, setSelectedCollabId] = useState<string>('');
  const selectedCollabIdRef = useRef<string>('');
  selectedCollabIdRef.current = selectedCollabId;
  const [experts, setExperts] = useState<ExpertDiscoveryDto[]>([]);
  const [matchReport, setMatchReport] = useState<ExpertMatchResponseDto | null>(null);
  const [evidenceShares, setEvidenceShares] = useState<EvidenceShareSummaryDto[]>([]);
  const [evidencePreview, setEvidencePreview] = useState<EvidencePreviewDto | null>(null);
  const [proposals, setProposals] = useState<CollaborationProposalOrgDto[]>([]);
  const [messages, setMessages] = useState<CollaborationMessageDto[]>([]);
  const [kbArticles, setKbArticles] = useState<KnowledgeArticleOrgDto[]>([]);
  const [marketplaceBudget, setMarketplaceBudget] = useState<string>('$100 - $140 / hr');
  const [proposalComment, setProposalComment] = useState<string>('');

  const [loading, setLoading] = useState<boolean>(true);
  const [busy, setBusy] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Create collaboration form
  const [newTitle, setNewTitle] = useState<string>(
    `External review: ${incident.title}`
  );
  const [newProblemDesc, setNewProblemDesc] = useState<string>(
    incident.description || `Sanitized investigation support for ${incident.service_name}.`
  );
  const [newSkillSlugs, setNewSkillSlugs] = useState<string>('opentelemetry, postgresql');
  const [newRequiredTechs, setNewRequiredTechs] = useState<string>('');
  const [newMinExpYears, setNewMinExpYears] = useState<number>(0);
  const [newRequireVerified, setNewRequireVerified] = useState<boolean>(false);
  const [showCreateForm, setShowCreateForm] = useState<boolean>(false);

  // Expert matching & discovery filters
  const [skillFilter, setSkillFilter] = useState<string>('');
  const [availabilityFilter, setAvailabilityFilter] = useState<string>('');
  const [minExpFilter, setMinExpFilter] = useState<number>(0);
  const [requireVerifiedFilter, setRequireVerifiedFilter] = useState<boolean>(false);

  // Evidence category toggles
  const [selectedCategories, setSelectedCategories] = useState<EvidenceCategory[]>([
    'incident_summary',
    'alerts',
    'log_events',
    'metric_series',
    'service_health',
  ]);

  // Room message & governance inputs
  const [messageInput, setMessageInput] = useState<string>('');
  const [messageType, setMessageType] = useState<'note' | 'question' | 'finding'>('note');
  const [reviewComment, setReviewComment] = useState<string>('');
  const [revokeReason, setRevokeReason] = useState<string>('');

  // Knowledge article draft form
  const [kbTitle, setKbTitle] = useState<string>('');
  const [kbProblemSummary, setKbProblemSummary] = useState<string>('');
  const [kbRootCause, setKbRootCause] = useState<string>('');
  const [kbResolutionSteps, setKbResolutionSteps] = useState<string>('');
  const [kbVisibility, setKbVisibility] = useState<KnowledgeArticleVisibility>('private_organization');

  const activeCollab = useMemo(
    () => collabs.find((c) => c.id === selectedCollabId) || collabs[0] || null,
    [collabs, selectedCollabId]
  );

  const loadCollabDetails = useCallback(
    async (collabId: string) => {
      const [detailRes, sharesRes, msgsRes, propsRes, matchRes] = await Promise.allSettled([
        getOrganizationCollaboration(orgSlug, collabId, clientOptions),
        listCollaborationEvidenceShares(orgSlug, collabId, clientOptions),
        listOrgCollaborationMessages(orgSlug, collabId, clientOptions),
        listCollaborationProposals(orgSlug, collabId, clientOptions),
        matchExpertsForCollaboration(orgSlug, collabId, {}, clientOptions),
      ]);
      if (detailRes.status === 'fulfilled') {
        setCollabs((prev) =>
          prev.map((item) => (item.id === collabId ? detailRes.value : item))
        );
      }
      if (sharesRes.status === 'fulfilled') {
        setEvidenceShares(sharesRes.value);
      }
      if (msgsRes.status === 'fulfilled') {
        setMessages(msgsRes.value);
      }
      if (propsRes.status === 'fulfilled') {
        setProposals(propsRes.value);
      } else {
        setProposals([]);
      }
      if (
        matchRes.status === 'fulfilled' &&
        matchRes.value &&
        typeof matchRes.value.has_matches === 'boolean' &&
        Array.isArray(matchRes.value.results)
      ) {
        setMatchReport(matchRes.value);
      }
    },
    [orgSlug, clientOptions]
  );

  const loadTabInitial = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [colListRes, expRes, kbRes, matchRes] = await Promise.allSettled([
        listOrganizationCollaborations(
          orgSlug,
          { incident_id: incident.id },
          clientOptions
        ),
        discoverOrganizationExperts(
          orgSlug,
          { incident_id: incident.id },
          clientOptions
        ),
        listOrgKnowledgeArticles(
          orgSlug,
          { source_incident_id: incident.id },
          clientOptions
        ),
        matchExpertsForIncident(
          orgSlug,
          incident.id,
          {},
          clientOptions
        ),
      ]);

      if (colListRes.status === 'fulfilled') {
        setCollabs(colListRes.value);
        const currentSelected = selectedCollabIdRef.current;
        const targetId =
          (currentSelected && colListRes.value.some((c) => c.id === currentSelected)
            ? currentSelected
            : colListRes.value[0]?.id) || '';
        setSelectedCollabId(targetId);
        if (targetId) {
          await loadCollabDetails(targetId);
        } else {
          setEvidenceShares([]);
          setMessages([]);
        }
      } else {
        setErrorMsg(
          colListRes.reason instanceof Error
            ? colListRes.reason.message
            : String(colListRes.reason)
        );
      }

      if (expRes.status === 'fulfilled') {
        setExperts(expRes.value);
      }
      if (
        matchRes.status === 'fulfilled' &&
        matchRes.value &&
        typeof matchRes.value.has_matches === 'boolean' &&
        Array.isArray(matchRes.value.results)
      ) {
        setMatchReport(matchRes.value);
      }
      if (kbRes.status === 'fulfilled') {
        setKbArticles(kbRes.value);
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, incident.id, clientOptions, loadCollabDetails]);

  useEffect(() => {
    void loadTabInitial();
  }, [loadTabInitial]);

  useEffect(() => {
    if (!activeCollab) return;
    if (!kbTitle) {
      setKbTitle(`Runbook: ${activeCollab.incident_title}`);
    }
    if (!kbProblemSummary) {
      setKbProblemSummary(activeCollab.problem_description);
    }
    if (!kbRootCause && activeCollab.proposed_root_cause) {
      setKbRootCause(activeCollab.proposed_root_cause);
    }
    if (!kbResolutionSteps && activeCollab.proposed_remediation_steps) {
      setKbResolutionSteps(activeCollab.proposed_remediation_steps);
    }
  }, [activeCollab, kbTitle, kbProblemSummary, kbRootCause, kbResolutionSteps]);

  const runAction = async (fn: () => Promise<void>, successText: string) => {
    setErrorMsg(null);
    setBusy(true);
    try {
      await fn();
      pushToast(successText, 'success');
    } catch (err) {
      const msg =
        err instanceof CollaborationApiError || err instanceof Error
          ? err.message
          : String(err);
      setErrorMsg(msg);
      pushToast(msg, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleCreateCollab = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim() || !newProblemDesc.trim()) {
      setErrorMsg(
        t('عنوان و شرح پالایش‌شده مسئله الزامی است.', 'Title and problem description are required.')
      );
      return;
    }
    const skillList = newSkillSlugs
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const techList = newRequiredTechs
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    await runAction(async () => {
      const created = await createOrganizationCollaboration(
        orgSlug,
        {
          incident_id: incident.id,
          title: newTitle.trim(),
          problem_description: newProblemDesc.trim(),
          required_skill_slugs: skillList,
          required_technologies: techList,
          minimum_experience_years: Number(newMinExpYears) || 0,
          require_verified_skills: newRequireVerified,
        },
        clientOptions
      );
      setCollabs((prev) => [created, ...prev]);
      setSelectedCollabId(created.id);
      setShowCreateForm(false);
      await loadCollabDetails(created.id);
      await onIncidentOrTimelineUpdated?.();
    }, t('درخواست همکاری امن ایجاد شد.', 'Collaboration request created.'));
  };

  const handleSearchExperts = async (e: React.FormEvent) => {
    e.preventDefault();
    await runAction(async () => {
      const parsedSkills = skillFilter
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const criteria = {
        required_skill_slugs: parsedSkills.length > 0 ? parsedSkills : undefined,
        minimum_experience_years: minExpFilter > 0 ? minExpFilter : undefined,
        require_verified_skills: requireVerifiedFilter ? true : undefined,
        availability_status: (availabilityFilter || undefined) as ExpertAvailabilityStatus | undefined,
      };
      const [matchRes, foundRes] = await Promise.allSettled([
        activeCollab
          ? matchExpertsForCollaboration(orgSlug, activeCollab.id, criteria, clientOptions)
          : matchExpertsForIncident(orgSlug, incident.id, criteria, clientOptions),
        discoverOrganizationExperts(
          orgSlug,
          {
            incident_id: incident.id,
            skills: skillFilter.trim() || undefined,
            availability_status: availabilityFilter || undefined,
          },
          clientOptions
        ),
      ]);
      if (
        matchRes.status === 'fulfilled' &&
        matchRes.value &&
        typeof matchRes.value.has_matches === 'boolean' &&
        Array.isArray(matchRes.value.results)
      ) {
        setMatchReport(matchRes.value);
      }
      if (foundRes.status === 'fulfilled') {
        setExperts(foundRes.value);
      }
    }, t('پیشنهادهای تطبیق متخصص به‌روزرسانی شد.', 'Expert matching recommendations refreshed.'));
  };

  const handleInviteExpert = async (expertId: string) => {
    if (!activeCollab) return;
    await runAction(async () => {
      const updated = await inviteExpertToCollaboration(
        orgSlug,
        activeCollab.id,
        { selected_expert_id: expertId, invitation_expires_hours: 48 },
        clientOptions
      );
      setCollabs((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      await loadCollabDetails(updated.id);
      await onIncidentOrTimelineUpdated?.();
    }, t('دعوت‌نامه همکاری برای متخصص ارسال شد.', 'Invitation sent to expert.'));
  };

  const toggleCategory = (cat: EvidenceCategory) => {
    setSelectedCategories((prev) =>
      prev.includes(cat) ? prev.filter((x) => x !== cat) : [...prev, cat]
    );
  };

  const handlePreviewEvidence = async () => {
    if (!activeCollab || selectedCategories.length === 0) return;
    await runAction(async () => {
      const preview = await previewCollaborationEvidence(
        orgSlug,
        activeCollab.id,
        selectedCategories,
        clientOptions
      );
      setEvidencePreview(preview);
    }, t('پیش‌نمایش پالایش‌شده شواهد تولید شد.', 'Sanitized evidence preview generated.'));
  };

  const handleApproveEvidence = async () => {
    if (!activeCollab || selectedCategories.length === 0) return;
    await runAction(async () => {
      await approveCollaborationEvidenceShare(
        orgSlug,
        activeCollab.id,
        selectedCategories,
        clientOptions
      );
      await loadCollabDetails(activeCollab.id);
      await onIncidentOrTimelineUpdated?.();
    }, t('اسنپ‌شات پالایش‌شده تایید و قفل (Immutable) شد.', 'Sanitized evidence snapshot approved and frozen.'));
  };

  const handlePublishMarketplace = async () => {
    if (!activeCollab) return;
    await runAction(async () => {
      const updated = await publishCollaborationToMarketplace(
        orgSlug,
        activeCollab.id,
        { budget_summary: marketplaceBudget.trim(), invitation_expires_hours: 48 },
        clientOptions
      );
      setCollabs((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      await loadCollabDetails(updated.id);
      await onIncidentOrTimelineUpdated?.();
    }, t('درخواست همکاری پس از تایید شواهد در بازار متخصصان منتشر شد.', 'Published sanitized request to the expert marketplace.'));
  };

  const handleAcceptProposal = async (proposalId: string) => {
    if (!activeCollab) return;
    await runAction(async () => {
      const res = await acceptCollaborationProposal(
        orgSlug,
        activeCollab.id,
        proposalId,
        { comment: proposalComment.trim(), grant_duration_hours: 48 },
        clientOptions
      );
      setCollabs((prev) =>
        prev.map((c) => (c.id === res.collaboration.id ? res.collaboration : c))
      );
      setProposalComment('');
      await loadCollabDetails(res.collaboration.id);
      await onIncidentOrTimelineUpdated?.();
    }, t('پروپوزال متخصص تایید شد، پیشنهادهای رقیب رد شدند و مجوز دسترسی فعال گردید.', 'Proposal accepted, competing bids declined, and access grant activated.'));
  };

  const handleDeclineProposal = async (proposalId: string) => {
    if (!activeCollab) return;
    await runAction(async () => {
      await declineCollaborationProposal(
        orgSlug,
        activeCollab.id,
        proposalId,
        proposalComment.trim() || 'Declined by organization reviewer.',
        clientOptions
      );
      await loadCollabDetails(activeCollab.id);
    }, t('پروپوزال رد شد.', 'Proposal declined.'));
  };

  const handlePostMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeCollab || !messageInput.trim()) return;
    await runAction(async () => {
      const msg = await postOrgCollaborationMessage(
        orgSlug,
        activeCollab.id,
        { content: messageInput.trim(), message_type: messageType },
        clientOptions
      );
      setMessages((prev) => [...prev, msg]);
      setMessageInput('');
    }, t('پیام در اتاق همکاری ثبت شد.', 'Sanitized message posted.'));
  };

  const handleReviewResolution = async (
    decision: 'approve' | 'request_changes',
    completeAfter = false
  ) => {
    if (!activeCollab) return;
    await runAction(async () => {
      const updated = await reviewCollaborationResolution(
        orgSlug,
        activeCollab.id,
        {
          decision,
          comment: reviewComment.trim(),
          complete_collaboration: completeAfter,
        },
        clientOptions
      );
      setCollabs((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      await loadCollabDetails(updated.id);
      await onIncidentOrTimelineUpdated?.();
    }, decision === 'approve'
      ? t('پیشنهاد حل متخصص تایید شد.', 'Expert resolution proposal approved.')
      : t('اصلاح پیشنهاد حل درخواست شد.', 'Requested revisions on resolution proposal.'));
  };

  const handleRevoke = async () => {
    if (!activeCollab) return;
    await runAction(async () => {
      const updated = await revokeCollaborationAccess(
        orgSlug,
        activeCollab.id,
        revokeReason.trim() || 'Revoked by organization operator',
        clientOptions
      );
      setCollabs((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      await loadCollabDetails(updated.id);
      await onIncidentOrTimelineUpdated?.();
    }, t('مجوز دسترسی متخصص فوراً لغو (Revoke) شد.', 'Expert access grant revoked immediately.'));
  };

  const handleComplete = async () => {
    if (!activeCollab) return;
    await runAction(async () => {
      const updated = await completeCollaborationRequest(
        orgSlug,
        activeCollab.id,
        reviewComment.trim(),
        clientOptions
      );
      setCollabs((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      await loadCollabDetails(updated.id);
      await onIncidentOrTimelineUpdated?.();
    }, t('همکاری با موفقیت تکمیل و دسترسی پایان یافت.', 'Collaboration completed cleanly.'));
  };

  const handleCancel = async () => {
    if (!activeCollab) return;
    await runAction(async () => {
      const updated = await cancelCollaborationRequest(
        orgSlug,
        activeCollab.id,
        revokeReason.trim() || 'Cancelled by organization operator',
        clientOptions
      );
      setCollabs((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      await loadCollabDetails(updated.id);
      await onIncidentOrTimelineUpdated?.();
    }, t('درخواست همکاری لغو و دسترسی‌های فعال قطع شد.', 'Collaboration request cancelled.'));
  };

  const handleCreateKbArticle = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!kbTitle.trim() || !kbProblemSummary.trim() || !kbRootCause.trim() || !kbResolutionSteps.trim()) {
      setErrorMsg(
        t('تمام فیلدهای الزامی مقاله دانش باید تکمیل شوند.', 'All required knowledge article fields must be filled.')
      );
      return;
    }
    await runAction(async () => {
      const art = await createOrgKnowledgeArticle(
        orgSlug,
        {
          title: kbTitle.trim(),
          problem_summary: kbProblemSummary.trim(),
          root_cause: kbRootCause.trim(),
          resolution_steps: kbResolutionSteps.trim(),
          applicable_modules: [incident.monitoring_module],
          source_incident_id: incident.id,
          source_collaboration_id: activeCollab?.id || null,
        },
        clientOptions
      );
      setKbArticles((prev) => [art, ...prev]);
    }, t('پیش‌نویس مقاله دانش ثبت شد.', 'Knowledge article draft created.'));
  };

  const handleApproveKb = async (articleId: string) => {
    await runAction(async () => {
      const updated = await approveOrgKnowledgeArticle(orgSlug, articleId, clientOptions);
      setKbArticles((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
    }, t('مقاله دانش تایید شد.', 'Knowledge article approved.'));
  };

  const handlePublishKb = async (articleId: string) => {
    await runAction(async () => {
      const updated = await publishOrgKnowledgeArticle(
        orgSlug,
        articleId,
        kbVisibility,
        clientOptions
      );
      setKbArticles((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
    }, t('مقاله دانش منتشر شد.', 'Knowledge article published.'));
  };

  if (loading) {
    return (
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs text-[var(--text-muted)]">
        {t('در حال بارگذاری وضعیت همکاری متخصص برای این رخداد...', 'Loading incident collaboration state...')}
      </div>
    );
  }

  return (
    <div className="space-y-5 text-xs">
      {errorMsg && (
        <div
          role="alert"
          className="p-3.5 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 font-semibold"
        >
          {errorMsg}
        </div>
      )}

      {/* Top Collaboration Bar */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-extrabold">
              {t('همکاری امن با متخصص خارجی برای این رخداد', 'Incident-Scoped External Expert Collaboration')}
            </h3>
            <p className="text-[11px] text-[var(--text-secondary)]">
              {t(
                'دسترسی متخصص منحصراً با دعوت سازمان، تایید صریح اسنپ‌شات شواهد پالایش‌شده و مجوز زمان‌دار برقرار می‌شود.',
                'External experts receive zero access until invited, granted time-bounded access, and shown an explicitly approved sanitized evidence snapshot.'
              )}
            </p>
          </div>
          {hasPerm('expert_request.create') && (
            <button
              type="button"
              onClick={() => setShowCreateForm((v) => !v)}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
            >
              {showCreateForm
                ? t('بستن فرم درخواست', 'Close Request Form')
                : t('ایجاد درخواست همکاری', 'New Collaboration Request')}
            </button>
          )}
        </div>

        {(showCreateForm || collabs.length === 0) && hasPerm('expert_request.create') && (
          <form
            onSubmit={handleCreateCollab}
            className="pt-4 border-t border-[var(--border-subtle)] grid grid-cols-1 md:grid-cols-2 gap-3"
          >
            <label className="space-y-1 block">
              <span className="font-bold">{t('عنوان پرونده همکاری', 'Collaboration Title')}</span>
              <input
                aria-label={t('عنوان پرونده همکاری', 'Collaboration request title')}
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              />
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('مهارت‌های تخصصی مورد نیاز (با کاما)', 'Required Skill Slugs (comma-separated)')}</span>
              <input
                aria-label={t('مهارت‌های مورد نیاز', 'Required skill slugs')}
                value={newSkillSlugs}
                onChange={(e) => setNewSkillSlugs(e.target.value)}
                placeholder="opentelemetry, postgresql, latency"
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('فناوری‌ها / سرویس‌های مورد نیاز (اختیاری)', 'Required Technologies / Stack (optional)')}</span>
              <input
                aria-label={t('فناوری‌های مورد نیاز', 'Required technologies')}
                value={newRequiredTechs}
                onChange={(e) => setNewRequiredTechs(e.target.value)}
                placeholder="postgresql, kubernetes, envoy"
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </label>
            <div className="flex flex-wrap items-center gap-4">
              <label className="space-y-1 block">
                <span className="font-bold block">{t('حداقل سابقه (سال)', 'Min Experience (Years)')}</span>
                <input
                  type="number"
                  min={0}
                  max={60}
                  aria-label={t('حداقل سال سابقه', 'Minimum experience years')}
                  value={newMinExpYears}
                  onChange={(e) => setNewMinExpYears(Math.max(0, Number(e.target.value) || 0))}
                  className="w-28 px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
              <label className="flex items-center gap-2 pt-5 cursor-pointer font-bold">
                <input
                  type="checkbox"
                  checked={newRequireVerified}
                  onChange={(e) => setNewRequireVerified(e.target.checked)}
                />
                <span>{t('الزام مهارت تاییدشده پلتفرم', 'Require Platform-Verified Skills')}</span>
              </label>
            </div>
            <label className="space-y-1 block md:col-span-2">
              <span className="font-bold">{t('شرح مسئله (پالایش خودکار پیش از ثبت)', 'Problem Description (auto-sanitized on save)')}</span>
              <textarea
                aria-label={t('شرح مسئله همکاری', 'Collaboration problem description')}
                rows={3}
                value={newProblemDesc}
                onChange={(e) => setNewProblemDesc(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              />
            </label>
            <div className="md:col-span-2 flex justify-end">
              <button
                type="submit"
                disabled={busy}
                className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
              >
                {t('ثبت درخواست همکاری', 'Create Collaboration Request')}
              </button>
            </div>
          </form>
        )}

        {collabs.length > 0 && (
          <div className="pt-3 border-t border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[var(--text-muted)] font-bold">
                {t('پرونده همکاری:', 'Collaboration:')}
              </span>
              <select
                aria-label={t('انتخاب پرونده همکاری', 'Select collaboration request')}
                value={activeCollab?.id || ''}
                onChange={(e) => {
                  const id = e.target.value;
                  setSelectedCollabId(id);
                  setEvidencePreview(null);
                  if (id) void loadCollabDetails(id);
                }}
                className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold"
              >
                {collabs.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.title} ({c.status.toUpperCase()})
                  </option>
                ))}
              </select>
            </div>

            {activeCollab && (
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] tabular-nums">
                <span className={statusTone(activeCollab.status)}>
                  STATE: {activeCollab.status.toUpperCase()}
                </span>
                <span aria-hidden="true">·</span>
                <span className={statusTone(activeCollab.resolution_status)}>
                  RESOLUTION: {activeCollab.resolution_status.toUpperCase()}
                </span>
                {activeCollab.active_grant && (
                  <>
                    <span aria-hidden="true">·</span>
                    <span className={statusTone(activeCollab.active_grant.status)}>
                      GRANT: {activeCollab.active_grant.status.toUpperCase()} (exp{' '}
                      {formatTs(activeCollab.active_grant.expires_at)})
                    </span>
                  </>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {activeCollab && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Left column: Discovery + Sanitized Evidence Gate */}
          <div className="lg:col-span-6 space-y-5">
            {/* Step 1: Intelligent Expert Matching & Explicit Selection */}
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <h4 className="text-sm font-extrabold flex items-center gap-1.5">
                  <UserPlus className="w-4 h-4 text-emerald-600" />
                  <span>{t('۱. تطبیق هوشمند و دعوت صریح متخصص', '1. Intelligent Expert Matching & Invitation')}</span>
                </h4>
                {activeCollab.selected_expert && (
                  <span className="font-mono text-[11px] text-emerald-700 dark:text-emerald-300 font-bold">
                    {t('متخصص منتخب:', 'Selected:')} {activeCollab.selected_expert.expert_handle}
                  </span>
                )}
              </div>

              {(activeCollab.status === 'rejected' || activeCollab.status === 'expired') && (
                <div className="p-3 rounded-lg border border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300 text-[11px] font-semibold">
                  {activeCollab.status === 'rejected'
                    ? t(
                        `دعوت‌نامه قبلی توسط متخصص رد شد${activeCollab.rejection_reason ? ` (${activeCollab.rejection_reason})` : ''}. می‌توانید متخصص جایگزین دیگری را انتخاب و دعوت کنید.`,
                        `Previous invitation was rejected${activeCollab.rejection_reason ? ` (${activeCollab.rejection_reason})` : ''}. Select and invite another recommended expert below.`
                      )
                    : t(
                        'مهلت دعوت‌نامه قبلی منقضی شده است. می‌توانید متخصص دیگری را انتخاب و دعوت کنید.',
                        'Previous invitation expired. Select and invite another recommended expert below.'
                      )}
                </div>
              )}

              <p className="text-[11px] text-[var(--text-secondary)]">
                {t(
                  'رتبه‌بندی بر اساس ماژول رخداد، سرویس و وابستگی‌ها، مهارت‌های تاییدشده در برابر خوداظهاری، سابقه و آمادگی واقعی محاسبه می‌شود. انتخاب متخصص دسترسی خودکار ایجاد نمی‌کند.',
                  'Ranking evaluates incident module, affected services & dependencies, platform-verified vs self-declared skills, experience, and availability. Selection does NOT auto-grant access.'
                )}
              </p>

              <form onSubmit={handleSearchExperts} className="grid grid-cols-1 sm:grid-cols-12 gap-2">
                <input
                  aria-label={t('جستجوی مهارت متخصص', 'Filter experts by skill slug')}
                  value={skillFilter}
                  onChange={(e) => setSkillFilter(e.target.value)}
                  placeholder={t('اسلاگ مهارت (مثال: opentelemetry)', 'Skill slugs (e.g. opentelemetry, postgresql)')}
                  className="sm:col-span-5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
                <select
                  aria-label={t('وضعیت آمادگی متخصص', 'Expert availability filter')}
                  value={availabilityFilter}
                  onChange={(e) => setAvailabilityFilter(e.target.value)}
                  className="sm:col-span-3 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                >
                  <option value="">{t('همه وضعیت‌ها', 'All Availability')}</option>
                  <option value="available">{t('آماده (available)', 'Available')}</option>
                  <option value="busy">{t('مشغول (busy)', 'Busy')}</option>
                </select>
                <input
                  type="number"
                  min={0}
                  max={60}
                  aria-label={t('فیلتر حداقل سابقه', 'Filter min experience years')}
                  value={minExpFilter}
                  onChange={(e) => setMinExpFilter(Math.max(0, Number(e.target.value) || 0))}
                  placeholder="Min yrs"
                  className="sm:col-span-2 px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
                <button
                  type="submit"
                  disabled={busy}
                  className="sm:col-span-2 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold whitespace-nowrap shrink-0 cursor-pointer"
                >
                  {t('تطبیق', 'Match')}
                </button>
                <label className="sm:col-span-12 flex items-center gap-2 text-[11px] font-semibold cursor-pointer">
                  <input
                    type="checkbox"
                    checked={requireVerifiedFilter}
                    onChange={(e) => setRequireVerifiedFilter(e.target.checked)}
                  />
                  <span>{t('فقط مهارت‌های تاییدشده را معیار قرار بده', 'Require platform-verified skills')}</span>
                </label>
              </form>

              {matchReport ? (
                <div className="space-y-3">
                  <div className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-secondary)] flex flex-wrap gap-x-3 gap-y-1">
                    <span>Category: {matchReport.criteria_summary.monitoring_module}</span>
                    <span>· Service: {matchReport.criteria_summary.affected_service.slug}</span>
                    {(matchReport.criteria_summary.upstream_services.length > 0 ||
                      matchReport.criteria_summary.downstream_services.length > 0) && (
                      <span>
                        · Deps:{' '}
                        {[
                          ...matchReport.criteria_summary.upstream_services,
                          ...matchReport.criteria_summary.downstream_services,
                        ]
                          .map((d) => d.slug)
                          .join(', ')}
                      </span>
                    )}
                    {matchReport.criteria_summary.required_skills.length > 0 && (
                      <span>· Required: {matchReport.criteria_summary.required_skills.join(', ')}</span>
                    )}
                  </div>

                  {!matchReport.has_matches || matchReport.results.length === 0 ? (
                    <div className="p-3.5 rounded-lg border border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300 space-y-1">
                      <p className="font-bold">
                        {t('هیچ متخصص منطبقی یافت نشد', 'No Matching Experts Found')}
                      </p>
                      <p className="text-[11px]">
                        {matchReport.no_match_reason ||
                          t(
                            'هیچ متخصص واجد شرایطی با مهارت‌ها یا الزامات این رخداد مطابقت نداشت.',
                            'No eligible available experts matched the required skills and incident criteria.'
                          )}
                      </p>
                    </div>
                  ) : (
                    <div className="divide-y divide-[var(--border-subtle)]">
                      {matchReport.no_match_reason && (
                        <p className="pb-2 text-[11px] text-amber-700 dark:text-amber-300 font-semibold">
                          {matchReport.no_match_reason}
                        </p>
                      )}
                      {matchReport.results.map((rec) => {
                        const exp = rec.expert;
                        const canInvite =
                          hasPerm('expert_request.manage') &&
                          rec.is_selectable &&
                          (activeCollab.status === 'draft' ||
                            activeCollab.status === 'requested' ||
                            activeCollab.status === 'rejected' ||
                            activeCollab.status === 'expired');
                        return (
                          <div key={exp.id} className="py-3 first:pt-0 last:pb-0 space-y-2">
                            <div className="flex items-start justify-between gap-3">
                              <div className="space-y-1 min-w-0">
                                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] font-mono">
                                  <span className="font-bold text-[var(--text-primary)]">
                                    {exp.expert_handle}
                                  </span>
                                  <span aria-hidden="true">·</span>
                                  <span className="font-extrabold text-emerald-700 dark:text-emerald-300">
                                    SCORE {rec.match_score}/100 ({rec.recommendation_tier.replace('_', ' ').toUpperCase()})
                                  </span>
                                  <span aria-hidden="true">·</span>
                                  <span>{exp.availability_status.toUpperCase()}</span>
                                  {typeof exp.years_of_experience === 'number' && (
                                    <>
                                      <span aria-hidden="true">·</span>
                                      <span>{exp.years_of_experience}y exp</span>
                                    </>
                                  )}
                                  <span>· {rec.completed_collaborations_count} completed</span>
                                </div>
                                <p className="font-semibold text-[var(--text-primary)]">{exp.headline}</p>
                                <p className="text-[11px] font-mono text-[var(--text-muted)]">
                                  Breakdown: skills {rec.score_breakdown.skills}/35 · category {rec.score_breakdown.category}/20 · service {rec.score_breakdown.service_context}/20 · exp {rec.score_breakdown.experience}/15 · avail {rec.score_breakdown.availability}/10
                                </p>
                              </div>
                              {canInvite && (
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void handleInviteExpert(exp.id)}
                                  className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                                >
                                  {activeCollab.status === 'rejected' || activeCollab.status === 'expired'
                                    ? t('انتخاب و دعوت مجدد', 'Re-select & Invite Expert')
                                    : t('دعوت متخصص', 'Invite Expert')}
                                </button>
                              )}
                            </div>

                            {/* Skills with verification badges */}
                            <div className="flex flex-wrap gap-1.5 font-mono text-[10px]">
                              {(exp.skill_qualifications && exp.skill_qualifications.length > 0
                                ? exp.skill_qualifications
                                : exp.skills.map((s) => ({
                                    skill_slug: s.slug,
                                    skill_name: s.name,
                                    is_verified: false,
                                    years_experience: 0,
                                  }))
                              ).map((sq) => (
                                <span
                                  key={sq.skill_slug}
                                  className={`px-2 py-0.5 rounded border ${
                                    sq.is_verified
                                      ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                                      : 'border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                                  }`}
                                >
                                  {sq.skill_slug} · {sq.is_verified ? 'VERIFIED' : 'UNVERIFIED'}
                                </span>
                              ))}
                            </div>

                            {rec.reasons.length > 0 && (
                              <ul className="space-y-0.5 text-[11px] text-[var(--text-secondary)] list-disc list-inside">
                                {rec.reasons.map((r, i) => (
                                  <li key={i}>{r}</li>
                                ))}
                              </ul>
                            )}

                            {(rec.missing_or_unverified_qualifications.length > 0 || rec.warnings.length > 0) && (
                              <div className="p-2 rounded-lg border border-amber-500/30 bg-amber-500/10 text-[11px] text-amber-800 dark:text-amber-300 space-y-0.5">
                                {rec.missing_or_unverified_qualifications.map((item, idx) => (
                                  <p key={idx} className="font-semibold">
                                    [{item.status.toUpperCase()}] {item.detail}
                                  </p>
                                ))}
                                {rec.warnings.map((w, idx) => (
                                  <p key={`w-${idx}`}>{w}</p>
                                ))}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              ) : experts.length === 0 ? (
                <p className="text-[var(--text-muted)]">
                  {t('متخصص تاییدشده‌ای با این فیلتر یافت نشد.', 'No eligible verified experts matched this filter.')}
                </p>
              ) : (
                <div className="divide-y divide-[var(--border-subtle)]">
                  {experts.map((exp) => (
                    <div key={exp.id} className="py-3 first:pt-0 last:pb-0 flex items-start justify-between gap-3">
                      <div className="space-y-1 min-w-0">
                        <div className="flex flex-wrap items-center gap-x-2 text-[11px] font-mono">
                          <span className="font-bold text-[var(--text-primary)]">
                            {exp.expert_handle}
                          </span>
                          <span aria-hidden="true">·</span>
                          <span className="text-emerald-700 dark:text-emerald-300 font-bold">
                            {exp.availability_status.toUpperCase()}
                          </span>
                        </div>
                        <p className="font-semibold text-[var(--text-primary)]">{exp.headline}</p>
                        <p className="text-[11px] font-mono text-[var(--text-muted)]">
                          {exp.skills.map((s) => s.slug).join(' / ') || '—'}
                        </p>
                      </div>
                      {hasPerm('expert_request.manage') &&
                        (activeCollab.status === 'draft' ||
                          activeCollab.status === 'requested' ||
                          activeCollab.status === 'rejected' ||
                          activeCollab.status === 'expired') && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handleInviteExpert(exp.id)}
                            className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                          >
                            {t('دعوت متخصص', 'Invite Expert')}
                          </button>
                        )}
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Step 2: Privacy & Sanitized Evidence Gate */}
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <h4 className="text-sm font-extrabold flex items-center gap-1.5">
                  <Lock className="w-4 h-4 text-emerald-600" />
                  <span>{t('۲. پیش‌نمایش و تایید شواهد پالایش‌شده', '2. Sanitized Evidence Preview & Approval')}</span>
                </h4>
                {activeCollab.active_evidence_share && (
                  <span className="font-mono text-[11px] text-emerald-700 dark:text-emerald-300 font-bold tabular-nums">
                    Active Snapshot v{activeCollab.active_evidence_share.version} ·{' '}
                    {activeCollab.active_evidence_share.content_digest.slice(0, 12)}
                  </span>
                )}
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                {ALL_EVIDENCE_CATEGORIES.map((cat) => (
                  <label
                    key={cat.id}
                    className="flex items-center gap-2 p-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={selectedCategories.includes(cat.id)}
                      onChange={() => toggleCategory(cat.id)}
                    />
                    <span className="font-semibold">{t(cat.fa, cat.en)}</span>
                  </label>
                ))}
              </div>

              <div className="flex flex-wrap gap-2">
                {hasPerm('evidence.sanitize') && (
                  <button
                    type="button"
                    disabled={busy || selectedCategories.length === 0}
                    onClick={() => void handlePreviewEvidence()}
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                  >
                    <Eye className="w-3.5 h-3.5" />
                    <span>{t('پیش‌نمایش پالایش‌شده', 'Preview Sanitized Evidence')}</span>
                  </button>
                )}
                {hasPerm('evidence.approve') && (
                  <button
                    type="button"
                    disabled={busy || selectedCategories.length === 0}
                    onClick={() => void handleApproveEvidence()}
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                  >
                    <ShieldCheck className="w-3.5 h-3.5" />
                    <span>{t('تایید و قفل اسنپ‌شات', 'Approve & Freeze Snapshot')}</span>
                  </button>
                )}
              </div>

              {evidencePreview && (
                <div className="pt-3 border-t border-[var(--border-subtle)] space-y-2">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] tabular-nums text-[var(--text-secondary)]">
                    <span>
                      {t('کلیدهای حذف/ماسک‌شده:', 'Redacted keys:')}{' '}
                      {evidencePreview.redaction_summary.redacted_key_count}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span>
                      {t('قواعد فعال‌شده:', 'Rules:')}{' '}
                      {evidencePreview.redaction_summary.triggered_rules.join(', ') || 'none'}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span>digest {evidencePreview.content_digest.slice(0, 12)}</span>
                  </div>
                  <pre className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] max-h-56 overflow-auto whitespace-pre-wrap">
                    {JSON.stringify(evidencePreview.shared_payload, null, 2)}
                  </pre>
                </div>
              )}

              {evidenceShares.length > 0 && (
                <div className="pt-3 border-t border-[var(--border-subtle)] space-y-1.5">
                  <span className="font-bold block text-[11px] text-[var(--text-muted)]">
                    {t('نسخه‌های اسنپ‌شات تاییدشده', 'Approved Immutable Snapshots')}
                  </span>
                  <div className="divide-y divide-[var(--border-subtle)]">
                    {evidenceShares.map((sh) => (
                      <div
                        key={sh.id}
                        className="py-1.5 flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] tabular-nums"
                      >
                        <span className="font-bold">
                          v{sh.version} {sh.is_active ? '(ACTIVE)' : '(SUPERSEDED)'} ·{' '}
                          {(sh.shared_scope.categories || []).join(', ')}
                        </span>
                        <span className="text-[var(--text-muted)]">
                          {sh.content_digest.slice(0, 12)} · {formatTs(sh.approved_at)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Step 2.5: Open Marketplace Publishing & Received Proposals */}
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <h4 className="text-sm font-extrabold">
                  {t('۲.۵ انتشار در بازار و بررسی پروپوزال‌های متخصصان', '2.5 Open Marketplace & Expert Proposals')}
                </h4>
                {activeCollab.is_open_marketplace && (
                  <span className="font-mono text-[11px] font-bold text-emerald-700 dark:text-emerald-300">
                    MARKETPLACE LIVE · {proposals.length} {t('پروپوزال', 'proposals')}
                  </span>
                )}
              </div>

              {hasPerm('expert_request.manage') &&
                !activeCollab.selected_expert &&
                (activeCollab.status === 'draft' || activeCollab.status === 'requested') && (
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      aria-label={t('خلاصه بودجه پیشنهادی', 'Marketplace budget summary')}
                      value={marketplaceBudget}
                      onChange={(e) => setMarketplaceBudget(e.target.value)}
                      placeholder="$100 - $140 / hr"
                      className="flex-1 min-w-[140px] px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                    />
                    <button
                      type="button"
                      disabled={busy || !activeCollab.active_evidence_share}
                      onClick={() => void handlePublishMarketplace()}
                      className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                    >
                      {activeCollab.is_open_marketplace
                        ? t('تمدید انتشار بازار', 'Refresh Marketplace Listing')
                        : t('انتشار در بازار متخصصان', 'Publish to Marketplace')}
                    </button>
                  </div>
                )}

              {!activeCollab.active_evidence_share && (
                <p className="text-[11px] text-amber-700 dark:text-amber-300 font-semibold">
                  {t(
                    'پیش از انتشار در بازار متخصصان، باید اسنپ‌شات شواهد پالایش‌شده را در مرحله ۲ تایید کنید.',
                    'Approve a sanitized evidence snapshot in Step 2 before publishing to the marketplace.'
                  )}
                </p>
              )}

              {hasPerm('expert_proposal.review') && (
                <div className="pt-2 border-t border-[var(--border-subtle)] space-y-2.5">
                  {proposals.length === 0 ? (
                    <p className="text-[var(--text-muted)]">
                      {t('هنوز پروپوزالی از سوی متخصصان ثبت نشده است.', 'No expert proposals submitted yet.')}
                    </p>
                  ) : (
                    <>
                      <input
                        aria-label={t('نظر بررسی پروپوزال', 'Proposal review note')}
                        value={proposalComment}
                        onChange={(e) => setProposalComment(e.target.value)}
                        placeholder={t('یادداشت اختیاری برای تایید یا رد پروپوزال...', 'Optional review comment for acceptance/decline...')}
                        className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                      />
                      <div className="divide-y divide-[var(--border-subtle)]">
                        {proposals.map((prop) => (
                          <div key={prop.id} className="py-2.5 first:pt-0 last:pb-0 space-y-1.5">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div>
                                <span className="font-mono font-bold text-[var(--text-primary)]">
                                  {prop.expert.expert_handle}
                                </span>
                                <span className="text-[var(--text-muted)]"> · {prop.expert.headline}</span>
                              </div>
                              <span className={`font-mono text-[11px] ${statusTone(prop.status)}`}>
                                {prop.status.toUpperCase()}
                              </span>
                            </div>
                            <p className="font-mono text-[11px] text-[var(--text-muted)]">
                              Rate: {prop.proposed_rate || '—'} · Effort: {prop.estimated_hours || '—'}
                            </p>
                            <p className="text-[var(--text-secondary)]">{prop.cover_note}</p>
                            <pre className="p-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] whitespace-pre-wrap">
                              {prop.proposed_approach}
                            </pre>
                            {prop.status === 'submitted' && !activeCollab.selected_expert && (
                              <div className="flex flex-wrap gap-2 pt-1">
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void handleAcceptProposal(prop.id)}
                                  className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
                                >
                                  {t('انتخاب متخصص و گشایش دسترسی', 'Accept Proposal & Activate Grant')}
                                </button>
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void handleDeclineProposal(prop.id)}
                                  className="px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-700 dark:text-rose-300 font-bold whitespace-nowrap shrink-0 cursor-pointer"
                                >
                                  {t('رد پیشنهاد', 'Decline')}
                                </button>
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    </>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* Right column: Room Messages, Resolution Review, Access Control, Knowledge Base */}
          <div className="lg:col-span-6 space-y-5">
            {/* Step 3: Collaboration Room Messages & Access Control */}
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <h4 className="text-sm font-extrabold flex items-center gap-1.5">
                  <MessageSquare className="w-4 h-4 text-emerald-600" />
                  <span>{t('۳. اتاق گفتگو و کنترل دسترسی متخصص', '3. Collaboration Room & Access Governance')}</span>
                </h4>
                <div className="flex flex-wrap items-center gap-2">
                  {hasPerm('collaboration.manage') && activeCollab.active_grant?.status === 'active' && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleRevoke()}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-700 dark:text-rose-300 font-bold whitespace-nowrap shrink-0 cursor-pointer"
                    >
                      <Ban className="w-3.5 h-3.5" />
                      <span>{t('لغو فوری دسترسی', 'Revoke Access')}</span>
                    </button>
                  )}
                  {hasPerm('collaboration.manage') &&
                    (activeCollab.status === 'active' || activeCollab.status === 'accepted') && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleComplete()}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        <span>{t('تکمیل همکاری', 'Complete')}</span>
                      </button>
                    )}
                  {hasPerm('collaboration.manage') &&
                    activeCollab.status !== 'completed' &&
                    activeCollab.status !== 'cancelled' && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleCancel()}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] text-[var(--text-secondary)] font-bold whitespace-nowrap shrink-0 cursor-pointer"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        <span>{t('لغو درخواست', 'Cancel')}</span>
                      </button>
                    )}
                </div>
              </div>

              {hasPerm('collaboration.manage') && (
                <input
                  aria-label={t('دلیل لغو یا پایان همکاری', 'Revocation or cancellation reason')}
                  value={revokeReason}
                  onChange={(e) => setRevokeReason(e.target.value)}
                  placeholder={t('دلیل اختیاری برای لغو دسترسی/درخواست...', 'Optional reason for revoke / cancel...')}
                  className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
              )}

              <div className="space-y-2 max-h-60 overflow-y-auto pt-2 border-t border-[var(--border-subtle)]">
                {messages.length === 0 ? (
                  <p className="text-[var(--text-muted)]">
                    {t('هنوز پیامی ثبت نشده است.', 'No messages posted in this room yet.')}
                  </p>
                ) : (
                  messages.map((m) => (
                    <div
                      key={m.id}
                      className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
                    >
                      <div className="flex items-center justify-between gap-2 font-mono text-[11px]">
                        <span className="font-bold">
                          {m.sender_label} · {m.sender_role} · {m.message_type}
                        </span>
                        <span className="text-[var(--text-muted)] tabular-nums">
                          {formatTs(m.created_at)}
                        </span>
                      </div>
                      <p className="text-[var(--text-primary)] whitespace-pre-wrap">{m.content}</p>
                    </div>
                  ))
                )}
              </div>

              {hasPerm('collaboration.manage') && (
                <form onSubmit={handlePostMessage} className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
                  <div className="flex gap-2">
                    <select
                      aria-label={t('نوع پیام', 'Message type')}
                      value={messageType}
                      onChange={(e) =>
                        setMessageType(e.target.value as 'note' | 'question' | 'finding')
                      }
                      className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
                    >
                      <option value="note">Note</option>
                      <option value="question">Question</option>
                      <option value="finding">Finding</option>
                    </select>
                    <input
                      aria-label={t('متن پیام همکاری', 'Sanitized collaboration message')}
                      value={messageInput}
                      onChange={(e) => setMessageInput(e.target.value)}
                      placeholder={t('پیام فنی بدون توکن/IP خصوصی...', 'Post sanitized room message...')}
                      className="flex-1 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                    />
                    <button
                      type="submit"
                      disabled={busy}
                      className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-600 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
                    >
                      <Send className="w-3.5 h-3.5" />
                      <span>{t('ارسال', 'Send')}</span>
                    </button>
                  </div>
                </form>
              )}
            </div>

            {/* Step 4: Resolution Proposal Review */}
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <h4 className="text-sm font-extrabold">
                {t('۴. بررسی پیشنهاد راه‌حل متخصص', '4. Expert Resolution Proposal Review')}
              </h4>
              {activeCollab.resolution_status === 'none' ? (
                <p className="text-[var(--text-muted)]">
                  {t(
                    'متخصص هنوز پیشنهاد علت ریشه‌ای و راه‌حل را ارسال نکرده است.',
                    'Waiting for the external expert to submit a resolution proposal.'
                  )}
                </p>
              ) : (
                <div className="space-y-2.5">
                  <div className="font-mono text-[11px] tabular-nums">
                    <span className={statusTone(activeCollab.resolution_status)}>
                      STATUS: {activeCollab.resolution_status.toUpperCase()}
                    </span>
                    {activeCollab.resolution_submitted_at && (
                      <span className="text-[var(--text-muted)]">
                        {' '}
                        · {formatTs(activeCollab.resolution_submitted_at)}
                      </span>
                    )}
                  </div>
                  <div>
                    <span className="font-bold block">{t('خلاصه:', 'Summary:')}</span>
                    <p className="text-[var(--text-secondary)]">
                      {activeCollab.proposed_resolution_summary}
                    </p>
                  </div>
                  <div>
                    <span className="font-bold block">{t('علت ریشه‌ای:', 'Root Cause:')}</span>
                    <p className="text-[var(--text-secondary)]">
                      {activeCollab.proposed_root_cause}
                    </p>
                  </div>
                  <div>
                    <span className="font-bold block">{t('مراحل رفع:', 'Remediation Steps:')}</span>
                    <pre className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] whitespace-pre-wrap">
                      {activeCollab.proposed_remediation_steps}
                    </pre>
                  </div>

                  {activeCollab.resolution_status === 'submitted' &&
                    hasPerm('resolution_report.review') && (
                      <div className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
                        <input
                          aria-label={t('نظر بررسی راه‌حل', 'Resolution review comment')}
                          value={reviewComment}
                          onChange={(e) => setReviewComment(e.target.value)}
                          placeholder={t('یادداشت بررسی سازمان...', 'Review comment...')}
                          className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                        />
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handleReviewResolution('approve', true)}
                            className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
                          >
                            {t('تایید و پایان همکاری', 'Approve & Complete Collaboration')}
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handleReviewResolution('approve', false)}
                            className="px-3.5 py-1.5 rounded-lg border border-emerald-500/40 text-emerald-700 dark:text-emerald-300 font-bold whitespace-nowrap shrink-0 cursor-pointer"
                          >
                            {t('فقط تایید راه‌حل', 'Approve Proposal Only')}
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handleReviewResolution('request_changes', false)}
                            className="px-3.5 py-1.5 rounded-lg border border-amber-500/40 text-amber-700 dark:text-amber-300 font-bold whitespace-nowrap shrink-0 cursor-pointer"
                          >
                            {t('درخواست اصلاح', 'Request Changes')}
                          </button>
                        </div>
                      </div>
                    )}
                </div>
              )}
            </div>

            {/* Step 5: Controlled Knowledge Base */}
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <h4 className="text-sm font-extrabold flex items-center gap-1.5">
                <BookOpen className="w-4 h-4 text-emerald-600" />
                <span>{t('۵. ثبت و انتشار مقاله پایگاه دانش', '5. Knowledge Article Creation & Controlled Publish')}</span>
              </h4>

              {hasPerm('knowledge.manage') && (
                <form onSubmit={handleCreateKbArticle} className="space-y-2">
                  <input
                    aria-label={t('عنوان مقاله دانش', 'Knowledge article title')}
                    value={kbTitle}
                    onChange={(e) => setKbTitle(e.target.value)}
                    placeholder={t('عنوان مقاله پایگاه دانش', 'Knowledge article title')}
                    className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  />
                  <input
                    aria-label={t('خلاصه مشکل دانش', 'Knowledge problem summary')}
                    value={kbProblemSummary}
                    onChange={(e) => setKbProblemSummary(e.target.value)}
                    placeholder={t('خلاصه مسئله (بدون نام مستاجر)', 'Sanitized problem summary')}
                    className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  />
                  <textarea
                    aria-label={t('علت ریشه‌ای دانش', 'Knowledge root cause')}
                    rows={2}
                    value={kbRootCause}
                    onChange={(e) => setKbRootCause(e.target.value)}
                    placeholder={t('علت ریشه‌ای پالایش‌شده', 'Sanitized root cause')}
                    className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  />
                  <textarea
                    aria-label={t('مراحل رفع دانش', 'Knowledge resolution steps')}
                    rows={2}
                    value={kbResolutionSteps}
                    onChange={(e) => setKbResolutionSteps(e.target.value)}
                    placeholder={t('گام‌های رفع و پیشگیری', 'Remediation steps')}
                    className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                  />
                  <button
                    type="submit"
                    disabled={busy}
                    className="px-3.5 py-1.5 rounded-lg bg-neutral-900 dark:bg-emerald-600 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
                  >
                    {t('ایجاد پیش‌نویس مقاله دانش', 'Save KB Draft')}
                  </button>
                </form>
              )}

              {kbArticles.length > 0 && (
                <div className="pt-3 border-t border-[var(--border-subtle)] space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-[11px] text-[var(--text-muted)]">
                      {t('مقالات متصل به این رخداد', 'Linked Knowledge Articles')} ({kbArticles.length})
                    </span>
                    <select
                      aria-label={t('سطح انتشار مقاله', 'Publish visibility')}
                      value={kbVisibility}
                      onChange={(e) =>
                        setKbVisibility(e.target.value as KnowledgeArticleVisibility)
                      }
                      className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]"
                    >
                      <option value="private_organization">private_organization</option>
                      <option value="public">public</option>
                    </select>
                  </div>
                  <div className="divide-y divide-[var(--border-subtle)]">
                    {kbArticles.map((art) => (
                      <div key={art.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <p className="font-bold">{art.title}</p>
                          <p className="font-mono text-[11px] text-[var(--text-muted)]">
                            {art.status.toUpperCase()} · {art.visibility}
                          </p>
                        </div>
                        <div className="flex items-center gap-2">
                          {art.status === 'draft' && hasPerm('knowledge.manage') && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => void handleApproveKb(art.id)}
                              className="px-3 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold whitespace-nowrap shrink-0 cursor-pointer"
                            >
                              {t('تایید مقاله', 'Approve Article')}
                            </button>
                          )}
                          {art.status === 'approved' && hasPerm('knowledge.publish') && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => void handlePublishKb(art.id)}
                              className="px-3 py-1 rounded-lg bg-emerald-600 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
                            >
                              {t('انتشار مقاله', 'Publish Article')}
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
