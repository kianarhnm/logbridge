/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { useParams } from 'react-router-dom';
import { ServiceReliabilityDetailView } from '../../components/slos/ServiceReliabilityDetailView';
import { PageHeader } from '../../components/ui/PageHeader';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';

export const OrgServiceReliabilityPage: React.FC = () => {
  const { orgSlug, serviceId } = useParams<{ orgSlug: string; serviceId: string }>();
  const { t } = useUiPreferences();
  const { org } = useResolvedOrg(orgSlug);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('حاکمیت SLO و قابلیت اطمینان سرویس', 'SLO Governance & Service Reliability')}
        title={t('نمای قابلیت اطمینان سطح سرویس', 'Service-Level Reliability View')}
        subtitle={t(
          'ترکیب SLOها، بودجه خطا، نرخ سوخت، رخدادهای مرتبط، تاریخچه تکرار (L5) و وضعیت اقدامات اصلاحی (L4).',
          'Unified view of SLOs, error budgets, burn rates, correlated incidents, L5 recurrence history, and L4 corrective action verification.'
        )}
      />
      {serviceId && (
        <ServiceReliabilityDetailView orgSlug={orgSlug || org.slug} serviceId={serviceId} />
      )}
    </div>
  );
};
