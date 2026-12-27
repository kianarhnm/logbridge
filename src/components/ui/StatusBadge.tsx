/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';

export type BadgeTone =
  | 'neutral'
  | 'success'
  | 'warning'
  | 'critical'
  | 'info'
  | 'purple';

interface StatusBadgeProps {
  label: string;
  tone?: BadgeTone;
  dot?: boolean;
  mono?: boolean;
  title?: string;
}

const TONE_MAP: Record<BadgeTone, string> = {
  neutral: 'bg-[var(--bg-panel)] text-[var(--text-secondary)] border-[var(--border-subtle)]',
  success: 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border-emerald-500/30',
  warning: 'bg-amber-500/12 text-amber-800 dark:text-amber-300 border-amber-500/30',
  critical: 'bg-rose-500/12 text-rose-700 dark:text-rose-300 border-rose-500/30',
  info: 'bg-sky-500/12 text-sky-700 dark:text-sky-300 border-sky-500/30',
  purple: 'bg-violet-500/12 text-violet-700 dark:text-violet-300 border-violet-500/30',
};

const DOT_MAP: Record<BadgeTone, string> = {
  neutral: 'bg-[var(--text-muted)]',
  success: 'bg-emerald-500',
  warning: 'bg-amber-500',
  critical: 'bg-rose-500',
  info: 'bg-sky-500',
  purple: 'bg-violet-500',
};

export function toneFromSeverity(sev: string): BadgeTone {
  switch (sev.toLowerCase()) {
    case 'critical':
    case 'p1':
    case 'rejected':
    case 'suspended':
    case 'invalidated':
      return 'critical';
    case 'high':
    case 'warning':
    case 'p2':
    case 'degraded_demo':
    case 'awaiting_approval':
    case 'pending':
    case 'changes_requested':
      return 'warning';
    case 'healthy':
    case 'verified':
    case 'approved':
    case 'resolved':
    case 'connected_demo':
    case 'accepted':
    case 'active':
    case 'settled_demo':
      return 'success';
    case 'investigating':
    case 'acknowledged':
    case 'in_collaboration':
    case 'awaiting_external':
    case 'proposals_received':
    case 'info':
      return 'info';
    default:
      return 'neutral';
  }
}

export const StatusBadge: React.FC<StatusBadgeProps> = ({
  label,
  tone = 'neutral',
  dot = false,
  mono = false,
  title,
}) => {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-lg border text-[11px] font-semibold whitespace-nowrap tabular-nums ${
        TONE_MAP[tone]
      } ${mono ? 'font-mono' : ''}`}
    >
      {dot && <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${DOT_MAP[tone]}`} />}
      <span>{label}</span>
    </span>
  );
};
