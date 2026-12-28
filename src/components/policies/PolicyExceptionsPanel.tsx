/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Ban, CheckCircle2, Plus, RefreshCw, ShieldAlert, XCircle } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { EnterpriseApiError } from '../../services/enterpriseApiClient';
import {
  createPolicyException,
  decidePolicyException,
  listPolicyExceptions,
  type PolicyExceptionDto,
  type PolicyExceptionStatus,
  revokePolicyException,
} from '../../services/policyExceptionApiService';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';
import { ConfirmDialog } from '../ui/ConfirmDialog';
import { EmptyState } from '../ui/EmptyState';
import { Modal } from '../ui/Modal';
import { StatusBadge, type BadgeTone } from '../ui/StatusBadge';

const EXC_TONE: Record<PolicyExceptionStatus, BadgeTone> = {
  requested: 'warning',
  approved: 'success',
  rejected: 'critical',
  expired: 'neutral',
  revoked: 'critical',
};

export const PolicyExceptionsPanel: React.FC<{ orgSlug: string; onSwitchToDemo?: () => void }> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [exceptions, setExceptions] = useState<PolicyExceptionDto[]>([]);
  const [statusFilter, setStatusFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [policyId, setPolicyId] = useState('');
  const [reason, setReason] = useState('');
  const [controls, setControls] = useState('');
  const [expiresAt, setExpiresAt] = useState('');
  const [formError, setFormError] = useState<string | null>(null);

  const [pendingDecision, setPendingDecision] = useState<{
    exc: PolicyExceptionDto;
    decision: 'approve' | 'reject';
  } | null>(null);
  const [pendingRevoke, setPendingRevoke] = useState<PolicyExceptionDto | null>(null);

  const loadExceptions = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const res = await listPolicyExceptions(
        orgSlug,
        { page_size: 25, status: statusFilter || undefined },
        clientOptions
      );
      setExceptions(res.results || []);
    } catch (err) {
      if (err instanceof EnterpriseApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorStatus(0);
        setErrorMessage(err instanceof Error ? err.message : 'Failed to load policy exceptions.');
      }
      setExceptions([]);
    } finally {
      setLoading(false);
    }
  }, [clientOptions, orgSlug, statusFilter]);

  useEffect(() => {
    void loadExceptions();
  }, [loadExceptions]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!policyId.trim() || reason.trim().length < 10 || controls.trim().length < 10 || !expiresAt) {
      setFormError(
        t(
          'شناسه سیاست، دلیل (حداقل ۱۰ کاراکتر)، کنترل‌های جبرانی (حداقل ۱۰ کاراکتر) و تاریخ انقضا الزامی است.',
          'Policy ID, reason (min 10 chars), compensating controls (min 10 chars), and future expiration are required.'
        )
      );
      return;
    }
    const isoExp = new Date(expiresAt);
    if (Number.isNaN(isoExp.getTime()) || isoExp.getTime() <= Date.now()) {
      setFormError(t('تاریخ انقضا باید در آینده باشد.', 'Expiration timestamp must be in the future.'));
      return;
    }
    setFormError(null);
    try {
      await createPolicyException(
        orgSlug,
        {
          policy_id: policyId.trim(),
          reason: reason.trim(),
          compensating_controls: controls.trim(),
          expires_at: isoExp.toISOString(),
        },
        clientOptions
      );
      setCreateOpen(false);
      setPolicyId('');
      setReason('');
      setControls('');
      setExpiresAt('');
      pushToast(t('درخواست استثنا ثبت شد و منتظر بررسی مستقل است.', 'Policy exception requested.'), 'success');
      await loadExceptions();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Request rejected by backend.');
    }
  };

  const handleConfirmDecision = async () => {
    if (!pendingDecision) return;
    try {
      await decidePolicyException(
        orgSlug,
        pendingDecision.exc.id,
        { decision: pendingDecision.decision },
        clientOptions
      );
      pushToast(
        pendingDecision.decision === 'approve'
          ? t('استثنا با تایید مستقل تایید شد.', 'Exception approved.')
          : t('استثنا رد شد.', 'Exception rejected.'),
        'info'
      );
      await loadExceptions();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Decision failed.', 'error');
    } finally {
      setPendingDecision(null);
    }
  };

  const handleConfirmRevoke = async () => {
    if (!pendingRevoke) return;
    try {
      await revokePolicyException(orgSlug, pendingRevoke.id, 'Revoked via governance console', clientOptions);
      pushToast(t('استثنا لغو شد.', 'Policy exception revoked.'), 'info');
      await loadExceptions();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Revocation failed.', 'error');
    } finally {
      setPendingRevoke(null);
    }
  };

  return (
    <div className="space-y-4">
      {/* Three-State Policy Semantics Legend */}
      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex items-center gap-2 flex-wrap">
          <StatusBadge label="MET" tone="success" mono />
          <StatusBadge label="NOT_MET" tone="critical" mono />
          <StatusBadge label="INSUFFICIENT_DATA" tone="warning" mono />
        </div>
        <p className="text-[11px] text-[var(--text-secondary)]">
          {t(
            'داده ناقص (INSUFFICIENT_DATA) هرگز موفقیت یا انطباق تلقی نمی‌شود. سیاست‌های قانونی/مقرراتی اجباری و تاییدشده قابل استثنا یا دور زدن با سیاست اضطراری نیستند.',
            'INSUFFICIENT_DATA is never treated as compliance success. Mandatory verified regulatory policies cannot be bypassed by exceptions or emergency policies.'
          )}
        </p>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <select
          aria-label="Filter exception status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs"
        >
          <option value="">{t('همه وضعیت‌ها', 'All Exception States')}</option>
          {(Object.keys(EXC_TONE) as PolicyExceptionStatus[]).map((st) => (
            <option key={st} value={st}>
              {st}
            </option>
          ))}
        </select>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadExceptions()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            {t('بروزرسانی', 'Refresh')}
          </button>
          <button
            type="button"
            onClick={() => setCreateOpen(true)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            {t('درخواست استثنا', 'Request Exception')}
          </button>
        </div>
      </div>

      {errorMessage ? (
        <LiveBackendErrorGate
          errorStatus={errorStatus}
          errorMessage={errorMessage}
          onAuthenticated={() => void loadExceptions()}
          onRetry={() => void loadExceptions()}
          onSwitchToDemo={onSwitchToDemo}
        />
      ) : loading ? (
        <div className="p-8 text-center text-xs font-mono text-[var(--text-muted)]">
          Loading policy exceptions...
        </div>
      ) : exceptions.length === 0 ? (
        <EmptyState
          icon={ShieldAlert}
          title={t('درخواست استثنایی وجود ندارد', 'No policy exceptions found')}
          description={t(
            'استثنائات دارای تاریخ انقضا، کنترل جبرانی و تایید مستقل (SoD) هستند.',
            'Exceptions are time-bounded, require compensating controls, and enforce independent approval (SoD).'
          )}
        />
      ) : (
        <div className="space-y-3">
          {exceptions.map((exc) => {
            const isMandatoryReg = exc.policy_domain === 'regulatory' && exc.policy_is_mandatory;
            return (
              <div
                key={exc.id}
                className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 space-y-2.5"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-sm font-extrabold">{exc.policy_name}</span>
                      <StatusBadge label={exc.policy_domain} tone={isMandatoryReg ? 'critical' : 'info'} mono />
                      {isMandatoryReg && (
                        <StatusBadge label="Mandatory — Non-Waivable" tone="critical" mono />
                      )}
                    </div>
                    <p className="text-[11px] font-mono text-[var(--text-muted)] mt-0.5">
                      Requested by: {exc.requested_by_email} · Expires: {exc.expires_at}
                    </p>
                  </div>
                  <StatusBadge label={exc.status} tone={EXC_TONE[exc.status]} mono />
                </div>
                <p className="text-xs text-[var(--text-secondary)]">
                  <strong>{t('دلیل:', 'Reason:')}</strong> {exc.reason}
                </p>
                <p className="text-xs text-[var(--text-secondary)]">
                  <strong>{t('کنترل‌های جبرانی:', 'Compensating Controls:')}</strong>{' '}
                  {exc.compensating_controls}
                </p>
                <div className="flex items-center gap-2 flex-wrap pt-1">
                  {exc.status === 'requested' && !isMandatoryReg && (
                    <>
                      <button
                        type="button"
                        onClick={() => setPendingDecision({ exc, decision: 'approve' })}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        {t('تایید مستقل', 'Approve')}
                      </button>
                      <button
                        type="button"
                        onClick={() => setPendingDecision({ exc, decision: 'reject' })}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-rose-600 text-white text-xs font-bold cursor-pointer"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        {t('رد', 'Reject')}
                      </button>
                    </>
                  )}
                  {(exc.status === 'requested' || exc.status === 'approved') && (
                    <button
                      type="button"
                      onClick={() => setPendingRevoke(exc)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-700 dark:text-rose-300 text-xs font-bold cursor-pointer"
                    >
                      <Ban className="w-3.5 h-3.5" />
                      {t('لغو', 'Revoke')}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={t('درخواست استثنای سیاست', 'Request Policy Exception')}
        subtitle={t(
          'سیاست‌های مقرراتی اجباری توسط بکند مسدود می‌شوند.',
          'Mandatory regulatory policies are hard-blocked by the backend.'
        )}
      >
        <form onSubmit={handleCreate} className="space-y-3">
          {formError && (
            <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-700 text-xs">
              {formError}
            </div>
          )}
          <div>
            <label className="block font-bold mb-1">OperationalPolicy UUID *</label>
            <input
              type="text"
              value={policyId}
              onChange={(e) => setPolicyId(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              required
            />
          </div>
          <div>
            <label className="block font-bold mb-1">{t('دلیل (حداقل ۱۰ کاراکتر) *', 'Reason (min 10 chars) *')}</label>
            <textarea
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={2}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              required
            />
          </div>
          <div>
            <label className="block font-bold mb-1">
              {t('کنترل‌های جبرانی (حداقل ۱۰ کاراکتر) *', 'Compensating Controls (min 10 chars) *')}
            </label>
            <textarea
              value={controls}
              onChange={(e) => setControls(e.target.value)}
              rows={2}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              required
            />
          </div>
          <div>
            <label className="block font-bold mb-1">{t('زمان انقضا *', 'Expires At *')}</label>
            <input
              type="datetime-local"
              value={expiresAt}
              onChange={(e) => setExpiresAt(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              required
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setCreateOpen(false)} className="px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] cursor-pointer">
              {t('انصراف', 'Cancel')}
            </button>
            <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">
              {t('ارسال درخواست', 'Submit')}
            </button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(pendingDecision)}
        onClose={() => setPendingDecision(null)}
        onConfirm={() => void handleConfirmDecision()}
        tone={pendingDecision?.decision === 'approve' ? 'emerald' : 'danger'}
        title={
          pendingDecision?.decision === 'approve'
            ? t('تایید مستقل استثنا', 'Confirm Exception Approval')
            : t('رد درخواست استثنا', 'Confirm Exception Rejection')
        }
        description={t(
          'تفکیک وظایف (SoD) توسط بکند بررسی می‌شود: درخواست‌دهنده نمی‌تواند درخواست خودش را تایید کند.',
          'Backend enforces separation of duties: requester cannot approve or reject their own exception.'
        )}
        confirmLabel={t('تایید', 'Confirm')}
        cancelLabel={t('انصراف', 'Cancel')}
      />

      <ConfirmDialog
        open={Boolean(pendingRevoke)}
        onClose={() => setPendingRevoke(null)}
        onConfirm={() => void handleConfirmRevoke()}
        tone="danger"
        title={t('لغو استثنای سیاست', 'Revoke Policy Exception')}
        description={t(
          'با لغو این استثنا، سیاست مجدداً بدون معافیت اعمال خواهد شد.',
          'Revoking this exception immediately removes the waiver record.'
        )}
        confirmLabel={t('لغو شود', 'Revoke')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
    </div>
  );
};
