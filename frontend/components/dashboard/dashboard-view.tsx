'use client';

import Link from 'next/link';
import { Activity, BriefcaseBusiness, FileCheck2, Fingerprint, Plus, ShieldAlert } from 'lucide-react';
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { useApiQuery } from '@/lib/queries';
import { ApiErrorView, PageHeader, ResourceData } from '@/components/ui/resource-page';

type ActivityEntry = {
  action: string;
  occurred_at: string;
  investigation_id: string;
  case_number: string;
  investigation_title: string;
};

type DashboardActivity = {
  recent_activity: ActivityEntry[];
  activity_by_day: { date: string; count: number }[];
};

function numericEntries(value: unknown): [string, number][] {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return [];
  return Object.entries(value as Record<string, unknown>).filter((entry): entry is [string, number] => typeof entry[1] === 'number').slice(0, 8);
}
function activitySeries(value: unknown) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const candidates = Object.values(value as Record<string, unknown>).filter(Array.isArray) as unknown[][];
  for (const rows of candidates) {
    const first = rows.find((row) => row && typeof row === 'object' && !Array.isArray(row)) as Record<string, unknown> | undefined;
    if (!first) continue;
    const keys = Object.keys(first);
    const xKey = keys.find((key) => /date|day|time|label/i.test(key));
    const yKey = keys.find((key) => typeof first[key] === 'number');
    if (xKey && yKey) return { rows: rows.filter((row): row is Record<string, unknown> => !!row && typeof row === 'object' && !Array.isArray(row)), xKey, yKey };
  }
  return null;
}
const metricIcons = [BriefcaseBusiness, FileCheck2, Activity, Fingerprint, ShieldAlert];

export function DashboardView() {
  const summary = useApiQuery<unknown>('/dashboard/summary');
  const activity = useApiQuery<DashboardActivity>('/dashboard/activity');
  const metrics = numericEntries(summary.data);
  const trend = activitySeries(activity.data);
  return <>
    <PageHeader title="Investigation overview" subtitle="Live operational totals across investigations you are authorized to access." eyebrow="Dashboard" actions={<Link className="button button-primary" href="/investigations/new"><Plus/>New investigation</Link>} />
    {summary.error && <div style={{marginBottom:16}}><ApiErrorView error={summary.error}/></div>}
    {summary.isPending && <div className="loading" role="status">Loading dashboard summary…</div>}
    {metrics.length > 0 && <div className="grid grid-4" style={{marginBottom:18}}>{metrics.map(([label, value], index) => { const Icon = metricIcons[index % metricIcons.length]; return <article className="panel metric" key={label}><Icon className="metric-icon" size={17}/><div className="metric-label">{label.replaceAll('_',' ')}</div><div className="metric-value">{value.toLocaleString()}</div><div className="metric-note">Computed by the backend</div></article>; })}</div>}
    <div className="grid grid-2"><section className="panel"><div className="panel-heading"><div><h2>Summary</h2><p className="panel-description">Authorised investigation data only</p></div></div>{summary.data !== undefined && <ResourceData data={summary.data}/>}</section><section className="panel"><div className="panel-heading"><div><h2>Recent activity</h2><p className="panel-description">Recent audited actions in investigations you can access</p></div></div>{activity.isPending && <div className="loading" role="status">Loading activity…</div>}{activity.error && <ApiErrorView error={activity.error}/ >}{activity.data && (activity.data.recent_activity.length ? <div className="data-table-wrap"><table className="data-table"><thead><tr><th>Action</th><th>Investigation</th><th>When</th></tr></thead><tbody>{activity.data.recent_activity.map((item, index) => <tr key={`${item.investigation_id}-${item.occurred_at}-${index}`}><td>{item.action.replaceAll('_', ' ')}</td><td><Link href={`/investigations/${item.investigation_id}`}>{item.case_number} · {item.investigation_title}</Link></td><td><time dateTime={item.occurred_at}>{new Date(item.occurred_at).toLocaleString()}</time></td></tr>)}</tbody></table></div> : <div className="empty-state"><div><strong>No recent activity</strong>Audited actions appear here as you work in accessible investigations.</div></div>)}</section></div>
    <section className="panel section-spacer"><div className="panel-heading"><div><h2>Activity trend</h2><p className="panel-description">Daily audited actions across investigations you can access.</p></div></div>{trend ? <div style={{width:'100%',height:260}}><ResponsiveContainer><AreaChart data={trend.rows} margin={{top:8,right:16,left:0,bottom:0}}><defs><linearGradient id="activityFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#456ff0" stopOpacity={0.42}/><stop offset="95%" stopColor="#456ff0" stopOpacity={0.02}/></linearGradient></defs><CartesianGrid stroke="#ffffff12" vertical={false}/><XAxis dataKey={trend.xKey} stroke="#9299a8" tickLine={false} axisLine={false} fontSize={11}/><YAxis stroke="#9299a8" tickLine={false} axisLine={false} fontSize={11}/><Tooltip contentStyle={{background:'#10141d',border:'1px solid #303747',borderRadius:8}}/><Area type="monotone" dataKey={trend.yKey} stroke="#456ff0" fill="url(#activityFill)" strokeWidth={2} /></AreaChart></ResponsiveContainer></div>:<div className="empty-state"><div><strong>No trend series available</strong>The activity response did not contain a date-like numeric series.</div></div>}</section>
    <div className="section-spacer"><Link className="button" href="/investigations">Browse investigations</Link></div>
  </>;
}
