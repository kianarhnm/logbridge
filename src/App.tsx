/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { UiPreferencesProvider } from './context/UiPreferencesContext';
import { PlatformStoreProvider } from './context/PlatformStoreContext';
import { AuthSessionProvider } from './context/AuthSessionContext';
import { AppRouter } from './app/router';

export default function App() {
  return (
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <AppRouter />
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}
