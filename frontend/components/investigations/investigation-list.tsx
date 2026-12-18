'use client';

import Link from 'next/link';
import { useState } from 'react';
import { useApiQuery } from '@/lib/queries';
import { ApiErrorView, PageHeader, ResourceData } from '@/components/ui/resource-page';

export function InvestigationList() {
  const [search, setSearch] = useState('');
  const endpoint = `/investigations?page=1&page_size=50${search.trim() ? `&q=${encodeURIComponent(search.trim())}` : ''}`;
  const query = useApiQuery<unknown>(endpoint);
  return <><PageHeader title="Investigations" subtitle="Cases visible to your account through investigation membership." eyebrow="Case management" actions={<Link href="/investigations/new" className="button button-primary">Create investigation</Link>}/>
    <section className="panel"><div className="search-row"><label className="field" style={{flex:1,margin:0}}><span className="field-hint">Search investigations</span><input className="input" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search title, case number…" aria-label="Search investigations"/></label><span className="badge" style={{alignSelf:'end',padding:'11px'}}>Live API</span></div>
      {query.isPending && <div className="loading" role="status">Loading investigations…</div>}{query.error && <ApiErrorView error={query.error}/ >}{query.data !== undefined && <ResourceData data={query.data}/ >}
    </section>
  </>;
}
