'use client';

import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { useParams } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { Plus, RefreshCw, Save, Search, ShieldCheck } from 'lucide-react';
import { apiRequest } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useApiQuery } from '@/lib/queries';
import { ApiErrorView, PageHeader } from '@/components/ui/resource-page';

type Status = 'draft' | 'under_review' | 'confirmed' | 'rejected' | 'superseded';
type Confidence = 'undetermined' | 'low' | 'medium' | 'high';
type LinkType = 'evidence' | 'event' | 'entity' | 'relationship';
type FindingLink = { link_type: LinkType; target_id: string; target_label: string; observation: string };
type Finding = {
  id: string; finding_no: number; display_id: string; title: string; category: string | null;
  summary: string; status: Status; confidence: Confidence; limitations: string; link_count: number;
  author_name?: string | null; links: FindingLink[]; created_at: string;
};
type FindingPage = { items: Finding[]; total: number };
type Target = { id: string; display_id?: string; label?: string; entity_type?: string; title?: string; original_filename?: string };
type Page<T> = { items?: T[] };
type GraphTargets = { edges?: { id: string; relation_type: string; basis: string; status: string }[] };

const transitions: Record<Status, Status[]> = {
  draft: ['under_review', 'rejected'], under_review: ['draft', 'confirmed', 'rejected'],
  confirmed: ['superseded'], rejected: ['draft', 'superseded'], superseded: [],
};
function records<T>(value: Page<T> | T[] | undefined): T[] {
  return Array.isArray(value) ? value : value?.items ?? [];
}
function readable(error: unknown): string {
  return error instanceof Error ? error.message : 'The request failed.';
}

export function FindingsView() {
  const { investigationId } = useParams<{ investigationId: string }>();
  const caseId = encodeURIComponent(investigationId);
  const [search, setSearch] = useState('');
  const list = useApiQuery<FindingPage>(`/investigations/${caseId}/findings?page=1&page_size=100${search.trim() ? `&q=${encodeURIComponent(search.trim())}` : ''}`);
  const [selectedId, setSelectedId] = useState('');
  const { token } = useAuth();
  const queryClient = useQueryClient();

  useEffect(() => {
    if (list.data?.items?.length && (!selectedId || !list.data.items.some((item) => item.id === selectedId))) {
      setSelectedId(list.data.items[0].id);
    }
    if (!list.isPending && !list.data?.items?.length) setSelectedId('');
  }, [list.data, list.isPending, selectedId]);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['api'] });
  return <>
    <PageHeader title="Findings" subtitle="Record reviewable conclusions, preserve source provenance, and enforce workflow constraints through the API." eyebrow="Analysis" />
    <div className="grid grid-2" style={{ alignItems: 'start' }}>
      <section className="panel">
        <div className="panel-heading"><div><h2>Investigation findings</h2><p className="panel-description">{list.data?.total ?? '—'} records · linked sources remain within this investigation.</p></div><button className="button button-quiet" type="button" onClick={() => void list.refetch()} aria-label="Refresh findings"><RefreshCw size={15}/></button></div>
        <div className="search-row"><label className="inline-form" style={{ flex: 1 }}><Search size={16}/><input className="input" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search title, summary, or limitations" aria-label="Search findings" /></label></div>
        {list.isPending && <div className="loading" role="status">Loading findings…</div>}
        {list.error && <ApiErrorView error={list.error}/ >}
        {list.data && !list.data.items.length && <div className="empty-state"><div><strong>No findings yet</strong>Create a draft finding to begin recording an analysis result.</div></div>}
        {!!list.data?.items.length && <div className="stack" style={{ gap: 8 }}>{list.data.items.map((item) => <button key={item.id} type="button" className={`assistant-conversation${selectedId === item.id ? ' selected' : ''}`} onClick={() => setSelectedId(item.id)}>
          <span style={{ display: 'flex', justifyContent: 'space-between', gap: 10, alignItems: 'center' }}><strong>{item.display_id} · {item.title}</strong><span className={`badge ${item.status === 'confirmed' ? 'badge-success' : item.status === 'rejected' ? 'badge-critical' : item.status === 'under_review' ? 'badge-warning' : ''}`}>{item.status.replaceAll('_', ' ')}</span></span>
          <small>{item.category || 'Uncategorised'} · {item.confidence} confidence · {item.link_count} source{item.link_count === 1 ? '' : 's'}</small>
        </button>)}</div>}
      </section>
      <CreateFinding caseId={caseId} token={token} onCreated={(id) => { setSelectedId(id); void refresh(); }} />
      {selectedId && <FindingEditor key={selectedId} caseId={caseId} findingId={selectedId} token={token} onChanged={() => { void refresh(); void list.refetch(); }} />}
      {selectedId && <SourceLinksEditor key={`links-${selectedId}`} caseId={caseId} findingId={selectedId} token={token} onChanged={() => { void refresh(); void list.refetch(); }} />}
    </div>
  </>;
}

