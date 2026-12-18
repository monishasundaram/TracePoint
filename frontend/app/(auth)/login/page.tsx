'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { FormEvent, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import { useAuth } from '@/lib/auth';
import { ApiError } from '@/lib/api';

export default function LoginPage() {
  const { signIn } = useAuth();
  const router = useRouter();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('');
    const form = new FormData(event.currentTarget);
    try { await signIn(String(form.get('email') || ''), String(form.get('password') || '')); router.replace('/dashboard'); }
    catch (e) { setError(e instanceof ApiError ? e.message : 'Unable to sign in. Check the API connection and try again.'); }
    finally { setBusy(false); }
  }
  return <main className="auth-shell"><section className="auth-aside"><div><Link href="/" className="brand"><span className="brand-mark"><ShieldCheck/></span>TRACEPOINT</Link><h1>Clarity for complex investigations.</h1><p>A secure workspace for organizing digital evidence, tracing provenance, and reviewing relationships—without confusing inference for fact.</p></div><small style={{color:'var(--muted)'}}>Evidence-first. Provenance always visible.</small></section><section className="auth-form-wrap"><div className="auth-card"><div className="eyebrow">Secure access</div><h1>Welcome back</h1><p>Sign in to your Tracepoint workspace.</p><form onSubmit={submit}><div className="field"><label htmlFor="email">Email address</label><input className="input" id="email" name="email" type="email" autoComplete="username" required /></div><div className="field"><label htmlFor="password">Password</label><input className="input" id="password" name="password" type="password" autoComplete="current-password" required /></div>{error && <div className="error-box" role="alert">{error}</div>}<button className="button button-primary" style={{width:'100%',marginTop:10}} disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button></form><div className="auth-links">New to Tracepoint? <Link href="/register">Create an account</Link></div><div className="divider"/><div className="notice">Access tokens stay in memory in this browser tab. Refresh sessions use an HTTP-only cookie.</div></div></section></main>;
}
