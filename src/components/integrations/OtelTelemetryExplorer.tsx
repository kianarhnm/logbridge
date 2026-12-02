/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useState } from 'react';
import { BarChart3, FileText, RefreshCw, ShieldAlert } from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { EmptyState } from '../ui/EmptyState';
import { StatusBadge, toneFromSeverity } from '../ui/StatusBadge';
import {
  ApiEnvironmentSummary,
  ApiServiceSummary,
  LogEventDto,
  MetricPointDto,
  MetricSeriesDto,
  OtelClientOptions,
  listServiceEnvironments,
  listTelemetryLogs,
  listTelemetryMetricPoints,
  listTelemetryMetricSeries,
} from '../../services/otelApiService';

interface OtelTelemetryExplorerProps {
  orgSlug: string;
  services: ApiServiceSummary[];
  clientOptions: OtelClientOptions;
}

function toIsoParam(localValue: string): string | undefined {
  const trimmed = localValue.trim();
  if (!trimmed) return undefined;
  const parsed = new Date(trimmed);
  return Number.isNaN(parsed.getTime()) ? undefined : parsed.toISOString();
}

export const OtelTelemetryExplorer: React.FC<OtelTelemetryExplorerProps> = ({
  orgSlug,
  services,
  clientOptions,
}) => {
  const { t } = useUiPreferences();

  const [activeTab, setActiveTab] = useState<'logs' | 'metrics'>('logs');
  const [serviceFilter, setServiceFilter] = useState<string>('');
  const [environments, setEnvironments] = useState<ApiEnvironmentSummary[]>([]);
  const [environmentFilter, setEnvironmentFilter] = useState<string>('');
  const [severityFilter, setSeverityFilter] = useState<string>('');
  const [metricTypeFilter, setMetricTypeFilter] = useState<string>('');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [sinceFilter, setSinceFilter] = useState<string>('');
  const [untilFilter, setUntilFilter] = useState<string>('');

  const [logs, setLogs] = useState<LogEventDto[]>([]);
  const [seriesList, setSeriesList] = useState<MetricSeriesDto[]>([]);
  const [selectedSeries, setSelectedSeries] = useState<MetricSeriesDto | null>(null);
  const [metricPoints, setMetricPoints] = useState<MetricPointDto[]>([]);

  const [loading, setLoading] = useState<boolean>(false);
  const [pointsLoading, setPointsLoading] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    if (!serviceFilter) {
      setEnvironments([]);
      setEnvironmentFilter('');
      return;
    }
    listServiceEnvironments(orgSlug, serviceFilter, clientOptions)
      .then((rows) => {
        if (!active) return;
        setEnvironments(rows);
        setEnvironmentFilter((prev) => (rows.some((e) => e.id === prev) ? prev : ''));
      })
      .catch(() => {
        if (!active) return;
        setEnvironments([]);
        setEnvironmentFilter('');
      });
    return () => {
      active = false;
    };
  }, [orgSlug, serviceFilter, clientOptions]);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    setErrorMessage(null);
    try {
      const rows = await listTelemetryLogs(
        orgSlug,
        {
          service_id: serviceFilter || undefined,
          environment_id: environmentFilter || undefined,
          severity: severityFilter || undefined,
          search: searchQuery.trim() || undefined,
          since: toIsoParam(sinceFilter),
          until: toIsoParam(untilFilter),
          limit: 50,
        },
        clientOptions
      );
      setLogs(rows);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [
    orgSlug,
    serviceFilter,
    environmentFilter,
    severityFilter,
    searchQuery,
    sinceFilter,
    untilFilter,
    clientOptions,
  ]);

  const loadPointsForSeries = useCallback(
    async (series: MetricSeriesDto) => {
      setSelectedSeries(series);
      setPointsLoading(true);
      setErrorMessage(null);
      try {
        const result = await listTelemetryMetricPoints(
          orgSlug,
          series.id,
          {
            since: toIsoParam(sinceFilter),
            until: toIsoParam(untilFilter),
            limit: 60,
          },
          clientOptions
        );
        setSelectedSeries(result.series);
        setMetricPoints(result.points);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      } finally {
        setPointsLoading(false);
      }
    },
    [orgSlug, sinceFilter, untilFilter, clientOptions]
  );

  const loadMetricSeries = useCallback(async () => {
    setLoading(true);
    setErrorMessage(null);
    try {
      const rows = await listTelemetryMetricSeries(
        orgSlug,
        {
          service_id: serviceFilter || undefined,
          environment_id: environmentFilter || undefined,
          metric_type: metricTypeFilter || undefined,
          search: searchQuery.trim() || undefined,
          limit: 50,
        },
        clientOptions
      );
      setSeriesList(rows);
      if (rows.length > 0) {
        const target =
          rows.find((s) => s.id === selectedSeries?.id) || rows[0];
        await loadPointsForSeries(target);
      } else {
        setSelectedSeries(null);
        setMetricPoints([]);
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [
    orgSlug,
    serviceFilter,
    environmentFilter,
    metricTypeFilter,
    searchQuery,
    clientOptions,
    selectedSeries?.id,
    loadPointsForSeries,
  ]);

  useEffect(() => {
    if (activeTab === 'logs') {
      void loadLogs();
    } else {
      void loadMetricSeries();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, orgSlug, clientOptions.bearerToken]);

  const renderSvgSparkline = (points: MetricPointDto[]) => {
    if (points.length === 0) return null;
    const width = 420;
    const height = 90;
    const values = points.map((p) => p.value);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;
    const coords = points.map((pt, idx) => {
      const x = points.length === 1 ? width / 2 : (idx / (points.length - 1)) * (width - 16) + 8;
      const y = height - 10 - ((pt.value - min) / span) * (height - 20);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });

    return (
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full h-24 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
        aria-label={t('نمودار روند متریک', 'Metric trend chart')}
      >
        <polyline
          fill="none"
          stroke="currentColor"
          strokeWidth="2.5"
          className="text-emerald-500"
          points={coords.join(' ')}
        />
      </svg>
    );
  };

  return (
    <section
      aria-label={t('مشاهده تله‌متری زنده OpenTelemetry', 'Live OpenTelemetry Telemetry Explorer')}
      className="space-y-4 p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)]"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="font-mono text-[11px] font-bold uppercase tracking-wider text-sky-600 dark:text-sky-400">
            TELEMETRY QUERY API · SOFTWARE MODULE
          </span>
          <h2 className="text-base font-extrabold text-[var(--text-primary)]">
            {t('لاگ‌ها و متریک‌های نرم‌افزاری دریافت‌شده', 'Ingested Software Logs & Metrics')}
          </h2>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setActiveTab('logs')}
            className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-bold cursor-pointer border ${
              activeTab === 'logs'
                ? 'bg-emerald-600 text-white border-emerald-600'
                : 'bg-[var(--bg-surface)] border-[var(--border-subtle)] text-[var(--text-secondary)]'
            }`}
          >
            <FileText className="w-3.5 h-3.5" />
            <span>{t('لاگ‌های نرم‌افزاری', 'Software Logs')}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('metrics')}
            className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-bold cursor-pointer border ${
              activeTab === 'metrics'
                ? 'bg-emerald-600 text-white border-emerald-600'
                : 'bg-[var(--bg-surface)] border-[var(--border-subtle)] text-[var(--text-secondary)]'
            }`}
          >
            <BarChart3 className="w-3.5 h-3.5" />
            <span>{t('متریک‌های نرم‌افزاری', 'Application Metrics')}</span>
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2.5">
        {services.length > 0 && (
          <select
            aria-label={t('فیلتر سرویس', 'Filter by service')}
            value={serviceFilter}
            onChange={(e) => setServiceFilter(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
          >
            <option value="">{t('همه سرویس‌های مجاز', 'All Authorized Services')}</option>
            {services.map((svc) => (
              <option key={svc.id} value={svc.id}>
                {svc.name}
              </option>
            ))}
          </select>
        )}

        {environments.length > 0 && (
          <select
            aria-label={t('فیلتر محیط', 'Filter by environment')}
            value={environmentFilter}
            onChange={(e) => setEnvironmentFilter(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
          >
            <option value="">{t('همه محیط‌ها', 'All Environments')}</option>
            {environments.map((env) => (
              <option key={env.id} value={env.id}>
                {env.name} ({env.slug})
              </option>
            ))}
          </select>
        )}

        {activeTab === 'logs' ? (
          <select
            aria-label={t('فیلتر شدت لاگ', 'Filter by severity')}
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
          >
            <option value="">{t('همه سطوح شدت', 'All Severities')}</option>
            <option value="debug">debug</option>
            <option value="info">info</option>
            <option value="warning">warning</option>
            <option value="error">error</option>
            <option value="critical">critical</option>
          </select>
        ) : (
          <select
            aria-label={t('فیلتر نوع متریک', 'Filter by metric type')}
            value={metricTypeFilter}
            onChange={(e) => setMetricTypeFilter(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
          >
            <option value="">{t('همه انواع متریک', 'All Metric Types')}</option>
            <option value="gauge">gauge</option>
            <option value="sum">sum</option>
          </select>
        )}

        <input
          type="datetime-local"
          dir="ltr"
          aria-label={t('از زمان', 'Since')}
          value={sinceFilter}
          onChange={(e) => setSinceFilter(e.target.value)}
          className="px-2.5 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-mono"
        />
        <input
          type="datetime-local"
          dir="ltr"
          aria-label={t('تا زمان', 'Until')}
          value={untilFilter}
          onChange={(e) => setUntilFilter(e.target.value)}
          className="px-2.5 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-mono"
        />

        <input
          type="text"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder={
            activeTab === 'logs'
              ? t('جستجو در پیام یا نوع رویداد...', 'Search message or event type...')
              : t('جستجو در نام متریک...', 'Search metric name...')
          }
          className="flex-1 min-w-[180px] px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
        />

        <button
          type="button"
          onClick={() => void (activeTab === 'logs' ? loadLogs() : loadMetricSeries())}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold cursor-pointer"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>{t('اعمال فیلتر', 'Apply')}</span>
        </button>
      </div>

      {errorMessage && (
        <div
          role="alert"
          className="flex items-start gap-2.5 p-3 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 text-xs"
        >
          <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{errorMessage}</span>
        </div>
      )}

      {loading ? (
        <div className="p-6 text-center text-xs text-[var(--text-secondary)]">
          {t('در حال بارگذاری داده‌های تله‌متری...', 'Loading telemetry data...')}
        </div>
      ) : activeTab === 'logs' ? (
        logs.length === 0 ? (
          <EmptyState
            title={t('لاگی برای نمایش یافت نشد', 'No Normalized Logs Found')}
            description={t(
              'هنوز لاگ نرم‌افزاری برای فیلترهای انتخابی ثبت نشده یا دسترسی مشاهده محیط فعال نیست.',
              'No sanitized LogEvents matched the selected filters.'
            )}
            icon={FileText}
          />
        ) : (
          <div className="space-y-2">
            {logs.map((ev) => (
              <div
                key={ev.id}
                className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <StatusBadge label={ev.severity} tone={toneFromSeverity(ev.severity)} mono />
                    <span className="font-mono text-xs font-bold text-[var(--text-primary)]">
                      {ev.event_type}
                    </span>
                    <span className="font-mono text-[11px] text-[var(--text-muted)]" dir="ltr">
                      {ev.service_slug}/{ev.environment_slug} · {ev.source}
                    </span>
                  </div>
                  <span className="font-mono text-[11px] text-[var(--text-muted)]" dir="ltr">
                    {new Date(ev.occurred_at).toLocaleString()}
                  </span>
                </div>
                <p className="text-xs text-[var(--text-primary)] break-words">{ev.message}</p>
                {Object.keys(ev.attributes || {}).length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1" dir="ltr">
                    {Object.entries(ev.attributes).slice(0, 8).map(([key, val]) => (
                      <span
                        key={key}
                        className="px-2 py-0.5 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono text-[10px] text-[var(--text-secondary)]"
                      >
                        {key}={typeof val === 'object' ? JSON.stringify(val) : String(val)}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )
      ) : seriesList.length === 0 ? (
        <EmptyState
          title={t('سری متریکی یافت نشد', 'No Application Metric Series Found')}
          description={t(
            'متریک‌های OTLP Gauge و Sum پس از ارسال روی /api/v1/otlp/v1/metrics در اینجا نمایش داده می‌شوند.',
            'Gauge and Sum metrics ingested via /api/v1/otlp/v1/metrics appear here.'
          )}
          icon={BarChart3}
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-5 space-y-2">
            {seriesList.map((ser) => {
              const selected = ser.id === selectedSeries?.id;
              return (
                <button
                  key={ser.id}
                  type="button"
                  onClick={() => void loadPointsForSeries(ser)}
                  className={`w-full text-start p-3.5 rounded-xl border cursor-pointer transition space-y-1 ${
                    selected
                      ? 'border-emerald-500 bg-emerald-500/5'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-surface)]'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-bold" dir="ltr">
                      {ser.name}
                    </span>
                    <StatusBadge
                      label={`${ser.metric_type}${ser.unit ? ` · ${ser.unit}` : ''}`}
                      tone="info"
                      mono
                    />
                  </div>
                  <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)]" dir="ltr">
                    <span>
                      {ser.service_slug}/{ser.environment_slug} · {ser.temporality}
                    </span>
                    <span className="font-mono font-bold text-[var(--text-primary)]">
                      {ser.last_value !== null ? ser.last_value : '—'}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>

          <div className="lg:col-span-7 p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-3">
            {selectedSeries && (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="font-mono text-sm font-extrabold" dir="ltr">
                      {selectedSeries.name}
                    </h3>
                    {selectedSeries.description && (
                      <p className="text-xs text-[var(--text-secondary)]">
                        {selectedSeries.description}
                      </p>
                    )}
                  </div>
                  <span className="font-mono text-xs text-[var(--text-muted)]" dir="ltr">
                    {selectedSeries.metric_type} / {selectedSeries.temporality}
                  </span>
                </div>

                {pointsLoading ? (
                  <div className="p-4 text-center text-xs text-[var(--text-secondary)]">
                    {t('در حال دریافت نقاط متریک...', 'Loading metric points...')}
                  </div>
                ) : metricPoints.length === 0 ? (
                  <p className="text-xs text-[var(--text-muted)]">
                    {t('نقطه‌ای در بازه زمانی انتخابی ثبت نشده است.', 'No samples recorded in this range.')}
                  </p>
                ) : (
                  <>
                    {renderSvgSparkline(metricPoints)}
                    <div className="max-h-52 overflow-y-auto space-y-1" dir="ltr">
                      {metricPoints.slice(-15).reverse().map((pt) => (
                        <div
                          key={pt.id}
                          className="flex items-center justify-between px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono text-[11px]"
                        >
                          <span className="text-[var(--text-secondary)]">
                            {new Date(pt.timestamp).toLocaleString()}
                          </span>
                          <span className="font-bold text-[var(--text-primary)]">
                            {pt.value}{' '}
                            <span className="text-[10px] text-[var(--text-muted)]">
                              {selectedSeries.unit || pt.value_type}
                            </span>
                          </span>
                        </div>
                      ))}
                    </div>
                  </>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
};
