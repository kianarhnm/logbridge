/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { createContext, useContext, useEffect, useState } from 'react';
import { Language, Theme } from '../types';
import { STORAGE_KEYS } from '../services/storageService';

export interface ToastItem {
  id: string;
  title: string;
  tone: 'info' | 'success' | 'warning' | 'error';
}

interface UiPreferencesContextValue {
  language: Language;
  lang: Language;
  setLanguage: (lang: Language) => void;
  toggleLanguage: () => void;
  theme: Theme;
  setTheme: (theme: Theme) => void;
  toggleTheme: () => void;
  t: (fa: string, en: string) => string;
  toasts: ToastItem[];
  pushToast: (title: string, tone?: ToastItem['tone']) => void;
  dismissToast: (id: string) => void;
}

const UiPreferencesContext = createContext<UiPreferencesContextValue | undefined>(undefined);

export const UiPreferencesProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [language, setLanguageState] = useState<Language>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEYS.LANG);
      return saved === 'en' ? 'en' : 'fa';
    } catch {
      return 'fa';
    }
  });

  const [theme, setThemeState] = useState<Theme>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEYS.THEME);
      return saved === 'dark' ? 'dark' : 'light';
    } catch {
      return 'light';
    }
  });

  const [toasts, setToasts] = useState<ToastItem[]>([]);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEYS.LANG, language);
    } catch {
      // ignore storage quota
    }
    document.documentElement.setAttribute('lang', language);
    document.documentElement.setAttribute('dir', language === 'fa' ? 'rtl' : 'ltr');
  }, [language]);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEYS.THEME, theme);
    } catch {
      // ignore
    }
    if (theme === 'dark') {
      document.documentElement.classList.add('dark');
    } else {
      document.documentElement.classList.remove('dark');
    }
  }, [theme]);

  const setLanguage = (lang: Language) => setLanguageState(lang);
  const toggleLanguage = () => setLanguageState((prev) => (prev === 'fa' ? 'en' : 'fa'));
  const setTheme = (nextTheme: Theme) => setThemeState(nextTheme);
  const toggleTheme = () => setThemeState((prev) => (prev === 'light' ? 'dark' : 'light'));

  const t = (fa: string, en: string) => (language === 'fa' ? fa : en);

  const dismissToast = (id: string) => {
    setToasts((prev) => prev.filter((item) => item.id !== id));
  };

  const pushToast = (title: string, tone: ToastItem['tone'] = 'info') => {
    const id = `toast-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    setToasts((prev) => [...prev.slice(-3), { id, title, tone }]);
    setTimeout(() => dismissToast(id), 4200);
  };

  return (
    <UiPreferencesContext.Provider
      value={{
        language,
        lang: language,
        setLanguage,
        toggleLanguage,
        theme,
        setTheme,
        toggleTheme,
        t,
        toasts,
        pushToast,
        dismissToast,
      }}
    >
      {children}
      {toasts.length > 0 && (
        <div
          aria-live="polite"
          className="fixed bottom-4 end-4 z-[90] flex flex-col gap-2 max-w-sm w-full pointer-events-none px-4 sm:px-0"
        >
          {toasts.map((toast) => {
            const toneClass =
              toast.tone === 'success'
                ? 'border-emerald-500/50 bg-[var(--bg-elevated)] text-[var(--text-primary)]'
                : toast.tone === 'warning'
                ? 'border-amber-500/50 bg-[var(--bg-elevated)] text-[var(--text-primary)]'
                : toast.tone === 'error'
                ? 'border-rose-500/50 bg-[var(--bg-elevated)] text-[var(--text-primary)]'
                : 'border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-primary)]';
            return (
              <div
                key={toast.id}
                className={`pointer-events-auto px-4 py-3 rounded-xl border shadow-lg text-xs font-medium flex items-center justify-between gap-3 animate-fadeIn ${toneClass}`}
              >
                <span>{toast.title}</span>
                <button
                  onClick={() => dismissToast(toast.id)}
                  className="text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer text-xs font-bold"
                  aria-label="Dismiss notification"
                >
                  ×
                </button>
              </div>
            );
          })}
        </div>
      )}
    </UiPreferencesContext.Provider>
  );
};

export function useUiPreferences() {
  const ctx = useContext(UiPreferencesContext);
  if (!ctx) throw new Error('useUiPreferences must be used within UiPreferencesProvider');
  return ctx;
}
