'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useState } from 'react';
import { Download, Fingerprint } from 'lucide-react';
import { apiRequest, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useApiQuery } from '@/lib/queries';
import { TimelineBuilder } from '@/components/evidence/timeline-builder';
import { ApiErrorView, PageHeader, ResourceData } from '@/components/ui/resource-page';

export function EvidenceDetail(){const {investigationId,evidenceId}=useParams<{investigationId:string;evidenceId:string}>();const caseId=encodeURIComponent(investigationId),fileId=encodeURIComponent(evidenceId);const {token}=useAuth();const query=useApiQuery<unknown>(`/investigations/${caseId}/evidence/${fileId}`);const [actionError,setActionError]=useState('');const [verification,setVerification]=useState<unknown>(null);const [busy,setBusy]=useState(false);
  async function verify(){setBusy(true);setActionError('');try{setVerification(await apiRequest(`/investigations/${caseId}/evidence/${fileId}/verify`,{method:'POST',token}));}catch(e){setActionError(e instanceof ApiError?e.message:'Verification request failed.');}finally{setBusy(false);}}
  async function download(){setBusy(true);setActionError('');try{const blob=await apiRequest<Blob>(`/investigations/${caseId}/evidence/${fileId}/download`,{token});const url=URL.createObjectURL(blob);const anchor=document.createElement('a');anchor.href=url;anchor.download=`evidence-${fileId}`;anchor.click();URL.revokeObjectURL(url);}catch(e){setActionError(e instanceof ApiError?e.message:'Download failed.');}finally{setBusy(false);}}
  return <><PageHeader title="Evidence record" subtitle="Source metadata is read from the protected evidence API. Original file bytes are only downloaded on explicit action." eyebrow="Evidence" actions={<Link className="button" href={`/investigations/${caseId}/evidence`}>All evidence</Link>}/><div className="two-col"><section className="panel"><div className="panel-heading"><div><h2>Record details</h2><p className="panel-description">Evidence ID <span className="mono">{evidenceId}</span></p></div></div>{query.isPending&&<div className="loading">Loading evidence record…</div>}{query.error&&<ApiErrorView error={query.error}/ >}{query.data!==undefined&&<ResourceData data={query.data}/>}</section><section className="panel"><div className="panel-heading"><div><h2>Integrity actions</h2><p className="panel-description">Verification recomputes the stored content hash on the server.</p></div><Fingerprint color="var(--accent)"/></div><div className="stack"><button className="button button-primary" onClick={verify} disabled={busy}>Verify recorded hash</button><button className="button" onClick={download} disabled={busy}><Download/>Download original</button>{actionError&&<div className="error-box" role="alert">{actionError}</div>}{verification!==null&&<><h3>Verification response</h3><ResourceData data={verification}/></>}</div><div className="divider"/><p className="field-hint">A mismatch means current content differs from the recorded hash; it does not establish cause or intent.</p></section></div><TimelineBuilder caseId={caseId} fileId={fileId}/></>;
}
