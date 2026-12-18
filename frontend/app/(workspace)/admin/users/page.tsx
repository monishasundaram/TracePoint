'use client';

import { useState } from 'react';
import { useApiQuery } from '@/lib/queries';
import { ApiErrorView, PageHeader, ResourceData } from '@/components/ui/resource-page';

export default function AdminUsersPage(){const [search,setSearch]=useState('');const endpoint=`/users?page=1&page_size=50${search.trim()?`&q=${encodeURIComponent(search.trim())}`:''}`;const query=useApiQuery<unknown>(endpoint);return <><PageHeader title="User management" subtitle="Administrator-only route; user records are retrieved from the API and not cached in the UI." eyebrow="Administration"/><section className="panel"><div className="field"><label htmlFor="user-search">Search users</label><input id="user-search" className="input" value={search} onChange={e=>setSearch(e.target.value)} placeholder="Search by email or name"/></div>{query.isPending&&<div className="loading" role="status">Loading users…</div>}{query.error&&<ApiErrorView error={query.error}/ >}{query.data!==undefined&&<ResourceData data={query.data}/>}</section><div className="notice section-spacer">Role and account changes are not exposed here until the administrative backend workflow has been reviewed. The API response remains authoritative.</div></>;
}