function CreateFinding({ caseId, token, onCreated }: { caseId: string; token: string | null; onCreated: (id: string) => void }) {
  const [title, setTitle] = useState('');
  const [category, setCategory] = useState('');
  const [summary, setSummary] = useState('');
  const [confidence, setConfidence] = useState<Confidence>('undetermined');
  const [limitations, setLimitations] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const result = await apiRequest<Finding>(`/investigations/${caseId}/findings`, { method: 'POST', token, body: JSON.stringify({ title, category: category || null, summary, confidence, limitations }) });
      setTitle(''); setCategory(''); setSummary(''); setConfidence('undetermined'); setLimitations(''); onCreated(result.id);
    } catch (e) { setError(readable(e)); } finally { setBusy(false); }
  }
  return <section className="panel">
    <div className="panel-heading"><div><h2><Plus size={17} style={{ verticalAlign: '-3px', marginRight: 6 }}/>New finding</h2><p className="panel-description">New records start as drafts; confirmation requires confidence and provenance.</p></div></div>
    <form onSubmit={submit}>
      <div className="field"><label htmlFor="finding-title">Title</label><input id="finding-title" className="input" minLength={3} maxLength={200} required value={title} onChange={(e) => setTitle(e.target.value)} /></div>
      <div className="form-grid"><div className="field"><label htmlFor="finding-category">Category</label><input id="finding-category" className="input" maxLength={100} value={category} onChange={(e) => setCategory(e.target.value)} placeholder="e.g. account access" /></div><div className="field"><label htmlFor="finding-confidence">Confidence</label><select id="finding-confidence" className="select" value={confidence} onChange={(e) => setConfidence(e.target.value as Confidence)}>{['undetermined','low','medium','high'].map((v) => <option key={v} value={v}>{v}</option>)}</select></div></div>
      <div className="field"><label htmlFor="finding-summary">Summary</label><textarea id="finding-summary" className="textarea" minLength={1} maxLength={20000} required value={summary} onChange={(e) => setSummary(e.target.value)} /></div>
      <div className="field"><label htmlFor="finding-limitations">Limitations</label><textarea id="finding-limitations" className="textarea" maxLength={20000} value={limitations} onChange={(e) => setLimitations(e.target.value)} placeholder="State uncertainty or gaps in the available material." /></div>
      {error && <div className="error-box" role="alert">{error}</div>}
      <div className="form-actions"><button className="button button-primary" disabled={busy} type="submit"><Plus size={15}/>{busy ? 'Creating…' : 'Create draft'}</button></div>
    </form>
  </section>;
}

