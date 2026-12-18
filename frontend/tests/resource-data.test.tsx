import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ResourceData } from '@/components/ui/resource-page';

describe('ResourceData', () => {
  it('shows a truthful empty state for an empty server list', () => {
    render(<ResourceData data={{ items: [], total: 0, page: 1, page_size: 25 }} />);
    expect(screen.getByText('No records yet')).toBeInTheDocument();
    expect(screen.getByText(/API returned an empty result/)).toBeInTheDocument();
  });

  it('renders fields from the supplied live response', () => {
    render(<ResourceData data={{ items: [{ display_id: 'EV-001', integrity_status: 'verified' }] }} />);
    expect(screen.getByText('display id')).toBeInTheDocument();
    expect(screen.getByText('EV-001')).toBeInTheDocument();
    expect(screen.getByText('verified')).toBeInTheDocument();
  });
});
