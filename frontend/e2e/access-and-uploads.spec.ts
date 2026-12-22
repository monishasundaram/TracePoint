import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';

const apiOrigin = (process.env.TRACEPOINT_E2E_API_ORIGIN || 'http://127.0.0.1:8000').replace(/\/$/, '');
const api = `${apiOrigin}/api/v1`;
const password = 'Tracepoint-E2E-Strong-Password-2026!';

test('signed-out visitors cannot reach protected pages or APIs', async ({ page, request }) => {
  const response = await request.get(`${api}/investigations`);
  expect([401, 403]).toContain(response.status());

  await page.goto('/dashboard');
  await expect(page).toHaveURL(/\/login/);
});

test('a text file disguised as a PDF is not stored as evidence', async ({ request }) => {
  const email = `tracepoint-e2e-${randomUUID()}@example.com`;
  const registered = await request.post(`${api}/auth/register`, {
    data: { email, display_name: 'Upload Tester', password },
  });
  expect(registered.status()).toBe(201);

  const login = await request.post(`${api}/auth/login`, { data: { email, password } });
  expect(login.status()).toBe(200);
  const headers = { Authorization: `Bearer ${(await login.json()).access_token}` };

  const created = await request.post(`${api}/investigations`, {
    headers,
    data: { title: 'Invalid upload check', description: 'Synthetic data only', tags: ['synthetic'] },
  });
  expect(created.status()).toBe(201);
  const base = `${api}/investigations/${(await created.json()).id}`;

  const upload = await request.post(`${base}/evidence`, {
    headers,
    multipart: {
      description: 'Deliberately invalid file',
      files: { name: 'fake.pdf', mimeType: 'application/pdf', buffer: Buffer.from('this is not a PDF') },
    },
  });
  // A rejection may be a 4xx or a per-file error, but never a server error.
  expect(upload.status()).toBeLessThan(500);

  const list = await request.get(`${base}/evidence`, { headers });
  expect(list.status()).toBe(200);
  expect((await list.json()).items).toHaveLength(0);
});