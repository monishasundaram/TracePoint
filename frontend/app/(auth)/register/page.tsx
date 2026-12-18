'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { FormEvent, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import { apiRequest, ApiError } from '@/lib/api';
import type { User } from '@/types/api';

export default function RegisterPage() {
  const router = useRouter();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('');
    const form = new FormData(event.currentTarget);
    const payload = { display_name: String(form.get('display_name') || ''), email: String(form.get('email') || ''), password: String(form.get('password') || '') };
    try { await apiRequest<User>('/auth/register', { method: 'POST', body: JSON.stringify(payload) }); router.replace('/login?registered=1'); }
    catch (e) { setError(e instanceof ApiError ? e.message : 'Registration could not be completed.'); }
    finally { setBusy(false); }
  }
  return <main className="auth-shell"><section className="auth-aside"><div><Link href="/" className="brand"><span className="brand-mark"><ShieldCheck/></span>TRACEPOINT</Link><h1>Investigate with a clear chain of evidence.</h1><p>Create an account to access your investigations. Account creation and role assignment are controlled by the Tracepoint backend.</p></div><small style={{color:'var(--muted)'}}>No synthetic cases or sample evidence.</small></section><section className="auth-form-wrap"><div className="auth-card"><div className="eyebrow">Create account</div><h1>Join Tracepoint</h1><p>Use your organization-approved account details.</p><form onSubmit={submit}><div className="field"><label htmlFor="display_name">Display name</label><input className="input" id="display_name" name="display_name" autoComplete="name" minLength={2} maxLength={80} required /></div><div className="field"><label htmlFor="email">Email address</label><input className="input" id="email" name="email" type="email" autoComplete="email" required /></div><div className="field"><label htmlFor="password">Password</label><input className="input" id="password" name="password" type="password" autoComplete="new-password" minLength={12} required /><span className="field-hint">Use at least 12 characters. The server enforces the full password policy.</span></div>{error && <div className="error-box" role="alert">{error}</div>}<button className="button button-primary" style={{width:'100%',marginTop:10}} disabled={busy}>{busy ? 'Creating account…' : 'Create account'}</button></form><div className="auth-links">Already registered? <Link href="/login">Sign in</Link></div></div></section></main>;
}
