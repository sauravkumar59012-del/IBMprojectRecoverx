import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import Settings from '../pages/Settings'

function renderSettings() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/settings']}>
        <Routes>
          <Route path="/settings" element={<Settings />} />
          <Route path="/drills/:drillId" element={<div>Demo Drill Detail</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Phase 4 Demo Mode UI Controls', () => {
  it('calls POST /api/v1/demo/reset and displays confirmation notice', async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/api/v1/health')) {
        return { ok: true, status: 200, json: async () => ({ status: 'ok', version: '0.1.0' }) } as Response
      }
      if (url.endsWith('/api/v1/demo/reset') && init?.method === 'POST') {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            source_id: 'demo-src',
            manifest_id: 'demo-man',
            demo_dir: 'data/demo',
            manifest_path: 'data/manifests/demo_manifest.json',
            entry_count: 8,
          }),
        } as Response
      }
      return { ok: true, status: 200, json: async () => ({}) } as Response
    })
    vi.stubGlobal('fetch', fetchMock)

    renderSettings()
    fireEvent.click(await screen.findByRole('button', { name: /Reset Demo Data/i }))
    expect(await screen.findByText(/Demo dataset reset under data\/demo/i)).toBeInTheDocument()
  })

  it('calls POST /api/v1/demo/run and navigates to drill detail', async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/api/v1/health')) {
        return { ok: true, status: 200, json: async () => ({ status: 'ok', version: '0.1.0' }) } as Response
      }
      if (url.endsWith('/api/v1/demo/run') && init?.method === 'POST') {
        return {
          ok: true,
          status: 202,
          json: async () => ({
            source_id: 'demo-src',
            scan_id: 'demo-scan',
            manifest_id: 'demo-man',
            drill_id: 'demo-drill-1',
            coverage: {
              source_id: 'demo-src',
              manifest_id: 'demo-man',
              total_in_manifest: 8,
              present: 6,
              missing: 1,
              metadata_differ: 1,
              extra_in_backup: 1,
              items: [],
            },
          }),
        } as Response
      }
      return { ok: true, status: 200, json: async () => ({}) } as Response
    })
    vi.stubGlobal('fetch', fetchMock)

    renderSettings()
    fireEvent.click(await screen.findByRole('button', { name: /Run Demo Drill/i }))
    await waitFor(() => expect(screen.getByText('Demo Drill Detail')).toBeInTheDocument())
  })
})
