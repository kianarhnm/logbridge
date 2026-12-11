/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  BookOpen,
  CheckCircle2,
  Clock,
  Lock,
  MessageSquare,
  RefreshCw,
  Send,
  ShieldAlert,
  UserCheck,
  XCircle,
} from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import {
  CollaborationApiError,
  CollaborationMessageDto,
  EvidenceShareDetailDto,
  ExpertAvailabilityStatus,
  ExpertCollaborationDto,
  ExpertOwnProfileDto,
  ExpertProposalOwnDto,
  MarketplaceOpportunityDto,
  PublicKnowledgeArticleDto,
  acceptExpertInvitation,
  getExpertApprovedEvidence,
  getExpertCollaborationDetail,
  getExpertOpportunityDetail,
  getOwnExpertProfile,
  listExpertCollaborations,
  listExpertCollaborationMessages,
  listExpertInvitations,
  listExpertOpportunities,
  listOwnExpertProposals,
  listPublicKnowledgeArticles,
  postExpertCollaborationMessage,
  rejectExpertInvitation,
  saveOwnExpertProfile,
  submitExpertOpportunityProposal,
  submitExpertResolution,
  withdrawExpertProposal,
} from '../../services/collaborationApiService';
import { BackendAuthPanel } from './BackendAuthPanel';

interface LiveExpertWorkspacePanelProps {
  defaultFocus?:
    | 'overview'
    | 'profile'
    | 'invitations'
    | 'opportunities'
    | 'proposals'
    | 'room'
    | 'resolution';
  initialCollabId?: string;
}

function formatTs(iso?: string | null): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toISOString().replace('T', ' ').slice(0, 19) + 'Z';
}

