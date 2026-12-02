/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { Globe, Moon, Sun } from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';

export const ThemeLangControls: React.FC = () => {
  const { lang, toggleLanguage, theme, toggleTheme, t } = useUiPreferences();

  return (
    <div className="flex items-center gap-1.5">
      <button
        type="button"
        onClick={toggleLanguage}
        className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500/60 text-xs font-bold text-[var(--text-primary)] transition cursor-pointer"
        title={t('تغییر زبان به انگلیسی', 'Switch language to Persian')}
      >
        <Globe className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
        <span className="font-mono uppercase">{lang === 'fa' ? 'EN' : 'FA'}</span>
      </button>

      <button
        type="button"
        onClick={toggleTheme}
        className="p-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500/60 text-[var(--text-primary)] transition cursor-pointer"
        title={theme === 'dark' ? t('حالت روشن', 'Light theme') : t('حالت تاریک', 'Dark theme')}
        aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
      >
        {theme === 'dark' ? (
          <Sun className="w-4 h-4 text-amber-400" />
        ) : (
          <Moon className="w-4 h-4 text-neutral-700" />
        )}
      </button>
    </div>
  );
};
