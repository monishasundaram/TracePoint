import { StrictMode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { AuthProvider, useAuth } from '@/lib/auth';

function SessionProbe(){const {ready,token}=useAuth();return <div>{ready?(token?'authenticated':'anonymous'):'loading'}</div>;}

describe('AuthProvider',()=>{
  it('deduplicates the initial refresh request under React Strict Mode',async()=>{
    const user={id:'u1',email:'analyst@example.test',display_name:'Analyst',roles:['investigator'],is_active:true,created_at:'2026-01-01T00:00:00Z',last_login_at:null};
    const fetchMock=vi.fn().mockResolvedValue(new Response(JSON.stringify({access_token:'access-jwt',token_type:'bearer',expires_in:900,user}),{status:200,headers:{'content-type':'application/json'}}));
    vi.stubGlobal('fetch',fetchMock);
    render(<StrictMode><AuthProvider><SessionProbe/></AuthProvider></StrictMode>);
    expect(await screen.findByText('authenticated')).toBeInTheDocument();
    await waitFor(()=>expect(fetchMock).toHaveBeenCalledTimes(1));
  });
});
