/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { ArrowRight, GitBranch, Layers } from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { StatusBadge, type BadgeTone } from '../ui/StatusBadge';
import type {
  DependencyEdgeDto,
  DependencyNodeDto,
} from '../../services/changeImpactApiService';

interface ChangeDependencyGraphProps {
  directServices: DependencyNodeDto[];
  dependentServices: DependencyNodeDto[];
  upstreamServices: DependencyNodeDto[];
  edges: DependencyEdgeDto[];
}

function healthTone(status: string): BadgeTone {
  switch (status) {
    case 'healthy':
      return 'success';
    case 'warning':
    case 'degraded':
      return 'warning';
    case 'critical':
    case 'down':
    case 'unhealthy':
      return 'critical';
    default:
      return 'neutral';
  }
}

function dependencyTypeTone(depType?: string): BadgeTone {
  switch (depType) {
    case 'hard':
      return 'critical';
    case 'soft':
      return 'warning';
    case 'async':
      return 'info';
    default:
      return 'neutral';
  }
}

const ServiceNodeCard: React.FC<{
  node: DependencyNodeDto;
  accent: 'upstream' | 'direct' | 'dependent';
  t: (fa: string, en: string) => string;
}> = ({ node, accent, t }) => {
  const borderClass =
    accent === 'direct'
      ? 'border-emerald-500/50 bg-emerald-500/5'
      : accent === 'dependent'
      ? 'border-amber-500/35 bg-[var(--bg-surface)]'
      : 'border-[var(--border-subtle)] bg-[var(--bg-surface)]';

  return (
    <div className={`p-3 rounded-xl border ${borderClass} space-y-2`}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-xs font-extrabold text-[var(--text-primary)] truncate">{node.name}</p>
          <p className="text-[11px] font-mono text-[var(--text-muted)] truncate" dir="ltr">
            {node.slug}
          </p>
        </div>
        <StatusBadge
          label={node.health_status || 'unknown'}
          tone={healthTone(node.health_status)}
          dot
          mono
        />
      </div>
      <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-[var(--text-secondary)]">
        <span className="px-1.5 py-0.5 rounded bg-[var(--bg-panel)] border border-[var(--border-subtle)] font-mono">
          {node.service_type}
        </span>
        {node.hop_depth > 0 && (
          <span className="px-1.5 py-0.5 rounded bg-[var(--bg-panel)] border border-[var(--border-subtle)] font-mono">
            {t(`گام ${node.hop_depth}`, `hop ${node.hop_depth}`)}
          </span>
        )}
        {node.dependency_type && (
          <StatusBadge
            label={node.dependency_type}
            tone={dependencyTypeTone(node.dependency_type)}
            mono
          />
        )}
        {node.protocol && (
          <span className="font-mono text-[var(--text-muted)]" dir="ltr">
            {node.protocol}
          </span>
        )}
      </div>
    </div>
  );
};

