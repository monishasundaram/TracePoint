'use client';

import type { ReactNode } from 'react';
import { AlertCircle, RefreshCw } from 'lucide-react';
import { useApiQuery } from '@/lib/queries';
import { ApiError } from '@/lib/api';

export function PageHeader({ title, subtitle, eyebrow = 'Workspace', actions }: { title: string; subtitle?: string; eyebrow?: string; actions?: ReactNode }) {
  return <header className="page-header"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1>{subtitle && <p className="page-subtitle">{subtitle}</p>}</div>{actions && <div className="header-actions">{actions}</div>}</header>;
}

function valueText(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function ResourceData({ data }: { data: unknown }) {
  const rows = Array.isArray(data) ? data : isRecord(data) && Array.isArray(data.items) ? data.items : null;
  if (rows) {
    if (!rows.length) return <div className="empty-state"><div><strong>No records yet</strong>The API returned an empty result for this view.</div></div>;
    const objects = rows.filter(isRecord);
    if (!objects.length) return <pre className="json-block">{JSON.stringify(rows, null, 2)}</pre>;
    const keys = Array.from(new Set(objects.flatMap((row) => Object.keys(row)))).slice(0, 8);
    return <div className="data-table-wrap"><table className="data-table"><thead><tr>{keys.map((key) => <th key={key}>{key.replaceAll('_', ' ')}</th>)}</tr></thead><tbody>{objects.map((row, index) => <tr key={String(row.id ?? row.event_id ?? index)}>{keys.map((key) => <td key={key} className={key === 'id' || key.endsWith('_id') || key.includes('sha256') ? 'mono' : ''}>{valueText(row[key])}</td>)}</tr>)}</tbody></table></div>;
  }
  if (!isRecord(data)) return <pre className="json-block">{valueText(data)}</pre>;
  const entries = Object.entries(data);
  if (!entries.length) return <div className="empty-state"><div><strong>No data returned</strong>The API response contains no fields.</div></div>;
  return <div className="data-table-wrap"><table className="data-table"><tbody>{entries.map(([key, value]) => <tr key={key}><th>{key.replaceAll('_', ' ')}</th><td className={key === 'id' || key.endsWith('_id') || key.includes('sha256') ? 'mono' : ''}>{valueText(value)}</td></tr>)}</tbody></table></div>;
}

export function ApiErrorView({ error }: { error: unknown }) {
  const apiError = error instanceof ApiError ? error : null;
  const message = error instanceof Error ? error.message : 'An unexpected request error occurred.';
  return <div className="error-box" role="alert"><strong><AlertCircle size={15} style={{verticalAlign:'-3px',marginRight:6}} />API request failed{apiError ? ` · ${apiError.status}` : ''}</strong>{message}{apiError?.requestId && <div className="mono" style={{marginTop:6}}>Request ID: {apiError.requestId}</div>}</div>;
}

export function ResourcePage({ title, subtitle, endpoint, eyebrow, actions, description }: { title: string; subtitle?: string; endpoint: string; eyebrow?: string; actions?: ReactNode; description?: string }) {
  const query = useApiQuery<unknown>(endpoint);
  return <>
    <PageHeader title={title} subtitle={subtitle} eyebrow={eyebrow} actions={actions} />
    {description && <div className="notice" style={{marginBottom:16}}>{description}</div>}
    <section className="panel"><div className="panel-heading"><div><h2>{title} data</h2><p className="panel-description">Live response from <code>/api/v1{endpoint}</code></p></div><button className="button button-quiet" type="button" onClick={() => void query.refetch()} aria-label="Refresh data"><RefreshCw size={15}/></button></div>
      {!query.data && query.isPending && <div className="loading" role="status">Loading from Tracepoint API…</div>}
      {query.error && <ApiErrorView error={query.error} />}
      {query.data !== undefined && <ResourceData data={query.data} />}
    </section>
  </>;
}

export function Notice({ children, warning = false }: { children: ReactNode; warning?: boolean }) { return <div className={`notice${warning ? ' notice-warning' : ''}`}>{children}</div>; }