function FindingEditor({ caseId, findingId, token, onChanged }: { caseId: string; findingId: string; token: string | null; onChanged: () => void }) {
  const endpoint = `/investigations/${caseId}/findings/${encodeURIComponent(findingId)}`;
  const detail = useApiQuery<Finding>(endpoint);
  const [title, setTitle] = useState(''); const [category, setCategory] = useState('');
  const [summary, setSummary] = useState(''); const [confidence, setConfidence] = useState<Confidence>('undetermined'); const [limitations, setLimitations] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  useEffect(() => { if (detail.data) { setTitle(detail.data.title); setCategory(detail.data.category ?? ''); setSummary(detail.data.summary); setConfidence(detail.data.confidence); setLimitations(detail.data.limitations); } }, [detail.data]);
  async function save(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try { await apiRequest(endpoint, { method: 'PATCH', token, body: JSON.stringify({ title, category: category || null, summary, confidence, limitations }) }); onChanged(); }
    catch (e) { setError(readable(e)); } finally { setBusy(false); }
  }
  async function changeStatus(status: Status) {
    setBusy(true); setError('');
    try { await apiRequest(endpoint + '/status', { method: 'POST', token, body: JSON.stringify({ status }) }); onChanged(); void detail.refetch(); }
    catch (e) { setError(readable(e)); } finally { setBusy(false); }
  }
  if (detail.isPending) return <section className="panel"><div className="loading">Loading finding detail…</div></section>;
  if (detail.error) return <section className="panel"><ApiErrorView error={detail.error}/></section>;
  if (!detail.data) return null;
  const finding = detail.data;
  const allowed = transitions[finding.status];
  const needsInputs = finding.confidence === 'undetermined' || finding.link_count < 1;
  return <section className="panel">
    <div className="panel-heading"><div><h2>{finding.display_id} · Review</h2><p className="panel-description">Created {new Date(finding.created_at).toLocaleString()} · author {finding.author_name || 'unknown'}</p></div><span className={`badge ${finding.status === 'confirmed' ? 'badge-success' : finding.status === 'rejected' ? 'badge-critical' : finding.status === 'under_review' ? 'badge-warning' : ''}`}>{finding.status.replaceAll('_', ' ')}</span></div>
    <form onSubmit={save}>
      <div className="field"><label htmlFor="edit-title">Title</label><input id="edit-title" className="input" minLength={3} maxLength={200} required value={title} onChange={(e) => setTitle(e.target.value)} /></div>
      <div className="form-grid"><div className="field"><label htmlFor="edit-category">Category</label><input id="edit-category" className="input" maxLength={100} value={category} onChange={(e) => setCategory(e.target.value)} /></div><div className="field"><label htmlFor="edit-confidence">Confidence</label><select id="edit-confidence" className="select" value={confidence} onChange={(e) => setConfidence(e.target.value as Confidence)}>{['undetermined','low','medium','high'].map((v) => <option key={v}>{v}</option>)}</select></div></div>
      <div className="field"><label htmlFor="edit-summary">Summary</label><textarea id="edit-summary" className="textarea" maxLength={20000} required value={summary} onChange={(e) => setSummary(e.target.value)} /></div>
      <div className="field"><label htmlFor="edit-limitations">Limitations</label><textarea id="edit-limitations" className="textarea" maxLength={20000} value={limitations} onChange={(e) => setLimitations(e.target.value)} /></div>
      {error && <div className="error-box" role="alert">{error}</div>}
      <div className="form-actions"><button className="button button-primary" type="submit" disabled={busy}><Save size={15}/>{busy ? 'Saving…' : 'Save changes'}</button></div>
    </form>
    <div className="divider"/><h3>Workflow transition</h3><p className="field-hint">Confirmation is blocked until confidence is determined and at least one source is linked. Invalid transitions are rejected by the server.</p>
    <div className="header-actions" style={{ marginTop: 12 }}>{allowed.map((status) => <button key={status} type="button" className={`button ${status === 'confirmed' ? 'button-primary' : ''}`} disabled={busy || (status === 'confirmed' && needsInputs)} onClick={() => void changeStatus(status)}>{status === 'confirmed' && <ShieldCheck size={14}/>}Move to {status.replaceAll('_', ' ')}</button>)}</div>
  </section>;
}

