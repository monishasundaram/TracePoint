'use client';

import { useState, type FormEvent } from 'react';
import { useParams } from 'next/navigation';
import { Download, FilePlus2, RefreshCw, ShieldCheck } from 'lucide-react';
import { apiRequest } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useApiQuery } from '@/lib/queries';
import { ApiErrorView, PageHeader } from '@/components/ui/resource-page';

type Section = { id: string; label: string; description: string };
const SECTIONS: Section[] = [
  { id: 'case_overview', label: 'Case overview', description: 'Investigation identifiers, status, and generation context.' },
  { id: 'executive_summary', label: 'Executive summary', description: 'Concise summary based on stored investigation records.' },
  { id: 'scope_methodology', label: 'Scope and methodology', description: 'Report filters, source coverage, and method limitations.' },
  { id: 'evidence_inventory', label: 'Evidence inventory', description: 'Evidence metadata and file hashes.' },
  { id: 'integrity_status', label: 'Integrity status', description: 'Current recorded evidence integrity results.' },
  { id: 'processing_history', label: 'Processing history', description: 'Analysis job and processing outcomes.' },
  { id: 'timeline', label: 'Timeline', description: 'Events and their retained timestamp status.' },
  { id: 'timeline_quality', label: 'Timeline quality', description: 'Timestamp quality counts and cautions.' },
  { id: 'entity_index', label: 'Entity index', description: 'Entities persisted for this investigation.' },
  { id: 'relationship_analysis', label: 'Relationship analysis', description: 'Persisted graph relationships and review state.' },
  { id: 'findings_register', label: 'Findings register', description: 'Findings, statuses, and confidence levels.' },
  { id: 'finding_provenance', label: 'Finding provenance', description: 'Finding-to-source links and observations.' },
  { id: 'investigator_notes', label: 'Investigator notes', description: 'Investigation notes included as recorded.' },
  { id: 'custody_history', label: 'Custody history', description: 'Custody entries and the generation-time chain head.' },
  { id: 'audit_and_limitations', label: 'Audit and limitations', description: 'Audit chain snapshot and interpretation limits.' },
];
type Chain = { valid?: boolean; entries_checked?: number; head_hash?: string; head_seq?: number | null };
type Snapshot = { generated_at?: string; generated_by?: string; chains?: { custody?: Chain; audit?: Chain }; row_counts?: Record<string, number> };
type Report = { id: string; title: string; sha256: string; size_bytes: number; parameters: { sections?: string[]; date_from?: string | null; date_to?: string | null }; source_snapshot: Snapshot; generated_at: string };
type ReportPage = { items: Report[]; total: number };
function describeError(error: unknown) { return error instanceof Error ? error.message : 'The request failed.'; }
function formatSize(size: number) { return size < 1024 ? `${size} B` : `${(size / 1024).toFixed(1)} KB`; }
function snapshotHead(chain: Chain | undefined) { return chain?.head_hash || 'No chain head recorded'; }

