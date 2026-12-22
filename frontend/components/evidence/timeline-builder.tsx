'use client';

import Link from 'next/link';
import { useState } from 'react';
import { apiRequest, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';

export function TimelineBuilder({ caseId, fileId }: { caseId: string; fileId: string }) {
  const { token } = useAuth();
  const [form, setForm] = useState({ time: 'timestamp', zone: 'UTC', title: '', details: '' });
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [failed, setFailed] = useState(false);
  const base = `/investigations/${caseId}/evidence/${fileId}`;

  async function build() {
    setBusy(true); setMessage(''); setFailed(false);
    try {
      if (form.time.trim()) {
        await apiRequest(`${base}/mapping`, { method: 'PUT', token, body: JSON.stringify({
          timestamp_field: form.time.trim(), timezone: form.zone.trim() || null,
          title_field: form.title.trim() || null,
          description_fields: form.details.split(',').map((f) => f.trim()).filter(Boolean),
        }) });
      }
      const result = await apiRequest<{ created: number; updated: number; warnings: string[] }>(`${base}/events/extract`, { method: 'POST', token });
      setMessage([`${result.created} events created, ${result.updated} updated.`, ...result.warnings].join(' '));
    } catch (error) {
      setFailed(true);
      setMessage(error instanceof ApiError ? error.message : 'Event extraction failed.');
    } finally { setBusy(false); }
  }

  const field = (key: keyof typeof form, label: string) => (
    <label>{label}<input value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })}/></label>
  );

  return <section className="panel" style={{ marginTop: 16 }}>
    <div className="panel-heading"><div><h2>Build timeline</h2><p className="panel-description">For CSV or JSON, enter the column names exactly as they appear in the file. Leave the timestamp column empty for other file types.</p></div></div>
    <div className="builder">
      {field('time', 'Timestamp column')}{field('zone', 'Timezone')}{field('title', 'Title column')}{field('details', 'Detail columns (comma separated)')}
      <button className="button button-primary" onClick={build} disabled={busy}>{busy ? 'Extracting…' : 'Extract events'}</button>
    </div>
    {message && <p role={failed ? 'alert' : 'status'} className={failed ? 'error-box' : 'field-hint'}>{message}</p>}
    <Link href={`/investigations/${caseId}/timeline`}>Open timeline</Link>
  </section>;
}
