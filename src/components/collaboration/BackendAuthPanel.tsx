/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { KeyRound, LogOut } from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import {
  loginWithBackendCredentials,
  logoutBackendSession,
} from '../../services/incidentApiService';

interface BackendAuthPanelProps {
  onAuthenticated?: () => void;
  compact?: boolean;
}

export const BackendAuthPanel: React.FC<BackendAuthPanelProps> = ({
  onAuthenticated,
  compact = false,
}) => {
  const { t, pushToast } = useUiPreferences();
  const {
    apiBearerToken,
    setApiBearerToken,
    backendUser,
    syncBackendSession,
  } = useAuthSession();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [manualTokenVisible, setManualTokenVisible] = useState(false);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    if (!email.trim() || !password) {
      setAuthError(
        t('ایمیل و رمز عبور حساب بکند الزامی است.', 'Backend email and password are required.')
      );
      return;
    }
    setBusy(true);
    try {
      const res = await loginWithBackendCredentials({
        email: email.trim(),
        password,
      });
      await syncBackendSession(res.access, res.user);
      setPassword('');
      pushToast(
        t(`احراز هویت بکند برای ${res.user.email} انجام شد.`, `Authenticated backend session for ${res.user.email}.`),
        'success'
      );
      onAuthenticated?.();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setAuthError(msg);
    } finally {
      setBusy(false);
    }
  };

  const handleBackendSignOut = async () => {
    setBusy(true);
    try {
      await logoutBackendSession({ bearerToken: apiBearerToken.trim() || undefined });
    } catch {
      // Ignore logout transport errors when clearing in-memory token
    } finally {
      setApiBearerToken('');
      setBusy(false);
      pushToast(t('توکن بکند از حافظه موقت پاک شد.', 'Cleared in-memory backend token.'), 'info');
    }
  };

  return (
    <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <KeyRound className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
          <span className="font-bold text-[var(--text-primary)]">
            {t('احراز هویت بکند (توکن JWT صرفاً در حافظه)', 'Backend Session Authentication (Memory-Only JWT)')}
          </span>
          {apiBearerToken.trim() ? (
            <span className="font-mono text-[11px] font-bold text-emerald-700 dark:text-emerald-300">
              {backendUser?.email
                ? t(`· متصل (${backendUser.email})`, `· Connected (${backendUser.email})`)
                : t('· متصل', '· Bearer Active')}
            </span>
          ) : (
            <span className="font-mono text-[11px] text-[var(--text-muted)]">
              {t('· در انتظار ورود', '· Unauthenticated')}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setManualTokenVisible((v) => !v)}
            className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold whitespace-nowrap shrink-0 cursor-pointer"
          >
            {manualTokenVisible
              ? t('مخفی‌سازی ورودی توکن', 'Hide Token Field')
              : t('وارد کردن مستقیم توکن', 'Paste Token')}
          </button>
          {apiBearerToken.trim() && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleBackendSignOut()}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] text-rose-700 dark:text-rose-300 font-semibold whitespace-nowrap shrink-0 cursor-pointer"
            >
              <LogOut className="w-3.5 h-3.5" />
              <span>{t('خروج بکند', 'Clear Session')}</span>
            </button>
          )}
        </div>
      </div>

      {(!compact || !apiBearerToken.trim()) && (
        <form onSubmit={handleLogin} className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-center">
          <input
            aria-label={t('ایمیل حساب بکند', 'Backend account email')}
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder={t('ایمیل کاربر بکند', 'Backend user email')}
            className="sm:col-span-5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
          <input
            aria-label={t('رمز عبور حساب بکند', 'Backend account password')}
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder={t('رمز عبور', 'Password')}
            className="sm:col-span-4 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
          <button
            type="submit"
            disabled={busy}
            className="sm:col-span-3 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
          >
            {busy ? t('در حال ورود...', 'Signing in...') : t('ورود به بکند', 'Sign in to Backend')}
          </button>
        </form>
      )}

      {manualTokenVisible && (
        <div className="flex items-center gap-2">
          <input
            aria-label={t('توکن Bearer JWT', 'Bearer JWT token')}
            type="password"
            value={apiBearerToken}
            onChange={(e) => setApiBearerToken(e.target.value)}
            placeholder="Bearer JWT token (stored in memory only)"
            className="flex-1 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
          />
          <button
            type="button"
            onClick={() => onAuthenticated?.()}
            className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer"
          >
            {t('اعمال', 'Apply')}
          </button>
        </div>
      )}

      {authError && (
        <p role="alert" className="text-[11px] font-semibold text-rose-700 dark:text-rose-300">
          {authError}
        </p>
      )}
    </div>
  );
};