export const LiveExpertWorkspacePanel: React.FC<LiveExpertWorkspacePanelProps> = ({
  defaultFocus = 'invitations',
  initialCollabId,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [profile, setProfile] = useState<ExpertOwnProfileDto | null>(null);
  const [profileNotCreated, setProfileNotCreated] = useState<boolean>(false);
  const [invitations, setInvitations] = useState<ExpertCollaborationDto[]>([]);
  const [opportunities, setOpportunities] = useState<MarketplaceOpportunityDto[]>([]);
  const [ownProposals, setOwnProposals] = useState<ExpertProposalOwnDto[]>([]);
  const [selectedOpportunityId, setSelectedOpportunityId] = useState<string>('');
  const [opportunityEvidence, setOpportunityEvidence] = useState<EvidenceShareDetailDto | null>(null);
  const [collaborations, setCollaborations] = useState<ExpertCollaborationDto[]>([]);
  const [publicArticles, setPublicArticles] = useState<PublicKnowledgeArticleDto[]>([]);

  const [selectedCollabId, setSelectedCollabId] = useState<string>(initialCollabId || '');
  const selectedCollabIdRef = useRef<string>(initialCollabId || '');
  selectedCollabIdRef.current = selectedCollabId;
  const [activeEvidence, setActiveEvidence] = useState<EvidenceShareDetailDto | null>(null);
  const [messages, setMessages] = useState<CollaborationMessageDto[]>([]);
  const [roomError, setRoomError] = useState<string | null>(null);
  const [roomErrorStatus, setRoomErrorStatus] = useState<number | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [busy, setBusy] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Proposal form state
  const [propRate, setPropRate] = useState<string>('$120/hr');
  const [propHours, setPropHours] = useState<string>('4-6 hrs');
  const [propCoverNote, setPropCoverNote] = useState<string>('');
  const [propApproach, setPropApproach] = useState<string>('');

  // Profile form state
  const [headline, setHeadline] = useState<string>('');
  const [summary, setSummary] = useState<string>('');
  const [availability, setAvailability] = useState<ExpertAvailabilityStatus>('available');
  const [yearsOfExperience, setYearsOfExperience] = useState<number>(0);
  const [specialtyModulesCsv, setSpecialtyModulesCsv] = useState<string>('software, database');
  const [serviceDomainsCsv, setServiceDomainsCsv] = useState<string>('postgresql, kubernetes');
  const [skillSlugsCsv, setSkillSlugsCsv] = useState<string>('opentelemetry, postgresql');

  // Invitation rejection reason
  const [rejectReason, setRejectReason] = useState<string>('');

  // Room message & resolution form
  const [msgContent, setMsgContent] = useState<string>('');
  const [msgType, setMsgType] = useState<'note' | 'question' | 'finding'>('finding');
  const [resSummary, setResSummary] = useState<string>('');
  const [resRootCause, setResRootCause] = useState<string>('');
  const [resSteps, setResSteps] = useState<string>('');

  const activeCollab = useMemo(
    () => collaborations.find((c) => c.id === selectedCollabId) || collaborations[0] || null,
    [collaborations, selectedCollabId]
  );

  const selectedOpportunity = useMemo(
    () => opportunities.find((o) => o.id === selectedOpportunityId) || null,
    [opportunities, selectedOpportunityId]
  );

  const loadRoomData = useCallback(
    async (collabId: string) => {
      setRoomError(null);
      setRoomErrorStatus(null);
      try {
        const [detailRes, evRes, msgsRes] = await Promise.all([
          getExpertCollaborationDetail(collabId, clientOptions),
          getExpertApprovedEvidence(collabId, clientOptions),
          listExpertCollaborationMessages(collabId, clientOptions),
        ]);
        setCollaborations((prev) =>
          prev.some((c) => c.id === collabId)
            ? prev.map((c) => (c.id === collabId ? detailRes.collaboration : c))
            : [detailRes.collaboration, ...prev]
        );
        setActiveEvidence(evRes);
        setMessages(msgsRes);
      } catch (err) {
        setActiveEvidence(null);
        setMessages([]);
        if (err instanceof CollaborationApiError) {
          setRoomErrorStatus(err.status);
          setRoomError(err.message);
        } else {
          setRoomError(err instanceof Error ? err.message : String(err));
        }
      }
    },
    [clientOptions]
  );

  const loadAll = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [profRes, invRes, colRes, pubRes, oppRes, ownPropRes] = await Promise.allSettled([
        getOwnExpertProfile(clientOptions),
        listExpertInvitations(clientOptions),
        listExpertCollaborations(clientOptions),
        listPublicKnowledgeArticles({}, clientOptions),
        listExpertOpportunities({}, clientOptions),
        listOwnExpertProposals(clientOptions),
      ]);

      if (profRes.status === 'fulfilled') {
        setProfile(profRes.value);
        setProfileNotCreated(false);
        setHeadline(profRes.value.headline);
        setSummary(profRes.value.professional_summary || '');
        setAvailability(profRes.value.availability_status);
        setYearsOfExperience(Number(profRes.value.years_of_experience || 0));
        setSpecialtyModulesCsv((profRes.value.specialty_modules || []).join(', '));
        setServiceDomainsCsv((profRes.value.service_domains || []).join(', '));
        setSkillSlugsCsv(profRes.value.skills.map((s) => s.slug).join(', '));
      } else if (
        profRes.reason instanceof CollaborationApiError &&
        profRes.reason.status === 404
      ) {
        setProfile(null);
        setProfileNotCreated(true);
      } else if (profRes.reason instanceof Error) {
        setErrorMsg(profRes.reason.message);
      }

      if (invRes.status === 'fulfilled') {
        setInvitations(invRes.value);
      }
      if (oppRes.status === 'fulfilled') {
        setOpportunities(oppRes.value);
      }
      if (ownPropRes.status === 'fulfilled') {
        setOwnProposals(ownPropRes.value);
      }
      if (colRes.status === 'fulfilled') {
        setCollaborations(colRes.value);
        const currentSelected = selectedCollabIdRef.current;
        const nextId =
          (currentSelected && colRes.value.some((c) => c.id === currentSelected)
            ? currentSelected
            : colRes.value[0]?.id) || '';
        setSelectedCollabId(nextId);
        if (nextId) {
          await loadRoomData(nextId);
        } else {
          setActiveEvidence(null);
          setMessages([]);
        }
      } else if (initialCollabId) {
        await loadRoomData(initialCollabId);
      }
      if (pubRes.status === 'fulfilled') {
        setPublicArticles(pubRes.value);
      }
    } finally {
      setLoading(false);
    }
  }, [clientOptions, initialCollabId, loadRoomData]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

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

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!headline.trim()) {
      setErrorMsg(t('عنوان تخصصی متخصص الزامی است.', 'Expert headline is required.'));
      return;
    }
    const slugs = skillSlugsCsv
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const modules = specialtyModulesCsv
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const domains = serviceDomainsCsv
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    await runAction(async () => {
      const saved = await saveOwnExpertProfile(
        {
          headline: headline.trim(),
          professional_summary: summary.trim(),
          availability_status: availability,
          years_of_experience: Math.max(0, Math.min(60, Number(yearsOfExperience) || 0)),
          specialty_modules: modules,
          service_domains: domains,
          skill_slugs: slugs,
        },
        clientOptions,
        profileNotCreated ? 'POST' : 'PATCH'
      );
      setProfile(saved);
      setProfileNotCreated(false);
    }, t('پروفایل متخصص با موفقیت در بکند ذخیره شد.', 'Expert profile saved.'));
  };

  const handleAccept = async (collabId: string) => {
    await runAction(async () => {
      const { collaboration } = await acceptExpertInvitation(collabId, clientOptions);
      setInvitations((prev) => prev.filter((i) => i.id !== collabId));
      setCollaborations((prev) => [
        collaboration,
        ...prev.filter((c) => c.id !== collabId),
      ]);
      setSelectedCollabId(collabId);
      await loadRoomData(collabId);
    }, t('دعوت‌نامه پذیرفته شد و مجوز دسترسی محدود فعال گردید.', 'Invitation accepted — scoped access grant activated.'));
  };

  const handleReject = async (collabId: string) => {
    await runAction(async () => {
      await rejectExpertInvitation(collabId, rejectReason.trim(), clientOptions);
      setInvitations((prev) => prev.filter((i) => i.id !== collabId));
      setRejectReason('');
    }, t('دعوت‌نامه رد شد.', 'Invitation rejected.'));
  };

  const handleInspectOpportunity = async (oppId: string) => {
    setSelectedOpportunityId(oppId);
    setErrorMsg(null);
    setBusy(true);
    try {
      const detail = await getExpertOpportunityDetail(oppId, clientOptions);
      setOpportunityEvidence(detail.evidence_share);
    } catch (err) {
      setOpportunityEvidence(null);
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleSubmitOpportunityProposal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedOpportunityId || !propCoverNote.trim() || !propApproach.trim()) {
      setErrorMsg(t('یادداشت تخصصی و رویکرد پیشنهادی الزامی است.', 'Cover note and proposed approach are required.'));
      return;
    }
    await runAction(async () => {
      const created = await submitExpertOpportunityProposal(
        selectedOpportunityId,
        {
          proposed_rate: propRate.trim(),
          estimated_hours: propHours.trim(),
          cover_note: propCoverNote.trim(),
          proposed_approach: propApproach.trim(),
        },
        clientOptions
      );
      setOwnProposals((prev) => [created, ...prev]);
      setPropCoverNote('');
      setPropApproach('');
    }, t('پروپوزال شما با موفقیت ثبت شد.', 'Expert proposal submitted to organization.'));
  };

  const handleWithdrawProposal = async (proposalId: string) => {
    await runAction(async () => {
      const updated = await withdrawExpertProposal(proposalId, clientOptions);
      setOwnProposals((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
    }, t('پروپوزال بازپس‌گیری شد.', 'Proposal withdrawn cleanly.'));
  };

  const handlePostMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeCollab || !msgContent.trim()) return;
    await runAction(async () => {
      const posted = await postExpertCollaborationMessage(
        activeCollab.id,
        { content: msgContent.trim(), message_type: msgType },
        clientOptions
      );
      setMessages((prev) => [...prev, posted]);
      setMsgContent('');
    }, t('پیام فنی در اتاق همکاری ثبت شد.', 'Technical finding posted to room.'));
  };

  const handleSubmitResolution = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeCollab || !resSummary.trim() || !resRootCause.trim() || !resSteps.trim()) {
      setErrorMsg(
        t('خلاصه، علت ریشه‌ای و گام‌های اصلاح الزامی است.', 'Summary, root cause, and remediation steps are required.')
      );
      return;
    }
    await runAction(async () => {
      const updated = await submitExpertResolution(
        activeCollab.id,
        {
          proposed_resolution_summary: resSummary.trim(),
          proposed_root_cause: resRootCause.trim(),
          proposed_remediation_steps: resSteps.trim(),
        },
        clientOptions
      );
      setCollaborations((prev) =>
        prev.map((c) => (c.id === updated.id ? updated : c))
      );
      setResSummary('');
      setResRootCause('');
      setResSteps('');
    }, t('پیشنهاد راه‌حل برای بررسی سازمان ارسال شد.', 'Resolution proposal submitted for organization review.'));
  };

  return (
    <div className="space-y-5 text-xs">
      <BackendAuthPanel onAuthenticated={() => void loadAll()} compact={!!apiBearerToken.trim()} />

      {errorMsg && (
        <div
          role="alert"
          className="p-3.5 rounded-xl border border-rose-500/40 bg-rose-500/10 flex items-start gap-2.5 text-rose-700 dark:text-rose-300 font-semibold"
        >
          <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{errorMsg}</span>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
          {profile
            ? `${profile.email} · ${profile.availability_status.toUpperCase()} · ${
                profile.is_eligible_for_collaboration ? 'ELIGIBLE' : 'INELIGIBLE'
              }`
            : profileNotCreated
            ? t('پروفایل متخصص هنوز ثبت نشده است', 'Expert profile not registered yet')
            : t('در انتظار ورود بکند', 'Awaiting backend session')}
          {' · '}
          {invitations.length} {t('دعوت‌نامه باز', 'invitations')} · {collaborations.length}{' '}
          {t('همکاری فعال/تکمیل‌شده', 'collaborations')}
        </div>
        <button
          type="button"
          onClick={() => void loadAll()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold whitespace-nowrap shrink-0 cursor-pointer"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>{t('بازخوانی', 'Refresh')}</span>
        </button>
      </div>

      {/* Expert Profile Registration & Update */}
      {(defaultFocus === 'profile' || defaultFocus === 'overview' || profileNotCreated) && (
        <form
          onSubmit={handleSaveProfile}
          className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
        >
          <h3 className="text-sm font-extrabold flex items-center gap-1.5">
            <UserCheck className="w-4 h-4 text-emerald-600" />
            <span>
              {profileNotCreated
                ? t('ثبت پروفایل متخصص خارجی', 'Register External Expert Profile')
                : t('پروفایل و مهارت‌های متخصص', 'Expert Profile & Normalized Skills')}
            </span>
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <label className="space-y-1 block md:col-span-2">
              <span className="font-bold">{t('عنوان تخصصی', 'Headline')}</span>
              <input
                aria-label={t('عنوان تخصصی', 'Expert headline')}
                value={headline}
                onChange={(e) => setHeadline(e.target.value)}
                placeholder="Principal OpenTelemetry & PostgreSQL Reliability Specialist"
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              />
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('وضعیت آمادگی', 'Availability Status')}</span>
              <select
                aria-label={t('وضعیت آمادگی', 'Expert availability')}
                value={availability}
                onChange={(e) =>
                  setAvailability(e.target.value as ExpertAvailabilityStatus)
                }
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
              >
                <option value="available">available</option>
                <option value="busy">busy</option>
                <option value="unavailable">unavailable</option>
              </select>
            </label>
            <label className="space-y-1 block md:col-span-2">
              <span className="font-bold">{t('اسلاگ مهارت‌ها (با کاما)', 'Skill Slugs (comma-separated)')}</span>
              <input
                aria-label={t('اسلاگ مهارت‌ها', 'Expert skill slugs')}
                value={skillSlugsCsv}
                onChange={(e) => setSkillSlugsCsv(e.target.value)}
                placeholder="opentelemetry, postgresql, latency"
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('سابقه تخصصی (سال)', 'Experience (Years)')}</span>
              <input
                type="number"
                min={0}
                max={60}
                aria-label={t('سابقه تخصصی', 'Expert years of experience')}
                value={yearsOfExperience}
                onChange={(e) => setYearsOfExperience(Math.max(0, Math.min(60, Number(e.target.value) || 0)))}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </label>
            <label className="space-y-1 block md:col-span-2">
              <span className="font-bold">{t('حوزه‌های تخصصی ماژول (با کاما)', 'Specialty Modules (comma-separated)')}</span>
              <input
                aria-label={t('ماژول‌های تخصصی', 'Specialty modules')}
                value={specialtyModulesCsv}
                onChange={(e) => setSpecialtyModulesCsv(e.target.value)}
                placeholder="software, database, infrastructure"
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </label>
            <label className="space-y-1 block">
              <span className="font-bold">{t('دامنه سرویس / فناوری‌ها', 'Service Domains')}</span>
              <input
                aria-label={t('دامنه‌های سرویس', 'Service domains')}
                value={serviceDomainsCsv}
                onChange={(e) => setServiceDomainsCsv(e.target.value)}
                placeholder="postgresql, order-api, kubernetes"
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </label>
            <label className="space-y-1 block md:col-span-3">
              <span className="font-bold">{t('خلاصه سوابق تخصصی', 'Professional Summary')}</span>
              <textarea
                aria-label={t('خلاصه سوابق', 'Professional summary')}
                rows={2}
                value={summary}
                onChange={(e) => setSummary(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              />
            </label>
            {profile?.skill_qualifications && profile.skill_qualifications.length > 0 && (
              <div className="md:col-span-3 space-y-1">
                <span className="font-bold text-[11px] text-[var(--text-muted)] block">
                  {t('وضعیت تایید مهارت‌ها (تایید صرفاً توسط مدیر پلتفرم)', 'Skill Verification Status (Platform Admin Verified Only)')}
                </span>
                <div className="flex flex-wrap gap-1.5 font-mono text-[10px]">
                  {profile.skill_qualifications.map((sq) => (
                    <span
                      key={sq.skill_slug}
                      className={`px-2 py-0.5 rounded border ${
                        sq.is_verified
                          ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                          : 'border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                      }`}
                    >
                      {sq.skill_slug} · {sq.is_verified ? 'VERIFIED' : 'UNVERIFIED (self-declared)'}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
          <button
            type="submit"
            disabled={busy}
            className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
          >
            {profileNotCreated
              ? t('ثبت پروفایل متخصص', 'Create Expert Profile')
              : t('به‌روزرسانی پروفایل', 'Save Expert Profile')}
          </button>
        </form>
      )}

      {/* Pending Invitations */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-extrabold">
            {t('دعوت‌نامه‌های همکاری ارسالی از سازمان‌ها', 'Pending Collaboration Invitations')} ({invitations.length})
          </h3>
          {invitations.length > 0 && (
            <input
              aria-label={t('دلیل رد دعوت‌نامه', 'Invitation rejection reason')}
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
              placeholder={t('دلیل اختیاری در صورت رد دعوت...', 'Optional decline reason...')}
              className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          )}
        </div>
        {loading ? (
          <p className="text-[var(--text-muted)]">{t('در حال بارگذاری...', 'Loading invitations...')}</p>
        ) : invitations.length === 0 ? (
          <p className="text-[var(--text-muted)]">
            {t('دعوت‌نامه در انتظار پاسخی وجود ندارد.', 'No pending invitations right now.')}
          </p>
        ) : (
          <div className="divide-y divide-[var(--border-subtle)]">
            {invitations.map((inv) => (
              <div key={inv.id} className="py-3 first:pt-0 last:pb-0 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-mono text-[11px] font-bold text-emerald-700 dark:text-emerald-300">
                      {inv.organization_name} · {inv.service_name}{' '}
                      {inv.environment_name ? `(${inv.environment_name})` : ''} ·{' '}
                      {inv.incident_severity.toUpperCase()}
                    </span>
                    <h4 className="text-sm font-extrabold">{inv.title}</h4>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleAccept(inv.id)}
                      className="inline-flex items-center gap-1 px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <span>{t('پذیرش دعوت و ورود', 'Accept Invitation')}</span>
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleReject(inv.id)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-700 dark:text-rose-300 font-bold whitespace-nowrap shrink-0 cursor-pointer"
                    >
                      <XCircle className="w-3.5 h-3.5" />
                      <span>{t('رد دعوت', 'Reject')}</span>
                    </button>
                  </div>
                </div>
                <p className="text-[var(--text-secondary)]">{inv.problem_description}</p>
                <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                  Skills: {inv.required_skills.map((s) => s.slug).join(' / ') || '—'} · Expires:{' '}
                  {formatTs(inv.invitation_expires_at)}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Open Sanitized Marketplace Opportunities */}
      {(defaultFocus === 'opportunities' || defaultFocus === 'overview' || opportunities.length > 0) && (
        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-extrabold">
              {t('فرصت‌های باز بازار (شواهد پالایش‌شده تاییدشده)', 'Open Marketplace Opportunities (Sanitized Only)')} ({opportunities.length})
            </h3>
          </div>
          {opportunities.length === 0 ? (
            <p className="text-[var(--text-muted)]">
              {t('فرصت باز پالایش‌شده‌ای در بازار وجود ندارد.', 'No open sanitized marketplace opportunities right now.')}
            </p>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
              <div className="lg:col-span-6 divide-y divide-[var(--border-subtle)]">
                {opportunities.map((opp) => (
                  <div key={opp.id} className="py-3 first:pt-0 last:pb-0 space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono text-[11px] font-bold text-emerald-700 dark:text-emerald-300">
                        {opp.organization_name} · {opp.service_name} · {opp.incident_severity.toUpperCase()}
                      </span>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleInspectOpportunity(opp.id)}
                        className="px-3 py-1 rounded-lg bg-emerald-600 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
                      >
                        {t('مشاهده شواهد و ارسال پیشنهاد', 'Inspect & Propose')}
                      </button>
                    </div>
                    <h4 className="font-extrabold">{opp.title}</h4>
                    <p className="text-[var(--text-secondary)]">{opp.problem_description}</p>
                    <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                      Skills: {opp.required_skills.map((s) => s.slug).join(' / ') || '—'} · Budget:{' '}
                      {opp.budget_summary || '—'} · Bids: {opp.submitted_proposal_count}
                    </p>
                  </div>
                ))}
              </div>

              {selectedOpportunity && (
                <div className="lg:col-span-6 p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <h4 className="font-extrabold">{selectedOpportunity.title}</h4>
                    {opportunityEvidence && (
                      <span className="font-mono text-[11px] text-emerald-700 dark:text-emerald-300 font-bold">
                        v{opportunityEvidence.version} · {opportunityEvidence.content_digest.slice(0, 12)}
                      </span>
                    )}
                  </div>
                  {opportunityEvidence && (
                    <pre className="p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono text-[11px] max-h-44 overflow-auto whitespace-pre-wrap">
                      {JSON.stringify(opportunityEvidence.shared_payload, null, 2)}
                    </pre>
                  )}
                  <form onSubmit={handleSubmitOpportunityProposal} className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        aria-label={t('نرخ پیشنهادی', 'Proposed rate')}
                        value={propRate}
                        onChange={(e) => setPropRate(e.target.value)}
                        placeholder="$120/hr"
                        className="px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono"
                      />
                      <input
                        aria-label={t('زمان تخمینی', 'Estimated hours')}
                        value={propHours}
                        onChange={(e) => setPropHours(e.target.value)}
                        placeholder="4-6 hrs"
                        className="px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono"
                      />
                    </div>
                    <textarea
                      aria-label={t('یادداشت تخصصی پروپوزال', 'Proposal cover note')}
                      rows={2}
                      value={propCoverNote}
                      onChange={(e) => setPropCoverNote(e.target.value)}
                      placeholder={t('تجربه مرتبط خود را بنویسید...', 'Relevant diagnostic experience...')}
                      className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                    />
                    <textarea
                      aria-label={t('رویکرد پیشنهادی پروپوزال', 'Proposed approach')}
                      rows={2}
                      value={propApproach}
                      onChange={(e) => setPropApproach(e.target.value)}
                      placeholder={t('گام‌های بررسی و رفع...', 'Step-by-step diagnostic approach...')}
                      className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono"
                    />
                    <button
                      type="submit"
                      disabled={busy}
                      className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
                    >
                      {t('ثبت پروپوزال', 'Submit Proposal')}
                    </button>
                  </form>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Own Submitted Proposals */}
      {(defaultFocus === 'proposals' || defaultFocus === 'opportunities' || ownProposals.length > 0) && (
        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="text-sm font-extrabold">
            {t('پروپوزال‌های ارسالی من', 'My Marketplace Proposals')} ({ownProposals.length})
          </h3>
          {ownProposals.length === 0 ? (
            <p className="text-[var(--text-muted)]">
              {t('هنوز پروپوزالی ارسال نکرده‌اید.', 'No marketplace proposals submitted yet.')}
            </p>
          ) : (
            <div className="divide-y divide-[var(--border-subtle)]">
              {ownProposals.map((p) => (
                <div key={p.id} className="py-3 first:pt-0 last:pb-0 flex flex-wrap items-center justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                      <span className="font-bold text-emerald-700 dark:text-emerald-300">
                        {p.organization_name} · {p.service_name}
                      </span>
                      <span className="font-bold">{p.status.toUpperCase()}</span>
                      <span className="text-[var(--text-muted)] tabular-nums">{formatTs(p.created_at)}</span>
                    </div>
                    <p className="font-extrabold">{p.collaboration_title}</p>
                    <p className="text-[var(--text-secondary)]">
                      {p.proposed_rate || '—'} · {p.estimated_hours || '—'}
                      {p.review_comment ? ` · ${p.review_comment}` : ''}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    {p.status === 'submitted' && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleWithdrawProposal(p.id)}
                        className="px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-700 dark:text-rose-300 font-bold whitespace-nowrap shrink-0 cursor-pointer"
                      >
                        {t('بازپس‌گیری پروپوزال', 'Withdraw Proposal')}
                      </button>
                    )}
                    {p.status === 'accepted' && (
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedCollabId(p.collaboration_request_id);
                          void loadRoomData(p.collaboration_request_id);
                        }}
                        className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
                      >
                        {t('ورود به اتاق همکاری', 'Open Room')}
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Scoped Granted Collaboration Room */}
      {(collaborations.length > 0 || roomError) && (
        <div className="space-y-4">
          {collaborations.length > 0 && (
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-bold">{t('پرونده همکاری:', 'Scoped Collaboration:')}</span>
                <select
                  aria-label={t('انتخاب همکاری متخصص', 'Select expert collaboration')}
                  value={activeCollab?.id || ''}
                  onChange={(e) => {
                    const id = e.target.value;
                    setSelectedCollabId(id);
                    if (id) void loadRoomData(id);
                  }}
                  className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold"
                >
                  {collaborations.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.organization_name} — {c.title} ({c.status.toUpperCase()})
                    </option>
                  ))}
                </select>
              </div>

              {activeCollab?.grant && (
                <span className="font-mono text-[11px] tabular-nums text-[var(--text-secondary)] flex items-center gap-1.5">
                  <Clock className="w-3.5 h-3.5 text-emerald-600" />
                  <span>
                    GRANT: {activeCollab.grant.status.toUpperCase()} · Exp{' '}
                    {formatTs(activeCollab.grant.expires_at)}
                  </span>
                </span>
              )}
            </div>
          )}

          {roomError ? (
            <div
              role="alert"
              className="p-5 rounded-xl border border-rose-500/40 bg-rose-500/10 space-y-1.5 text-rose-700 dark:text-rose-300"
            >
              <p className="font-bold text-sm">
                {roomErrorStatus === 403
                  ? t('مجوز دسترسی این همکاری لغو یا منقضی شده است (403)', 'Collaboration access grant revoked or expired (403)')
                  : roomErrorStatus === 404
                  ? t('این همکاری در دسترس نیست (404)', 'Collaboration scope unavailable (404)')
                  : t('خطا در بارگذاری اتاق همکاری', 'Failed to load collaboration room')}
              </p>
              <p className="font-mono text-[11px]">{roomError}</p>
            </div>
          ) : (
            activeCollab && (
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
                {/* Approved Sanitized Evidence Snapshot */}
                <div className="lg:col-span-5 p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <h4 className="text-sm font-extrabold flex items-center gap-1.5">
                      <Lock className="w-4 h-4 text-emerald-600" />
                      <span>{t('اسنپ‌شات شواهد پالایش‌شده تاییدشده', 'Approved Sanitized Evidence Snapshot')}</span>
                    </h4>
                    {activeEvidence && (
                      <span className="font-mono text-[11px] text-emerald-700 dark:text-emerald-300 font-bold tabular-nums">
                        v{activeEvidence.version} · {activeEvidence.content_digest.slice(0, 12)}
                      </span>
                    )}
                  </div>
                  {!activeEvidence ? (
                    <p className="text-[var(--text-muted)]">
                      {t(
                        'سازمان هنوز هیچ اسنپ‌شات شواهدی را برای این همکاری تایید و اشتراک‌گذاری نکرده است.',
                        'No approved sanitized evidence snapshot has been shared by the organization yet.'
                      )}
                    </p>
                  ) : (
                    <>
                      <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                        Categories: {(activeEvidence.shared_scope.categories || []).join(', ')} ·{' '}
                        {formatTs(activeEvidence.approved_at)}
                      </p>
                      <pre className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] max-h-80 overflow-auto whitespace-pre-wrap">
                        {JSON.stringify(activeEvidence.shared_payload, null, 2)}
                      </pre>
                    </>
                  )}
                </div>

                {/* Room Messages & Resolution Proposal Submission */}
                <div className="lg:col-span-7 space-y-5">
                  <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                    <h4 className="text-sm font-extrabold flex items-center gap-1.5">
                      <MessageSquare className="w-4 h-4 text-emerald-600" />
                      <span>{t('گفتگوی فنی ایزوله‌شده اتاق همکاری', 'Scoped Collaboration Room Messages')}</span>
                    </h4>
                    <div className="space-y-2 max-h-56 overflow-y-auto">
                      {messages.length === 0 ? (
                        <p className="text-[var(--text-muted)]">
                          {t('هنوز پیامی ثبت نشده است.', 'No messages yet.')}
                        </p>
                      ) : (
                        messages.map((m) => (
                          <div
                            key={m.id}
                            className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
                          >
                            <div className="flex items-center justify-between gap-2 font-mono text-[11px]">
                              <span className="font-bold">
                                {m.sender_label} · {m.message_type}
                              </span>
                              <span className="text-[var(--text-muted)] tabular-nums">
                                {formatTs(m.created_at)}
                              </span>
                            </div>
                            <p className="whitespace-pre-wrap">{m.content}</p>
                          </div>
                        ))
                      )}
                    </div>
                    <form onSubmit={handlePostMessage} className="flex gap-2 pt-2 border-t border-[var(--border-subtle)]">
                      <select
                        aria-label={t('نوع پیام متخصص', 'Expert message type')}
                        value={msgType}
                        onChange={(e) =>
                          setMsgType(e.target.value as 'note' | 'question' | 'finding')
                        }
                        className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
                      >
                        <option value="finding">Finding</option>
                        <option value="question">Question</option>
                        <option value="note">Note</option>
                      </select>
                      <input
                        aria-label={t('متن پیام متخصص', 'Expert message content')}
                        value={msgContent}
                        onChange={(e) => setMsgContent(e.target.value)}
                        placeholder={t('یافته فنی یا سوال برای سازمان...', 'Post sanitized finding or question...')}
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
                    </form>
                  </div>

                  {/* Resolution Proposal Form */}
                  <form
                    onSubmit={handleSubmitResolution}
                    className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h4 className="text-sm font-extrabold">
                        {t('ارسال پیشنهاد راه‌حل و علت ریشه‌ای', 'Submit Resolution Proposal')}
                      </h4>
                      <span className="font-mono text-[11px] font-bold text-[var(--text-muted)]">
                        RESOLUTION: {activeCollab.resolution_status.toUpperCase()}
                      </span>
                    </div>
                    {activeCollab.resolution_review_comment && (
                      <p className="text-[11px] text-amber-700 dark:text-amber-300 font-semibold">
                        {t('بازخورد سازمان:', 'Org Review Note:')} {activeCollab.resolution_review_comment}
                      </p>
                    )}
                    <input
                      aria-label={t('خلاصه راه‌حل پیشنهادی', 'Proposed resolution summary')}
                      value={resSummary}
                      onChange={(e) => setResSummary(e.target.value)}
                      placeholder={t('خلاصه راه‌حل پیشنهادی', 'Proposed resolution summary')}
                      className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                    />
                    <textarea
                      aria-label={t('علت ریشه‌ای پیشنهادی', 'Proposed root cause')}
                      rows={2}
                      value={resRootCause}
                      onChange={(e) => setResRootCause(e.target.value)}
                      placeholder={t('علت ریشه‌ای شناسایی‌شده از روی شواهد پالایش‌شده', 'Identified root cause')}
                      className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                    />
                    <textarea
                      aria-label={t('گام‌های اصلاح پیشنهادی', 'Proposed remediation steps')}
                      rows={3}
                      value={resSteps}
                      onChange={(e) => setResSteps(e.target.value)}
                      placeholder={t('گام‌های اجرایی اصلاح و اعتبارسنجی', 'Step-by-step remediation steps')}
                      className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                    />
                    <button
                      type="submit"
                      disabled={busy}
                      className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                    >
                      {t('ارسال پیشنهاد راه‌حل', 'Submit Resolution Proposal')}
                    </button>
                  </form>
                </div>
              </div>
            )
          )}
        </div>
      )}

      {/* Sanitized Public Knowledge Catalog */}
      {publicArticles.length > 0 && (
        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="text-sm font-extrabold flex items-center gap-1.5">
            <BookOpen className="w-4 h-4 text-emerald-600" />
            <span>{t('پایگاه دانش عمومی پالایش‌شده', 'Sanitized Public Knowledge Catalog')} ({publicArticles.length})</span>
          </h3>
          <div className="divide-y divide-[var(--border-subtle)]">
            {publicArticles.map((art) => (
              <div key={art.id} className="py-2.5 first:pt-0 last:pb-0 space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-bold">{art.title}</span>
                  <span className="font-mono text-[11px] text-[var(--text-muted)]">
                    {art.applicable_modules.join(', ')}
                  </span>
                </div>
                <p className="text-[var(--text-secondary)]">{art.root_cause}</p>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
