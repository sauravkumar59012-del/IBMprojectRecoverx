import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import Drills from '../pages/Drills'
import DrillDetail from '../pages/DrillDetail'
import Sources from '../pages/Sources'
import Overview from '../pages/Overview'
import AuditLog from '../pages/AuditLog'

function renderWithProviders(ui: React.ReactElement, initialRoute = '/') {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialRoute]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Phase 3 UI & Bug Fix Tests', () => {
  it('Drills wizard populates scan_id and submits all paginated items', async () => {
    const postBodies: unknown[] = []
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/api/v1/sources')) {
        return {
          ok: true,
          status: 200,
          json: async () => [
            {
              id: 'src-1',
              name: 'Local Backup',
              provider: 'local',
              root_path: '/tmp/b',
              enabled: true,
              last_scan_at: '2026-12-17T00:00:00Z',
              created_at: '2026-12-17T00:00:00Z',
              updated_at: '2026-12-17T00:00:00Z',
              capabilities: ['list_items', 'copy_to_test_area'],
            },
          ],
        } as Response
      }
      if (url.includes('/api/v1/drills?')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ total: 0, page: 1, per_page: 20, pages: 1, drills: [] }),
        } as Response
      }
      if (url.includes('/api/v1/sources/src-1/items') && url.includes('page=1')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: 2,
            page: 1,
            per_page: 200,
            pages: 2,
            scan_id: 'scan-abc',
            items: [
              {
                id: 'item-1',
                source_id: 'src-1',
                scan_id: 'scan-abc',
                item_id: 'a.txt',
                relative_path: 'a.txt',
                size_bytes: 10,
                modified_at: '2026-12-17T00:00:00Z',
                version_id: null,
                content_available: true,
              },
            ],
          }),
        } as Response
      }
      if (url.includes('/api/v1/sources/src-1/items') && url.includes('page=2')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: 2,
            page: 2,
            per_page: 200,
            pages: 2,
            scan_id: 'scan-abc',
            items: [
              {
                id: 'item-2',
                source_id: 'src-1',
                scan_id: 'scan-abc',
                item_id: 'b.txt',
                relative_path: 'b.txt',
                size_bytes: 20,
                modified_at: '2026-12-17T00:00:00Z',
                version_id: null,
                content_available: true,
              },
            ],
          }),
        } as Response
      }
      if (url.endsWith('/api/v1/manifests?source_id=src-1')) {
        return { ok: true, status: 200, json: async () => [] } as Response
      }
      if (url.endsWith('/api/v1/drills') && init?.method === 'POST') {
        postBodies.push(JSON.parse(init.body as string))
        return {
          ok: true,
          status: 202,
          json: async () => ({
            drill_id: 'drill-99',
            status: 'PENDING',
            test_dir: '/tmp/test_runs/drill-99',
          }),
        } as Response
      }
      return { ok: true, status: 200, json: async () => ({}) } as Response
    })
    vi.stubGlobal('fetch', fetchMock)

    renderWithProviders(
      <Routes>
        <Route path="/" element={<Drills />} />
        <Route path="/drills/:drillId" element={<div>Drill Detail Route</div>} />
      </Routes>,
    )

    fireEvent.click(await screen.findByRole('button', { name: /Run New Drill/i }))
    const radio = await screen.findByRole('radio', { name: /Local Backup/i })
    fireEvent.click(radio)
    fireEvent.click(screen.getByRole('button', { name: /Next/i }))

    await screen.findByText('a.txt')
    await screen.findByText('b.txt')
    fireEvent.click(screen.getByRole('button', { name: /Next/i }))
    fireEvent.click(screen.getByRole('button', { name: /Next/i }))
    fireEvent.click(screen.getByRole('button', { name: /Start Drill/i }))

    await waitFor(() => expect(postBodies).toHaveLength(1))
    expect(postBodies[0]).toEqual({
      source_id: 'src-1',
      scan_id: 'scan-abc',
      item_ids: ['item-1', 'item-2'],
      manifest_id: undefined,
    })
  })

  it('DrillDetail shows elapsed time and requires two-step cleanup confirmation', async () => {
    const deleteCalls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith('/api/v1/drills/d-1') && (!init || !init.method || init.method === 'GET')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              id: 'd-1',
              source_id: 's-1',
              scan_id: 'sc-1',
              manifest_id: null,
              status: 'COMPLETE',
              test_dir: '/data/test_runs/d-1',
              started_at: '2026-12-17T10:00:00Z',
              finished_at: '2026-12-17T10:00:03Z',
              elapsed_seconds: 3.0,
              total_files: 1,
              pass_count: 0,
              fail_count: 0,
              unknown_count: 1,
              error_count: 0,
              not_tested_count: 0,
              bytes_restored: 42,
              error_detail: null,
              drill_items: [
                {
                  id: 'di-1',
                  drill_id: 'd-1',
                  backup_item_id: 'bi-1',
                  relative_path: 'doc.txt',
                  status: 'UNKNOWN',
                  restored_path: '/data/test_runs/d-1/doc.txt',
                  source_hash: null,
                  restored_hash: 'a'.repeat(64),
                  size_bytes: 42,
                  error_detail: null,
                },
              ],
            }),
          } as Response
        }
        if (url.includes('/api/v1/reports')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              total: 1,
              page: 1,
              per_page: 50,
              pages: 1,
              reports: [{ id: 'rep-1', drill_id: 'd-1', created_at: '2026-12-17T10:00:03Z', json_path: null, csv_path: null }],
            }),
          } as Response
        }
        if (url.endsWith('/api/v1/drills/d-1') && init?.method === 'DELETE') {
          deleteCalls.push(init.body as string)
          return {
            ok: true,
            status: 200,
            json: async () => ({ deleted_paths: ['/data/test_runs/d-1/doc.txt'], freed_bytes: 42 }),
          } as Response
        }
        return { ok: true, status: 200, json: async () => ({}) } as Response
      }),
    )

    renderWithProviders(
      <Routes>
        <Route path="/drills/:drillId" element={<DrillDetail />} />
      </Routes>,
      '/drills/d-1',
    )

    expect(await screen.findByText('3.0 s')).toBeInTheDocument()
    expect(screen.getByText('/data/test_runs/d-1')).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: /View Report/i })).toHaveAttribute(
      'href',
      '/reports/rep-1',
    )

    // First click reveals confirmation panel without calling DELETE
    fireEvent.click(screen.getByRole('button', { name: 'Delete Test Artifacts' }))
    expect(deleteCalls).toHaveLength(0)

    // Second click confirms and triggers DELETE with { confirm: true }
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Delete Test Artifacts' }))
    await waitFor(() => expect(deleteCalls).toHaveLength(1))
    expect(JSON.parse(deleteCalls[0])).toEqual({ confirm: true })
  })

  it('Sources renders cloud connectors as unsupported / not connected', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => ({
        ok: true,
        status: 200,
        json: async () => [],
      }) as Response),
    )

    renderWithProviders(<Sources />)
    expect(await screen.findByText('Google Drive')).toBeInTheDocument()
    expect(screen.getByText('Microsoft OneDrive')).toBeInTheDocument()
    expect(screen.getByText('Dropbox')).toBeInTheDocument()
    expect(screen.getByLabelText('UNSUPPORTED')).toBeInTheDocument()
  })

  it('Overview displays real backend overview KPIs and AuditLog renders backend event types', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.endsWith('/api/v1/overview')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              total_sources: 2,
              enabled_sources: 2,
              total_inventoried_files: 345,
              total_manifests: 1,
              total_drills: 12,
              total_reports: 12,
              total_pass: 100,
              total_fail: 3,
              total_unknown: 5,
              total_error: 1,
              total_bytes_verified: 2048,
              files_needing_attention: 4,
              latest_drill_id: 'd-last',
              latest_drill_status: 'PARTIAL',
              latest_drill_at: '2026-12-17T10:00:00Z',
            }),
          } as Response
        }
        if (url.endsWith('/api/v1/sources')) {
          return { ok: true, status: 200, json: async () => [] } as Response
        }
        if (url.includes('/api/v1/drills?')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({ total: 12, page: 1, per_page: 5, pages: 3, drills: [] }),
          } as Response
        }
        if (url.includes('/api/v1/audit?')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              total: 2,
              page: 1,
              per_page: 50,
              pages: 1,
              events: [
                {
                  id: 'e1',
                  event_type: 'SOURCE_REGISTERED',
                  source_id: 's1',
                  drill_id: null,
                  description: 'Registered local folder',
                  created_at: '2026-12-17T10:00:00Z',
                },
                {
                  id: 'e2',
                  event_type: 'COVERAGE_CHECKED',
                  source_id: 's1',
                  drill_id: null,
                  description: 'Checked coverage',
                  created_at: '2026-12-17T10:01:00Z',
                },
              ],
            }),
          } as Response
        }
        return { ok: true, status: 200, json: async () => ({}) } as Response
      }),
    )

    renderWithProviders(<Overview />)
    expect(await screen.findByText('345')).toBeInTheDocument()
    expect(screen.getByText('Inventoried Files')).toBeInTheDocument()

    renderWithProviders(<AuditLog />)
    expect(await screen.findByText('SOURCE_REGISTERED')).toBeInTheDocument()
    expect(screen.getByText('COVERAGE_CHECKED')).toBeInTheDocument()
  })

  it('Overview shows empty state when no sources/drills exist and surfaces HTTP status on error', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.endsWith('/api/v1/overview')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              total_sources: 0,
              enabled_sources: 0,
              total_inventoried_files: 0,
              total_manifests: 0,
              total_drills: 0,
              total_reports: 0,
              total_pass: 0,
              total_fail: 0,
              total_unknown: 0,
              total_error: 0,
              total_bytes_verified: 0,
              files_needing_attention: 0,
              latest_drill_id: null,
              latest_drill_status: null,
              latest_drill_at: null,
            }),
          } as Response
        }
        if (url.endsWith('/api/v1/sources')) {
          return { ok: true, status: 200, json: async () => [] } as Response
        }
        if (url.includes('/api/v1/drills?')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({ total: 0, page: 1, per_page: 5, pages: 1, drills: [] }),
          } as Response
        }
        return { ok: true, status: 200, json: async () => ({}) } as Response
      }),
    )

    renderWithProviders(<Overview />)
    expect(await screen.findByText('No backup data verified yet')).toBeInTheDocument()

    // Error state surfaces status code
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.endsWith('/api/v1/overview')) {
          return {
            ok: false,
            status: 404,
            statusText: 'Not Found',
            json: async () => ({ error: 'HTTP_ERROR', detail: 'Not Found', status_code: 404 }),
          } as Response
        }
        return { ok: true, status: 200, json: async () => [] } as Response
      }),
    )

    renderWithProviders(<Overview />)
    expect(
      await screen.findByText(/Failed to load dashboard overview \(HTTP 404/i),
    ).toBeInTheDocument()
  })
})
