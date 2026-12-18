import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, ApiException, formatApiError } from '../api/client'
import Spinner from '../components/Spinner'
import ErrorMessage from '../components/ErrorMessage'
import EmptyState from '../components/EmptyState'
import Pagination from '../components/Pagination'
import { formatDate } from '../utils/format'

export default function Reports() {
  const [page, setPage] = useState(1)
  const [downloading, setDownloading] = useState<string | null>(null)
  const [dlError, setDlError] = useState('')

  const reports = useQuery({ queryKey: ['reports', page], queryFn: () => api.reports.list(page, 20) })
  const reportList = reports.data?.reports ?? []

  async function handleExport(reportId: string, format: 'json' | 'csv') {
    setDownloading(reportId + format)
    setDlError('')
    try {
      const { content, filename } =
        format === 'json'
          ? await api.reports.exportJson(reportId)
          : await api.reports.exportCsv(reportId)
      const blob = new Blob([content], { type: format === 'json' ? 'application/json' : 'text/csv' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      setDlError(e instanceof ApiException ? e.message : 'Download failed.')
    } finally {
      setDownloading(null)
    }
  }

  if (reports.isLoading) return <Spinner label="Loading reports…" />
  if (reports.error)
    return (
      <ErrorMessage
        message={formatApiError('Failed to load reports', reports.error)}
        onRetry={() => reports.refetch()}
      />
    )

  return (
    <div className="p-6 max-w-5xl">
      <div className="mb-6">
        <h2 className="text-2xl font-bold text-white">Reports</h2>
        <p className="text-sm text-slate-400 mt-0.5">
          Recovery drill reports with per-file evidence. Export as JSON or CSV.
        </p>
      </div>

      {dlError && (
        <div className="card p-3 mb-4 border-red-800 bg-red-900/20" role="alert">
          <p className="text-xs text-red-300">{dlError}</p>
        </div>
      )}

      {reportList.length === 0 ? (
        <EmptyState
          icon="📄"
          title="No reports yet"
          description="Reports are created automatically after each recovery drill completes."
          action={<Link to="/drills" className="btn-primary text-sm">Go to Drills →</Link>}
        />
      ) : (
        <div className="card">
          <table className="w-full" aria-label="Recovery reports">
            <thead className="bg-navy-700">
              <tr>
                <th className="table-header">Created</th>
                <th className="table-header">Drill ID</th>
                <th className="table-header">View</th>
                <th className="table-header">Export</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-700/40">
              {reportList.map((report) => (
                <tr key={report.id} className="hover:bg-navy-700/30">
                  <td className="table-cell text-xs text-slate-300">{formatDate(report.created_at)}</td>
                  <td className="table-cell font-mono text-xs text-slate-400 truncate max-w-[12rem]">
                    {report.drill_id.slice(0, 12)}…
                  </td>
                  <td className="table-cell">
                    <Link to={`/reports/${report.id}`} className="text-blue-400 hover:underline text-xs">
                      Detail →
                    </Link>
                  </td>
                  <td className="table-cell">
                    <div className="flex gap-2">
                      <button
                        className="btn-secondary text-xs px-2 py-1"
                        onClick={() => handleExport(report.id, 'json')}
                        disabled={downloading === report.id + 'json'}
                        aria-label={`Export report as JSON`}
                      >
                        {downloading === report.id + 'json' ? '⟳' : '⬇ JSON'}
                      </button>
                      <button
                        className="btn-secondary text-xs px-2 py-1"
                        onClick={() => handleExport(report.id, 'csv')}
                        disabled={downloading === report.id + 'csv'}
                        aria-label={`Export report as CSV`}
                      >
                        {downloading === report.id + 'csv' ? '⟳' : '⬇ CSV'}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {reports.data && (
            <Pagination
              page={page}
              pages={reports.data.pages}
              total={reports.data.total}
              perPage={20}
              onPage={setPage}
            />
          )}
        </div>
      )}
    </div>
  )
}
