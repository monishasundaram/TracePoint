'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useApiQuery } from '@/lib/queries';
import { ApiErrorView, PageHeader, ResourceData } from '@/components/ui/resource-page';

export function EvidenceList() {
  const {investigationId}=useParams<{investigationId:string}>(); const id=encodeURIComponent(investigationId);
  const query=useApiQuery<unknown>(`/investigations/${id}/evidence?page=1&page_size=100`);
  const rows=query.data && typeof query.data==='object' && 'items' in query.data && Array.isArray((query.data as {items:unknown[]}).items) ? (query.data as {items:Record<string,unknown>[]}).items : null;
  return <><PageHeader title="Evidence" subtitle="Evidence records, processing state and integrity fields returned by the backend." eyebrow="Investigation" actions={<Link className="button button-primary" href={`/investigations/${id}/evidence/upload`}>Upload evidence</Link>}/>
    <section className="panel"><div className="panel-heading"><div><h2>Evidence records</h2><p className="panel-description">No file content is read or executed in the browser.</p></div><Link className="button" href={`/investigations/${id}`}>Case overview</Link></div>
      {query.isPending && <div className="loading" role="status">Loading evidence…</div>}{query.error && <ApiErrorView error={query.error}/ >}
      {rows && rows.length===0 && <div className="empty-state"><div><strong>No evidence records</strong>The API returned no evidence for this investigation.</div></div>}
      {rows && rows.length>0 && <div className="data-table-wrap"><table className="data-table"><thead><tr><th>Record</th><th>Filename</th><th>Type</th><th>Status</th><th>Integrity</th></tr></thead><tbody>{rows.map((row,index)=>{const eid=String(row.id??row.evidence_id??'');return <tr key={eid||index}><td className="mono">{eid?<Link href={`/investigations/${id}/evidence/${encodeURIComponent(eid)}`}>{String(row.display_id??eid)}</Link>:'—'}</td><td>{String(row.original_filename??row.filename??'—')}</td><td>{String(row.type??row.evidence_type??'—')}</td><td><span className="badge">{String(row.status??'—')}</span></td><td><span className="badge">{String(row.integrity_status??'—')}</span></td></tr>})}</tbody></table></div>}
      {query.data!==undefined&&!rows&&<ResourceData data={query.data}/>}
    </section>
  </>;
}
