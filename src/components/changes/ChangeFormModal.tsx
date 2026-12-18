/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { Modal } from '../ui/Modal';
import {
  listServiceEnvironments,
  type ApiEnvironmentSummary,
  type ApiServiceSummary,
} from '../../services/otelApiService';
import type { OrgMemberSummaryDto } from '../../services/incidentApiService';
import {
  CHANGE_STATUSES,
  CHANGE_TYPES,
  ChangeImpactApiError,
  ENVIRONMENT_TYPES,
  createChange,
  updateChange,
  type ChangeClientOptions,
  type ChangeCreatePayload,
  type ChangeDetailDto,
  type ChangeStatus,
  type ChangeType,
  type ChangeUpdatePayload,
  type EnvironmentTypeOption,
} from '../../services/changeImpactApiService';

interface AffectedServiceRow {
  key: string;
  service_id: string;
  environment_id: string;
}

interface ChangeFormModalProps {
  open: boolean;
  onClose: () => void;
  orgSlug: string;
  clientOptions: ChangeClientOptions;
  services: ApiServiceSummary[];
  members: OrgMemberSummaryDto[];
  initialChange?: ChangeDetailDto | null;
  onSaved: (saved: ChangeDetailDto, isEdit: boolean) => void;
}

function toLocalDateTimeInput(iso?: string | null): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`;
}

function fromLocalDateTimeInput(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const date = new Date(trimmed);
  if (Number.isNaN(date.getTime())) return null;
  return date.toISOString();
}

export const ChangeFormModal: React.FC<ChangeFormModalProps> = ({
  open,
  onClose,
  orgSlug,
  clientOptions,
  services,
  members,
  initialChange = null,
  onSaved,
}) => {
  const { t } = useUiPreferences();
  const isEdit = Boolean(initialChange);

  const [title, setTitle] = useState('');
  const [changeType, setChangeType] = useState<ChangeType>('deployment');
  const [status, setStatus] = useState<ChangeStatus>('completed');
  const [environmentType, setEnvironmentType] = useState<EnvironmentTypeOption>('');
  const [startedAt, setStartedAt] = useState('');
  const [completedAt, setCompletedAt] = useState('');
  const [rolledBackAt, setRolledBackAt] = useState('');
  const [initiatorMembershipId, setInitiatorMembershipId] = useState('');
  const [initiatorLabel, setInitiatorLabel] = useState('');
  const [releaseIdentifier, setReleaseIdentifier] = useState('');
  const [description, setDescription] = useState('');
  const [rollbackPlan, setRollbackPlan] = useState('');
  const [rollbackReference, setRollbackReference] = useState('');
  const [autoAnalyze, setAutoAnalyze] = useState(true);
  const [baselineWindow, setBaselineWindow] = useState(60);
  const [postWindow, setPostWindow] = useState(60);
  const [rows, setRows] = useState<AffectedServiceRow[]>([]);
  const [envsByService, setEnvsByService] = useState<Record<string, ApiEnvironmentSummary[]>>({});
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchedEnvServicesRef = useRef<Set<string>>(new Set());
  const wasOpenRef = useRef(false);

  const ensureEnvironmentsLoaded = useCallback(
    async (serviceId: string) => {
      if (!serviceId || fetchedEnvServicesRef.current.has(serviceId)) return;
      fetchedEnvServicesRef.current.add(serviceId);
      try {
        const list = await listServiceEnvironments(orgSlug, serviceId, clientOptions);
        setEnvsByService((prev) => ({ ...prev, [serviceId]: list }));
      } catch {
        // Allow retry later if needed; service-wide target remains selectable
        fetchedEnvServicesRef.current.delete(serviceId);
      }
    },
    [orgSlug, clientOptions]
  );

  useEffect(() => {
    fetchedEnvServicesRef.current.clear();
    setEnvsByService({});
  }, [orgSlug]);

  useEffect(() => {
    if (!open) {
      wasOpenRef.current = false;
      return;
    }
    if (wasOpenRef.current) return;
    wasOpenRef.current = true;
    setErrorMessage(null);
    if (initialChange) {
      setTitle(initialChange.title);
      setChangeType(initialChange.change_type);
      setStatus(initialChange.status);
      setEnvironmentType(initialChange.environment_type || '');
      setStartedAt(toLocalDateTimeInput(initialChange.started_at));
      setCompletedAt(toLocalDateTimeInput(initialChange.completed_at));
      setRolledBackAt(toLocalDateTimeInput(initialChange.rolled_back_at));
      setInitiatorMembershipId(initialChange.initiator_membership_id || '');
      setInitiatorLabel(initialChange.initiator_label || '');
      setReleaseIdentifier(initialChange.release_identifier || '');
      setDescription(initialChange.description || '');
      setRollbackPlan(initialChange.rollback_plan || '');
      setRollbackReference(initialChange.rollback_reference || '');
      const mapped = initialChange.affected_services.map((link, idx) => ({
        key: `${link.service_id}-${link.environment_id || 'all'}-${idx}`,
        service_id: link.service_id,
        environment_id: link.environment_id || '',
      }));
      setRows(
        mapped.length > 0
          ? mapped
          : [{ key: 'row-0', service_id: services[0]?.id || '', environment_id: '' }]
      );
      mapped.forEach((r) => {
        if (r.service_id) void ensureEnvironmentsLoaded(r.service_id);
      });
    } else {
      const now = new Date();
      setTitle('');
      setChangeType('deployment');
      setStatus('completed');
      setEnvironmentType('production');
      setStartedAt(toLocalDateTimeInput(now.toISOString()));
      setCompletedAt('');
      setRolledBackAt('');
      setInitiatorMembershipId('');
      setInitiatorLabel('');
      setReleaseIdentifier('');
      setDescription('');
      setRollbackPlan('');
      setRollbackReference('');
      setAutoAnalyze(true);
      setBaselineWindow(60);
      setPostWindow(60);
      const firstSvcId = services[0]?.id || '';
      setRows([{ key: 'row-0', service_id: firstSvcId, environment_id: '' }]);
      if (firstSvcId) void ensureEnvironmentsLoaded(firstSvcId);
    }
  }, [open, initialChange, services, ensureEnvironmentsLoaded]);

  const handleAddRow = () => {
    setRows((prev) => [
      ...prev,
      {
        key: `row-${Date.now()}-${prev.length}`,
        service_id: '',
        environment_id: '',
      },
    ]);
  };

  const handleRemoveRow = (key: string) => {
    setRows((prev) => (prev.length <= 1 ? prev : prev.filter((r) => r.key !== key)));
  };

  const handleRowServiceChange = (key: string, nextServiceId: string) => {
    setRows((prev) =>
      prev.map((r) => (r.key === key ? { ...r, service_id: nextServiceId, environment_id: '' } : r))
    );
    if (nextServiceId) {
      void ensureEnvironmentsLoaded(nextServiceId);
    }
  };

  const handleRowEnvChange = (key: string, nextEnvId: string) => {
    setRows((prev) =>
      prev.map((r) => (r.key === key ? { ...r, environment_id: nextEnvId } : r))
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);

    const trimmedTitle = title.trim();
    if (!trimmedTitle) {
      setErrorMessage(t('عنوان تغییر الزامی است.', 'Change title is required.'));
      return;
    }

    const startedIso = fromLocalDateTimeInput(startedAt);
    if (!startedIso) {
      setErrorMessage(t('زمان شروع تغییر معتبر نیست.', 'A valid started-at timestamp is required.'));
      return;
    }

    const completedIso = fromLocalDateTimeInput(completedAt);
    if (completedAt.trim() && !completedIso) {
      setErrorMessage(t('زمان پایان تغییر معتبر نیست.', 'Completed-at timestamp is invalid.'));
      return;
    }
    if (completedIso && new Date(completedIso).getTime() < new Date(startedIso).getTime()) {
      setErrorMessage(
        t('زمان پایان نمی‌تواند قبل از زمان شروع باشد.', 'Completed-at cannot be earlier than started-at.')
      );
      return;
    }

    const rolledBackIso = fromLocalDateTimeInput(rolledBackAt);
    if (rolledBackAt.trim() && !rolledBackIso) {
      setErrorMessage(t('زمان بازگردانی معتبر نیست.', 'Rolled-back-at timestamp is invalid.'));
      return;
    }
    if (rolledBackIso && new Date(rolledBackIso).getTime() < new Date(startedIso).getTime()) {
      setErrorMessage(
        t('زمان بازگردانی نمی‌تواند قبل از زمان شروع باشد.', 'Rolled-back-at cannot be earlier than started-at.')
      );
      return;
    }

    const validRows = rows.filter((r) => r.service_id.trim() !== '');
    if (validRows.length === 0) {
      setErrorMessage(
        t('حداقل یک سرویس تحت‌تأثیر را انتخاب کنید.', 'Select at least one affected service.')
      );
      return;
    }

    const seenPairs = new Set<string>();
    for (const row of validRows) {
      const pairKey = `${row.service_id}::${row.environment_id || 'ALL'}`;
      if (seenPairs.has(pairKey)) {
        setErrorMessage(
          t('ترکیب سرویس و محیط تکراری مجاز نیست.', 'Duplicate service/environment target rows are not allowed.')
        );
        return;
      }
      seenPairs.add(pairKey);
    }

    const affectedServices = validRows.map((row) => ({
      service_id: row.service_id,
      environment_id: row.environment_id ? row.environment_id : null,
    }));

    setSubmitting(true);
    try {
      if (isEdit && initialChange) {
        const payload: ChangeUpdatePayload = {
          title: trimmedTitle,
          description: description.trim(),
          change_type: changeType,
          status,
          environment_type: environmentType,
          started_at: startedIso,
          completed_at: completedIso,
          rolled_back_at: rolledBackIso,
          initiator_membership_id: initiatorMembershipId || null,
          initiator_label: initiatorLabel.trim(),
          release_identifier: releaseIdentifier.trim(),
          rollback_plan: rollbackPlan.trim(),
          rollback_reference: rollbackReference.trim(),
          affected_services: affectedServices,
        };
        const saved = await updateChange(orgSlug, initialChange.id, payload, clientOptions);
        onSaved(saved, true);
        onClose();
      } else {
        const payload: ChangeCreatePayload = {
          title: trimmedTitle,
          description: description.trim(),
          change_type: changeType,
          status,
          environment_type: environmentType,
          started_at: startedIso,
          completed_at: completedIso,
          rolled_back_at: rolledBackIso,
          initiator_membership_id: initiatorMembershipId || null,
          initiator_label: initiatorLabel.trim(),
          release_identifier: releaseIdentifier.trim(),
          rollback_plan: rollbackPlan.trim(),
          rollback_reference: rollbackReference.trim(),
          affected_services: affectedServices,
          auto_analyze: autoAnalyze,
          baseline_window_minutes: baselineWindow,
          post_window_minutes: postWindow,
        };
        const saved = await createChange(orgSlug, payload, clientOptions);
        onSaved(saved, false);
        onClose();
      }
    } catch (err) {
      if (err instanceof ChangeImpactApiError) {
        setErrorMessage(err.message);
      } else if (err instanceof Error) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage(t('ذخیره تغییر ناموفق بود.', 'Failed to save change event.'));
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      maxWidth="2xl"
      title={isEdit ? t('ویرایش رویداد تغییر', 'Edit Change Event') : t('ثبت رویداد تغییر جدید', 'Register Change Event')}
      subtitle={t(
        'استقرارها، تغییرات پیکربندی، مهاجرت‌های پایگاه‌داده یا نگهداری‌ها را برای مقایسه قطعی مبنا و پساتغییر ثبت کنید.',
        'Record deployments, configuration updates, database migrations, or maintenance for deterministic baseline vs. post-change comparison.'
      )}
      footer={
        <div className="flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            disabled={submitting}
            className="px-3.5 py-2 rounded-lg border border-[var(--border-subtle)] text-xs font-bold text-[var(--text-secondary)] cursor-pointer disabled:opacity-50"
          >
            {t('انصراف', 'Cancel')}
          </button>
          <button
            type="submit"
            form="change-event-form"
            disabled={submitting}
            className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
          >
            {submitting
              ? t('در حال ذخیره...', 'Saving...')
              : isEdit
              ? t('ذخیره تغییرات', 'Save Changes')
              : t('ثبت تغییر', 'Register Change')}
          </button>
        </div>
      }
    >
      <form id="change-event-form" onSubmit={handleSubmit} className="space-y-4 text-xs">
        {errorMessage && (
          <div
            role="alert"
            className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/35 text-rose-700 dark:text-rose-300 font-semibold"
          >
            {errorMessage}
          </div>
        )}

        <label className="block space-y-1">
          <span className="font-bold text-[var(--text-primary)]">
            {t('عنوان تغییر *', 'Change Title *')}
          </span>
          <input
            type="text"
            required
            maxLength={200}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder={t('مثلاً: استقرار Checkout API نسخه v2.14.0', 'e.g., Deploy Checkout API v2.14.0')}
            className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
        </label>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <label className="block space-y-1">
            <span className="font-bold">{t('نوع تغییر *', 'Change Type *')}</span>
            <select
              value={changeType}
              onChange={(e) => setChangeType(e.target.value as ChangeType)}
              className="w-full px-2.5 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              {CHANGE_TYPES.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {t(opt.fa, opt.en)}
                </option>
              ))}
            </select>
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('وضعیت', 'Status')}</span>
            <select
              value={status}
              onChange={(e) => setStatus(e.target.value as ChangeStatus)}
              className="w-full px-2.5 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              {CHANGE_STATUSES.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {t(opt.fa, opt.en)}
                </option>
              ))}
            </select>
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('نوع محیط', 'Environment Type')}</span>
            <select
              value={environmentType}
              onChange={(e) => setEnvironmentType(e.target.value as EnvironmentTypeOption)}
              className="w-full px-2.5 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              {ENVIRONMENT_TYPES.map((opt) => (
                <option key={opt.value || 'all'} value={opt.value}>
                  {t(opt.fa, opt.en)}
                </option>
              ))}
            </select>
          </label>
        </div>

        {/* Affected Services Builder */}
        <div className="space-y-2 p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
          <div className="flex items-center justify-between gap-2">
            <span className="font-bold text-[var(--text-primary)]">
              {t('سرویس‌های تحت‌تأثیر *', 'Affected Services *')}
            </span>
            <button
              type="button"
              onClick={handleAddRow}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-[11px] font-bold cursor-pointer"
            >
              <Plus className="w-3 h-3" />
              {t('افزودن سرویس', 'Add Service')}
            </button>
          </div>
          {services.length === 0 ? (
            <p className="text-[11px] text-amber-700 dark:text-amber-300">
              {t(
                'هیچ سرویس قابل مشاهده‌ای بارگذاری نشد. ابتدا دسترسی سرویس‌ها را بررسی کنید.',
                'No visible services were loaded. Ensure you have access to at least one service.'
              )}
            </p>
          ) : (
            <div className="space-y-2">
              {rows.map((row, idx) => {
                const envOptions = row.service_id ? envsByService[row.service_id] || [] : [];
                return (
                  <div key={row.key} className="grid grid-cols-1 sm:grid-cols-[1fr_1fr_auto] gap-2 items-center">
                    <select
                      aria-label={t(`سرویس ${idx + 1}`, `Affected service ${idx + 1}`)}
                      value={row.service_id}
                      onChange={(e) => handleRowServiceChange(row.key, e.target.value)}
                      className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                    >
                      <option value="">{t('انتخاب سرویس...', 'Select service...')}</option>
                      {services.map((svc) => (
                        <option key={svc.id} value={svc.id}>
                          {svc.name} ({svc.slug})
                        </option>
                      ))}
                    </select>
                    <select
                      aria-label={t(`محیط ${idx + 1}`, `Environment ${idx + 1}`)}
                      value={row.environment_id}
                      onChange={(e) => handleRowEnvChange(row.key, e.target.value)}
                      disabled={!row.service_id}
                      className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] disabled:opacity-50"
                    >
                      <option value="">{t('کل سرویس (همه محیط‌ها)', 'Service-wide (optional)')}</option>
                      {envOptions.map((env) => (
                        <option key={env.id} value={env.id}>
                          {env.name} ({env.environment_type})
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      aria-label={t('حذف ردیف سرویس', 'Remove service row')}
                      onClick={() => handleRemoveRow(row.key)}
                      disabled={rows.length <= 1}
                      className="p-1.5 rounded-lg border border-[var(--border-subtle)] text-[var(--text-muted)] hover:text-rose-600 disabled:opacity-35 cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Timestamps */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <label className="block space-y-1">
            <span className="font-bold">{t('زمان شروع *', 'Started At *')}</span>
            <input
              type="datetime-local"
              required
              value={startedAt}
              onChange={(e) => setStartedAt(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('زمان پایان (اختیاری)', 'Completed At')}</span>
            <input
              type="datetime-local"
              value={completedAt}
              onChange={(e) => setCompletedAt(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('زمان بازگردانی', 'Rolled Back At')}</span>
            <input
              type="datetime-local"
              value={rolledBackAt}
              onChange={(e) => setRolledBackAt(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
        </div>

        {/* Initiator & Release */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <label className="block space-y-1">
            <span className="font-bold">{t('آغازگر (عضو سازمان)', 'Initiator (Member)')}</span>
            <select
              value={initiatorMembershipId}
              onChange={(e) => setInitiatorMembershipId(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              <option value="">{t('نامشخص / پیش‌فرض', 'Unassigned')}</option>
              {members.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.email}
                </option>
              ))}
            </select>
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('برچسب آغازگر خارجی', 'External Initiator Label')}</span>
            <input
              type="text"
              maxLength={160}
              value={initiatorLabel}
              onChange={(e) => setInitiatorLabel(e.target.value)}
              placeholder={t('مثلاً: GitHub Actions #418', 'e.g., CI Pipeline #418')}
              className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('شناسه انتشار / تگ', 'Release Identifier')}</span>
            <input
              type="text"
              maxLength={128}
              value={releaseIdentifier}
              onChange={(e) => setReleaseIdentifier(e.target.value)}
              placeholder="v2.14.0"
              className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
        </div>

        <label className="block space-y-1">
          <span className="font-bold">{t('توضیحات', 'Description')}</span>
          <textarea
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
        </label>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="block space-y-1">
            <span className="font-bold">{t('طرح بازگردانی (Rollback Plan)', 'Rollback Plan')}</span>
            <textarea
              rows={2}
              value={rollbackPlan}
              onChange={(e) => setRollbackPlan(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('مرجع بازگردانی', 'Rollback Reference')}</span>
            <input
              type="text"
              maxLength={160}
              value={rollbackReference}
              onChange={(e) => setRollbackReference(e.target.value)}
              placeholder="v2.13.4"
              className="w-full px-2.5 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
        </div>

        {!isEdit && (
          <div className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-wrap items-center gap-4">
            <label className="inline-flex items-center gap-2 font-bold cursor-pointer">
              <input
                type="checkbox"
                checked={autoAnalyze}
                onChange={(e) => setAutoAnalyze(e.target.checked)}
              />
              {t('اجرای خودکار تحلیل اثر پس از ثبت', 'Run impact analysis automatically on register')}
            </label>
            {autoAnalyze && (
              <div className="flex items-center gap-3">
                <label className="inline-flex items-center gap-1.5">
                  <span className="text-[11px] text-[var(--text-secondary)]">{t('مبنا (دقیقه)', 'Baseline (m)')}</span>
                  <input
                    type="number"
                    min={5}
                    max={10080}
                    value={baselineWindow}
                    onChange={(e) => setBaselineWindow(Math.max(5, Math.min(10080, Number(e.target.value) || 60)))}
                    className="w-20 px-2 py-1 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono"
                  />
                </label>
                <label className="inline-flex items-center gap-1.5">
                  <span className="text-[11px] text-[var(--text-secondary)]">{t('پساتغییر (دقیقه)', 'Post (m)')}</span>
                  <input
                    type="number"
                    min={5}
                    max={10080}
                    value={postWindow}
                    onChange={(e) => setPostWindow(Math.max(5, Math.min(10080, Number(e.target.value) || 60)))}
                    className="w-20 px-2 py-1 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono"
                  />
                </label>
              </div>
            )}
          </div>
        )}
      </form>
    </Modal>
  );
};
