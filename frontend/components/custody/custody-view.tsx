'use client';

import { useParams } from 'next/navigation';
import { useState } from 'react';
import { AlertTriangle, CheckCircle2, ShieldCheck } from 'lucide-react';
import { apiRequest, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useApiQuery } from '@/lib/queries';
import { ApiErrorView, PageHeader } from '@/components/ui/resource-page';

type IntegritySummary = {
  total: number;
  verified: number;
  unverified: number;
  mismatch: number;
  missing: number;
  last_verified_at: string | null;
};

type ChainVerification = {
  valid: boolean;
  entries_checked: number;
  head_hash: string | null;
  first_invalid_seq: number | null;
  reason: string | null;
};

type CustodyEntry = {
  seq: number;
  action: string;
  evidence_display_id: string | null;
  actor_name: string | null;
  occurred_at: string;
  details: Record<string, unknown>;
  entry_hash: string;
};

type Page<T> = { items: T[]; total: number };
type VerificationState = { result: ChainVerification; checkedAt: string };

function Metric({ label, value, tone }: { label: string; value: number; tone?: 'warning' | 'critical' }) {
  const color = tone === 'critical' ? 'var(--critical)' : tone === 'warning' ? 'var(--warning)' : undefined;
  return <div className="metric panel" style={{ padding: 14 }}><div className="metric-label">{label}</div><div className="metric-value" style={{ color }}>{value}</div></div>;
}

function formatDate(value: string | null) {
  if (!value) return 'Never';
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString();
}

export function CustodyView() {
  const { investigationId } = useParams<{ investigationId: string }>();
  const id = encodeURIComponent(investigationId);
  const { token } = useAuth();
  const custody = useApiQuery<Page<CustodyEntry>>(`/investigations/${id}/custody?page=1&page_size=100`);
  const integrity = useApiQuery<IntegritySummary>(`/investigations/${id}/integrity`);
  const [verification, setVerification] = useState<VerificationState | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function verify() {
    setBusy(true);
    setError('');
    try {
      const result = await apiRequest<ChainVerification>(`/investigations/${id}/custody/verify`, { method: 'POST', token });
      setVerification({ result, checkedAt: new Date().toISOString() });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Chain verification failed.');
    } finally {
      setBusy(false);
    }
  }

  const integrityData = integrity.data;
  const verificationResult = verification?.result;

  return <>
    <PageHeader
      title="Custody & integrity"
      subtitle="Review the investigation’s custody activity, file-hash status, and hash-chain verification details."
      eyebrow="Evidence integrity"
      actions={<button className="button button-primary" onClick={verify} disabled={busy} aria-busy={busy}><ShieldCheck />{busy ? 'Verifying…' : 'Verify custody chain'}</button>}
    />
    {error && <div style={{ marginBottom: 16 }}><ApiErrorView error={new Error(error)} /></div>}
    <div className="notice notice-warning" role="note" style={{ marginBottom: 16 }}>
      A valid chain detects edits, reordering, and gaps within the stored entries. It cannot detect deletion of the final entries without an independently stored chain-head value, and it does not prove that a privileged operator could not rewrite and recompute the chain.
    </div>

    <div className="grid grid-2">
      <section className="panel" aria-labelledby="integrity-heading">
        <div className="panel-heading"><div><h2 id="integrity-heading">Evidence-file integrity</h2><p className="panel-description">Current hash checks against the SHA-256 recorded at upload.</p></div></div>
        {integrity.isPending && <div className="loading" aria-label="Loading integrity summary" />}
        {integrity.error && <ApiErrorView error={integrity.error} />}
        {integrityData && <>
          <div className="grid grid-2">
            <Metric label="Evidence items" value={integrityData.total} />
            <Metric label="Verified" value={integrityData.verified} />
            <Metric label="Not yet verified" value={integrityData.unverified} tone="warning" />
            <Metric label="Mismatch / missing" value={integrityData.mismatch + integrityData.missing} tone={integrityData.mismatch + integrityData.missing ? 'critical' : undefined} />
          </div>
          <p className="panel-description" style={{ marginTop: 14 }}>Last file verification: <strong>{formatDate(integrityData.last_verified_at)}</strong></p>
        </>}
      </section>

      <section className="panel" aria-labelledby="verification-heading" aria-live="polite">
        <div className="panel-heading"><div><h2 id="verification-heading">Custody-chain verification</h2><p className="panel-description">Checks sequence continuity, links, and recomputed entry hashes.</p></div></div>
        {!verificationResult && <div className="empty-state"><div><strong>Verification not run</strong>Run a check to see the live chain result.</div></div>}
        {verificationResult && <>
          <div className="notice" style={{ borderColor: verificationResult.valid ? '#22c55e66' : '#ef444466', background: verificationResult.valid ? '#22c55e0d' : '#ef44440d', color: verificationResult.valid ? '#bbf7d0' : '#fecaca' }}>
            {verificationResult.valid ? <CheckCircle2 size={18} style={{ verticalAlign: 'middle', marginRight: 7 }} /> : <AlertTriangle size={18} style={{ verticalAlign: 'middle', marginRight: 7 }} />}
            <strong>{verificationResult.valid ? 'Chain valid' : 'Chain verification failed'}</strong>
            <span> — {verificationResult.entries_checked} entr{verificationResult.entries_checked === 1 ? 'y' : 'ies'} checked</span>
          </div>
          <dl style={{ display: 'grid', gridTemplateColumns: 'minmax(120px,.45fr) minmax(0,1fr)', gap: '9px 14px', margin: '16px 0 0' }}>
            <dt className="metric-label">Chain head</dt><dd className="mono" style={{ margin: 0, overflowWrap: 'anywhere' }}>{verificationResult.head_hash ?? 'No entries'}</dd>
            {!verificationResult.valid && <><dt className="metric-label">First invalid sequence</dt><dd style={{ margin: 0 }}>{verificationResult.first_invalid_seq ?? 'Not identified'}</dd><dt className="metric-label">Reason</dt><dd style={{ margin: 0 }}>{verificationResult.reason ?? 'The verifier did not provide a reason.'}</dd></>}
            <dt className="metric-label">Checked at</dt><dd style={{ margin: 0 }}>{formatDate(verification.checkedAt)}</dd>
          </dl>
        </>}
      </section>
    </div>

    <section className="panel section-spacer">
      <div className="panel-heading"><div><h2>Custody activity</h2><p className="panel-description">Server-recorded activity for this investigation. Showing the latest {custody.data?.items.length ?? 0} of {custody.data?.total ?? 0} entries.</p></div></div>
      {custody.isPending && <div className="loading" aria-label="Loading custody activity" />}
      {custody.error && <ApiErrorView error={custody.error} />}
      {custody.data && (custody.data.items.length === 0 ? <div className="empty-state"><div><strong>No custody entries</strong>Activity will appear here as evidence is handled.</div></div> :
        <div className="data-table-wrap"><table className="data-table"><thead><tr><th>Sequence</th><th>Time</th><th>Action</th><th>Evidence</th><th>Actor</th><th>Entry hash</th></tr></thead><tbody>
          {custody.data.items.map((entry) => <tr key={entry.seq}><td>{entry.seq}</td><td>{formatDate(entry.occurred_at)}</td><td><span className="badge">{entry.action}</span></td><td>{entry.evidence_display_id ?? '—'}</td><td>{entry.actor_name ?? 'Unknown'}</td><td className="mono">{entry.entry_hash}</td></tr>)}
        </tbody></table></div>
      )}
    </section>
  </>;
}
