import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { FindingsView } from '@/components/findings/findings-view';
import { ReportsView } from '@/components/reports/reports-view';

const mocks = vi.hoisted(() => ({
  query: vi.fn(),
  request: vi.fn(),
  invalidate: vi.fn(),
}));

vi.mock('@/lib/queries', () => ({ useApiQuery: (...args: unknown[]) => mocks.query(...args) }));
vi.mock('@/lib/api', () => ({ apiRequest: (...args: unknown[]) => mocks.request(...args) }));
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ token: 'test-token' }) }));
vi.mock('next/navigation', () => ({ useParams: () => ({ investigationId: 'case-123' }) }));
vi.mock('@tanstack/react-query', () => ({ useQueryClient: () => ({ invalidateQueries: mocks.invalidate }) }));

const finding = {
  id: 'finding-1', finding_no: 1, display_id: 'F-0001', title: 'Existing record', category: null,
  summary: 'Stored summary', status: 'draft', confidence: 'undetermined', limitations: '', link_count: 0,
  links: [], created_at: '2026-01-01T00:00:00Z',
};

beforeEach(() => {
  vi.clearAllMocks();
  mocks.query.mockImplementation((path: string) => ({
    data: path.endsWith('/findings?page=1&page_size=100')
      ? { items: [finding], total: 1 }
      : /\/findings\/[^?]+$/.test(path) ? { ...finding, id: path.split('/').pop() }
      : path.includes('/graph?') ? { nodes: [], edges: [] }
      : { items: [], total: 0 },
    isPending: false,
    error: undefined,
    refetch: vi.fn(),
  }));
});

describe('Phase 9 workspaces', () => {
  it('creates a draft finding from the form and sends its confidence', async () => {
    mocks.request.mockResolvedValueOnce({ ...finding, id: 'finding-2' });
    const { container } = render(<FindingsView />);
    fireEvent.change(container.querySelector<HTMLInputElement>('#finding-title')!, { target: { value: 'New observed finding' } });
    fireEvent.change(container.querySelector<HTMLTextAreaElement>('#finding-summary')!, { target: { value: 'A concrete summary from the source record.' } });
    fireEvent.change(container.querySelector<HTMLSelectElement>('#finding-confidence')!, { target: { value: 'medium' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create draft' }));

    await waitFor(() => expect(mocks.request).toHaveBeenCalledTimes(1));
    const [path, options] = mocks.request.mock.calls[0];
    expect(path).toBe('/investigations/case-123/findings');
    expect(options.method).toBe('POST');
    expect(JSON.parse(options.body)).toMatchObject({ title: 'New observed finding', confidence: 'medium' });
  });

  it('offers all required sections and sends them when generating a PDF', async () => {
    mocks.request.mockResolvedValueOnce({ id: 'report-1' });
    render(<ReportsView />);
    expect(screen.getAllByRole('checkbox')).toHaveLength(15);
    fireEvent.click(screen.getByRole('button', { name: 'Generate PDF report' }));

    await waitFor(() => expect(mocks.request).toHaveBeenCalledTimes(1));
    const [path, options] = mocks.request.mock.calls[0];
    const body = JSON.parse(options.body);
    expect(path).toBe('/investigations/case-123/reports');
    expect(options.method).toBe('POST');
    expect(body.sections).toHaveLength(15);
    expect(body.sections).toContain('finding_provenance');
    expect(body.sections).toContain('audit_and_limitations');
  });
});
