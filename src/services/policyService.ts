/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  CategoryPolicy,
  AlertNotification,
  Incident,
  CategoryMetric,
  PolicyExecutionRecord,
} from '../types';

export interface PolicyEvaluationResult {
  policyId: string;
  policyName: string;
  enabled: boolean;
  evaluated: boolean;
  condition: string;
  conditionMet: boolean;
  metricCurrentValue?: string;
  message: { fa: string; en: string };
  actionResult: { fa: string; en: string };
  generatedAlert?: AlertNotification;
  generatedIncident?: Incident;
  executionRecord: PolicyExecutionRecord;
}

function parseMetricNumeric(value: string | number): number {
  if (typeof value === 'number') return value;
  const cleaned = value.replace(/[^0-9.-]/g, '');
  const parsed = parseFloat(cleaned);
  return isNaN(parsed) ? 0 : parsed;
}

export function evaluateCondition(
  policy: CategoryPolicy,
  metrics: CategoryMetric[]
): { conditionMet: boolean; currentValStr: string } {
  if (!policy.enabled) {
    return { conditionMet: false, currentValStr: 'Disabled' };
  }

  const condLower = policy.triggerCondition.toLowerCase();
  let relevantMetric: CategoryMetric | undefined;

  if (condLower.includes('5xx') || condLower.includes('error') || condLower.includes('latency')) {
    relevantMetric = metrics.find(
      (m) => m.moduleId === 'software' && (m.id.includes('err') || m.label.en.toLowerCase().includes('5xx') || m.isCritical || m.isWarning)
    );
  } else if (condLower.includes('cpu') || condLower.includes('temp') || condLower.includes('load') || condLower.includes('pod')) {
    relevantMetric = metrics.find(
      (m) => m.moduleId === 'infrastructure' && (m.id.includes('cpu') || m.id.includes('temp') || m.isCritical || m.isWarning)
    );
  } else if (condLower.includes('conn') || condLower.includes('pool') || condLower.includes('lock') || condLower.includes('query')) {
    relevantMetric = metrics.find(
      (m) => m.moduleId === 'database' && (m.id.includes('pool') || m.id.includes('lock') || m.isCritical || m.isWarning)
    );
  } else if (condLower.includes('packet') || condLower.includes('loss') || condLower.includes('rtt') || condLower.includes('tls')) {
    relevantMetric = metrics.find(
      (m) => m.moduleId === 'network' && (m.id.includes('loss') || m.id.includes('rtt') || m.isCritical || m.isWarning)
    );
  } else if (condLower.includes('auth') || condLower.includes('failed_login') || condLower.includes('waf') || condLower.includes('secret')) {
    relevantMetric = metrics.find(
      (m) => m.moduleId === 'security' && (m.id.includes('auth') || m.id.includes('waf') || m.isCritical || m.isWarning)
    );
  } else if (condLower.includes('smart') || condLower.includes('disk') || condLower.includes('backup') || condLower.includes('iops')) {
    relevantMetric = metrics.find(
      (m) => m.moduleId === 'storage_backup' && (m.id.includes('disk') || m.id.includes('backup') || m.isCritical || m.isWarning)
    );
  }

  if (!relevantMetric) {
    relevantMetric = metrics.find((m) => m.moduleId === policy.moduleId) || metrics[0];
  }

  if (!relevantMetric) {
    return { conditionMet: true, currentValStr: 'Simulated Threshold Breach' };
  }

  const numericVal = parseMetricNumeric(relevantMetric.value);
  const currentValStr = `${relevantMetric.value} ${relevantMetric.unit || ''}`.trim();

  if (condLower.includes('>')) {
    const thresholdMatch = condLower.match(/>\s*([0-9.]+)/);
    if (thresholdMatch) {
      const threshold = parseFloat(thresholdMatch[1]);
      return { conditionMet: numericVal > threshold, currentValStr };
    }
  } else if (condLower.includes('<')) {
    const thresholdMatch = condLower.match(/<\s*([0-9.]+)/);
    if (thresholdMatch) {
      const threshold = parseFloat(thresholdMatch[1]);
      return { conditionMet: numericVal < threshold, currentValStr };
    }
  }

  const isTriggered = !!(relevantMetric.isCritical || relevantMetric.isWarning);
  return { conditionMet: isTriggered, currentValStr };
}

