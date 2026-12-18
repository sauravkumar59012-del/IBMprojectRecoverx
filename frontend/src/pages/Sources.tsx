import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { ApiException, api, formatApiError } from '../api/client'
import EmptyState from '../components/EmptyState'
import ErrorMessage from '../components/ErrorMessage'
import Spinner from '../components/Spinner'
import StatusBadge from '../components/StatusBadge'
import { formatDate } from '../utils/format'

interface ActiveScan {
  sourceId: string
  scanId: string
  status: string
  itemCount?: number
  errorDetail?: string | null
}

const UNSUPPORTED_CLOUD_PROVIDERS = [
  {
    name: 'Microsoft OneDrive',
    note: 'Microsoft Graph OAuth connector planned for a later phase.',
  },
  {
    name: 'Dropbox',
    note: 'Dropbox API OAuth connector planned for a later phase.',
  },
]

const OAUTH_ERROR_LABELS: Record<string, string> = {
  access_denied: 'Google Drive authorization was cancelled by the user.',
  invalid_state: 'OAuth state expired or was invalid. Please try connecting again.',
  missing_params: 'Google OAuth callback was missing required authorization parameters.',
  not_configured: 'Google OAuth client credentials are not configured on the backend.',
  token_storage_unavailable: 'No encrypted token storage backend is available on the server.',
  exchange_failed: 'Failed to exchange Google authorization code for tokens.',
  oauth_error: 'Google OAuth returned an authorization error.',
}

