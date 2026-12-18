import { describe, it, expect, vi, afterEach } from 'vitest'
import { ApiException, api } from '../api/client'

/**
 * We mock globalThis.fetch using vi.stubGlobal to intercept all HTTP calls
 * made by the api client module.
 */

function mockFetch(status: number, body: unknown) {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue({
      ok: status >= 200 && status < 300,
      status,
      statusText: status === 200 ? 'OK' : 'Error',
      headers: { get: () => null },
      json: () => Promise.resolve(body),
      text: () =>
        Promise.resolve(typeof body === 'string' ? body : JSON.stringify(body)),
    } as unknown as Response),
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
})

// ── ApiException ──────────────────────────────────────────────────────────────

describe('ApiException', () => {
  it('has correct name and properties', () => {
    const ex = new ApiException(404, 'NOT_FOUND', 'Resource not found')
    expect(ex.name).toBe('ApiException')
    expect(ex.statusCode).toBe(404)
    expect(ex.errorCode).toBe('NOT_FOUND')
    expect(ex.message).toBe('Resource not found')
    expect(ex).toBeInstanceOf(Error)
  })
})

// ── api client fetch wrapper ──────────────────────────────────────────────────

describe('api client fetch wrapper', () => {
  it('GET /api/v1/health returns data', async () => {
    mockFetch(200, { status: 'ok', version: '0.1.0' })
    const result = await api.health.get()
    expect(result.status).toBe('ok')
    expect(result.version).toBe('0.1.0')
    const fetchMock = globalThis.fetch as ReturnType<typeof vi.fn>
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toMatch(/\/api\/v1\/health$/)
    expect((init.headers as Record<string, string>)['Accept']).toBe('application/json')
  })

  it('throws ApiException on 404', async () => {
    mockFetch(404, { error: 'NOT_FOUND', detail: 'Source not found', status_code: 404 })
    await expect(api.sources.get('bad-id')).rejects.toBeInstanceOf(ApiException)
  })

  it('throws ApiException with correct statusCode and errorCode', async () => {
    mockFetch(404, { error: 'NOT_FOUND', detail: 'Not found', status_code: 404 })
    try {
      await api.sources.get('bad-id')
    } catch (e) {
      expect(e).toBeInstanceOf(ApiException)
      expect((e as ApiException).statusCode).toBe(404)
      expect((e as ApiException).errorCode).toBe('NOT_FOUND')
    }
  })

  it('POST sets Content-Type: application/json', async () => {
    mockFetch(200, {
      id: 'src-1',
      name: 'Test',
      provider: 'local',
      root_path: '/tmp/test',
      enabled: true,
      last_scan_at: null,
      created_at: '2024-01-01T00:00:00Z',
      updated_at: '2024-01-01T00:00:00Z',
      capabilities: ['LIST', 'READ'],
    })
    await api.sources.createLocal({ name: 'Test', root_path: '/tmp/test' })
    const fetchMock = globalThis.fetch as ReturnType<typeof vi.fn>
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect((init.headers as Record<string, string>)['Content-Type']).toBe('application/json')
    expect(init.method).toBe('POST')
  })

  it('DELETE sends JSON body with confirm:true', async () => {
    mockFetch(200, { deleted_paths: [], freed_bytes: 0 })
    await api.drills.cleanup('drill-1')
    const fetchMock = globalThis.fetch as ReturnType<typeof vi.fn>
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(init.method).toBe('DELETE')
    expect(init.body).toBe(JSON.stringify({ confirm: true }))
  })

  it('handles 204 No Content without throwing', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 204,
        statusText: 'No Content',
        headers: { get: () => null },
        json: () => Promise.reject(new Error('no body')),
        text: () => Promise.resolve(''),
      } as unknown as Response),
    )
    const result = await api.sources.remove('src-1')
    expect(result).toBeUndefined()
  })

  it('handles non-JSON error response gracefully', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 503,
        statusText: 'Service Unavailable',
        headers: { get: () => null },
        json: () => Promise.reject(new SyntaxError('not json')),
        text: () => Promise.resolve('Service Unavailable'),
      } as unknown as Response),
    )
    try {
      await api.health.get()
    } catch (e) {
      expect(e).toBeInstanceOf(ApiException)
      expect((e as ApiException).statusCode).toBe(503)
      expect((e as ApiException).errorCode).toBe('UNKNOWN')
    }
  })

  it('builds correct URL path for inventory list with query params', async () => {
    mockFetch(200, { total: 0, page: 1, per_page: 20, pages: 0, items: [] })
    await api.inventory.list('src-1', {
      page: 2,
      per_page: 10,
      search: 'db.sql',
      sort_by: 'size_bytes',
      sort_dir: 'desc',
      available: true,
    })
    const fetchMock = globalThis.fetch as ReturnType<typeof vi.fn>
    const [url] = fetchMock.mock.calls[0] as [string]
    expect(url).toContain('sources/src-1/items')
    expect(url).toContain('page=2')
    expect(url).toContain('per_page=10')
    expect(url).toContain('search=db.sql')
    expect(url).toContain('sort_by=size_bytes')
    expect(url).toContain('sort_dir=desc')
    expect(url).toContain('available=true')
  })

  it('calls GET /api/v1/overview and GET /api/v1/sources/:id/freshness', async () => {
    mockFetch(200, { total_sources: 1 })
    await api.overview.get()
    let fetchMock = globalThis.fetch as ReturnType<typeof vi.fn>
    expect((fetchMock.mock.calls[0] as [string])[0]).toMatch(/\/api\/v1\/overview$/)

    mockFetch(200, { source_id: 'src-1', total_items: 3 })
    await api.inventory.freshness('src-1', 14)
    fetchMock = globalThis.fetch as ReturnType<typeof vi.fn>
    expect((fetchMock.mock.calls[0] as [string])[0]).toMatch(
      /\/api\/v1\/sources\/src-1\/freshness\?stale_days=14$/,
    )
  })

  it('POST /api/v1/manifests/import sends JSON entries', async () => {
    mockFetch(201, { id: 'm-1', name: 'Imported' })
    await api.manifests.import({
      source_id: 'src-1',
      name: 'Imported',
      entries: [
        {
          relative_path: 'a.txt',
          size_bytes: 5,
          modified_at: '2026-01-01T00:00:00Z',
          sha256: null,
        },
      ],
    })
    const fetchMock = globalThis.fetch as ReturnType<typeof vi.fn>
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toMatch(/\/api\/v1\/manifests\/import$/)
    expect(init.method).toBe('POST')
  })
})
