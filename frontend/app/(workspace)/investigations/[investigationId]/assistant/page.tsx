'use client';

import { FormEvent, KeyboardEvent, useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { FileSearch, Plus, Send, Sparkles } from 'lucide-react';
import { apiRequest } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { ApiErrorView, PageHeader } from '@/components/ui/resource-page';

type Citation = { ref: string; record_type: string; record_id: string; locator?: Record<string, unknown> | null };
type SectionItem = { text: string; refs: string[] };
type Sections = { facts: SectionItem[]; observations: SectionItem[]; hypotheses: SectionItem[]; recommendations: SectionItem[]; insufficient_evidence: SectionItem[] };
type Validation = { dropped_refs: string[]; downgraded: number; blocked_phrases: string[] };
type Message = { id: string; role: 'user' | 'assistant'; content: string; mode?: 'deterministic' | 'search_only' | 'llm' | null; sections?: Sections | null; citations?: Citation[]; validation?: Validation | null; disclaimer?: string | null; created_at: string };
type Conversation = { id: string; investigation_id: string; user_id: string; title: string | null; created_at: string };
type ConversationList = { items: Conversation[] };
type ConversationDetail = Conversation & { messages: Message[] };
type Status = { provider: string; configured: boolean; mode: 'llm' | 'search_only' };
type SearchResult = { ref: string; record_type: string; record_id: string; locator?: Record<string, unknown> | null; excerpt: string; score: number };
type SearchResponse = { query: string; items: SearchResult[]; disclaimer: string };
type AssistantAnswer = { id: string; mode: 'deterministic' | 'search_only' | 'llm'; content: string; sections: Sections; citations: Citation[]; validation: Validation; disclaimer: string; created_at: string };
type ReportDraft = AssistantAnswer & { conversation_id: string; title: string };

function showError(error: unknown) { return error instanceof Error ? error.message : 'The request could not be completed.'; }

function RefList({ citations }: { citations: Citation[] }) {
  if (!citations.length) return null;
  return <div className="assistant-citations"><strong>Sources</strong>{citations.map((citation) => <span className="badge mono" key={`${citation.ref}:${citation.record_id}`}>{citation.ref} · {citation.record_type}</span>)}</div>;
}

export default function AssistantPage() {
  const params = useParams<{ investigationId: string }>();
  const investigationId = encodeURIComponent(params.investigationId);
  const { token } = useAuth();
  const cache = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [searchText, setSearchText] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);
  const base = `/investigations/${investigationId}/assistant`;

  const status = useQuery({ queryKey: ['api', '/assistant/status'], queryFn: () => apiRequest<Status>('/assistant/status', { token }), enabled: Boolean(token) });
  const conversations = useQuery({ queryKey: ['api', `${base}/conversations`], queryFn: () => apiRequest<ConversationList>(`${base}/conversations`, { token }), enabled: Boolean(token) });
  useEffect(() => {
    if (!selectedId && conversations.data?.items.length) setSelectedId(conversations.data.items[0].id);
  }, [selectedId, conversations.data]);
  const detail = useQuery({ queryKey: ['api', `${base}/conversations/${selectedId}`], queryFn: () => apiRequest<ConversationDetail>(`${base}/conversations/${selectedId}`, { token }), enabled: Boolean(token && selectedId) });

  const createConversation = useMutation({
    mutationFn: () => apiRequest<Conversation>(`${base}/conversations`, { method: 'POST', token, body: JSON.stringify({ title: 'New conversation' }) }),
    onSuccess: async (conversation) => { setSelectedId(conversation.id); await cache.invalidateQueries({ queryKey: ['api', `${base}/conversations`] }); setLocalError(null); },
    onError: (error) => setLocalError(showError(error)),
  });
  const sendMessage = useMutation({
    mutationFn: (content: string) => apiRequest<AssistantAnswer>(`${base}/conversations/${selectedId}/messages`, { method: 'POST', token, body: JSON.stringify({ content }) }),
    onSuccess: async () => { setDraft(''); await Promise.all([cache.invalidateQueries({ queryKey: ['api', `${base}/conversations/${selectedId}`] }), cache.invalidateQueries({ queryKey: ['api', `${base}/conversations`] })]); setLocalError(null); },
    onError: (error) => setLocalError(showError(error)),
  });
  const search = useMutation({
    mutationFn: (query: string) => apiRequest<SearchResponse>(`${base}/search`, { method: 'POST', token, body: JSON.stringify({ query, record_types: ['evidence_chunk', 'event', 'note'], limit: 10 }) }),
    onError: (error) => setLocalError(showError(error)),
  });
  const reportDraft = useMutation({
    mutationFn: () => apiRequest<ReportDraft>(`${base}/report-draft`, { method: 'POST', token }),
    onSuccess: async (result) => { setSelectedId(result.conversation_id); await Promise.all([cache.invalidateQueries({ queryKey: ['api', `${base}/conversations`] }), cache.invalidateQueries({ queryKey: ['api', `${base}/conversations/${result.conversation_id}`] })]); setLocalError(null); },
    onError: (error) => setLocalError(showError(error)),
  });

  function submitMessage(event: FormEvent) {
    event.preventDefault();
    const content = draft.trim();
    if (!content) return;
    if (!selectedId) { setLocalError('Start a conversation before sending a message.'); return; }
    sendMessage.mutate(content);
  }
  function onComposerKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); }
  }
  function submitSearch(event: FormEvent) { event.preventDefault(); if (searchText.trim()) { setLocalError(null); search.mutate(searchText.trim()); } }

  return <>
    <PageHeader title="Investigation assistant" eyebrow="AI-assisted search" subtitle="Ask questions about this investigation, inspect cited sources, or search records directly." actions={<><button className="button" type="button" onClick={() => createConversation.mutate()} disabled={createConversation.isPending}><Plus size={15}/>New conversation</button><button className="button button-primary" type="button" onClick={() => reportDraft.mutate()} disabled={reportDraft.isPending}><Sparkles size={15}/>{reportDraft.isPending ? 'Drafting…' : 'Draft narrative'}</button></>} />
    <div className="notice notice-warning section-spacer"><strong>AI-assisted analysis — not forensic proof.</strong>{' '}{status.data?.mode === 'search_only' ? 'Search-only mode is active: matching source excerpts are returned without generated analysis.' : 'All generated statements are assistance for human review and must be checked against the record.'}</div>
    {status.error && <div className="section-spacer"><ApiErrorView error={status.error}/></div>}
    {localError && <div className="error-box section-spacer" role="alert">{localError}</div>}
    {conversations.error && <div className="section-spacer"><ApiErrorView error={conversations.error}/></div>}
    <div className="assistant-layout section-spacer">
      <aside className="panel assistant-sidebar" aria-label="Assistant conversations">
        <div className="panel-heading"><div><h2>Conversations</h2><p className="panel-description">Saved in this investigation</p></div></div>
        {!conversations.data && conversations.isPending && <div className="loading" role="status">Loading conversations…</div>}
        {conversations.data?.items.length === 0 && <div className="empty-state"><div><strong>No conversations yet</strong>Start a new conversation to ask about the records.</div></div>}
        <div className="assistant-conversation-list">{conversations.data?.items.map((item) => <button key={item.id} className={`assistant-conversation${selectedId === item.id ? ' selected' : ''}`} type="button" onClick={() => setSelectedId(item.id)}>{item.title || 'Untitled conversation'}<small>{new Date(item.created_at).toLocaleString()}</small></button>)}</div>
        <div className="divider"/>
        <form onSubmit={submitSearch} className="stack"><h3><FileSearch size={15} style={{verticalAlign:'-3px',marginRight:6}}/>Search records</h3><input className="input" value={searchText} onChange={(event) => setSearchText(event.target.value)} placeholder="Keyword or phrase" aria-label="Search investigation records" maxLength={2000}/><button className="button" type="submit" disabled={search.isPending || !searchText.trim()}>{search.isPending ? 'Searching…' : 'Search only'}</button></form>
        {search.data && <div className="assistant-search-results" aria-live="polite"><strong>{search.data.items.length} source result{search.data.items.length === 1 ? '' : 's'}</strong>{search.data.items.map((item) => <article key={`${item.record_id}:${item.ref}`}><span className="badge">{item.ref}</span><p>{item.excerpt}</p></article>)}</div>}
        {search.error && <ApiErrorView error={search.error}/>}
      </aside>
      <section className="panel assistant-chat" aria-label="Conversation">
        <div className="panel-heading"><div><h2>{detail.data?.title || 'Ask about this investigation'}</h2><p className="panel-description">{status.data ? (status.data.mode === 'llm' ? `Provider: ${status.data.provider}` : 'Search-only; no provider configured') : 'Assistant mode is provided by the API.'}</p></div></div>
        {!selectedId && <div className="empty-state"><div><strong>No conversation selected</strong>Create a conversation or choose one from the list.</div></div>}
        {selectedId && detail.isPending && <div className="loading" role="status">Loading conversation…</div>}
        {detail.error && <ApiErrorView error={detail.error}/>}
        {detail.data && <div className="assistant-transcript" role="log" aria-label="Conversation messages" aria-live="polite">{detail.data.messages.length === 0 && <div className="empty-state"><div><strong>Ask a question</strong>Answers use only records from this investigation and show citations where available.</div></div>}{detail.data.messages.map((message) => <article key={message.id} className={`assistant-message ${message.role}`}><div className="assistant-message-head"><strong>{message.role === 'user' ? 'You' : 'Tracepoint assistant'}</strong>{message.mode && <span className="badge">{message.mode.replace('_', ' ')}</span>}<time>{new Date(message.created_at).toLocaleTimeString()}</time></div><p className="assistant-message-content">{message.content}</p>{message.role === 'assistant' && message.validation && (message.validation.dropped_refs.length > 0 || message.validation.downgraded > 0 || message.validation.blocked_phrases.length > 0) && <div className="field-hint">Validation: {message.validation.dropped_refs.length} unsupported citation(s) removed, {message.validation.downgraded} uncited fact(s) downgraded, {message.validation.blocked_phrases.length} prohibited claim(s) withheld.</div>}{message.role === 'assistant' && <RefList citations={message.citations || []}/>}</article>)}</div>}
        <form onSubmit={submitMessage} className="assistant-composer"><textarea className="textarea" value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={onComposerKey} placeholder={selectedId ? 'Ask a question about evidence, events, or notes…' : 'Create a conversation to begin…'} maxLength={2000} disabled={!selectedId || sendMessage.isPending} aria-label="Your question"/><div className="assistant-composer-footer"><span className="field-hint">Enter to send · Shift+Enter for a new line</span><button className="button button-primary" type="submit" disabled={!selectedId || !draft.trim() || sendMessage.isPending}><Send size={15}/>{sendMessage.isPending ? 'Working…' : 'Send'}</button></div></form>
      </section>
    </div>
  </>;
}