function SourceLinksEditor({ caseId, findingId, token, onChanged }: { caseId: string; findingId: string; token: string | null; onChanged: () => void }) {
  const detail = useApiQuery<Finding>(`/investigations/${caseId}/findings/${encodeURIComponent(findingId)}`);
  const evidence = useApiQuery<Page<Target>>(`/investigations/${caseId}/evidence?page=1&page_size=100`);
  const events = useApiQuery<Page<Target>>(`/investigations/${caseId}/events?page=1&page_size=100&include_undated=true`);
  const entities = useApiQuery<Page<Target>>(`/investigations/${caseId}/entities?page=1&page_size=100`);
  const relationships = useApiQuery<GraphTargets>(`/investigations/${caseId}/graph?include_rejected=true`);
  const [type, setType] = useState<LinkType>('evidence'); const [targetId, setTargetId] = useState(''); const [observation, setObservation] = useState('');
  const [draft, setDraft] = useState<FindingLink[]>([]); const [dirty, setDirty] = useState(false); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  useEffect(() => { if (detail.data && !dirty) setDraft(detail.data.links); }, [detail.data, dirty]);
  const options = useMemo(() => {
    if (type === 'relationship') return (relationships.data?.edges ?? []).map((edge) => ({
      id: edge.id, label: `${edge.relation_type} · ${edge.basis} · ${edge.status}`,
    }));
    const raw: Target[] = type === 'evidence' ? records(evidence.data as Page<Target> | undefined)
      : type === 'event' ? records(events.data as Page<Target> | undefined)
      : records(entities.data as Page<Target> | undefined);
    return raw.map((item) => ({ id: item.id, label: item.display_id || item.label || item.title || item.original_filename || item.id }));
  }, [type, evidence.data, events.data, entities.data, relationships.data]);
  function addLink() {
    if (!targetId.trim() || draft.some((link) => link.link_type === type && link.target_id === targetId.trim())) return;
    const label = options.find((item) => item.id === targetId.trim())?.label || targetId.trim();
    setDraft((prev) => [...prev, { link_type: type, target_id: targetId.trim(), target_label: label, observation: observation.trim() }]);
    setTargetId(''); setObservation(''); setDirty(true);
  }
  function removeLink(link: FindingLink) { setDraft((prev) => prev.filter((item) => !(item.link_type === link.link_type && item.target_id === link.target_id))); setDirty(true); }
  async function saveLinks() {
    setBusy(true); setError('');
    try {
      const body = { links: draft.map(({ link_type, target_id, observation }) => ({ link_type, target_id, observation })) };
      await apiRequest(`/investigations/${caseId}/findings/${encodeURIComponent(findingId)}/links`, { method: 'PUT', token, body: JSON.stringify(body) });
      setDirty(false); onChanged(); void detail.refetch();
    } catch (e) { setError(readable(e)); } finally { setBusy(false); }
  }
  return <section className="panel">
    <div className="panel-heading"><div><h2>Source provenance</h2><p className="panel-description">Add evidence, events, entities, or relationships from this investigation only.</p></div><span className="badge">{draft.length} linked</span></div>
    {error && <div className="error-box" role="alert" style={{ marginBottom: 12 }}>{error}</div>}
    {!draft.length && <div className="empty-state" style={{ minHeight: 90 }}><div><strong>No sources linked</strong>Link the records that support or qualify this finding.</div></div>}
    {!!draft.length && <div className="stack" style={{ gap: 8, marginBottom: 16 }}>{draft.map((link) => <article key={`${link.link_type}:${link.target_id}`} className="assistant-conversation"><div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}><strong>{link.link_type} · {link.target_label}</strong><button type="button" className="button button-danger" onClick={() => removeLink(link)} aria-label={`Remove ${link.target_label}`}>Remove</button></div><div className="field-hint mono">{link.target_id}</div>{link.observation && <p style={{ margin: '7px 0 0' }}>{link.observation}</p>}</article>)}</div>}
    <div className="form-grid"><div className="field"><label htmlFor="source-type">Source type</label><select id="source-type" className="select" value={type} onChange={(e) => { setType(e.target.value as LinkType); setTargetId(''); }}>{(['evidence','event','entity','relationship'] as LinkType[]).map((value) => <option key={value}>{value}</option>)}</select></div><div className="field"><label htmlFor="source-target">Target record</label>{options.length ? <select id="source-target" className="select" value={targetId} onChange={(e) => setTargetId(e.target.value)}><option value="">Choose a {type}…</option>{options.map((item) => <option key={item.id} value={item.id}>{item.label} · {item.id}</option>)}</select> : <input id="source-target" className="input" value={targetId} onChange={(e) => setTargetId(e.target.value)} placeholder="Paste source UUID" aria-describedby="source-target-hint" />}<small id="source-target-hint" className="field-hint">{options.length ? `${options.length} source records available.` : 'Enter the UUID; the API validates that it belongs to this investigation.'}</small></div></div>
    <div className="field"><label htmlFor="source-observation">Observation / relevance</label><input id="source-observation" className="input" maxLength={5000} value={observation} onChange={(e) => setObservation(e.target.value)} placeholder="How this source relates to the finding" /></div>
    <div className="form-actions" style={{ justifyContent: 'space-between' }}><button className="button" type="button" disabled={!targetId.trim()} onClick={addLink}><Plus size={14}/>Add source</button><button className="button button-primary" type="button" disabled={busy || !dirty} onClick={() => void saveLinks()}><Save size={14}/>{busy ? 'Saving…' : 'Save provenance'}</button></div>
  </section>;
}