export function ReportsView() {
  const { investigationId } = useParams<{ investigationId: string }>();
  const caseId = encodeURIComponent(investigationId);
  const { token } = useAuth();
  const reports = useApiQuery<ReportPage>(`/investigations/${caseId}/reports?page=1&page_size=100`);
  const [selected, setSelected] = useState<string[]>(SECTIONS.map((item) => item.id));
  const [title, setTitle] = useState(''); const [dateFrom, setDateFrom] = useState(''); const [dateTo, setDateTo] = useState('');
  const [busy, setBusy] = useState(false); const [downloading, setDownloading] = useState(''); const [error, setError] = useState(''); const [success, setSuccess] = useState('');
  function toggle(id: string) { setSelected((prev) => prev.includes(id) ? prev.filter((value) => value !== id) : [...prev, id]); }
  async function generate(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(''); setSuccess('');
    if (!selected.length) { setError('Choose at least one report section.'); setBusy(false); return; }
    if (dateFrom && dateTo && new Date(dateFrom) > new Date(dateTo)) { setError('The start date must be before the end date.'); setBusy(false); return; }
    const body: Record<string, unknown> = { sections: selected };
    if (title.trim()) body.title = title.trim();
    if (dateFrom) body.date_from = new Date(dateFrom).toISOString();
    if (dateTo) body.date_to = new Date(dateTo).toISOString();
    try {
      const created = await apiRequest<Report>(`/investigations/${caseId}/reports`, { method: 'POST', token, body: JSON.stringify(body) });
      setSuccess(`Report ${created.id} was generated and its PDF hash was recorded.`);
      void reports.refetch();
    } catch (e) { setError(describeError(e)); } finally { setBusy(false); }
  }
  async function download(report: Report) {
    setDownloading(report.id); setError('');
    try {
      const blob = await apiRequest<Blob>(`/investigations/${caseId}/reports/${encodeURIComponent(report.id)}/download`, { token });
      const url = URL.createObjectURL(blob); const anchor = document.createElement('a'); anchor.href = url; anchor.download = `tracepoint-report-${report.id}.pdf`; anchor.click(); URL.revokeObjectURL(url);
    } catch (e) { setError(describeError(e)); } finally { setDownloading(''); }
  }
  const selectedAll = selected.length === SECTIONS.length;
  return <>
    <PageHeader title="Reports" subtitle="Generate PDF reports from persisted investigation data. Each report records its generation-time custody and audit chain heads." eyebrow="Reporting" actions={<button className="button button-quiet" type="button" onClick={() => void reports.refetch()} aria-label="Refresh reports"><RefreshCw size={15}/>Refresh</button>} />
    {error && <div className="section-spacer"><ApiErrorView error={new Error(error)} /></div>}
    {success && <div className="notice section-spacer" role="status">{success}</div>}
    <div className="two-col section-spacer">
      <form className="panel" onSubmit={generate}>
        <div className="panel-heading"><div><h2><FilePlus2 size={18} style={{ verticalAlign: '-4px', marginRight: 7 }}/>Generate a report</h2><p className="panel-description">The generated PDF is immutable; later changes appear only in a new report.</p></div></div>
        <div className="field"><label htmlFor="report-title">Report title (optional)</label><input className="input" id="report-title" maxLength={200} minLength={3} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Defaults to the investigation report title" /></div>
        <div className="form-grid"><div className="field"><label htmlFor="report-from">Timeline start (optional)</label><input className="input" type="datetime-local" id="report-from" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} /><small className="field-hint">Your browser converts this local time to an explicit offset before sending.</small></div><div className="field"><label htmlFor="report-to">Timeline end (optional)</label><input className="input" type="datetime-local" id="report-to" value={dateTo} onChange={(e) => setDateTo(e.target.value)} /><small className="field-hint">Only the timeline date filter is affected.</small></div></div>
        <div className="panel-heading" style={{ alignItems: 'center', marginTop: 10 }}><div><h3>PDF sections ({selected.length}/{SECTIONS.length})</h3><p className="panel-description">All 15 required sections are selected by default.</p></div><button className="button button-quiet" type="button" onClick={() => setSelected(selectedAll ? [] : SECTIONS.map((item) => item.id))}>{selectedAll ? 'Clear all' : 'Select all'}</button></div>
        <div className="grid grid-2" style={{ gap: 8 }}>{SECTIONS.map((section) => <label key={section.id} className="assistant-conversation" style={{ display: 'flex', gap: 10, alignItems: 'flex-start', cursor: 'pointer' }}><input type="checkbox" checked={selected.includes(section.id)} onChange={() => toggle(section.id)} style={{ marginTop: 4, accentColor: 'var(--accent)' }}/><span><strong>{section.label}</strong><small style={{ whiteSpace: 'normal' }}>{section.description}</small><span className="field-hint mono">{section.id}</span></span></label>)}</div>
        <div className="form-actions"><button className="button button-primary" type="submit" disabled={busy || !selected.length}><FilePlus2 size={15}/>{busy ? 'Building PDF…' : 'Generate PDF report'}</button></div>
        <p className="field-hint">Generation is synchronous. Large investigations may take longer; the report record and PDF hash are committed together.</p>
      </form>
      <section className="panel">
        <div className="panel-heading"><div><h2>Generation integrity</h2><p className="panel-description">Every output includes a point-in-time snapshot of both hash chains.</p></div><ShieldCheck color="var(--accent)"/></div>
        <div className="stack"><div className="notice"><strong>Database-derived</strong><br/>Report sections are assembled from investigation, evidence, event, graph, finding, notes, custody, and audit rows. No placeholder facts are inserted.</div><div className="notice"><strong>Chain snapshot</strong><br/>The chain heads are captured while append locks are held and written inside the PDF. Later downloads add new activity but do not alter the immutable generation snapshot.</div><div className="notice notice-warning"><strong>Interpretation</strong><br/>A valid hash chain detects uncoordinated changes; it does not prove that a privileged operator could not recompute the full chain.</div></div>
      </section>
    </div>
    <section className="panel section-spacer">
      <div className="panel-heading"><div><h2>Report history</h2><p className="panel-description">{reports.data?.total ?? '—'} report records · every download re-verifies the stored PDF hash.</p></div><button className="button button-quiet" type="button" onClick={() => void reports.refetch()} aria-label="Refresh report history"><RefreshCw size={15}/></button></div>
      {reports.isPending && <div className="loading" role="status">Loading reports…</div>}
      {reports.error && <ApiErrorView error={reports.error}/ >}
      {reports.data && !reports.data.items.length && <div className="empty-state"><div><strong>No reports generated</strong>Choose sections and generate the first PDF for this investigation.</div></div>}
      {!!reports.data?.items.length && <div className="data-table-wrap"><table className="data-table"><thead><tr><th>Report</th><th>Generated</th><th>Sections</th><th>File</th><th>Chain snapshot</th><th>Action</th></tr></thead><tbody>{reports.data.items.map((report) => {
        const custody = report.source_snapshot?.chains?.custody; const audit = report.source_snapshot?.chains?.audit;
        return <tr key={report.id}><td><strong>{report.title}</strong><div className="mono">{report.id}</div><div className="mono">SHA-256 {report.sha256}</div></td><td>{new Date(report.generated_at).toLocaleString()}</td><td>{report.parameters.sections?.length ?? 0} selected<br/><span className="field-hint">{report.parameters.sections?.map((id) => SECTIONS.find((s) => s.id === id)?.label ?? id).join(', ')}</span></td><td>{formatSize(report.size_bytes)}</td><td><span className={`badge ${custody?.valid && audit?.valid ? 'badge-success' : 'badge-critical'}`}>{custody?.valid && audit?.valid ? 'Verified at generation' : 'Snapshot unavailable'}</span><div className="field-hint">Custody seq {custody?.head_seq ?? 0} · {snapshotHead(custody)}</div><div className="field-hint">Audit seq {audit?.head_seq ?? 0} · {snapshotHead(audit)}</div></td><td><button className="button button-primary" type="button" disabled={!!downloading} onClick={() => void download(report)}><Download size={14}/>{downloading === report.id ? 'Verifying…' : 'Download PDF'}</button></td></tr>;
      })}</tbody></table></div>}
    </section>
  </>;
}
