/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { Info } from 'lucide-react';

interface DemoNoticeProps {
  text: string;
  compact?: boolean;
}

export const DemoNotice: React.FC<DemoNoticeProps> = ({ text, compact = false }) => {
  return (
    <div
      className={`rounded-xl border border-amber-500/30 bg-amber-500/10 text-amber-900 dark:text-amber-200 flex items-start gap-2.5 ${
        compact ? 'px-3 py-2 text-[11px]' : 'px-4 py-3 text-xs'
      }`}
    >
      <Info className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
      <span className="leading-relaxed">{text}</span>
    </div>
  );
};
