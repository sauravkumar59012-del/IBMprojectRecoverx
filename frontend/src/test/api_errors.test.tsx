import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import Overview from '../pages/Overview'
import Inventory from '../pages/Inventory'
import Drills from '../pages/Drills'
import ReportDetail from '../pages/ReportDetail'
import Reports from '../pages/Reports'
import AuditLog from '../pages/AuditLog'

function renderPage(ui: React.ReactElement, initialRoute = '/', path = '/') {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialRoute]}>
        <Routes>
          <Route path={path} element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('API Error Handling & Diagnostics', () => {
  it('Overview displays clear network error when backend is unreachable', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      }),
    )

    renderPage(<Overview />)
    expect(
      await screen.findByText(
        /Failed to load dashboard overview \(backend API server unreachable or network error\)\./i,
      ),
    ).toBeInTheDocument()
  })

  it('Inventory surfaces sources API failures instead of showing empty dropdown', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => ({
        ok: false,
        status: 503,
        statusText: 'Service Unavailable',
        json: async () => ({ error: 'DB_ERROR', detail: 'Database unavailable', status_code: 503 }),
      }) as Response),
    )

    renderPage(<Inventory />)
    expect(
      await screen.findByText(/Failed to load backup sources \(HTTP 503: Database unavailable\)\./i),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Retry/i })).toBeInTheDocument()
  })

  it('Drills wizard surfaces sources error in Step 1 instead of empty-sources notice', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.includes('/api/v1/drills')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({ total: 0, page: 1, per_page: 20, pages: 1, drills: [] }),
          } as Response
        }
        return {
          ok: false,
          status: 500,
          statusText: 'Internal Server Error',
          json: async () => ({ error: 'INTERNAL', detail: 'Sources query failed', status_code: 500 }),
        } as Response
      }),
    )

    renderPage(<Drills />)
    const openBtns = await screen.findAllByRole('button', { name: /Run New Drill/i })
    fireEvent.click(openBtns[0])
    expect(
      await screen.findByText(/Failed to load sources \(HTTP 500: Sources query failed\)\./i),
    ).toBeInTheDocument()
  })

  it('ReportDetail surfaces linked drill API error instead of hiding drill evidence', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.includes('/api/v1/reports/rep-1')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              id: 'rep-1',
              drill_id: 'drill-missing',
              created_at: '2026-12-18T00:00:00Z',
            }),
          } as Response
        }
        return {
          ok: false,
          status: 404,
          statusText: 'Not Found',
          json: async () => ({ error: 'NOT_FOUND', detail: 'Drill not found', status_code: 404 }),
        } as Response
      }),
    )

    renderPage(<ReportDetail />, '/reports/rep-1', '/reports/:reportId')
    expect(
      await screen.findByText(/Failed to load drill evidence \(HTTP 404: Drill not found\)\./i),
    ).toBeInTheDocument()
  })

  it('Reports and AuditLog surface network failures cleanly', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      }),
    )

    renderPage(<Reports />)
    expect(
      await screen.findByText(/Failed to load reports \(backend API server unreachable or network error\)\./i),
    ).toBeInTheDocument()

    renderPage(<AuditLog />)
    expect(
      await screen.findByText(/Failed to load audit log \(backend API server unreachable or network error\)\./i),
    ).toBeInTheDocument()
  })
})
