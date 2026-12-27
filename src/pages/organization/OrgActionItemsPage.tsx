/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { useParams } from 'react-router-dom';
import { LiveOrgActionItemsDashboard } from '../../components/incidents/LiveOrgActionItemsDashboard';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';

export const OrgActionItemsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { org } = useResolvedOrg(orgSlug);
  return <LiveOrgActionItemsDashboard orgSlug={org.slug} />;
};
