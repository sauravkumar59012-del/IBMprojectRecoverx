/**
 * RECOVERX — API client.
 *
 * All requests go through this single fetch wrapper which:
 * - Reads the base URL from VITE_API_BASE_URL (never hardcoded)
 * - Prefixes every path with /api/v1/
 * - Sets Content-Type: application/json on mutating requests
 * - Throws ApiError for non-2xx responses
 */
import type { ApiError } from '../types/api'

const BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? ''

export class ApiException extends Error {
  readonly statusCode: number
  readonly errorCode: string

  constructor(statusCode: number, errorCode: string, message: string) {
    super(message)
    this.name = 'ApiException'
    this.statusCode = statusCode
    this.errorCode = errorCode
  }
}

export function formatApiError(baseMessage: string, err: unknown): string {
  if (err instanceof ApiException) {
    return `${baseMessage} (HTTP ${err.statusCode}: ${err.message}).`
  }
  return `${baseMessage} (backend API server unreachable or network error).`
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  extraHeaders?: Record<string, string>,
): Promise<T> {
  const url = `${BASE}/api/v1/${path.replace(/^\//, '')}`
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...extraHeaders,
  }
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
  }

  const res = await fetch(url, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })

  if (!res.ok) {
    let err: ApiError
    try {
      err = (await res.json()) as ApiError
    } catch {
      err = { error: 'UNKNOWN', detail: res.statusText, status_code: res.status }
    }
    const detail = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail)
    throw new ApiException(res.status, err.error, detail)
  }

  // 204 No Content
  if (res.status === 204) return undefined as unknown as T

  return res.json() as Promise<T>
}

async function download(path: string): Promise<{ content: string; filename: string }> {
  const url = `${BASE}/api/v1/${path.replace(/^\//, '')}`
  const res = await fetch(url, { headers: { Accept: '*/*' } })
  if (!res.ok) throw new ApiException(res.status, 'DOWNLOAD_FAILED', res.statusText)
  const disposition = res.headers.get('content-disposition') ?? ''
  const match = disposition.match(/filename="?([^";\n]+)"?/)
  const filename = match ? match[1] : 'export'
  const content = await res.text()
  return { content, filename }
}

// ── API surface ───────────────────────────────────────────────────────────────

export const api = {
  health: {
    get: () => request<{ status: string; version: string }>('GET', 'health'),
  },

  overview: {
    get: () => request<import('../types/api').OverviewStats>('GET', 'overview'),
  },

  sources: {
    list: () => request<import('../types/api').Source[]>('GET', 'sources'),
    get: (id: string) => request<import('../types/api').Source>('GET', `sources/${id}`),
    createLocal: (body: import('../types/api').SourceCreate) =>
      request<import('../types/api').Source>('POST', 'sources/local', body),
    createGDrive: (body: import('../types/api').GDriveSourceCreate) =>
      request<import('../types/api').Source>('POST', 'sources/gdrive', body),
    update: (id: string, body: import('../types/api').SourceUpdate) =>
      request<import('../types/api').Source>('PATCH', `sources/${id}`, body),
    remove: (id: string) => request<void>('DELETE', `sources/${id}`),
    scan: (id: string) =>
      request<import('../types/api').ScanTaskResponse>('POST', `sources/${id}/scan`),
    getScan: (sourceId: string, scanId: string) =>
      request<import('../types/api').Scan>('GET', `sources/${sourceId}/scans/${scanId}`),
  },

  connectors: {
    gdrive: {
      status: () =>
        request<import('../types/api').GDriveConnectionStatus>('GET', 'connectors/gdrive/status'),
      startOAuth: () =>
        request<import('../types/api').GDriveOAuthStartResponse>(
          'POST',
          'connectors/gdrive/oauth/start',
          {},
        ),
      disconnect: () =>
        request<import('../types/api').GDriveDisconnectResponse>(
          'POST',
          'connectors/gdrive/disconnect',
          {},
        ),
    },
  },

  inventory: {
    list: (
      sourceId: string,
      params: {
        page?: number
        per_page?: number
        search?: string
        scan_id?: string
        available?: boolean
        min_size?: number
        max_size?: number
        sort_by?: 'relative_path' | 'size_bytes' | 'modified_at'
        sort_dir?: 'asc' | 'desc'
      },
    ) => {
      const q = new URLSearchParams()
      if (params.page) q.set('page', String(params.page))
      if (params.per_page) q.set('per_page', String(params.per_page))
      if (params.search) q.set('search', params.search)
      if (params.scan_id) q.set('scan_id', params.scan_id)
      if (params.available !== undefined) q.set('available', String(params.available))
      if (params.min_size !== undefined) q.set('min_size', String(params.min_size))
      if (params.max_size !== undefined) q.set('max_size', String(params.max_size))
      if (params.sort_by) q.set('sort_by', params.sort_by)
      if (params.sort_dir) q.set('sort_dir', params.sort_dir)
      return request<import('../types/api').BackupItemListResponse>(
        'GET',
        `sources/${sourceId}/items?${q.toString()}`,
      )
    },
    freshness: (sourceId: string, staleDays = 30) =>
      request<import('../types/api').FreshnessSummary>(
        'GET',
        `sources/${sourceId}/freshness?stale_days=${staleDays}`,
      ),
  },

  manifests: {
    list: (sourceId?: string) => {
      const q = sourceId ? `?source_id=${sourceId}` : ''
      return request<import('../types/api').Manifest[]>('GET', `manifests${q}`)
    },
    get: (id: string) => request<import('../types/api').Manifest>('GET', `manifests/${id}`),
    create: (body: import('../types/api').ManifestCreate) =>
      request<import('../types/api').Manifest>('POST', 'manifests', body),
    import: (body: import('../types/api').ManifestImport) =>
      request<import('../types/api').Manifest>('POST', 'manifests/import', body),
    remove: (id: string) => request<void>('DELETE', `manifests/${id}`),
  },

  coverage: {
    check: (body: import('../types/api').CoverageCheckRequest) =>
      request<import('../types/api').CoverageCheckResponse>('POST', 'coverage/check', body),
  },

  drills: {
    list: (page = 1, per_page = 20) =>
      request<import('../types/api').DrillListResponse>(
        'GET',
        `drills?page=${page}&per_page=${per_page}`,
      ),
    get: (id: string) => request<import('../types/api').Drill>('GET', `drills/${id}`),
    create: (body: import('../types/api').DrillCreate) =>
      request<import('../types/api').DrillStartResponse>('POST', 'drills', body),
    cleanup: (id: string) =>
      request<import('../types/api').DrillCleanupResponse>('DELETE', `drills/${id}`, {
        confirm: true,
      }),
  },

  reports: {
    list: (page = 1, per_page = 20) =>
      request<import('../types/api').ReportListResponse>(
        'GET',
        `reports?page=${page}&per_page=${per_page}`,
      ),
    get: (id: string) => request<import('../types/api').Report>('GET', `reports/${id}`),
    exportJson: (id: string) => download(`reports/${id}/export?format=json`),
    exportCsv: (id: string) => download(`reports/${id}/export?format=csv`),
  },

  audit: {
    list: (page = 1, per_page = 50) =>
      request<import('../types/api').AuditListResponse>(
        'GET',
        `audit?page=${page}&per_page=${per_page}`,
      ),
  },

  demo: {
    reset: () => request<import('../types/api').DemoResetResponse>('POST', 'demo/reset'),
    run: () => request<import('../types/api').DemoRunResponse>('POST', 'demo/run'),
  },
}