export const ChangeDependencyGraph: React.FC<ChangeDependencyGraphProps> = ({
  directServices,
  dependentServices,
  upstreamServices,
  edges,
}) => {
  const { t } = useUiPreferences();
  const hasAny =
    directServices.length > 0 ||
    dependentServices.length > 0 ||
    upstreamServices.length > 0;

  // Group downstream dependents by hop depth
  const dependentsByHop = dependentServices.reduce<Record<number, DependencyNodeDto[]>>(
    (acc, node) => {
      const hop = node.hop_depth || 1;
      if (!acc[hop]) acc[hop] = [];
      acc[hop].push(node);
      return acc;
    },
    {}
  );
  const hopLevels = Object.keys(dependentsByHop)
    .map(Number)
    .sort((a, b) => a - b);

  return (
    <section
      aria-label={t('گراف وابستگی سرویس‌های تغییر', 'Change Dependency Impact Graph')}
      className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 sm:p-5 space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <GitBranch className="w-4 h-4 text-emerald-600 shrink-0" />
          <h3 className="text-sm font-extrabold text-[var(--text-primary)]">
            {t('گراف وابستگی‌های قابل مشاهده (بالادست / هدف / پایین‌دست)', 'Visible Dependency Scope (Upstream / Target / Downstream)')}
          </h3>
        </div>
        <span className="text-[11px] font-mono text-[var(--text-muted)]">
          {t(
            `${upstreamServices.length} بالادست · ${directServices.length} مستقیم · ${dependentServices.length} وابسته`,
            `${upstreamServices.length} upstream · ${directServices.length} direct · ${dependentServices.length} dependent`
          )}
        </span>
      </div>

      {!hasAny ? (
        <div className="rounded-xl border border-dashed border-[var(--border-strong)] p-6 text-center text-xs text-[var(--text-secondary)]">
          {t(
            'هیچ سرویس یا یال وابستگی قابل مشاهده‌ای در محدوده دسترسی فعلی برای این اسنپ‌شات ثبت نشده است.',
            'No visible services or dependency edges were recorded for this snapshot within your current RBAC scope.'
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
          {/* Upstream dependencies */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between text-[11px] font-bold uppercase tracking-wider text-[var(--text-muted)] pb-1 border-b border-[var(--border-subtle)]">
              <span>{t('وابستگی‌های بالادست (ارائه‌دهنده)', 'Upstream Dependencies')}</span>
              <span className="font-mono">{upstreamServices.length}</span>
            </div>
            {upstreamServices.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)] py-3">
                {t('وابستگی بالادستی ثبت یا مشاهده نشد.', 'No upstream dependencies mapped.')}
              </p>
            ) : (
              <div className="space-y-2">
                {upstreamServices.map((node) => (
                  <ServiceNodeCard key={node.service_id} node={node} accent="upstream" t={t} />
                ))}
              </div>
            )}
          </div>

          {/* Directly affected targets */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between text-[11px] font-bold uppercase tracking-wider text-emerald-700 dark:text-emerald-400 pb-1 border-b border-emerald-500/30">
              <span>{t('سرویس‌های هدف مستقیم تغییر', 'Directly Affected Target(s)')}</span>
              <span className="font-mono">{directServices.length}</span>
            </div>
            {directServices.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)] py-3">
                {t('سرویس مستقیمی در دسترس نیست.', 'No directly affected services visible.')}
              </p>
            ) : (
              <div className="space-y-2">
                {directServices.map((node) => (
                  <ServiceNodeCard key={node.service_id} node={node} accent="direct" t={t} />
                ))}
              </div>
            )}
          </div>

          {/* Downstream dependents grouped by hop */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between text-[11px] font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400 pb-1 border-b border-amber-500/30">
              <span>{t('مصرف‌کنندگان پایین‌دست (شعاع اثر بالقوه)', 'Downstream Dependents')}</span>
              <span className="font-mono">{dependentServices.length}</span>
            </div>
            {dependentServices.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)] py-3">
                {t('سرویس وابسته پایین‌دستی ثبت یا مشاهده نشد.', 'No downstream dependents mapped.')}
              </p>
            ) : (
              <div className="space-y-3">
                {hopLevels.map((hop) => (
                  <div key={hop} className="space-y-2">
                    <p className="text-[10px] font-bold text-[var(--text-muted)] flex items-center gap-1">
                      <Layers className="w-3 h-3" />
                      {hop === 1
                        ? t('گام ۱ (وابسته مستقیم)', 'Hop 1 (Direct Dependent)')
                        : t(`گام ${hop} (وابسته غیرمستقیم)`, `Hop ${hop} (Transitive Dependent)`)}
                    </p>
                    {dependentsByHop[hop].map((node) => (
                      <ServiceNodeCard
                        key={node.service_id}
                        node={node}
                        accent="dependent"
                        t={t}
                      />
                    ))}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Directional dependency edges list */}
      {edges.length > 0 && (
        <div className="pt-3 border-t border-[var(--border-subtle)] space-y-2">
          <p className="text-[11px] font-bold text-[var(--text-secondary)]">
            {t('یال‌های جهت‌دار (مصرف‌کننده ← وابسته به ارائه‌دهنده)', 'Directional Edges (Consumer depends on Provider)')}
          </p>
          <ul className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[11px]">
            {edges.map((edge) => (
              <li
                key={edge.id}
                className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <span className="inline-flex items-center gap-1.5 font-mono text-[var(--text-primary)] min-w-0" dir="ltr">
                  <span className="truncate">{edge.source_service_slug}</span>
                  <ArrowRight className="w-3 h-3 text-[var(--text-muted)] shrink-0" />
                  <span className="truncate">{edge.target_service_slug}</span>
                </span>
                <span className="inline-flex items-center gap-1.5 shrink-0">
                  <StatusBadge
                    label={edge.dependency_type}
                    tone={dependencyTypeTone(edge.dependency_type)}
                    mono
                  />
                  {edge.protocol && (
                    <span className="font-mono text-[10px] text-[var(--text-muted)]" dir="ltr">
                      {edge.protocol}
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
};
