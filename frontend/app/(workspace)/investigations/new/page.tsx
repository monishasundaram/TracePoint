'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { FormEvent, useState } from 'react';
import { apiRequest, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { PageHeader } from '@/components/ui/resource-page';

export default function NewInvestigationPage() {
  const { token } = useAuth(); const router = useRouter();
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('');
    const form = new FormData(event.currentTarget);
    try {
      const result = await apiRequest<{id?: string; investigation_id?: string}>('/investigations', { method:'POST', token, body:JSON.stringify({title:String(form.get('title')||''),description:String(form.get('description')||''),tags:String(form.get('tags')||'').split(',').map((v)=>v.trim()).filter(Boolean)}) });
      const id = result.id || result.investigation_id;
      if (!id) throw new Error('The API did not return an investigation identifier.');
      router.replace(`/investigations/${encodeURIComponent(id)}`);
    } catch (e) { setError(e instanceof ApiError ? e.message : e instanceof Error ? e.message : 'Unable to create investigation.'); }
    finally { setBusy(false); }
  }
  return <><PageHeader title="New investigation" subtitle="The backend assigns the case number and records the creator as lead." eyebrow="Case management" actions={<Link href="/investigations" className="button">Cancel</Link>}/><section className="panel" style={{maxWidth:760}}><form onSubmit={submit}><div className="field"><label htmlFor="title">Investigation title</label><input className="input" id="title" name="title" maxLength={200} required/></div><div className="field"><label htmlFor="description">Description</label><textarea className="textarea" id="description" name="description" maxLength={10000}/></div><div className="field"><label htmlFor="tags">Tags</label><input className="input" id="tags" name="tags" placeholder="Comma-separated labels"/><span className="field-hint">Labels only; do not include sensitive credentials or secrets.</span></div>{error && <div className="error-box" role="alert">{error}</div>}<div className="form-actions"><button className="button button-primary" disabled={busy}>{busy?'Creating…':'Create investigation'}</button></div></form></section></>;
}
