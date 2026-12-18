'use client';

import { FormEvent, useEffect, useState } from 'react';
import { apiRequest, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useApiQuery } from '@/lib/queries';
import type { User } from '@/types/api';
import { ApiErrorView, PageHeader, ResourceData } from '@/components/ui/resource-page';

export default function ProfilePage(){const {token}=useAuth();const query=useApiQuery<User>('/users/me');const [name,setName]=useState('');const [message,setMessage]=useState('');const [error,setError]=useState('');const [busy,setBusy]=useState(false);useEffect(()=>{if(query.data)setName(query.data.display_name);},[query.data]);
 async function save(event:FormEvent<HTMLFormElement>){event.preventDefault();setBusy(true);setError('');setMessage('');try{const updated=await apiRequest<User>('/users/me',{method:'PATCH',token,body:JSON.stringify({display_name:name})});setMessage('Profile updated by the server.');void query.refetch();}catch(e){setError(e instanceof ApiError?e.message:'Profile update failed.');}finally{setBusy(false);}}
 return <><PageHeader title="My profile" subtitle="Account details are read and updated through the authenticated API." eyebrow="Account"/>{query.isPending&&<div className="loading"/>}{query.error&&<ApiErrorView error={query.error}/ >}{query.data&&<div className="grid grid-2"><section className="panel"><h2>Profile details</h2><p className="panel-description">Only display name is editable here. Roles are controlled by an administrator.</p><form onSubmit={save} className="section-spacer"><div className="field"><label htmlFor="display_name">Display name</label><input className="input" id="display_name" value={name} onChange={e=>setName(e.target.value)} minLength={2} maxLength={80} required/></div><div className="field"><label>Email</label><input className="input" value={query.data.email} readOnly/></div><div className="field"><label>Assigned roles</label><input className="input" value={query.data.roles.join(', ')} readOnly/></div>{error&&<div className="error-box" role="alert">{error}</div>}{message&&<div className="notice" role="status">{message}</div>}<button className="button button-primary" disabled={busy}>{busy?'Saving…':'Save profile'}</button></form></section><section className="panel"><h2>Account record</h2><p className="panel-description">Server response; identifiers and timestamps are not editable.</p><div className="section-spacer"><ResourceData data={query.data}/></div></section></div>}</>;
}
