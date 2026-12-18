'use client';

import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { FormEvent, useState } from 'react';
import { ApiError, apiRequest } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { PageHeader, ResourceData } from '@/components/ui/resource-page';

export function EvidenceUpload() {
  const {investigationId}=useParams<{investigationId:string}>(); const id=encodeURIComponent(investigationId); const {token}=useAuth();const router=useRouter();
  const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [result,setResult]=useState<unknown>(null);
  async function submit(event:FormEvent<HTMLFormElement>){event.preventDefault();setError('');setBusy(true);const form=new FormData(event.currentTarget);const files=form.getAll('files').filter((v):v is File=>v instanceof File&&v.size>0);if(!files.length){setError('Choose at least one file to upload.');setBusy(false);return;}const body=new FormData();files.forEach(file=>body.append('files',file));body.set('description',String(form.get('description')||''));body.set('tags',String(form.get('tags')||''));body.set('allow_duplicate',form.get('allow_duplicate')?'true':'false');
    try{const value=await apiRequest<unknown>(`/investigations/${id}/evidence`,{method:'POST',token,body});setResult(value);}catch(e){setError(e instanceof ApiError?e.message:e instanceof Error?e.message:'Upload failed.');}finally{setBusy(false);}}
  return <><PageHeader title="Upload evidence" subtitle="Uploads are validated and stored by the backend; this screen does not modify local files." eyebrow="Evidence" actions={<Link className="button" href={`/investigations/${id}/evidence`}>Back to evidence</Link>}/><section className="panel" style={{maxWidth:820}}><form onSubmit={submit}><div className="field"><label htmlFor="files">Files</label><input className="input" id="files" name="files" type="file" multiple required/><span className="field-hint">Allowed types and size limits are enforced by the backend.</span></div><div className="field"><label htmlFor="description">Description</label><textarea className="textarea" id="description" name="description" maxLength={5000}/></div><div className="field"><label htmlFor="tags">Tags</label><input className="input" id="tags" name="tags" maxLength={1000} placeholder="Comma-separated"/></div><label style={{display:'flex',gap:9,alignItems:'center',color:'var(--muted)',fontSize:12}}><input type="checkbox" name="allow_duplicate"/>Allow duplicate evidence if the backend reports a match</label><div className="form-actions"><button className="button button-primary" disabled={busy}>{busy?'Uploading…':'Upload files'}</button></div></form>{error&&<div className="error-box" role="alert" style={{marginTop:16}}>{error}</div>}{result!==null&&<div className="stack section-spacer"><div className="notice">The backend returned an upload result. Review each created or rejected file outcome.</div><ResourceData data={result}/><div><button className="button" onClick={()=>router.push(`/investigations/${id}/evidence`)}>View evidence records</button></div></div>}</section></>;
}
