import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { ApiException, api, formatApiError } from '../api/client'
import ErrorMessage from '../components/ErrorMessage'
import Spinner from '../components/Spinner'
import StatusBadge from '../components/StatusBadge'
import type { ItemStatus } from '../types/api'
import { formatBytes, formatDate, formatDuration, shortHash } from '../utils/format'

const TERMINAL = new Set(['COMPLETE', 'PARTIAL', 'ERROR'])

export default function DrillDetail() {
  const { drillId } = useParams<{ drillId: string }>()
  const qc = useQueryClient()
  const [confirmCleanup, setConfirmCleanup] = useState(false)
  const [cleanupError, setCleanupError] = useState('')
  const [nowMs, setNowMs] = useState(() => Date.now())

  const drill = useQuery({
    queryKey: ['drill', drillId],
    queryFn: () => api.drills.get(drillId!),
    refetchInterval: (query) => {
      const status = query.state.data?.status
      return status && TERMINAL.has(status) ? false : 1500
    },
    enabled: !!drillId,
  })

  const reports = useQuery({
    queryKey: ['reports', 1],
    queryFn: () => api.reports.list(1, 50),
    enabled: !!drill.data && TERMINAL.has(drill.data.status),
  })

  const cleanupMutation = useMutation({
    mutationFn: () => api.drills.cleanup(drillId!),
    onSuccess: () => {
      setConfirmCleanup(false)
      setCleanupError('')
      qc.invalidateQueries({ queryKey: ['drill', drillId] })
      qc.invalidateQueries({ queryKey: ['drills'] })
    },
    onError: (e) => {
      setCleanupError(e instanceof ApiException ? e.message : 'Cleanup failed.')
    },
  })

  const data = drill.data
  const isRunning = data ? !TERMINAL.has(data.status) : false

  // Live elapsed timer tick while drill is active
  useEffect(() => {
    if (!isRunning) return
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [isRunning])

  if (drill.isLoading) return <Spinner label="Loading drill…" />
  if (drill.error || !data)
    return (
      <ErrorMessage
        message={formatApiError('Failed to load drill', drill.error)}
        onRetry={() => drill.refetch()}
      />
    )

  const processedCount =
    data.pass_count +
    data.fail_count +
    data.unknown_count +
    data.error_count +
    (data.unsupported_count ?? 0)
  const progressPct =
    data.total_files > 0 ? Math.min(100, Math.round((processedCount / data.total_files) * 100)) : 0

  const computedElapsedSeconds =
    data.elapsed_seconds !== undefined && data.elapsed_seconds !== null
      ? data.elapsed_seconds
      : (() => {
          const start = Date.parse(data.started_at)
          const end = data.finished_at ? Date.parse(data.finished_at) : nowMs
          if (Number.isNaN(start) || Number.isNaN(end)) return null
          return Math.max(0, (end - start) / 1000)
        })()

  const linkedReport = reports.data?.reports.find((r) => r.drill_id === data.id)
  const hasRestoredArtifacts = data.drill_items.some((i) => Boolean(i.restored_path))

  return (
    <div className="p-6 max-w-5xl">
      <div className="flex items-center gap-3 mb-2">
        <Link to="/drills" className="text-slate-400 hover:text-white text-sm">
          ← Drills
        </Link>
        <span className="text-slate-600">/</span>
        <span className="text-slate-300 font-mono text-xs truncate max-w-xs">{data.id}</span>
      </div>

      <div className="flex flex-wrap items-start justify-between gap-4 mb-6">
        <div>
          <h2 className="text-2xl font-bold text-white flex items-center gap-3">
            Recovery Drill
            {isRunning && (
              <span className="inline-flex items-center gap-1 text-sm font-normal text-blue-300 animate-pulse">
                <span className="w-2 h-2 bg-blue-400 rounded-full animate-ping" aria-hidden="true" />
                {data.status === 'PENDING' ? 'Queued…' : 'Running…'}
              </span>
            )}
          </h2>
          <p className="text-sm text-slate-400 mt-0.5">Started {formatDate(data.started_at)}</p>
        </div>
        <div className="flex items-center gap-3">
          {linkedReport && (
            <Link to={`/reports/${linkedReport.id}`} className="btn-secondary text-xs">
              📄 View Report →
            </Link>
          )}
          <StatusBadge status={data.status as ItemStatus} />
        </div>
      </div>

      {/* Live progress bar while running */}
      {isRunning && (
        <div className="card p-4 mb-6 border-blue-800 bg-blue-900/20" role="status" aria-live="polite">
          <div className="flex items-center justify-between text-xs text-slate-200 mb-2">
            <span>
              Processing {processedCount} of {data.total_files} file(s)…
            </span>
            <span className="font-mono">{progressPct}%</span>
          </div>
          <div className="w-full h-2 bg-navy-900 rounded-full overflow-hidden">
            <div
              className="h-full bg-blue-500 transition-all duration-300"
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </div>
      )}

      {/* Summary cards */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-4 mb-6">
        {[
          { label: 'PASS', value: data.pass_count, color: 'text-green-400' },
          { label: 'FAIL', value: data.fail_count, color: 'text-red-400' },
          { label: 'UNKNOWN', value: data.unknown_count, color: 'text-yellow-400' },
          { label: 'ERROR', value: data.error_count, color: 'text-orange-400' },
          { label: 'UNSUPPORTED', value: data.unsupported_count ?? 0, color: 'text-slate-400' },
        ].map(({ label, value, color }) => (
          <div key={label} className="card p-4 text-center">
            <div className={`text-3xl font-bold font-mono ${color}`}>{value}</div>
            <div className="text-xs text-slate-400 mt-1">{label}</div>
          </div>
        ))}
      </div>

      {/* Meta */}
      <div className="card p-4 mb-6 grid grid-cols-2 md:grid-cols-5 gap-3 text-xs">
        <div>
          <div className="text-slate-400">Total files</div>
          <div className="text-white font-mono">{data.total_files}</div>
        </div>
        <div>
          <div className="text-slate-400">Bytes verified</div>
          <div className="text-white font-mono">{formatBytes(data.bytes_restored)}</div>
        </div>
        <div>
          <div className="text-slate-400">Elapsed time</div>
          <div className="text-white font-mono">{formatDuration(computedElapsedSeconds)}</div>
        </div>
        <div>
          <div className="text-slate-400">Finished</div>
          <div className="text-white">{formatDate(data.finished_at)}</div>
        </div>
        <div>
          <div className="text-slate-400">Manifest</div>
          <div className="text-white">{data.manifest_id ? '✓ Used' : '✗ None'}</div>
        </div>
      </div>

      <div className="card p-3 mb-6 text-xs text-slate-400">
        <span className="text-slate-500">Isolated test directory: </span>
        <span className="font-mono text-slate-300 break-all">{data.test_dir}</span>
      </div>

      {data.error_detail && (
        <div className="card p-3 mb-4 border-orange-800 bg-orange-900/20">
          <p className="text-xs text-orange-300">
            <strong>Note:</strong> {data.error_detail}
          </p>
        </div>
      )}

      {/* File results */}
      {data.drill_items.length > 0 && (
        <div className="card mb-6">
          <div className="px-5 py-3 border-b border-slate-700 text-sm font-semibold text-white">
            Per-File Results
          </div>
          <div className="overflow-x-auto">
            <table className="w-full" aria-label="Per-file drill results">
              <thead className="bg-navy-700">
                <tr>
                  <th scope="col" className="table-header">
                    File
                  </th>
                  <th scope="col" className="table-header">
                    Status
                  </th>
                  <th scope="col" className="table-header">
                    Size
                  </th>
                  <th scope="col" className="table-header">
                    Trusted Hash
                  </th>
                  <th scope="col" className="table-header">
                    Restored Hash
                  </th>
                  <th scope="col" className="table-header">
                    Note
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-700/40">
                {data.drill_items.map((item) => (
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

      {/* SHA-256 limitations */}
      <div className="card p-4 mb-6 border-slate-600 bg-slate-800/40">
        <h4 className="text-xs font-semibold text-slate-300 mb-1">What SHA-256 proves:</h4>
        <ul className="text-xs text-slate-400 space-y-0.5 list-disc list-inside">
          <li>PASS = restored file is byte-for-byte identical to the trusted reference hash.</li>
          <li>FAIL = restored file differs from the trusted reference hash.</li>
          <li>UNKNOWN = no trusted reference hash was available for comparison.</li>
          <li>
            SHA-256 does not prove files are malware-free or that the reference itself is correct.
          </li>
        </ul>
      </div>

      {/* Cleanup */}
      {TERMINAL.has(data.status) && (
        <div className="card p-4 border-slate-700">
          <h4 className="text-sm font-semibold text-white mb-2">Cleanup Test Artifacts</h4>
          <p className="text-xs text-slate-400 mb-3">
            Delete only the isolated test copies created by RECOVERX for this drill. Your original
            backup files are never touched.
          </p>

          {!confirmCleanup ? (
            <button
              type="button"
              className="btn-danger text-xs"
              onClick={() => setConfirmCleanup(true)}
              disabled={cleanupMutation.isPending || (!hasRestoredArtifacts && cleanupMutation.isSuccess)}
            >
              Delete Test Artifacts
            </button>
          ) : (
            <div className="border border-red-800 bg-red-900/20 rounded-lg p-3 flex flex-wrap items-center justify-between gap-3">
              <span className="text-xs text-red-200">
                Confirm permanent deletion of RECOVERX test copies under{' '}
                <span className="font-mono">{data.test_dir}</span>?
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="btn-secondary text-xs"
                  onClick={() => setConfirmCleanup(false)}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn-danger text-xs"
                  onClick={() => cleanupMutation.mutate()}
                  disabled={cleanupMutation.isPending}
                >
                  {cleanupMutation.isPending ? 'Deleting…' : 'Confirm Delete Test Artifacts'}
                </button>
              </div>
            </div>
          )}

          {cleanupError && (
            <p className="text-xs text-red-400 mt-2" role="alert">
              {cleanupError}
            </p>
          )}
          {cleanupMutation.isSuccess && (
            <p className="text-xs text-green-400 mt-2">
              ✓ Deleted {cleanupMutation.data?.deleted_paths.length} file(s) ·{' '}
              {formatBytes(cleanupMutation.data?.freed_bytes ?? 0)} freed.
            </p>
          )}
        </div>
      )}
    </div>
  )
}
