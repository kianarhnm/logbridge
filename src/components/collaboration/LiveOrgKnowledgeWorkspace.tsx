/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { BookOpen, Globe, Lock, RefreshCw, ShieldAlert } from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import {
  AuthorizationMeDto,
  getAuthorizationMe,
} from '../../services/incidentApiService';
import {
  CollaborationApiError,
  KnowledgeArticleOrgDto,
  KnowledgeArticleVisibility,
  PublicKnowledgeArticleDto,
  approveOrgKnowledgeArticle,
  createOrgKnowledgeArticle,
  listOrgKnowledgeArticles,
  listPublicKnowledgeArticles,
  publishOrgKnowledgeArticle,
} from '../../services/collaborationApiService';
import { BackendAuthPanel } from './BackendAuthPanel';

interface LiveOrgKnowledgeWorkspaceProps {
  orgSlug: string;
}

export const LiveOrgKnowledgeWorkspace: React.FC<LiveOrgKnowledgeWorkspaceProps> = ({
  orgSlug,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [orgArticles, setOrgArticles] = useState<KnowledgeArticleOrgDto[]>([]);
  const [publicArticles, setPublicArticles] = useState<PublicKnowledgeArticleDto[]>([]);
  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);
  const [search, setSearch] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(true);
  const [busy, setBusy] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [title, setTitle] = useState<string>('');
  const [problemSummary, setProblemSummary] = useState<string>('');
  const [symptoms, setSymptoms] = useState<string>('');
  const [rootCause, setRootCause] = useState<string>('');
  const [resolutionSteps, setResolutionSteps] = useState<string>('');
  const [modulesCsv, setModulesCsv] = useState<string>('SOFTWARE');
  const [publishVisibility, setPublishVisibility] =
    useState<KnowledgeArticleVisibility>('private_organization');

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

  const loadKnowledge = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [orgRes, pubRes, meRes] = await Promise.allSettled([
        listOrgKnowledgeArticles(
          orgSlug,
          { search: search.trim() || undefined },
          clientOptions
        ),
        listPublicKnowledgeArticles(
          { search: search.trim() || undefined },
          clientOptions
        ),
        getAuthorizationMe(orgSlug, clientOptions),
      ]);

      if (orgRes.status === 'fulfilled') {
        setOrgArticles(orgRes.value);
      } else {
        setErrorMsg(
          orgRes.reason instanceof Error
            ? orgRes.reason.message
            : String(orgRes.reason)
        );
      }
      if (pubRes.status === 'fulfilled') {
        setPublicArticles(pubRes.value);
      }
      if (meRes.status === 'fulfilled') {
        setAuthMe(meRes.value);
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, search, clientOptions]);

  useEffect(() => {
    void loadKnowledge();
  }, [loadKnowledge]);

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

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !problemSummary.trim() || !rootCause.trim() || !resolutionSteps.trim()) {
      setErrorMsg(
        t('عنوان، خلاصه مشکل، علت ریشه‌ای و گام‌های رفع الزامی است.', 'Title, problem summary, root cause, and resolution steps are required.')
      );
      return;
    }
    const applicableModules = modulesCsv
      .split(',')
      .map((m) => m.trim())
      .filter(Boolean);
    await runAction(async () => {
      const created = await createOrgKnowledgeArticle(
        orgSlug,
        {
          title: title.trim(),
          problem_summary: problemSummary.trim(),
          symptoms: symptoms.trim(),
          root_cause: rootCause.trim(),
          resolution_steps: resolutionSteps.trim(),
          applicable_modules: applicableModules,
        },
        clientOptions
      );
      setOrgArticles((prev) => [created, ...prev]);
      setTitle('');
      setProblemSummary('');
      setSymptoms('');
      setRootCause('');
      setResolutionSteps('');
    }, t('پیش‌نویس مقاله دانش ثبت شد.', 'Draft knowledge article created.'));
  };

  const handleApprove = async (articleId: string) => {
    await runAction(async () => {
      const updated = await approveOrgKnowledgeArticle(orgSlug, articleId, clientOptions);
      setOrgArticles((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
    }, t('مقاله دانش تایید شد.', 'Knowledge article approved.'));
  };

  const handlePublish = async (
    articleId: string,
    visibility: KnowledgeArticleVisibility
  ) => {
    await runAction(async () => {
      const updated = await publishOrgKnowledgeArticle(
        orgSlug,
        articleId,
        visibility,
        clientOptions
      );
      setOrgArticles((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
      if (visibility === 'public') {
        const refreshedPub = await listPublicKnowledgeArticles(
          { search: search.trim() || undefined },
          clientOptions
        );
        setPublicArticles(refreshedPub);
      }
    }, t('مقاله دانش منتشر شد.', 'Knowledge article published.'));
  };

  return (
    <div className="space-y-5 text-xs">
      <BackendAuthPanel onAuthenticated={() => void loadKnowledge()} compact={!!apiBearerToken.trim()} />

      {errorMsg && (
        <div
          role="alert"
          className="p-3.5 rounded-xl border border-rose-500/40 bg-rose-500/10 flex items-start gap-2.5 text-rose-700 dark:text-rose-300 font-semibold"
        >
          <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{errorMsg}</span>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <input
          aria-label={t('جستجو در پایگاه دانش', 'Search knowledge articles')}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={t('جستجو در مقالات سازمانی و عمومی...', 'Search organization & public articles...')}
          className="flex-1 min-w-[220px] px-3 py-2 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
        />
        <button
          type="button"
          onClick={() => void loadKnowledge()}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold whitespace-nowrap shrink-0 cursor-pointer"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>{t('بازخوانی', 'Refresh')}</span>
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {hasPerm('knowledge.create') && (
          <form
            onSubmit={handleCreate}
            className="lg:col-span-5 p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
          >
            <h3 className="text-sm font-extrabold">
              {t('ایجاد پیش‌نویس مقاله دانش', 'Create Draft Knowledge Article')}
            </h3>
            <input
              aria-label={t('عنوان مقاله', 'Article title')}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder={t('عنوان راهنمای عملیاتی', 'Sanitized runbook title')}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
            <textarea
              aria-label={t('خلاصه مسئله', 'Problem summary')}
              rows={2}
              value={problemSummary}
              onChange={(e) => setProblemSummary(e.target.value)}
              placeholder={t('خلاصه مشکل بدون نام مستاجر یا کلید محرمانه', 'Sanitized problem summary')}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
            <input
              aria-label={t('علائم', 'Symptoms')}
              value={symptoms}
              onChange={(e) => setSymptoms(e.target.value)}
              placeholder={t('علائم مشاهده‌شده (اختیاری)', 'Observed symptoms (optional)')}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
            <textarea
              aria-label={t('علت ریشه‌ای', 'Root cause')}
              rows={2}
              value={rootCause}
              onChange={(e) => setRootCause(e.target.value)}
              placeholder={t('علت ریشه‌ای تاییدشده', 'Confirmed root cause')}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
            <textarea
              aria-label={t('مراحل رفع', 'Resolution steps')}
              rows={3}
              value={resolutionSteps}
              onChange={(e) => setResolutionSteps(e.target.value)}
              placeholder={t('گام‌های گام‌به‌گام رفع و پیشگیری', 'Step-by-step remediation')}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
            <input
              aria-label={t('ماژول‌های مرتبط', 'Applicable modules')}
              value={modulesCsv}
              onChange={(e) => setModulesCsv(e.target.value)}
              placeholder="SOFTWARE, DATABASE"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
            <button
              type="submit"
              disabled={busy}
              className="w-full py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
            >
              {t('ثبت پیش‌نویس مقاله', 'Save Draft Knowledge Article')}
            </button>
          </form>
        )}

        <div className={`${hasPerm('knowledge.create') ? 'lg:col-span-7' : 'lg:col-span-12'} space-y-5`}>
          <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-extrabold flex items-center gap-1.5">
                <Lock className="w-4 h-4 text-emerald-600" />
                <span>{t('مقالات پایگاه دانش سازمان', 'Organization Knowledge Articles')} ({orgArticles.length})</span>
              </h3>
              <select
                aria-label={t('انتخاب سطح دسترسی انتشار', 'Default publish visibility')}
                value={publishVisibility}
                onChange={(e) =>
                  setPublishVisibility(e.target.value as KnowledgeArticleVisibility)
                }
                className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]"
              >
                <option value="private_organization">private_organization</option>
                <option value="public">public</option>
              </select>
            </div>

            {loading ? (
              <p className="text-[var(--text-muted)]">{t('در حال بارگذاری...', 'Loading articles...')}</p>
            ) : orgArticles.length === 0 ? (
              <p className="text-[var(--text-muted)]">
                {t('مقاله‌ای در پایگاه دانش سازمان ثبت نشده است.', 'No organization knowledge articles found.')}
              </p>
            ) : (
              <div className="divide-y divide-[var(--border-subtle)]">
                {orgArticles.map((art) => (
                  <div key={art.id} className="py-3 first:pt-0 last:pb-0 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-bold text-sm">{art.title}</span>
                      <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                        {art.status.toUpperCase()} · {art.visibility} ·{' '}
                        {art.applicable_modules.join(', ') || 'SOFTWARE'}
                      </span>
                    </div>
                    <p className="text-[var(--text-secondary)]">{art.root_cause}</p>
                    <pre className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] whitespace-pre-wrap">
                      {art.resolution_steps}
                    </pre>
                    <div className="flex flex-wrap gap-2">
                      {art.status === 'draft' && hasPerm('knowledge.approve') && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleApprove(art.id)}
                          className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold whitespace-nowrap shrink-0 cursor-pointer"
                        >
                          {t('تایید مقاله', 'Approve')}
                        </button>
                      )}
                      {art.status === 'approved' && hasPerm('knowledge.publish') && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handlePublish(art.id, publishVisibility)}
                          className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
                        >
                          {t(`انتشار (${publishVisibility})`, `Publish (${publishVisibility})`)}
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <h3 className="text-sm font-extrabold flex items-center gap-1.5">
              <Globe className="w-4 h-4 text-sky-600" />
              <span>{t('مقالات عمومی پالایش‌شده (بدون شناسه مستاجر)', 'Published Public Knowledge Catalog (Tenant-Free)')} ({publicArticles.length})</span>
            </h3>
            {publicArticles.length === 0 ? (
              <p className="text-[var(--text-muted)]">
                {t('مقاله عمومی منتشری وجود ندارد.', 'No published public articles available.')}
              </p>
            ) : (
              <div className="divide-y divide-[var(--border-subtle)]">
                {publicArticles.map((art) => (
                  <div key={art.id} className="py-3 first:pt-0 last:pb-0 space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-bold flex items-center gap-1.5">
                        <BookOpen className="w-3.5 h-3.5 text-emerald-600" />
                        <span>{art.title}</span>
                      </span>
                      <span className="font-mono text-[11px] text-[var(--text-muted)]">
                        {art.applicable_modules.join(', ')}
                      </span>
                    </div>
                    <p className="text-[var(--text-secondary)]">{art.root_cause}</p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
