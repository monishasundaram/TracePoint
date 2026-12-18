'use client';

import { useParams } from 'next/navigation';
import { useState } from 'react';
import { Download } from 'lucide-react';
import { apiRequest, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useApiQuery } from '@/lib/queries';
import { ApiErrorView, PageHeader, ResourceData } from '@/components/ui/resource-page';

export function TimelineView(){const {investigationId}=useParams<{investigationId:string}>();const id=encodeURIComponent(investigationId);const {token}=useAuth();const events=useApiQuery<unknown>(`/investigations/${id}/events?page=1&page_size=100&include_undated=true`);const anomalies=useApiQuery<unknown>(`/investigations/${id}/timeline/anomalies`);const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 async function exportCsv(){setBusy(true);setError('');try{const blob=await apiRequest<Blob>(`/investigations/${id}/timeline/export?format=csv`,{token});const url=URL.createObjectURL(blob);const anchor=document.createElement('a');anchor.href=url;anchor.download=`timeline-${id}.csv`;anchor.click();URL.revokeObjectURL(url);}catch(e){setError(e instanceof ApiError?e.message:'Export failed.');}finally{setBusy(false);}}
 return <><PageHeader title="Timeline" subtitle="Events retain original timestamp text and timestamp-status provenance. Ambiguous or naive times are never silently guessed." eyebrow="Event analysis" actions={<button className="button button-primary" onClick={exportCsv} disabled={busy}><Download/>{busy?'Preparing…':'Export CSV'}</button>}/><div className="grid grid-2"><section className="panel"><div className="panel-heading"><div><h2>Events</h2><p className="panel-description">Chronological event records and the undated bucket from the API.</p></div></div>{events.isPending&&<div className="loading" role="status">Loading events…</div>}{events.error&&<ApiErrorView error={events.error}/ >}{events.data!==undefined&&<ResourceData data={events.data}/>}</section><section className="panel"><div className="panel-heading"><div><h2>Heuristic checks</h2><p className="panel-description">Rule-based anomalies are leads for review, not proof.</p></div></div>{anomalies.isPending&&<div className="loading" role="status">Checking timeline…</div>}{anomalies.error&&<ApiErrorView error={anomalies.error}/ >}{anomalies.data!==undefined&&<ResourceData data={anomalies.data}/>}</section></div>{error&&<div className="section-spacer"><ApiErrorView error={new Error(error)}/></div>}<div className="notice notice-warning section-spacer">Timezone and timestamp status are source data. Do not treat an assumed or ambiguous timestamp as a resolved instant.</div></>;
}
