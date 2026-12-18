import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import StatusBadge from '../components/StatusBadge'
import Pagination from '../components/Pagination'
import EmptyState from '../components/EmptyState'
import ErrorMessage from '../components/ErrorMessage'
import Spinner from '../components/Spinner'

// ── StatusBadge ───────────────────────────────────────────────────────────────

describe('StatusBadge', () => {
  it('renders PASS with correct aria-label', () => {
    render(<StatusBadge status="PASS" />)
    expect(screen.getByRole('generic', { name: 'PASS' })).toBeInTheDocument()
  })

  it('renders FAIL with red classes via aria-label', () => {
    render(<StatusBadge status="FAIL" />)
    expect(screen.getByLabelText('FAIL')).toBeInTheDocument()
  })

  it('renders UNKNOWN', () => {
    render(<StatusBadge status="UNKNOWN" />)
    expect(screen.getByLabelText('UNKNOWN')).toBeInTheDocument()
  })

  it('renders NOT_TESTED with label "NOT TESTED"', () => {
    render(<StatusBadge status="NOT_TESTED" />)
    expect(screen.getByLabelText('NOT TESTED')).toBeInTheDocument()
  })

  it('renders ERROR', () => {
    render(<StatusBadge status="ERROR" />)
    expect(screen.getByLabelText('ERROR')).toBeInTheDocument()
  })

  it('renders UNSUPPORTED', () => {
    render(<StatusBadge status="UNSUPPORTED" />)
    expect(screen.getByLabelText('UNSUPPORTED')).toBeInTheDocument()
  })

  it('renders coverage statuses: PRESENT', () => {
    render(<StatusBadge status="PRESENT" />)
    expect(screen.getByLabelText('PRESENT')).toBeInTheDocument()
  })

  it('renders MISSING', () => {
    render(<StatusBadge status="MISSING" />)
    expect(screen.getByLabelText('MISSING')).toBeInTheDocument()
  })

  it('renders METADATA_DIFFER as "CHANGED"', () => {
    render(<StatusBadge status="METADATA_DIFFER" />)
    expect(screen.getByLabelText('CHANGED')).toBeInTheDocument()
  })

  it('renders EXTRA', () => {
    render(<StatusBadge status="EXTRA" />)
    expect(screen.getByLabelText('EXTRA')).toBeInTheDocument()
  })
})

// ── Pagination ────────────────────────────────────────────────────────────────

describe('Pagination', () => {
  it('returns null when pages <= 1', () => {
    const { container } = render(
      <Pagination page={1} pages={1} total={5} perPage={10} onPage={vi.fn()} />,
    )
    expect(container.firstChild).toBeNull()
  })

  it('renders Prev / Next buttons when pages > 1', () => {
    render(<Pagination page={2} pages={5} total={50} perPage={10} onPage={vi.fn()} />)
    expect(screen.getByLabelText('Previous page')).toBeInTheDocument()
    expect(screen.getByLabelText('Next page')).toBeInTheDocument()
  })

  it('disables Prev on first page', () => {
    render(<Pagination page={1} pages={3} total={30} perPage={10} onPage={vi.fn()} />)
    expect(screen.getByLabelText('Previous page')).toBeDisabled()
  })

  it('disables Next on last page', () => {
    render(<Pagination page={3} pages={3} total={30} perPage={10} onPage={vi.fn()} />)
    expect(screen.getByLabelText('Next page')).toBeDisabled()
  })

  it('calls onPage with page - 1 when Prev is clicked', () => {
    const onPage = vi.fn()
    render(<Pagination page={3} pages={5} total={50} perPage={10} onPage={onPage} />)
    fireEvent.click(screen.getByLabelText('Previous page'))
    expect(onPage).toHaveBeenCalledWith(2)
  })

  it('calls onPage with page + 1 when Next is clicked', () => {
    const onPage = vi.fn()
    render(<Pagination page={2} pages={5} total={50} perPage={10} onPage={onPage} />)
    fireEvent.click(screen.getByLabelText('Next page'))
    expect(onPage).toHaveBeenCalledWith(3)
  })

  it('shows range text', () => {
    render(<Pagination page={2} pages={5} total={50} perPage={10} onPage={vi.fn()} />)
    expect(screen.getByText('11–20 of 50')).toBeInTheDocument()
  })

  it('marks current page button with aria-current', () => {
    render(<Pagination page={2} pages={4} total={40} perPage={10} onPage={vi.fn()} />)
    const btn = screen.getByRole('button', { name: '2' })
    expect(btn).toHaveAttribute('aria-current', 'page')
  })
})

// ── EmptyState ────────────────────────────────────────────────────────────────

describe('EmptyState', () => {
  it('renders title', () => {
    render(<EmptyState title="Nothing here" />)
    expect(screen.getByText('Nothing here')).toBeInTheDocument()
  })

  it('renders description when provided', () => {
    render(<EmptyState title="Empty" description="Start by adding a source." />)
    expect(screen.getByText('Start by adding a source.')).toBeInTheDocument()
  })

  it('renders action node when provided', () => {
    render(
      <EmptyState title="Empty" action={<button>Add Source</button>} />,
    )
    expect(screen.getByRole('button', { name: 'Add Source' })).toBeInTheDocument()
  })

  it('uses default icon when none provided', () => {
    const { container } = render(<EmptyState title="X" />)
    // Default icon is ◎
    expect(container.textContent).toContain('◎')
  })
})

// ── ErrorMessage ──────────────────────────────────────────────────────────────

describe('ErrorMessage', () => {
  it('renders the error message', () => {
    render(<ErrorMessage message="Something went wrong." />)
    expect(screen.getByText('Something went wrong.')).toBeInTheDocument()
  })

  it('renders Retry button when onRetry provided', () => {
    render(<ErrorMessage message="Error" onRetry={vi.fn()} />)
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument()
  })

  it('calls onRetry when Retry clicked', () => {
    const onRetry = vi.fn()
    render(<ErrorMessage message="Error" onRetry={onRetry} />)
    fireEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(onRetry).toHaveBeenCalledOnce()
  })

  it('does not render Retry button when onRetry omitted', () => {
    render(<ErrorMessage message="Error" />)
    expect(screen.queryByRole('button')).toBeNull()
  })
})

// ── Spinner ───────────────────────────────────────────────────────────────────

describe('Spinner', () => {
  it('renders a loading label', () => {
    render(<Spinner label="Loading items…" />)
    expect(screen.getByText('Loading items…')).toBeInTheDocument()
  })

  it('renders without label', () => {
    // Should not throw
    const { container } = render(<Spinner />)
    expect(container.firstChild).toBeTruthy()
  })
})
