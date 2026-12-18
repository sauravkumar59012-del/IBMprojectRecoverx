import { useState } from 'react'
import { useParams, Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api, ApiException, formatApiError } from '../api/client'
import Spinner from '../components/Spinner'
import ErrorMessage from '../components/ErrorMessage'
import StatusBadge from '../components/StatusBadge'
import { formatDate, formatBytes, shortHash, downloadText } from '../utils/format'
import type { ItemStatus } from '../types/api'

export default function ReportDetail() {
  const { reportId } = useParams<{ reportId: string }>()
  const [downloading, setDownloading] = useState<'json' | 'csv' | null>(null)
  const [dlError, setDlError] = useState('')

  const report = useQuery({
    queryKey: ['report', reportId],
    queryFn: () => api.reports.get(reportId!),
    enabled: !!reportId,
  })

  const drill = useQuery({
    queryKey: ['drill', report.data?.drill_id],
    queryFn: () => api.drills.get(report.data!.drill_id),
    enabled: !!report.data?.drill_id,
  })

  async function handleExport(format: 'json' | 'csv') {
    setDownloading(format)
    setDlError('')
    try {
      const { content, filename } =
        format === 'json'
          ? await api.reports.exportJson(reportId!)
          : await api.reports.exportCsv(reportId!)
      downloadText(content, filename, format === 'json' ? 'application/json' : 'text/csv')
    } catch (e) {
      setDlError(e instanceof ApiException ? e.message : 'Download failed.')
    } finally {
      setDownloading(null)
    }
  }

  if (report.isLoading) return <Spinner label="Loading report…" />
  if (report.error || !report.data)
    return (
      <ErrorMessage
        message={formatApiError('Failed to load report', report.error)}
        onRetry={() => report.refetch()}
      />
    )

  const r = report.data
  const d = drill.data

  return (
    <div className="p-6 max-w-5xl">
      {/* Breadcrumb */}
      <div className="flex items-center gap-3 mb-2">
        <Link to="/reports" className="text-slate-400 hover:text-white text-sm">
          ← Reports
        </Link>
        <span className="text-slate-600">/</span>
        <span className="text-slate-300 font-mono text-xs truncate max-w-xs">{r.id}</span>
      </div>

      <div className="flex items-start justify-between mb-6">
        <div>
          <h2 className="text-2xl font-bold text-white">Report Detail</h2>
          <p className="text-sm text-slate-400 mt-0.5">Created {formatDate(r.created_at)}</p>
        </div>
        <div className="flex gap-2">
          <button
            className="btn-secondary text-xs"
            onClick={() => handleExport('json')}
            disabled={downloading === 'json'}
            aria-label="Export report as JSON"
          >
            {downloading === 'json' ? '⟳' : '⬇ JSON'}
          </button>
          <button
            className="btn-secondary text-xs"
            onClick={() => handleExport('csv')}
            disabled={downloading === 'csv'}
            aria-label="Export report as CSV"
          >
            {downloading === 'csv' ? '⟳' : '⬇ CSV'}
          </button>
        </div>
      </div>

      {dlError && (
        <div className="card p-3 mb-4 border-red-800 bg-red-900/20" role="alert">
          <p className="text-xs text-red-300">{dlError}</p>
        </div>
      )}

      {/* Report metadata */}
      <div className="card p-4 mb-6 grid grid-cols-2 md:grid-cols-3 gap-3 text-xs">
        <div>
          <div className="text-slate-400">Report ID</div>
          <div className="text-white font-mono break-all">{r.id}</div>
        </div>
        <div>
          <div className="text-slate-400">Drill ID</div>
          <div className="text-white font-mono break-all">
            <Link to={`/drills/${r.drill_id}`} className="text-blue-400 hover:underline">
              {r.drill_id.slice(0, 12)}…
            </Link>
          </div>
        </div>
        <div>
          <div className="text-slate-400">Created</div>
          <div className="text-white">{formatDate(r.created_at)}</div>
        </div>
      </div>

      {/* Drill summary (loaded via linked drill query) */}
      {drill.isLoading && <Spinner label="Loading drill data…" />}
      {drill.error && (
        <ErrorMessage
          message={formatApiError('Failed to load drill evidence', drill.error)}
          onRetry={() => drill.refetch()}
        />
      )}
      {d && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-5 gap-4 mb-6">
            {[
              { label: 'PASS',        value: d.pass_count,               color: 'text-green-400' },
              { label: 'FAIL',        value: d.fail_count,               color: 'text-red-400'   },
              { label: 'UNKNOWN',     value: d.unknown_count,            color: 'text-yellow-400' },
              { label: 'ERROR',       value: d.error_count,              color: 'text-orange-400' },
              { label: 'UNSUPPORTED', value: d.unsupported_count ?? 0,   color: 'text-slate-400' },
            ].map(({ label, value, color }) => (
              <div key={label} className="card p-4 text-center">
                <div className={`text-3xl font-bold font-mono ${color}`}>{value}</div>
                <div className="text-xs text-slate-400 mt-1">{label}</div>
              </div>
            ))}
          </div>

          <div className="card p-4 mb-6 grid grid-cols-2 md:grid-cols-3 gap-3 text-xs">
            <div>
              <div className="text-slate-400">Total files</div>
              <div className="text-white font-mono">{d.total_files}</div>
            </div>
            <div>
              <div className="text-slate-400">Bytes verified</div>
              <div className="text-white font-mono">{formatBytes(d.bytes_restored)}</div>
            </div>
            <div>
              <div className="text-slate-400">Drill status</div>
              <StatusBadge status={d.status as ItemStatus} size="sm" />
            </div>
          </div>

          {d.drill_items.length > 0 && (
            <div className="card">
              <div className="px-5 py-3 border-b border-slate-700 text-sm font-semibold text-white">
                Per-File Evidence
              </div>
              <div className="overflow-x-auto">
                <table className="w-full" aria-label="Per-file recovery evidence">
                  <thead className="bg-navy-700">
                    <tr>
                      <th className="table-header">File</th>
                      <th className="table-header">Status</th>
                      <th className="table-header">Size</th>
                      <th className="table-header">Trusted Hash</th>
                      <th className="table-header">Restored Hash</th>
                      <th className="table-header">Note</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-700/40">
                    {d.drill_items.map((item) => (
                      <tr key={item.id} className="hover:bg-navy-700/30">
                        <td className="table-cell font-mono text-xs text-slate-300 max-w-xs truncate">
                          {item.relative_path}
                        </td>
                        <td className="table-cell">
                          <StatusBadge status={item.status as ItemStatus} size="sm" />
                        </td>
                        <td className="table-cell font-mono text-xs">
                          {item.size_bytes != null ? formatBytes(item.size_bytes) : '—'}
                        </td>
                        <td className="table-cell font-mono text-xs text-slate-400">
                          {shortHash(item.source_hash)}
                        </td>
                        <td className="table-cell font-mono text-xs text-slate-400">
                          {shortHash(item.restored_hash)}
                        </td>
                        <td className="table-cell text-xs text-slate-500">
                          {item.error_detail ?? ''}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}
