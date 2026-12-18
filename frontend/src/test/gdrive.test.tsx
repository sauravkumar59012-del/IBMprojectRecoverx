import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import Sources from '../pages/Sources'
import Drills from '../pages/Drills'
import DrillDetail from '../pages/DrillDetail'
import ReportDetail from '../pages/ReportDetail'

function renderSources(initialRoute = '/sources') {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialRoute]}>
        <Sources />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Phase 5 Google Drive Connector UI', () => {
  it('shows honest not_configured state when backend OAuth env vars are absent', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.endsWith('/api/v1/sources')) {
          return { ok: true, status: 200, json: async () => [] } as Response
        }
        if (url.endsWith('/api/v1/connectors/gdrive/status')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              provider: 'gdrive',
              configured: false,
              status: 'not_configured',
              account_email: null,
              scopes: [],
              expires_at: null,
              token_storage_backend: 'dpapi',
            }),
          } as Response
        }
        return { ok: false, status: 404, json: async () => ({}) } as Response
      }),
    )

    renderSources()
    expect(await screen.findByText('Google Drive')).toBeInTheDocument()
    expect(screen.getByText(/Not connected \(unconfigured\)/i)).toBeInTheDocument()
    expect(screen.getByText(/RECOVERX_GOOGLE_CLIENT_ID/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Connect Google Drive' })).toBeDisabled()
    expect(screen.getByText('Microsoft OneDrive')).toBeInTheDocument()
    expect(screen.getByText('Dropbox')).toBeInTheDocument()
    expect(screen.getByLabelText('UNSUPPORTED')).toBeInTheDocument()
  })

  it('shows connected Google account, registers a Drive source, and disconnects cleanly', async () => {
    const requests: { method: string; url: string; body?: unknown }[] = []
    let currentStatus = 'connected'

    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        const method = init?.method ?? 'GET'
        requests.push({
          method,
          url,
          body: init?.body ? JSON.parse(String(init.body)) : undefined,
        })

        if (url.endsWith('/api/v1/sources') && method === 'GET') {
          return { ok: true, status: 200, json: async () => [] } as Response
        }
        if (url.endsWith('/api/v1/connectors/gdrive/status')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              provider: 'gdrive',
              configured: true,
              status: currentStatus,
              account_email: currentStatus === 'connected' ? 'alice@example.com' : null,
              scopes:
                currentStatus === 'connected'
                  ? ['https://www.googleapis.com/auth/drive.readonly']
                  : [],
              expires_at: '2026-12-18T12:00:00Z',
              token_storage_backend: 'dpapi',
            }),
          } as Response
        }
        if (url.endsWith('/api/v1/sources/gdrive') && method === 'POST') {
          return {
            ok: true,
            status: 201,
            json: async () => ({
              id: 'gd-src-1',
              name: 'Drive Archive',
              provider: 'gdrive',
              root_path: 'gdrive://folder/fld-123',
              enabled: true,
              last_scan_at: null,
              created_at: '2026-12-18T00:00:00Z',
              updated_at: '2026-12-18T00:00:00Z',
              capabilities: ['list_items', 'get_metadata', 'download_to_test_area', 'get_versions'],
            }),
          } as Response
        }
        if (url.endsWith('/api/v1/connectors/gdrive/disconnect') && method === 'POST') {
          currentStatus = 'disconnected'
          return {
            ok: true,
            status: 200,
            json: async () => ({ status: 'disconnected', revoked: true }),
          } as Response
        }
        return { ok: false, status: 404, json: async () => ({}) } as Response
      }),
    )

    renderSources('/sources?gdrive=connected')
    expect(await screen.findByText('alice@example.com')).toBeInTheDocument()
    expect(screen.getByText(/Google Drive connected via read-only OAuth 2\.0 PKCE/i)).toBeInTheDocument()

    // Register a Drive source
    fireEvent.click(screen.getByRole('button', { name: /\+ Register Drive Source/i }))
    fireEvent.change(screen.getByLabelText(/Source Name/i), {
      target: { value: 'Drive Archive' },
    })
    fireEvent.change(screen.getByLabelText(/Folder ID/i), {
      target: { value: 'fld-123' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Register Google Drive Source/i }))

    await waitFor(() => {
      const post = requests.find((r) => r.url.endsWith('/api/v1/sources/gdrive'))
      expect(post).toBeDefined()
      expect(post?.body).toEqual({ name: 'Drive Archive', folder_id: 'fld-123' })
    })

    // Disconnect
    fireEvent.click(screen.getByRole('button', { name: 'Disconnect' }))
    await waitFor(() => {
      expect(requests.some((r) => r.url.endsWith('/api/v1/connectors/gdrive/disconnect'))).toBe(
        true,
      )
    })
    expect(await screen.findByText('Connect Google Drive')).toBeInTheDocument()
  })

  it('surfaces OAuth callback error reason cleanly', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.endsWith('/api/v1/sources')) {
          return { ok: true, status: 200, json: async () => [] } as Response
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            provider: 'gdrive',
            configured: true,
            status: 'disconnected',
            account_email: null,
            scopes: [],
            expires_at: null,
            token_storage_backend: 'dpapi',
          }),
        } as Response
      }),
    )

    renderSources('/sources?gdrive=error&reason=access_denied')
    expect(
      await screen.findByText(/Google Drive authorization was cancelled by the user\./i),
    ).toBeInTheDocument()
  })

  it('shows token_expired reconnect guidance cleanly on Sources', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.endsWith('/api/v1/sources')) {
          return { ok: true, status: 200, json: async () => [] } as Response
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            provider: 'gdrive',
            configured: true,
            status: 'token_expired',
            account_email: null,
            scopes: [],
            expires_at: null,
            token_storage_backend: 'dpapi',
            error_detail:
              'Stored Google Drive credentials are corrupted or unreadable. Please reconnect Google Drive.',
          }),
        } as Response
      }),
    )

    renderSources()
    expect(await screen.findByText('Token expired')).toBeInTheDocument()
    expect(
      screen.getByText(/Stored Google Drive credentials are corrupted or unreadable/i),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reconnect Google Drive' })).toBeEnabled()
  })

  it('DrillDetail counts UNSUPPORTED in progress bar (100%) and ReportDetail displays UNSUPPORTED counter', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.includes('/api/v1/reports/rep-gd')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              id: 'rep-gd',
              drill_id: 'drill-gd',
              created_at: '2026-12-18T00:00:00Z',
            }),
          } as Response
        }
        if (url.includes('/api/v1/reports')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({ total: 1, page: 1, per_page: 50, pages: 1, reports: [] }),
          } as Response
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            id: 'drill-gd',
            source_id: 'src-gd',
            scan_id: 'scan-gd',
            manifest_id: 'man-gd',
            status: 'RUNNING',
            test_dir: 'test_runs/drill-gd',
            started_at: '2026-12-18T00:00:00Z',
            finished_at: null,
            total_files: 3,
            pass_count: 1,
            fail_count: 0,
            unknown_count: 0,
            error_count: 0,
            not_tested_count: 0,
            unsupported_count: 2,
            bytes_restored: 100,
            error_detail: null,
            drill_items: [],
          }),
        } as Response
      }),
    )

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/drills/drill-gd']}>
          <Routes>
            <Route path="/drills/:drillId" element={<DrillDetail />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByText(/Processing 3 of 3 file\(s\)/i)).toBeInTheDocument()
    expect(screen.getByText('100%')).toBeInTheDocument()
    expect(screen.getByText('UNSUPPORTED')).toBeInTheDocument()

    const qc2 = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc2}>
        <MemoryRouter initialEntries={['/reports/rep-gd']}>
          <Routes>
            <Route path="/reports/:reportId" element={<ReportDetail />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByText('Report Detail')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getAllByText('UNSUPPORTED').length).toBeGreaterThanOrEqual(2)
    })
  })

  it('Drills wizard clearly identifies unsupported Google Workspace items and cloud download wording', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.endsWith('/api/v1/sources')) {
          return {
            ok: true,
            status: 200,
            json: async () => [
              {
                id: 'src-gd',
                name: 'My Drive Backup',
                provider: 'gdrive',
                root_path: 'gdrive://root',
                enabled: true,
                last_scan_at: '2026-12-18T00:00:00Z',
                created_at: '2026-12-18T00:00:00Z',
                updated_at: '2026-12-18T00:00:00Z',
                capabilities: ['list_items', 'download_to_test_area'],
              },
            ],
          } as Response
        }
        if (url.includes('/api/v1/sources/src-gd/items')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              total: 2,
              page: 1,
              per_page: 200,
              pages: 1,
              scan_id: 'scan-gd',
              items: [
                {
                  id: 'it-1',
                  source_id: 'src-gd',
                  scan_id: 'scan-gd',
                  item_id: 'gd-1',
                  relative_path: 'archive.zip',
                  size_bytes: 512,
                  modified_at: '2026-12-18T00:00:00Z',
                  version_id: '1',
                  content_available: true,
                },
                {
                  id: 'it-doc',
                  source_id: 'src-gd',
                  scan_id: 'scan-gd',
                  item_id: 'gd-doc',
                  relative_path: 'Design Notes',
                  size_bytes: 0,
                  modified_at: '2026-12-18T00:00:00Z',
                  version_id: null,
                  content_available: false,
                },
              ],
            }),
          } as Response
        }
        if (url.includes('/api/v1/manifests')) {
          return { ok: true, status: 200, json: async () => [] } as Response
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({ total: 0, page: 1, per_page: 20, pages: 1, drills: [] }),
        } as Response
      }),
    )

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/drills?sourceId=src-gd']}>
          <Routes>
            <Route path="/drills" element={<Drills />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByText('UNSUPPORTED (cannot download)')).toBeInTheDocument()
    expect(
      screen.getByText(/cannot be downloaded or restored as binary files by the current Google Drive connector/i),
    ).toBeInTheDocument()

    // Advance Step 2 -> Step 3 -> Step 4 Confirm
    fireEvent.click(screen.getByRole('button', { name: 'Next →' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Next →' }))
    expect(await screen.findByText(/Supported files will be/i)).toBeInTheDocument()
    expect(screen.getByText(/downloaded/i)).toBeInTheDocument()
  })
})
