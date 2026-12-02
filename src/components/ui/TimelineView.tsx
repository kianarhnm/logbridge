/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { IncidentTimelineEvent } from '../../types';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { Clock } from 'lucide-react';

interface TimelineViewProps {
  events: IncidentTimelineEvent[];
}

export const TimelineView: React.FC<TimelineViewProps> = ({ events }) => {
  const { lang } = useUiPreferences();

  return (
    <div className="space-y-3">
      {events.map((ev, idx) => (
        <div
          key={ev.id || idx}
          className="relative ps-6 pb-3 border-s-2 border-[var(--border-subtle)] last:border-s-transparent"
        >
          <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 absolute -start-[6px] top-1 ring-4 ring-[var(--bg-card)]" />
          <div className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <span className="text-xs font-bold text-[var(--text-primary)]">{ev.title[lang]}</span>
              <span className="text-[10px] font-mono text-[var(--text-muted)] flex items-center gap-1">
                <Clock className="w-3 h-3" />
                {ev.time}
              </span>
            </div>
            {ev.detail && (
              <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{ev.detail[lang]}</p>
            )}
            <span className="text-[10px] font-mono text-emerald-600 dark:text-emerald-400 block">
              {ev.actor}
            </span>
          </div>
        </div>
      ))}
    </div>
  );
};
