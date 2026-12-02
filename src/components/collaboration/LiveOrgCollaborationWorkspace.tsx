/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { RefreshCw, ShieldAlert } from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import {
  AuthorizationMeDto,
  IncidentApiError,
  IncidentDto,
  getAuthorizationMe,
  listIncidents,
} from '../../services/incidentApiService';
import {
  CollaborationApiError,
  CollaborationRequestOrgDto,
  listOrganizationCollaborations,
} from '../../services/collaborationApiService';
import { BackendAuthPanel } from './BackendAuthPanel';
import { LiveIncidentCollaborationTab } from './LiveIncidentCollaborationTab';

interface LiveOrgCollaborationWorkspaceProps {
  orgSlug: string;
}

export const LiveOrgCollaborationWorkspace: React.FC<LiveOrgCollaborationWorkspaceProps> = ({
  orgSlug,
}) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [incidents, setIncidents] = useState<IncidentDto[]>([]);
  const [collaborations, setCollaborations] = useState<CollaborationRequestOrgDto[]>([]);
  const [selectedIncidentId, setSelectedIncidentId] = useState<string>('');
  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    setErrorStatus(null);
    try {
      const [incRes, colRes, meRes] = await Promise.all([
        listIncidents(orgSlug, { page_size: 25 }, clientOptions),
        listOrganizationCollaborations(orgSlug, {}, clientOptions),
        getAuthorizationMe(orgSlug, clientOptions).catch(() => null),
      ]);
      setIncidents(incRes.results);
      setCollaborations(colRes);
      setAuthMe(meRes);
      setSelectedIncidentId((prev) => {
        if (prev && incRes.results.some((i) => i.id === prev)) return prev;
        if (colRes[0]?.incident_id) return colRes[0].incident_id;
        return incRes.results[0]?.id || '';
      });
    } catch (err) {
      if (err instanceof IncidentApiError || err instanceof CollaborationApiError) {
        setErrorStatus(err.status);
        setErrorMsg(err.message);
      } else {
        setErrorMsg(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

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

  const activeIncident = useMemo(
    () => incidents.find((i) => i.id === selectedIncidentId) || incidents[0] || null,
    [incidents, selectedIncidentId]
  );

  return (
    <div className="space-y-5 text-xs">
      <BackendAuthPanel onAuthenticated={() => void loadWorkspace()} compact={!!apiBearerToken.trim()} />

      <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <span className="font-bold text-[var(--text-primary)]">
            {t('انتخاب رخداد برای مدیریت همکاری:', 'Target Live Incident:')}
          </span>
          <select
            aria-label={t('انتخاب رخداد زنده', 'Select live incident')}
            value={activeIncident?.id || ''}
            onChange={(e) => setSelectedIncidentId(e.target.value)}
            disabled={incidents.length === 0}
            className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
          >
            {incidents.length === 0 ? (
              <option value="">{t('رخدادی یافت نشد', 'No live incidents loaded')}</option>
            ) : (
              incidents.map((inc) => (
                <option key={inc.id} value={inc.id}>
                  {inc.title} · {inc.service_slug} ({inc.status.toUpperCase()})
                </option>
              ))
            )}
          </select>
          <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
            {collaborations.length} {t('درخواست همکاری ثبت‌شده', 'collaboration requests')}
          </span>
        </div>

        <button
          type="button"
          onClick={() => void loadWorkspace()}
          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold whitespace-nowrap shrink-0 cursor-pointer"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>{t('بازخوانی', 'Refresh')}</span>
        </button>
      </div>

      {errorMsg && (
        <div
          role="alert"
          className="p-4 rounded-xl border border-rose-500/40 bg-rose-500/10 flex items-start gap-2.5 text-rose-700 dark:text-rose-300"
        >
          <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
          <div>
            <p className="font-bold">
              {errorStatus === 401
                ? t('نیاز به ورود بکند برای بارگذاری همکاری‌های سازمان', 'Authentication required to access organization collaboration')
                : errorStatus === 403
                ? t('دسترسی توسط RBAC سازمان رد شد', 'Access denied by Organization RBAC')
                : t('خطا در دریافت داده‌های همکاری', 'Failed to load organization collaboration')}
            </p>
            <p className="font-mono text-[11px]">{errorMsg}</p>
          </div>
        </div>
      )}

      {!loading && activeIncident && (
        <LiveIncidentCollaborationTab
          orgSlug={orgSlug}
          incident={activeIncident}
          hasPerm={hasPerm}
          onIncidentOrTimelineUpdated={loadWorkspace}
        />
      )}
    </div>
  );
};