export function evaluatePolicyEngine(
  policy: CategoryPolicy,
  metrics: CategoryMetric[],
  organizationId: string,
  existingAlerts: AlertNotification[]
): PolicyEvaluationResult {
  const timestamp = new Date().toISOString().slice(11, 19);

  if (!policy.enabled) {
    const record: PolicyExecutionRecord = {
      id: `exec-${Date.now()}`,
      timestamp,
      status: 'disabled',
      metricValue: 'Disabled',
      actionResult: 'Policy is disabled; evaluation skipped.',
    };

    return {
      policyId: policy.id,
      policyName: policy.name.en,
      enabled: false,
      evaluated: false,
      condition: policy.triggerCondition,
      conditionMet: false,
      message: {
        fa: `سیاست ${policy.id} غیرفعال است و هیچ هشداری صادر نمی‌شود.`,
        en: `Policy ${policy.id} is disabled. Evaluation skipped.`,
      },
      actionResult: {
        fa: 'اقدامی صورت نگرفت (غیرفعال).',
        en: 'No action taken (disabled).',
      },
      executionRecord: record,
    };
  }

  const { conditionMet, currentValStr } = evaluateCondition(policy, metrics);

  if (!conditionMet) {
    const record: PolicyExecutionRecord = {
      id: `exec-${Date.now()}`,
      timestamp,
      status: 'passed',
      metricValue: currentValStr,
      actionResult: 'Metrics within configured threshold',
    };

    return {
      policyId: policy.id,
      policyName: policy.name.en,
      enabled: true,
      evaluated: true,
      condition: policy.triggerCondition,
      conditionMet: false,
      metricCurrentValue: currentValStr,
      message: {
        fa: `شرط ${policy.triggerCondition} بررسی شد؛ شاخص (${currentValStr}) در محدوده ایمن قرار دارد.`,
        en: `Condition ${policy.triggerCondition} evaluated; metric (${currentValStr}) is within safe limits.`,
      },
      actionResult: {
        fa: 'بدون هشدار؛ وضعیت عادی پایش شد.',
        en: 'No alarm triggered; nominal operating state.',
      },
      executionRecord: record,
    };
  }

  const hasActiveAlert = existingAlerts.some(
    (a) => a.policyId === policy.id && a.organizationId === organizationId && !a.acknowledged
  );

  if (hasActiveAlert) {
    const record: PolicyExecutionRecord = {
      id: `exec-${Date.now()}`,
      timestamp,
      status: 'suppressed',
      metricValue: currentValStr,
      actionResult: 'Alert storm suppression active (unacknowledged alert exists)',
    };

    return {
      policyId: policy.id,
      policyName: policy.name.en,
      enabled: true,
      evaluated: true,
      condition: policy.triggerCondition,
      conditionMet: true,
      metricCurrentValue: currentValStr,
      message: {
        fa: `شرط سیاست برقرار است (${currentValStr}) اما هشدار باز قبلی هنوز تایید نشده است (سرکوب هشدار تکراری).`,
        en: `Condition met (${currentValStr}) but previous unacknowledged alert exists; suppressing duplicate notification.`,
      },
      actionResult: {
        fa: 'سرکوب هشدار تکراری فعال شد.',
        en: 'Duplicate alert suppressed.',
      },
      executionRecord: record,
    };
  }

  const alertId = `alt-pol-${Date.now().toString().slice(-6)}`;
  const generatedAlert: AlertNotification = {
    id: alertId,
    timestamp: new Date().toISOString().replace('T', ' ').slice(0, 19),
    title: {
      fa: `نقض سیاست: ${policy.name.fa}`,
      en: `Policy Triggered: ${policy.name.en}`,
    },
    message: {
      fa: `شرط "${policy.triggerCondition}" با مقدار جاری ${currentValStr} نقض گردید.`,
      en: `Condition "${policy.triggerCondition}" breached with value ${currentValStr}.`,
    },
    severity: policy.severity,
    organizationId,
    serviceId: policy.serviceId || 'srv-core',
    environment: 'production',
    moduleId: policy.moduleId,
    service: policy.targetComponent,
    policyId: policy.id,
    acknowledged: false,
    status: 'new',
    suggestedAction: policy.action,
  };

  let generatedIncident: Incident | undefined;
  if (policy.severity === 'critical') {
    const nowIso = new Date().toISOString().replace('T', ' ').slice(0, 16);
    generatedIncident = {
      id: `inc-pol-${Date.now().toString().slice(-6)}`,
      ticketNumber: `INC-2026-${Math.floor(1000 + Math.random() * 9000)}`,
      title: policy.name.en,
      organizationId,
      serviceId: policy.serviceId || 'srv-core',
      serviceName: policy.targetComponent,
      environment: 'production',
      moduleId: policy.moduleId,
      category: policy.moduleId,
      severity: 'critical',
      priority: 'P1',
      status: 'OPEN',
      affectedSystem: policy.targetComponent,
      description: `Auto-created from critical policy ${policy.id} (${policy.triggerCondition}). Measured value: ${currentValStr}.`,
      createdAt: nowIso,
      updatedAt: nowIso,
      isSample: false,
      timeline: [
        {
          time: nowIso,
          actor: 'Policy Engine',
          title: { fa: 'ماشه سیاست بحرانی', en: 'Critical Policy Triggered' },
          detail: {
            fa: `شرط ${policy.triggerCondition} با مقدار ${currentValStr} نقض شد.`,
            en: `Condition ${policy.triggerCondition} breached at ${currentValStr}.`,
          },
          type: 'policy_tripped',
        },
      ],
    };
  }

  const record: PolicyExecutionRecord = {
    id: `exec-${Date.now()}`,
    timestamp,
    status: 'tripped',
    metricValue: currentValStr,
    actionResult: policy.action.en,
  };

  return {
    policyId: policy.id,
    policyName: policy.name.en,
    enabled: true,
    evaluated: true,
    condition: policy.triggerCondition,
    conditionMet: true,
    metricCurrentValue: currentValStr,
    message: {
      fa: `شرط "${policy.triggerCondition}" با مقدار ${currentValStr} نقض شد.`,
      en: `Condition "${policy.triggerCondition}" breached with current value ${currentValStr}.`,
    },
    actionResult: policy.action,
    generatedAlert,
    generatedIncident,
    executionRecord: record,
  };
}
