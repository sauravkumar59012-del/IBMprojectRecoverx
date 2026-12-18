import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, formatApiError } from '../api/client'
import EmptyState from '../components/EmptyState'
import Spinner from '../components/Spinner'
import ErrorMessage from '../components/ErrorMessage'
import StatusBadge from '../components/StatusBadge'
import { formatBytes, formatDate } from '../utils/format'
import type { ItemStatus } from '../types/api'

export default function Overview() {
  const stats = useQuery({ queryKey: ['overview'], queryFn: api.overview.get })
  const sources = useQuery({ queryKey: ['sources'], queryFn: api.sources.list })
  const drills = useQuery({ queryKey: ['drills', 1], queryFn: () => api.drills.list(1, 5) })

  const isLoading = stats.isLoading || sources.isLoading || drills.isLoading
  if (isLoading) return <Spinner label="Loading dashboard…" />

  const firstError = stats.error ?? sources.error ?? drills.error
  if (firstError) {
    const detail = formatApiError('Failed to load dashboard overview', firstError)
    return (
      <ErrorMessage
        message={detail}
        onRetry={() => {
          stats.refetch()
          sources.refetch()
          drills.refetch()
        }}
      />
    )
  }

  const ov = stats.data
  const sourceList = sources.data ?? []
  const drillList = drills.data?.drills ?? []
  const isEmpty = (ov?.total_sources ?? sourceList.length) === 0 && (ov?.total_drills ?? 0) === 0

  const kpis = [
    {
      label: 'Connected Sources',
      value: ov?.total_sources ?? sourceList.length,
      to: '/sources',
      color: 'text-blue-400',
    },
    {
      label: 'Inventoried Files',
      value: ov?.total_inventoried_files ?? 0,
      to: '/inventory',
      color: 'text-indigo-400',
    },
    {
      label: 'Drills Run',
      value: ov?.total_drills ?? 0,
      to: '/drills',
      color: 'text-purple-400',
    },
    {
      label: 'Needs Attention (Latest)',
      value: ov?.files_needing_attention ?? 0,
      to: ov?.latest_drill_id ? `/drills/${ov.latest_drill_id}` : '/drills',
      color: (ov?.files_needing_attention ?? 0) > 0 ? 'text-orange-400' : 'text-slate-300',
    },
    {
      label: 'PASS (All Drills)',
      value: ov?.total_pass ?? 0,
      to: '/drills',
      color: 'text-green-400',
    },
    {
      label: 'FAIL (All Drills)',
      value: ov?.total_fail ?? 0,
      to: '/drills',
      color: 'text-red-400',
    },
    {
      label: 'Bytes Verified',
      value: formatBytes(ov?.total_bytes_verified ?? 0),
      to: '/drills',
      color: 'text-cyan-400',
    },
    {
      label: 'Reports',
      value: ov?.total_reports ?? 0,
      to: '/reports',
      color: 'text-slate-300',
    },
  ]

  return (
    <div className="p-6 max-w-6xl">
      <div className="flex flex-wrap items-start justify-between gap-4 mb-6">
        <div>
          <h2 className="text-2xl font-bold text-white mb-1">Overview</h2>
          <p className="text-sm text-slate-400">
            Evidence-based backup recovery status — live database totals, no fake scores.
          </p>
        </div>
        {ov?.latest_drill_id && ov.latest_drill_status && (
          <Link
            to={`/drills/${ov.latest_drill_id}`}
            className="card px-4 py-2 flex items-center gap-3 hover:border-slate-500 transition-colors"
          >
            <span className="text-xs text-slate-400">Last drill:</span>
            <StatusBadge status={ov.latest_drill_status as ItemStatus} size="sm" />
          </Link>
        )}
      </div>

      {/* KPI grid */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
        {kpis.map(({ label, value, to, color }) => (
          <Link
            key={label}
            to={to}
            className="card p-4 hover:border-slate-500 transition-colors block"
          >
            <div className={`text-2xl font-bold font-mono ${color}`}>{value}</div>
            <div className="text-xs text-slate-400 mt-1">{label}</div>
          </Link>
        ))}
      </div>

      {isEmpty && (
        <div className="card mb-8">
          <EmptyState
            icon="◉"
            title="No backup data verified yet"
            description="Register a local backup source or run the synthetic demo from Settings to start verifying backups."
            action={
              <div className="flex gap-3">
                <Link to="/sources" className="btn-primary text-xs">
                  + Register Source
                </Link>
                <Link to="/settings" className="btn-secondary text-xs">
                  Open Demo Controls
                </Link>
              </div>
            }
          />
        </div>
      )}

      {/* Important disclaimer */}
      <div className="card p-4 mb-8 border-yellow-800 bg-yellow-900/20">
        <p className="text-xs text-yellow-300">
          <strong>What this tells you:</strong> SHA-256 comparison proves byte-for-byte
          equality between restored files and trusted reference hashes. It does not prove
          backups are free of malware, encryption, or corruption introduced before
          hashing. UNKNOWN means no trusted reference hash was available.
        </p>
      </div>

      {/* Recent drills */}
      <div className="card mb-6">
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-700">
          <h3 className="font-semibold text-white">Recent Recovery Drills</h3>
          <Link to="/drills" className="text-xs text-blue-400 hover:underline">
            View all →
          </Link>
        </div>
        {drillList.length === 0 ? (
          <p className="px-5 py-6 text-sm text-slate-500">
            No drills yet.{' '}
            <Link to="/drills" className="text-blue-400 hover:underline">
              Run your first drill →
            </Link>
          </p>
        ) : (
          <table className="w-full" aria-label="Recent recovery drills">
            <thead className="bg-navy-700">
              <tr>
                <th className="table-header">Started</th>
                <th className="table-header">Status</th>
                <th className="table-header">Files</th>
                <th className="table-header">Pass</th>
                <th className="table-header">Fail</th>
                <th className="table-header">Unknown</th>
                <th className="table-header">Bytes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-700/50">
              {drillList.map((drill) => (
                <tr key={drill.id} className="hover:bg-navy-700/40 transition-colors">
                  <td className="table-cell">
                    <Link to={`/drills/${drill.id}`} className="text-blue-400 hover:underline font-mono text-xs">
                      {formatDate(drill.started_at)}
                    </Link>
                  </td>
                  <td className="table-cell">
                    <StatusBadge status={drill.status as ItemStatus} size="sm" />
                  </td>
                  <td className="table-cell font-mono">{drill.total_files}</td>
                  <td className="table-cell font-mono text-green-400">{drill.pass_count}</td>
                  <td className="table-cell font-mono text-red-400">{drill.fail_count}</td>
                  <td className="table-cell font-mono text-yellow-400">{drill.unknown_count}</td>
                  <td className="table-cell font-mono text-xs">{formatBytes(drill.bytes_restored)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Sources summary */}
      <div className="card">
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-700">
          <h3 className="font-semibold text-white">Registered Sources</h3>
          <Link to="/sources" className="text-xs text-blue-400 hover:underline">
            Manage →
          </Link>
        </div>
        {sourceList.length === 0 ? (
          <p className="px-5 py-6 text-sm text-slate-500">
            No sources registered.{' '}
            <Link to="/sources" className="text-blue-400 hover:underline">
              Add a source →
            </Link>
          </p>
        ) : (
          <ul className="divide-y divide-slate-700/50">
            {sourceList.map((s) => (
              <li key={s.id} className="flex items-center justify-between px-5 py-3">
                <div>
                  <span className="text-sm text-white font-medium">{s.name}</span>
                  <span className="ml-2 text-xs text-slate-500 font-mono">{s.provider}</span>
                </div>
                <div className="text-xs text-slate-400">
                  {s.last_scan_at ? `Last scan: ${formatDate(s.last_scan_at)}` : 'Never scanned'}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
