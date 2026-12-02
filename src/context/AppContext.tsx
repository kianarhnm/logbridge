/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { useUiPreferences } from './UiPreferencesContext';
import { useAuthSession } from './AuthSessionContext';

/**
 * Lightweight compatibility hook for shared components (3D core, Conceptual Diagram, Contextual Help)
 * that consume language, theme, and bilingual translator `t`.
 */
export function useApp() {
  const ui = useUiPreferences();
  const auth = useAuthSession();
  return {
    language: ui.language,
    lang: ui.lang,
    setLanguage: ui.setLanguage,
    toggleLanguage: ui.toggleLanguage,
    theme: ui.theme,
    setTheme: ui.setTheme,
    toggleTheme: ui.toggleTheme,
    t: ui.t,
    currentAccount: auth.currentAccount,
  };
}
