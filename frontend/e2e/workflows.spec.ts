import { createHash, randomUUID } from 'node:crypto';
import { expect, test, type APIRequestContext, type APIResponse } from '@playwright/test';

const apiOrigin = (process.env.TRACEPOINT_E2E_API_ORIGIN || 'http://127.0.0.1:8000').replace(/\/$/, '');
const api = `${apiOrigin}/api/v1`;
const password = 'Tracepoint-E2E-Strong-Password-2026!';

type JsonObject = Record<string, any>;

async function json(response: APIResponse, status: number): Promise<JsonObject> {
  const text = await response.text();
  expect(response.status(), text).toBe(status);
  return text ? JSON.parse(text) as JsonObject : {};
}

async function registerAndLogin(request: APIRequestContext, displayName: string) {
  const email = `tracepoint-e2e-${randomUUID()}@example.com`;
  await json(await request.post(`${api}/auth/register`, {
    data: { email, display_name: displayName, password },
  }), 201);
  const login = await json(await request.post(`${api}/auth/login`, {
    data: { email, password },
  }), 200);
  return { email, accessToken: login.access_token as string, userId: login.user.id as string };
}

test('A-H integrated workflows: evidence to report, membership, and browser review', async ({ page, request }) => {
  const lead = await registerAndLogin(request, 'A-H Acceptance Lead');
  const member = await registerAndLogin(request, 'A-H Acceptance Member');
  const outsider = await registerAndLogin(request, 'A-H Acceptance Outsider');
  const leadHeaders = { Authorization: `Bearer ${lead.accessToken}` };
  const memberHeaders = { Authorization: `Bearer ${member.accessToken}` };
  const outsiderHeaders = { Authorization: `Bearer ${outsider.accessToken}` };

  // A — create and open an investigation after successful registration/login.
  const title = `A-H acceptance ${randomUUID().slice(0, 8)}`;
  const created = await json(await request.post(`${api}/investigations`, {
    headers: leadHeaders,
    data: { title, description: 'Synthetic end-to-end acceptance case', tags: ['acceptance', 'synthetic'] },
  }), 201);
  const investigationId = created.id as string;
  const base = `${api}/investigations/${investigationId}`;
  await json(await request.get(base, { headers: leadHeaders }), 200);

  // B — upload the same synthetic fixture used by the backend integration suite.
  const csv = [
    'timestamp,actor,action,remote_ip',
    '2026-01-02T03:04:05Z,analyst-a,login,203.0.113.18',
    '2026-01-02T03:05:10Z,analyst-b,file_read,203.0.113.18',
    '2026-01-02T03:06:20Z,analyst-a,logout,203.0.113.18',
  ].join('\n') + '\n';
  const expectedHash = createHash('sha256').update(csv).digest('hex');
  const upload = await json(await request.post(`${base}/evidence`, {
    headers: leadHeaders,
    multipart: {
      description: 'Fictional Playwright acceptance data',
      files: { name: 'acceptance-access-log.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) },
    },
  }), 201);
  const evidence = upload.results[0].evidence as JsonObject;
  expect(evidence.sha256).toBe(expectedHash);
  expect(evidence.size_bytes).toBe(Buffer.byteLength(csv));

  await expect.poll(async () => {
    const jobs = await json(await request.get(`${base}/evidence/${evidence.id}/jobs`, {
      headers: leadHeaders,
      params: { page_size: '20' },
    }), 200);
    if (jobs.items.some((job: JsonObject) => job.status === 'failed')) return 'failed';
    return jobs.items.some((job: JsonObject) => job.status === 'succeeded') ? 'succeeded' : 'pending';
  }, { timeout: 45_000, message: 'evidence analysis should complete' }).toBe('succeeded');

  const verified = await json(await request.post(`${base}/evidence/${evidence.id}/verify`, {
    headers: leadHeaders,
  }), 200);
  expect(verified.result).toBe('verified');

  // C — map, normalize and extract events; inspect a source locator.
  await json(await request.put(`${base}/evidence/${evidence.id}/mapping`, {
    headers: leadHeaders,
    data: { timestamp_field: 'timestamp', timezone: 'UTC', title_field: 'actor', description_fields: ['action'] },
  }), 200);
  await json(await request.post(`${base}/evidence/${evidence.id}/events/extract`, {
    headers: leadHeaders,
  }), 200);
  const events = await json(await request.get(`${base}/events`, { headers: leadHeaders }), 200);
  expect(events.total).toBe(3);
  const event = events.items[0] as JsonObject;
  const eventDetail = await json(await request.get(`${base}/events/${event.id}`, {
    headers: leadHeaders,
  }), 200);
  expect(eventDetail.evidence_display_id).toBe('EV-0001');

  // D — create and explore a source-backed graph with a reasoned relationship.
  const account = await json(await request.post(`${base}/entities`, {
    headers: leadHeaders,
    data: { entity_type: 'account', label: 'analyst-a' },
  }), 201);
  const ip = await json(await request.post(`${base}/entities`, {
    headers: leadHeaders,
    data: { entity_type: 'ip_address', label: '203.0.113.18' },
  }), 201);
  await json(await request.post(`${base}/relationships`, {
    headers: leadHeaders,
    data: {
      src_type: 'entity', src_id: account.id, dst_type: 'entity', dst_id: ip.id,
      relation_type: 'associated_with', rationale: 'Both values occur in this synthetic CSV source.',
    },
  }), 201);
  const graph = await json(await request.get(`${base}/graph`, { headers: leadHeaders }), 200);
  expect(graph.nodes.length).toBeGreaterThanOrEqual(2);
  expect(graph.edges.length).toBeGreaterThanOrEqual(1);
  await json(await request.get(`${base}/graph/nodes/entity/${account.id}`, {
    headers: leadHeaders,
  }), 200);

  // E — use deterministic/search-only assistant behavior; no provider key is required.
  const conversation = await json(await request.post(`${base}/assistant/conversations`, {
    headers: leadHeaders,
    data: { title: 'Playwright acceptance review' },
  }), 201);
  const answer = await json(await request.post(
    `${base}/assistant/conversations/${conversation.id}/messages`,
    { headers: leadHeaders, data: { content: 'How many evidence files are in this investigation?' } },
  ), 200);
  expect(answer.mode).toBe('deterministic');
  const search = await json(await request.post(`${base}/assistant/search`, {
    headers: leadHeaders,
    data: { query: 'analyst-a file_read' },
  }), 200);
  expect(search.items.length).toBeGreaterThan(0);

  // F — verify both hash chains after the preceding audited actions.
  const custody = await json(await request.post(`${base}/custody/verify`, {
    headers: leadHeaders,
  }), 200);
  const audit = await json(await request.post(`${base}/audit/verify`, {
    headers: leadHeaders,
  }), 200);
  expect(custody.valid).toBe(true);
  expect(audit.valid).toBe(true);

  // G — create a provenance-linked finding and verify the generated PDF download.
  const finding = await json(await request.post(`${base}/findings`, {
    headers: leadHeaders,
    data: {
      title: 'Repeated documentation-range source address', category: 'access',
      summary: 'The same synthetic source address occurs in multiple events.',
      confidence: 'medium', limitations: 'All records are fictional test data.',
    },
  }), 201);
  await json(await request.put(`${base}/findings/${finding.id}/links`, {
    headers: leadHeaders,
    data: { links: [
      { link_type: 'evidence', target_id: evidence.id, observation: 'See the synthetic CSV.' },
      { link_type: 'event', target_id: event.id, observation: 'The parsed row has an evidence locator.' },
    ] },
  }), 200);
  const report = await json(await request.post(`${base}/reports`, {
    headers: leadHeaders,
    data: { title: 'Playwright A-H report' },
  }), 201);
  const download = await request.get(`${base}/reports/${report.id}/download`, { headers: leadHeaders });
  expect(download.status()).toBe(200);
  expect((await download.body()).subarray(0, 4).toString()).toBe('%PDF');

  // H — prove an outsider sees no case, then grant the second user membership.
  expect((await request.get(base, { headers: outsiderHeaders })).status()).toBe(404);
  expect((await request.get(`${base}/evidence`, { headers: memberHeaders })).status()).toBe(404);
  await json(await request.post(`${base}/members`, {
    headers: leadHeaders,
    data: { user_id: member.userId, member_role: 'member' },
  }), 201);
  await json(await request.get(`${base}/evidence`, { headers: memberHeaders }), 200);
  await json(await request.get(`${base}/reports`, { headers: memberHeaders }), 200);

  // Browser proof — use the real Next.js same-origin proxy and login flow.
  await page.goto('/login');
  await page.getByLabel('Email address').fill(lead.email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
  await page.goto(`/investigations/${investigationId}`);
  await expect(page.getByRole('heading', { name: 'Investigation details' })).toBeVisible();
  await expect(page.getByText(/case number/i)).toBeVisible();
});
