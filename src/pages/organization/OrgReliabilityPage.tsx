/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { useParams } from 'react-router-dom';
import { LiveReliabilityDashboard } from '../../components/reliability/LiveReliabilityDashboard';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';

export const OrgReliabilityPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { org } = useResolvedOrg(orgSlug);
  return <LiveReliabilityDashboard orgSlug={org.slug} />;
};