export default function Sources() {
  const qc = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const [showAdd, setShowAdd] = useState(false)
  const [name, setName] = useState('')
  const [rootPath, setRootPath] = useState('')
  const [formError, setFormError] = useState('')
  const [confirmRemoveId, setConfirmRemoveId] = useState<string | null>(null)
  const [activeScan, setActiveScan] = useState<ActiveScan | null>(null)
  const [actionError, setActionError] = useState('')

  const [showAddGDrive, setShowAddGDrive] = useState(false)
  const [gdriveSourceName, setGdriveSourceName] = useState('')
  const [gdriveFolderId, setGdriveFolderId] = useState('')
  const [gdriveFormError, setGdriveFormError] = useState('')
  const [gdriveBanner, setGdriveBanner] = useState<{
    type: 'success' | 'error'
    text: string
  } | null>(null)

  const sources = useQuery({ queryKey: ['sources'], queryFn: api.sources.list })
  const gdriveStatus = useQuery({
    queryKey: ['connectors', 'gdrive', 'status'],
    queryFn: api.connectors.gdrive.status,
  })

  useEffect(() => {
    const gdriveOutcome = searchParams.get('gdrive')
    if (!gdriveOutcome) return
    if (gdriveOutcome === 'connected') {
      setGdriveBanner({
        type: 'success',
        text: 'Google Drive connected via read-only OAuth 2.0 PKCE.',
      })
      qc.invalidateQueries({ queryKey: ['connectors', 'gdrive', 'status'] })
    } else if (gdriveOutcome === 'error') {
      const reason = searchParams.get('reason') ?? 'oauth_error'
      setGdriveBanner({
        type: 'error',
        text: OAUTH_ERROR_LABELS[reason] ?? OAUTH_ERROR_LABELS.oauth_error,
      })
    }
    const next = new URLSearchParams(searchParams)
    next.delete('gdrive')
    next.delete('reason')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams, qc])

  const addMutation = useMutation({
    mutationFn: () => api.sources.createLocal({ name: name.trim(), root_path: rootPath.trim() }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['sources'] })
      qc.invalidateQueries({ queryKey: ['overview'] })
      setName('')
      setRootPath('')
      setShowAdd(false)
      setFormError('')
    },
    onError: (e) => setFormError(e instanceof ApiException ? e.message : 'Failed to add source.'),
  })

  const removeMutation = useMutation({
    mutationFn: (id: string) => api.sources.remove(id),
    onSuccess: () => {
      setConfirmRemoveId(null)
      qc.invalidateQueries({ queryKey: ['sources'] })
      qc.invalidateQueries({ queryKey: ['overview'] })
      qc.invalidateQueries({ queryKey: ['inventory'] })
    },
    onError: (e) =>
      setActionError(e instanceof ApiException ? e.message : 'Failed to remove source.'),
  })

  const scanMutation = useMutation({
    mutationFn: (id: string) => api.sources.scan(id),
    onMutate: () => setActionError(''),
    onSuccess: (res, sourceId) => {
      setActiveScan({ sourceId, scanId: res.scan_id, status: res.status })
    },
    onError: (e) =>
      setActionError(e instanceof ApiException ? e.message : 'Failed to start scan.'),
  })

  const toggleMutation = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      api.sources.update(id, { enabled }),
    onSuccess: () => {
      setActionError('')
      qc.invalidateQueries({ queryKey: ['sources'] })
      qc.invalidateQueries({ queryKey: ['overview'] })
    },
    onError: (e) =>
      setActionError(e instanceof ApiException ? e.message : 'Failed to update source.'),
  })

  const connectGDriveMutation = useMutation({
    mutationFn: () => api.connectors.gdrive.startOAuth(),
    onMutate: () => setGdriveBanner(null),
    onSuccess: (res) => {
      window.location.assign(res.authorization_url)
    },
    onError: (e) => {
      setGdriveBanner({
        type: 'error',
        text: e instanceof ApiException ? e.message : 'Failed to start Google Drive OAuth flow.',
      })
    },
  })

  const disconnectGDriveMutation = useMutation({
    mutationFn: () => api.connectors.gdrive.disconnect(),
    onMutate: () => setGdriveBanner(null),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['connectors', 'gdrive', 'status'] })
      setShowAddGDrive(false)
      setGdriveBanner({
        type: 'success',
        text: 'Google Drive disconnected and local encrypted tokens removed.',
      })
    },
    onError: (e) => {
      setGdriveBanner({
        type: 'error',
        text: e instanceof ApiException ? e.message : 'Failed to disconnect Google Drive.',
      })
    },
  })

  const addGDriveSourceMutation = useMutation({
    mutationFn: () =>
      api.sources.createGDrive({
        name: gdriveSourceName.trim(),
        folder_id: gdriveFolderId.trim() || null,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['sources'] })
      qc.invalidateQueries({ queryKey: ['overview'] })
      setGdriveSourceName('')
      setGdriveFolderId('')
      setShowAddGDrive(false)
      setGdriveFormError('')
      setGdriveBanner({
        type: 'success',
        text: 'Google Drive source registered. Run a scan to inventory Drive files.',
      })
    },
    onError: (e) => {
      setGdriveFormError(
        e instanceof ApiException ? e.message : 'Failed to register Google Drive source.',
      )
    },
  })

  // Poll active scan until terminal state (COMPLETE or ERROR)
  const scanRunning =
    activeScan !== null && (activeScan.status === 'PENDING' || activeScan.status === 'RUNNING')

  useEffect(() => {
    if (!activeScan || !scanRunning) return
    let cancelled = false

    const poll = async () => {
      try {
        const scan = await api.sources.getScan(activeScan.sourceId, activeScan.scanId)
        if (cancelled) return
        setActiveScan({
          sourceId: activeScan.sourceId,
          scanId: scan.id,
          status: scan.status,
          itemCount: scan.item_count,
          errorDetail: scan.error_detail,
        })
        if (scan.status === 'COMPLETE' || scan.status === 'ERROR') {
          qc.invalidateQueries({ queryKey: ['sources'] })
          qc.invalidateQueries({ queryKey: ['inventory'] })
          qc.invalidateQueries({ queryKey: ['freshness'] })
          qc.invalidateQueries({ queryKey: ['overview'] })
        }
      } catch (e) {
        if (cancelled) return
        setActiveScan((prev) =>
          prev
            ? {
                ...prev,
                status: 'ERROR',
                errorDetail: e instanceof ApiException ? e.message : 'Failed to poll scan status.',
              }
            : null,
        )
      }
    }

    const timer = window.setInterval(poll, 1000)
    void poll()
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [activeScan, scanRunning, qc])

  if (sources.isLoading) return <Spinner label="Loading sources…" />
  if (sources.error)
    return (
      <ErrorMessage
        message={formatApiError('Failed to load sources', sources.error)}
        onRetry={() => sources.refetch()}
      />
    )

  const list = sources.data ?? []

  return (
    <div className="p-6 max-w-5xl">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-2xl font-bold text-white">Backup Sources</h2>
          <p className="text-sm text-slate-400 mt-0.5">
            Register local folders or drives to scan and verify.
          </p>
        </div>
        <button className="btn-primary" onClick={() => setShowAdd(!showAdd)}>
          {showAdd ? '✕ Cancel' : '+ Add Source'}
        </button>
      </div>

      {actionError && (
        <div className="card p-3 mb-4 border-red-800 bg-red-900/20" role="alert">
          <p className="text-xs text-red-300">{actionError}</p>
        </div>
      )}

      {activeScan && (
        <div
          className={`card p-4 mb-6 ${
            activeScan.status === 'ERROR'
              ? 'border-orange-800 bg-orange-900/20'
              : activeScan.status === 'COMPLETE'
                ? 'border-green-800 bg-green-900/20'
                : 'border-blue-800 bg-blue-900/20'
          }`}
          role="status"
          aria-live="polite"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="text-slate-200">
              {activeScan.status === 'PENDING' || activeScan.status === 'RUNNING' ? (
                <span>⟳ Inventory scan {activeScan.status.toLowerCase()}…</span>
              ) : activeScan.status === 'COMPLETE' ? (
                <span>
                  ✓ Scan complete: <strong>{activeScan.itemCount ?? 0}</strong> item(s) inventoried.{' '}
                  <Link to="/inventory" className="text-blue-400 hover:underline ml-1">
                    Browse Inventory →
                  </Link>
                </span>
              ) : (
                <span>⚠ Scan failed: {activeScan.errorDetail ?? 'Unknown error'}</span>
              )}
            </div>
            {!scanRunning && (
              <button
                className="text-slate-400 hover:text-white"
                onClick={() => setActiveScan(null)}
                aria-label="Dismiss scan status"
              >
                ✕
              </button>
            )}
          </div>
        </div>
      )}

      {/* Add source form */}
      {showAdd && (
        <div className="card p-5 mb-6 border-blue-800">
          <h3 className="font-semibold text-white mb-4">Register Local Folder</h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
            <div>
              <label htmlFor="src-name" className="label">
                Display Name
              </label>
              <input
                id="src-name"
                className="input"
                placeholder="My USB Backup"
                value={name}
                onChange={(e) => setName(e.target.value)}
                autoComplete="off"
              />
            </div>
            <div>
              <label htmlFor="src-path" className="label">
                Folder Path
              </label>
              <input
                id="src-path"
                className="input font-mono"
                placeholder="/mnt/backup or C:\Backup"
                value={rootPath}
                onChange={(e) => setRootPath(e.target.value)}
                autoComplete="off"
              />
            </div>
          </div>
          {formError && (
            <p className="text-xs text-red-400 mb-3" role="alert">
              {formError}
            </p>
          )}
          <button
            className="btn-primary"
            onClick={() => addMutation.mutate()}
            disabled={addMutation.isPending || !name.trim() || !rootPath.trim()}
          >
            {addMutation.isPending ? 'Registering…' : 'Register Source'}
          </button>
        </div>
      )}

      {/* Source list */}
      {list.length === 0 ? (
        <EmptyState
          icon="⬡"
          title="No sources registered"
          description="Add a local backup folder to get started."
          action={
            <button className="btn-primary" onClick={() => setShowAdd(true)}>
              + Add Source
            </button>
          }
        />
      ) : (
        <div className="space-y-3 mb-8">
          {list.map((source) => {
            const isThisScanning =
              (scanMutation.isPending && scanMutation.variables === source.id) ||
              (scanRunning && activeScan?.sourceId === source.id)
            return (
              <div key={source.id} className="card p-5">
                <div className="flex items-start justify-between gap-4">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 mb-1">
                      <span className="font-semibold text-white">{source.name}</span>
                      <span className="text-xs bg-slate-700 text-slate-300 rounded px-2 py-0.5 capitalize">
                        {source.provider}
                      </span>
                      {!source.enabled && (
                        <span className="text-xs bg-orange-900/50 text-orange-300 rounded px-2 py-0.5">
                          Disabled
                        </span>
                      )}
                    </div>
                    <p className="text-xs font-mono text-slate-400 truncate">{source.root_path}</p>
                    <div className="flex flex-wrap gap-4 mt-2 text-xs text-slate-500">
                      <span>Last scan: {formatDate(source.last_scan_at)}</span>
                      <span>Capabilities: {source.capabilities.join(', ') || 'none'}</span>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 flex-shrink-0">
                    <button
                      className="btn-secondary text-xs"
                      onClick={() => scanMutation.mutate(source.id)}
                      disabled={isThisScanning || !source.enabled}
                      aria-busy={isThisScanning}
                    >
                      {isThisScanning ? '⟳ Scanning…' : '↺ Scan'}
                    </button>
                    <button
                      className="btn-secondary text-xs"
                      onClick={() =>
                        toggleMutation.mutate({ id: source.id, enabled: !source.enabled })
                      }
                    >
                      {source.enabled ? 'Disable' : 'Enable'}
                    </button>
                    <button
                      className="btn-danger text-xs"
                      onClick={() =>
                        setConfirmRemoveId(confirmRemoveId === source.id ? null : source.id)
                      }
                    >
                      Remove
                    </button>
                  </div>
                </div>

                {confirmRemoveId === source.id && (
                  <div className="mt-4 pt-3 border-t border-slate-700 flex flex-wrap items-center justify-between gap-3">
                    <p className="text-xs text-slate-300">
                      Remove registration for <strong>{source.name}</strong>? Your original backup
                      files on disk will not be modified or deleted.
                    </p>
                    <div className="flex gap-2">
                      <button
                        className="btn-secondary text-xs"
                        onClick={() => setConfirmRemoveId(null)}
                      >
                        Cancel
                      </button>
                      <button
                        className="btn-danger text-xs"
                        onClick={() => removeMutation.mutate(source.id)}
                        disabled={removeMutation.isPending}
                      >
                        {removeMutation.isPending ? 'Removing…' : 'Confirm Remove'}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {/* Cloud connectors status */}
      <div className="card p-5 space-y-5">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-sm font-semibold text-white">Cloud Connectors</h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Read-only OAuth integration is available for Google Drive. OneDrive and Dropbox are
              not implemented yet.
            </p>
          </div>
          <StatusBadge status="UNSUPPORTED" size="sm" />
        </div>

        {gdriveBanner && (
          <div
            className={`card p-3 border ${
              gdriveBanner.type === 'success'
                ? 'border-emerald-700 bg-emerald-900/20 text-emerald-300'
                : 'border-red-800 bg-red-900/20 text-red-300'
            }`}
            role={gdriveBanner.type === 'error' ? 'alert' : 'status'}
          >
            <p className="text-xs">{gdriveBanner.text}</p>
          </div>
        )}

        {/* Google Drive real connector card */}
        <div className="border border-slate-700 rounded-lg p-4 bg-navy-900/50">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <span className="text-sm font-semibold text-white">Google Drive</span>
                {gdriveStatus.isLoading ? (
                  <span className="text-xs text-slate-400 font-mono">Checking status…</span>
                ) : gdriveStatus.error ? (
                  <span className="text-xs text-red-400 font-mono">Status check failed</span>
                ) : gdriveStatus.data?.status === 'connected' ? (
                  <span className="text-xs bg-emerald-900/50 text-emerald-300 rounded px-2 py-0.5 font-mono">
                    Connected
                  </span>
                ) : gdriveStatus.data?.status === 'token_expired' ? (
                  <span className="text-xs bg-amber-900/50 text-amber-300 rounded px-2 py-0.5 font-mono">
                    Token expired
                  </span>
                ) : gdriveStatus.data?.status === 'disconnected' ? (
                  <span className="text-xs bg-slate-700 text-slate-300 rounded px-2 py-0.5 font-mono">
                    Not connected
                  </span>
                ) : (
                  <span className="text-xs text-slate-500 font-mono">Not connected (unconfigured)</span>
                )}
              </div>

              {gdriveStatus.data?.status === 'connected' ? (
                <div className="text-xs text-slate-400 space-y-0.5">
                  <p>
                    Account:{' '}
                    <span className="text-slate-200 font-mono">
                      {gdriveStatus.data.account_email ?? 'Authenticated Google account'}
                    </span>
                  </p>
                  <p>
                    Scope: <span className="font-mono">drive.readonly</span> · Token store:{' '}
                    <span className="font-mono">{gdriveStatus.data.token_storage_backend}</span>
                  </p>
                </div>
              ) : gdriveStatus.data?.status === 'token_expired' ? (
                <p className="text-xs text-amber-300">
                  {gdriveStatus.data.error_detail ??
                    'Stored Google Drive credentials expired or are unreadable. Reconnect Google Drive via OAuth 2.0 PKCE.'}
                </p>
              ) : gdriveStatus.data?.status === 'disconnected' ? (
                <p className="text-xs text-slate-400">
                  Authorize read-only access via official Google OAuth 2.0 PKCE. RECOVERX never asks
                  for your Google password and never modifies Drive files.
                </p>
              ) : (
                <p className="text-xs text-slate-500">
                  {gdriveStatus.data?.error_detail ?? (
                    <>
                      OAuth client credentials are not configured on the backend. Set{' '}
                      <code className="text-slate-400">RECOVERX_GOOGLE_CLIENT_ID</code> and{' '}
                      <code className="text-slate-400">RECOVERX_GOOGLE_CLIENT_SECRET</code> to
                      enable Google Drive.
                    </>
                  )}
                </p>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {gdriveStatus.data?.status === 'connected' ? (
                <>
                  <button
                    className="btn-primary text-xs"
                    onClick={() => {
                      setShowAddGDrive(!showAddGDrive)
                      setGdriveFormError('')
                    }}
                  >
                    {showAddGDrive ? '✕ Cancel' : '+ Register Drive Source'}
                  </button>
                  <button
                    className="btn-danger text-xs"
                    onClick={() => disconnectGDriveMutation.mutate()}
                    disabled={disconnectGDriveMutation.isPending}
                  >
                    {disconnectGDriveMutation.isPending ? 'Disconnecting…' : 'Disconnect'}
                  </button>
                </>
              ) : (
                <button
                  className="btn-primary text-xs"
                  onClick={() => connectGDriveMutation.mutate()}
                  disabled={
                    connectGDriveMutation.isPending ||
                    gdriveStatus.isLoading ||
                    !gdriveStatus.data?.configured
                  }
                >
                  {connectGDriveMutation.isPending
                    ? 'Redirecting to Google…'
                    : gdriveStatus.data?.status === 'token_expired'
                      ? 'Reconnect Google Drive'
                      : 'Connect Google Drive'}
                </button>
              )}
            </div>
          </div>

          {showAddGDrive && gdriveStatus.data?.status === 'connected' && (
            <form
              className="mt-4 pt-4 border-t border-slate-700 space-y-3"
              onSubmit={(e) => {
                e.preventDefault()
                if (!gdriveSourceName.trim()) {
                  setGdriveFormError('Source name is required.')
                  return
                }
                addGDriveSourceMutation.mutate()
              }}
            >
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-400 mb-1" htmlFor="gdrive-source-name">
                    Source Name
                  </label>
                  <input
                    id="gdrive-source-name"
                    type="text"
                    className="input"
                    placeholder="e.g. Google Drive — Work Backup"
                    value={gdriveSourceName}
                    onChange={(e) => setGdriveSourceName(e.target.value)}
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1" htmlFor="gdrive-folder-id">
                    Folder ID (optional — blank for My Drive root)
                  </label>
                  <input
                    id="gdrive-folder-id"
                    type="text"
                    className="input font-mono text-xs"
                    placeholder="e.g. 1AbCdeFgHiJkLmNoP (optional)"
                    value={gdriveFolderId}
                    onChange={(e) => setGdriveFolderId(e.target.value)}
                  />
                </div>
              </div>
              {gdriveFormError && <p className="text-xs text-red-400">{gdriveFormError}</p>}
              <div className="flex gap-2">
                <button
                  type="submit"
                  className="btn-primary text-xs"
                  disabled={addGDriveSourceMutation.isPending}
                >
                  {addGDriveSourceMutation.isPending
                    ? 'Registering…'
                    : 'Register Google Drive Source'}
                </button>
                <button
                  type="button"
                  className="btn-secondary text-xs"
                  onClick={() => {
                    setShowAddGDrive(false)
                    setGdriveFormError('')
                  }}
                >
                  Cancel
                </button>
              </div>
            </form>
          )}
        </div>

        {/* Unsupported future cloud providers */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {UNSUPPORTED_CLOUD_PROVIDERS.map((p) => (
            <div key={p.name} className="border border-slate-700 rounded-lg p-3 bg-navy-900/50">
              <div className="flex items-center justify-between mb-1">
                <span className="text-sm font-medium text-slate-200">{p.name}</span>
                <span className="text-xs text-slate-500 font-mono">Not connected</span>
              </div>
              <p className="text-xs text-slate-500">{p.note}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
