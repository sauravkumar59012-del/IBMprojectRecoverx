import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, formatApiError } from '../api/client'
import Spinner from '../components/Spinner'
import ErrorMessage from '../components/ErrorMessage'
import EmptyState from '../components/EmptyState'
import Pagination from '../components/Pagination'
import { formatDate } from '../utils/format'
import type { AuditEvent } from '../types/api'

const EVENT_COLORS: Record<string, string> = {
  SOURCE_REGISTERED: 'text-blue-300',
  SOURCE_CREATED:    'text-blue-300',
  SOURCE_UPDATED:    'text-blue-300',
  SOURCE_REMOVED:    'text-red-300',
  SOURCE_DELETED:    'text-red-300',
  SCAN_STARTED:      'text-yellow-300',
  SCAN_COMPLETED:    'text-green-300',
  SCAN_FAILED:       'text-orange-300',
  SCAN_ERROR:        'text-orange-300',
  MANIFEST_CREATED:  'text-blue-300',
  MANIFEST_REMOVED:  'text-red-300',
  MANIFEST_DELETED:  'text-red-300',
  COVERAGE_CHECKED:  'text-cyan-300',
  DRILL_STARTED:     'text-yellow-300',
  DRILL_COMPLETED:   'text-green-300',
  DRILL_FAILED:      'text-orange-300',
  DRILL_ERROR:       'text-orange-300',
  DRILL_CLEANED_UP:  'text-slate-300',
  DRILL_CLEANUP:     'text-slate-300',
  REPORT_EXPORTED:   'text-green-300',
  REPORT_CREATED:     'text-green-300',
  DEMO_RESET:         'text-purple-300',
  CLOUD_CONNECTED:    'text-green-300',
  CLOUD_DISCONNECTED: 'text-slate-300',
  CLOUD_AUTH_FAILED:  'text-orange-300',
}

function eventColor(eventType: string): string {
  return EVENT_COLORS[eventType] ?? 'text-slate-400'
}

function DrillLink({ drillId }: { drillId: string | null }) {
  if (!drillId) return <span className="text-slate-500">—</span>
  return (
    <Link to={`/drills/${drillId}`} className="text-blue-400 hover:underline font-mono text-xs">
      {drillId.slice(0, 8)}…
    </Link>
  )
}

function SourceLink({ sourceId }: { sourceId: string | null }) {
  if (!sourceId) return <span className="text-slate-500">—</span>
  return (
    <Link to="/sources" className="text-blue-400 hover:underline font-mono text-xs">
      {sourceId.slice(0, 8)}…
    </Link>
  )
}

const PER_PAGE = 50

export default function AuditLog() {
  const [page, setPage] = useState(1)

  const auditQuery = useQuery({
    queryKey: ['audit', page],
    queryFn: () => api.audit.list(page, PER_PAGE),
  })

  const events: AuditEvent[] = auditQuery.data?.events ?? []

  if (auditQuery.isLoading) return <Spinner label="Loading audit log…" />
  if (auditQuery.error)
    return (
      <ErrorMessage
        message={formatApiError('Failed to load audit log', auditQuery.error)}
        onRetry={() => auditQuery.refetch()}
      />
    )

  return (
    <div className="p-6 max-w-5xl">
      <div className="mb-6">
        <h2 className="text-2xl font-bold text-white">Audit Log</h2>
        <p className="text-sm text-slate-400 mt-0.5">
          Immutable record of all system events — sources, scans, drills, reports, manifests.
        </p>
      </div>

      {events.length === 0 ? (
        <EmptyState
          icon="📋"
          title="No events yet"
          description="Audit events are recorded automatically as you use RECOVERX."
        />
      ) : (
        <div className="card">
          <table className="w-full" aria-label="Audit log">
            <thead className="bg-navy-700">
              <tr>
                <th className="table-header">Timestamp</th>
                <th className="table-header">Event</th>
                <th className="table-header">Source</th>
                <th className="table-header">Drill</th>
                <th className="table-header">Description</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-700/40">
              {events.map((ev) => (
                <tr key={ev.id} className="hover:bg-navy-700/30">
                  <td className="table-cell text-xs text-slate-400 whitespace-nowrap">
                    {formatDate(ev.created_at)}
                  </td>
                  <td className="table-cell">
                    <span className={`text-xs font-mono font-semibold ${eventColor(ev.event_type)}`}>
                      {ev.event_type}
                    </span>
                  </td>
                  <td className="table-cell">
                    <SourceLink sourceId={ev.source_id} />
                  </td>
                  <td className="table-cell">
                    <DrillLink drillId={ev.drill_id} />
                  </td>
                  <td className="table-cell text-xs text-slate-300 max-w-sm break-words">
                    {ev.description}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {auditQuery.data && (
            <Pagination
              page={page}
              pages={auditQuery.data.pages}
              total={auditQuery.data.total}
              perPage={PER_PAGE}
              onPage={setPage}
            />
          )}
        </div>
      )}
    </div>
  )
}
