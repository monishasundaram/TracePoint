'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { Activity, Archive, FileClock, FileText, Fingerprint, Network, Plus, Sparkles } from 'lucide-react';
import { useApiQuery } from '@/lib/queries';
import { ApiErrorView, PageHeader, ResourceData } from '@/components/ui/resource-page';

const views = [
  { href:'evidence',label:'Evidence',icon:Archive,description:'Review evidence records and upload original files.' },
  { href:'timeline',label:'Timeline',icon:Activity,description:'Inspect time-normalized events and source provenance.' },
  { href:'graph',label:'Relationship graph',icon:Network,description:'Explore verified, inferred and manual relationships.' },
  { href:'assistant',label:'Assistant',icon:Sparkles,description:'Search investigation data and inspect grounded responses.' },
  { href:'findings',label:'Findings',icon:FileText,description:'Review and organize analysis findings.' },
  { href:'custody',label:'Custody & integrity',icon:Fingerprint,description:'Inspect custody events and verify integrity records.' },
  { href:'reports',label:'Reports',icon:FileClock,description:'List and generate investigation reports.' }
];
export function CaseOverview() {
  const { investigationId } = useParams<{ investigationId:string }>();
  const id = encodeURIComponent(investigationId);
  const query = useApiQuery<unknown>(`/investigations/${id}`);
  return <><PageHeader title="Investigation" subtitle="Case detail is loaded from the membership-protected API." eyebrow="Case file" actions={<Link className="button button-primary" href={`/investigations/${id}/evidence/upload`}><Plus/>Upload evidence</Link>}/>
    {query.isPending && <div className="loading" role="status">Loading investigation…</div>}{query.error && <ApiErrorView error={query.error}/ >}{query.data !== undefined && <section className="panel"><div className="panel-heading"><div><h2>Investigation details</h2><p className="panel-description">Live record, counts and member role returned by the backend</p></div></div><ResourceData data={query.data}/></section>}
    <div className="grid grid-3 section-spacer">{views.map(({href,label,icon:Icon,description})=><Link key={href} href={`/investigations/${id}/${href}`} className="panel" style={{display:'block',color:'var(--text)'}}><Icon size={19} color="var(--accent)"/><h3 style={{marginTop:12}}>{label}</h3><p className="panel-description">{description}</p></Link>)}</div>
  </>;
}
