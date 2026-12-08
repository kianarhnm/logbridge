/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { KeyRound, ShieldAlert } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { loginWithBackendCredentials } from '../../services/authApiService';

export const DataModeToggle: React.FC<{
  mode: 'demo' | 'api';
  onChange: (next: 'demo' | 'api') => void;
}> = ({ mode, onChange }) => {
  const { t } = useUiPreferences();
  return (
    <div className="inline-flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
      <button
        type="button"
        onClick={() => onChange('api')}
        className={`px-3 py-1 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer ${
          mode === 'api' ? 'bg-emerald-600 text-white' : 'text-[var(--text-secondary)]'
        }`}
      >
        {t('API زنده بکند', 'Live Backend API')}
      </button>
      <button
        type="button"
        onClick={() => onChange('demo')}
        className={`px-3 py-1 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer ${
          mode === 'demo' ? 'bg-emerald-600 text-white' : 'text-[var(--text-secondary)]'
        }`}
      >
        {t('دموی تعاملی', 'Demo Sandbox')}
      </button>
    </div>
  );
};

interface LiveBackendErrorGateProps {
  errorStatus: number | null;
  errorMessage: string | null;
  onAuthenticated?: () => void;
  onRetry?: () => void;
  onSwitchToDemo?: () => void;
}

export const LiveBackendErrorGate: React.FC<LiveBackendErrorGateProps> = ({
  errorStatus,
  errorMessage,
  onAuthenticated,
  onRetry,
  onSwitchToDemo,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { setApiBearerToken } = useAuthSession();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [loginError, setLoginError] = useState<string | null>(null);

  if (!errorMessage) return null;

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !password) return;
    setBusy(true);
    setLoginError(null);
    try {
      const res = await loginWithBackendCredentials({
        email: email.trim(),
        password,
      });
      if (res.access) {
        setApiBearerToken(res.access);
      }
      setPassword('');
      pushToast(t('احراز هویت بکند انجام شد.', 'Authenticated with live backend.'), 'success');
      onAuthenticated?.();
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : 'Authentication failed.');
    } finally {
      setBusy(false);
    }
  };

  if (errorStatus === 401) {
    return (
      <div className="p-6 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 max-w-lg">
        <div className="flex items-start gap-3">
          <KeyRound className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
          <div className="space-y-1">
            <h3 className="text-sm font-extrabold">
              {t('احراز هویت برای API زنده بکند لازم است', 'Backend Sign-In Required')}
            </h3>
            <p className="text-xs text-[var(--text-secondary)]">
              {t(
                'برای مشاهده و مدیریت داده‌های واقعی بکند، با حساب LogBridge خود وارد شوید. هیچ داده نمایشی به صورت خودکار جایگزین نمی‌شود.',
                'Sign in with your verified backend account to load live data. No demo data is substituted silently.'
              )}
            </p>
          </div>
        </div>

        <form onSubmit={handleLogin} className="space-y-3 text-xs">
          <label className="block space-y-1">
            <span className="font-bold">{t('ایمیل حساب', 'Account Email')}</span>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="operator@company.com"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('گذرواژه', 'Password')}</span>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
          {loginError && (
            <p className="text-rose-600 dark:text-rose-400 font-semibold">{loginError}</p>
          )}
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <button
              type="submit"
              disabled={busy}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold whitespace-nowrap cursor-pointer disabled:opacity-50"
            >
              {busy ? t('در حال ورود...', 'Signing in...') : t('ورود به بکند', 'Sign In')}
            </button>
            {onSwitchToDemo && (
              <button
                type="button"
                onClick={onSwitchToDemo}
                className="px-3 py-2 rounded-lg border border-[var(--border-subtle)] text-[var(--text-secondary)] font-bold whitespace-nowrap cursor-pointer"
              >
                {t('رفتن به دموی تعاملی', 'Switch to Demo Sandbox')}
              </button>
            )}
          </div>
        </form>
      </div>
    );
  }

  return (
    <div
      role="alert"
      className="p-5 rounded-xl bg-rose-500/5 border border-rose-500/35 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs"
    >
      <div className="flex items-start gap-2.5">
        <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
        <div className="space-y-0.5">
          <p className="font-bold text-rose-700 dark:text-rose-300">
            {errorStatus === 403
              ? t('دسترسی توسط RBAC سازمان رد شد', 'Access Denied by Organization RBAC (403)')
              : errorStatus === 404
              ? t('سازمان یا منبع در بکند یافت نشد (404)', 'Organization or Resource Not Found (404)')
              : t('خطا در دریافت داده از بکند', 'Live Backend Request Failed')}
          </p>
          <p className="text-[var(--text-secondary)]">{errorMessage}</p>
        </div>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold whitespace-nowrap cursor-pointer"
          >
            {t('تلاش مجدد', 'Retry')}
          </button>
        )}
        {onSwitchToDemo && (
          <button
            type="button"
            onClick={onSwitchToDemo}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] text-[var(--text-secondary)] font-bold whitespace-nowrap cursor-pointer"
          >
            {t('دموی تعاملی', 'Demo Sandbox')}
          </button>
        )}
      </div>
    </div>
  );
};
