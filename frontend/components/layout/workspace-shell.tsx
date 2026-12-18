'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useState, type ReactNode } from 'react';
import { Activity, Archive, BriefcaseBusiness, FileClock, FileText, Fingerprint, LayoutDashboard, LogOut, Menu, Network, Settings, ShieldCheck, Sparkles, UserRound, Users, X } from 'lucide-react';
import { useAuth } from '@/lib/auth';

const mainNav = [
  { href: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { href: '/investigations', label: 'Investigations', icon: BriefcaseBusiness }
];
const accountNav = [
  { href: '/profile', label: 'My profile', icon: UserRound },
  { href: '/settings', label: 'Settings', icon: Settings }
];
const caseNav = [
  { href: '/investigations', label: 'Evidence', icon: Archive },
  { href: '/investigations', label: 'Timeline', icon: Activity },
  { href: '/investigations', label: 'Graph', icon: Network },
  { href: '/investigations', label: 'Assistant', icon: Sparkles },
  { href: '/investigations', label: 'Findings', icon: FileText },
  { href: '/investigations', label: 'Custody', icon: Fingerprint },
  { href: '/investigations', label: 'Reports', icon: FileClock }
];
const caseSegments: Record<string, string> = { Evidence: 'evidence', Timeline: 'timeline', Graph: 'graph', Assistant: 'assistant', Findings: 'findings', Custody: 'custody', Reports: 'reports' };

function NavItems({ items, onNavigate }: { items: typeof mainNav; onNavigate?: () => void }) {
  const pathname = usePathname();
  const pathId = pathname.match(/^\/investigations\/([^/]+)/)?.[1];
  const caseId = pathId && pathId !== 'new' ? pathId : undefined;
  return <div className="nav-list">{items.map(({ href: baseHref, label, icon: Icon }) => {
    const href = caseId && caseSegments[label] ? `/investigations/${caseId}/${caseSegments[label]}` : baseHref;
    const active = pathname === href || (href === '/investigations' && pathname === '/investigations');
    return <Link key={label} href={href} className="nav-link" aria-current={active ? 'page' : undefined} onClick={onNavigate}><Icon aria-hidden="true"/><span>{label}</span></Link>;
  })}</div>;
}

export function WorkspaceShell({ children }: { children: ReactNode }) {
  const { user, ready, signOut } = useAuth();
  const router = useRouter();
  const [mobileOpen, setMobileOpen] = useState(false);
  useEffect(() => { if (ready && !user) router.replace('/login'); }, [ready, user, router]);
  if (!ready || !user) return <main className="loading" role="status">Restoring secure session…</main>;
  const isAdmin = user.roles?.includes('administrator');
  const initials = user.display_name.split(/\s+/).map((part) => part[0]).join('').slice(0, 2).toUpperCase();
  const closeMenu = () => setMobileOpen(false);
  return <div className="app-shell">
    {mobileOpen && <button className="sidebar-overlay" aria-label="Close navigation" onClick={closeMenu}/>}
    <aside className={`sidebar${mobileOpen ? ' sidebar-open' : ''}`} aria-label="Main navigation">
      <div className="sidebar-brand-row"><Link href="/dashboard" className="brand" onClick={closeMenu}><span className="brand-mark"><ShieldCheck aria-hidden="true"/></span>TRACEPOINT</Link><button className="button button-quiet sidebar-close" aria-label="Close navigation" onClick={closeMenu}><X size={18}/></button></div>
      <div className="nav-label">Workspace</div><NavItems items={mainNav} onNavigate={closeMenu}/>
      <div className="nav-label">Investigation tools</div><NavItems items={caseNav} onNavigate={closeMenu}/>
      {isAdmin && <><div className="nav-label">Administration</div><div className="nav-list"><Link className="nav-link" href="/admin/users" onClick={closeMenu}><Users/><span>User management</span></Link></div></>}
      <div className="sidebar-bottom"><NavItems items={accountNav} onNavigate={closeMenu}/><div className="user-mini"><div className="avatar" aria-hidden="true">{initials}</div><div className="user-meta"><strong>{user.display_name}</strong><small>{user.email}</small></div><button className="button button-quiet" aria-label="Sign out" title="Sign out" onClick={async () => { try { await signOut(); } finally { router.replace('/login'); } }}><LogOut size={15}/></button></div></div>
    </aside>
    <div className="main-area"><header className="topbar"><button className="button button-quiet mobile-menu" aria-label={mobileOpen ? 'Close navigation' : 'Open navigation'} aria-expanded={mobileOpen} onClick={() => setMobileOpen((open) => !open)}>{mobileOpen?<X size={18}/>:<Menu size={18}/>}</button><div className="breadcrumbs">Tracepoint <span aria-hidden="true">/</span> Secure investigation workspace</div><div className="top-actions"><span className="badge badge-success">Session protected</span><span className="avatar" aria-label={user.display_name}>{initials}</span></div></header><main className="main-content">{children}</main></div>
  </div>;
}
