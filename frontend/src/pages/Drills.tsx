import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ApiException, api, formatApiError } from '../api/client'
import EmptyState from '../components/EmptyState'
import ErrorMessage from '../components/ErrorMessage'
import Pagination from '../components/Pagination'
import Spinner from '../components/Spinner'
import StatusBadge from '../components/StatusBadge'
import type { BackupItem, ItemStatus } from '../types/api'
import { formatBytes, formatDate, formatDuration } from '../utils/format'

type WizardStep = 'source' | 'items' | 'manifest' | 'confirm'

async function fetchAllSourceItems(sourceId: string): Promise<{
  scanId: string
  items: BackupItem[]
}> {
  const perPage = 200
  const first = await api.inventory.list(sourceId, { page: 1, per_page: perPage })
  const allItems = [...first.items]
  let scanId = first.scan_id ?? first.items[0]?.scan_id ?? ''

  for (let p = 2; p <= first.pages; p += 1) {
    const next = await api.inventory.list(sourceId, { page: p, per_page: perPage })
    allItems.push(...next.items)
    if (!scanId) {
      scanId = next.scan_id ?? next.items[0]?.scan_id ?? ''
    }
  }
  return { scanId, items: allItems }
}

export default function Drills() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  const [page, setPage] = useState(1)
  const [showWizard, setShowWizard] = useState(false)
  const [step, setStep] = useState<WizardStep>('source')
  const [selectedSourceId, setSelectedSourceId] = useState('')
  const [selectedScanId, setSelectedScanId] = useState('')
  const [selectedItems, setSelectedItems] = useState<string[]>([])
  const [selectedManifestId, setSelectedManifestId] = useState('')
  const [wizardError, setWizardError] = useState('')

  useEffect(() => {
    const srcParam = searchParams.get('sourceId')
    const manParam = searchParams.get('manifestId')
    if (srcParam) {
      setSelectedSourceId(srcParam)
      if (manParam) setSelectedManifestId(manParam)
      setShowWizard(true)
      setStep('items')
      setSearchParams({}, { replace: true })
    }
  }, [searchParams, setSearchParams])

  const sources = useQuery({ queryKey: ['sources'], queryFn: api.sources.list })
  const drills = useQuery({ queryKey: ['drills', page], queryFn: () => api.drills.list(page, 20) })

  const inventoryQuery = useQuery({
    queryKey: ['drill-wizard-inventory', selectedSourceId],
    queryFn: () => fetchAllSourceItems(selectedSourceId),
    enabled: !!selectedSourceId && showWizard,
  })

  // Sync scanId and default item selection whenever source inventory loads
  useEffect(() => {
    if (!inventoryQuery.data) return
    setSelectedScanId(inventoryQuery.data.scanId)
    setSelectedItems(inventoryQuery.data.items.map((i) => i.id))
  }, [inventoryQuery.data])

  const manifestsQuery = useQuery({
    queryKey: ['manifests', selectedSourceId],
    queryFn: () => api.manifests.list(selectedSourceId),
    enabled: !!selectedSourceId && showWizard && (step === 'manifest' || step === 'confirm'),
  })

  const startDrillMutation = useMutation({
    mutationFn: () => {
      if (!selectedScanId) {
        throw new ApiException(422, 'NO_SCAN', 'No completed scan found for this source.')
      }
      return api.drills.create({
        source_id: selectedSourceId,
        scan_id: selectedScanId,
        item_ids: selectedItems,
        manifest_id: selectedManifestId || undefined,
      })
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['drills'] })
      qc.invalidateQueries({ queryKey: ['overview'] })
      qc.invalidateQueries({ queryKey: ['reports'] })
      setShowWizard(false)
      resetWizard()
      navigate(`/drills/${res.drill_id}`)
    },
    onError: (e) =>
      setWizardError(e instanceof ApiException ? e.message : 'Failed to start drill.'),
  })

  function resetWizard() {
    setStep('source')
    setSelectedSourceId('')
    setSelectedScanId('')
    setSelectedItems([])
    setSelectedManifestId('')
    setWizardError('')
  }

  function handleSourceChange(sourceId: string) {
    setSelectedSourceId(sourceId)
    setSelectedScanId('')
    setSelectedItems([])
    setSelectedManifestId('')
    setWizardError('')
  }

  const sourceList = sources.data ?? []
  const drillList = drills.data?.drills ?? []
  const wizardItems = inventoryQuery.data?.items ?? []

  return (
    <div className="p-6 max-w-6xl">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-2xl font-bold text-white">Recovery Drills</h2>
          <p className="text-sm text-slate-400 mt-0.5">
            Verify backup recoverability by restoring copies to an isolated directory and hashing
            files.
          </p>
        </div>
        <button
          className="btn-primary"
          onClick={() => {
            resetWizard()
            setShowWizard(true)
          }}
        >
          ▶ Run New Drill
        </button>
      </div>

      {/* Wizard modal */}
      {showWizard && (
        <div
          className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Recovery Drill Wizard"
        >
          <div className="bg-navy-800 border border-slate-600 rounded-xl w-full max-w-2xl">
            <div className="flex items-center justify-between p-5 border-b border-slate-700">
              <div>
                <h3 className="font-bold text-white text-lg">Recovery Drill Wizard</h3>
                <p className="text-xs text-slate-400 mt-0.5">
                  Step {['source', 'items', 'manifest', 'confirm'].indexOf(step) + 1} of 4
                </p>
              </div>
              <button
                className="text-slate-400 hover:text-white text-xl"
                onClick={() => {
                  setShowWizard(false)
                  resetWizard()
                }}
                aria-label="Close wizard"
              >
                ✕
              </button>
            </div>

            <div className="p-5">
              {/* Step 1: Source */}
              {step === 'source' && (
                <div>
                  <h4 className="font-semibold text-white mb-3">1. Select a Source</h4>
                  {sources.isLoading ? (
                    <Spinner label="Loading sources…" />
                  ) : sources.error ? (
                    <ErrorMessage
                      message={formatApiError('Failed to load sources', sources.error)}
                      onRetry={() => sources.refetch()}
                    />
                  ) : sourceList.length === 0 ? (
                    <p className="text-xs text-slate-400">
                      No sources registered yet.{' '}
                      <Link to="/sources" className="text-blue-400 hover:underline">
                        Add a source first →
                      </Link>
                    </p>
                  ) : (
                    <div className="space-y-2 max-h-72 overflow-y-auto">
                      {sourceList.map((s) => (
                        <label
                          key={s.id}
                          className={`flex items-center gap-3 p-3 card transition-colors ${
                            s.enabled
                              ? 'cursor-pointer hover:border-blue-600'
                              : 'opacity-50 cursor-not-allowed'
                          }`}
                        >
                          <input
                            type="radio"
                            name="drill-source"
                            value={s.id}
                            disabled={!s.enabled}
                            checked={selectedSourceId === s.id}
                            onChange={() => handleSourceChange(s.id)}
                            className="accent-blue-500"
                          />
                          <div className="min-w-0">
                            <div className="text-sm font-medium text-white">
                              {s.name} {!s.enabled && '(Disabled)'}
                            </div>
                            <div className="text-xs text-slate-400 font-mono truncate">
                              {s.root_path}
                            </div>
                          </div>
                        </label>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Step 2: Items */}
              {step === 'items' && (
                <div>
                  <h4 className="font-semibold text-white mb-3">
                    2. Select Files ({selectedItems.length} of {wizardItems.length} selected)
                  </h4>
                  {inventoryQuery.isLoading ? (
                    <Spinner label="Loading scanned files…" />
                  ) : inventoryQuery.error ? (
                    <ErrorMessage
                      message="Failed to load scanned items for this source."
                      onRetry={() => inventoryQuery.refetch()}
                    />
                  ) : wizardItems.length === 0 ? (
                    <p className="text-xs text-orange-300 bg-orange-900/20 border border-orange-800 rounded p-3">
                      No scanned items found for this source. Please run an inventory scan on the{' '}
                      <Link to="/sources" className="underline text-blue-400">
                        Sources
                      </Link>{' '}
                      page first.
                    </p>
                  ) : (
                    <div>
                      {wizardItems.some((i) => !i.content_available) && (
                        <div className="mb-3 p-2.5 rounded border border-slate-700 bg-navy-900/60 text-xs text-slate-300">
                          <strong>Note:</strong> Native Google Workspace files marked{' '}
                          <span className="font-mono text-slate-400">UNSUPPORTED</span> cannot be
                          downloaded or restored as binary files by the current Google Drive connector
                          and will be recorded as UNSUPPORTED in drill results.
                        </div>
                      )}
                      <div className="flex gap-2 mb-3">
                        <button
                          type="button"
                          className="btn-secondary text-xs"
                          onClick={() => setSelectedItems(wizardItems.map((i) => i.id))}
                        >
                          Select all ({wizardItems.length})
                        </button>
                        <button
                          type="button"
                          className="btn-secondary text-xs"
                          onClick={() => setSelectedItems([])}
                        >
                          Clear
                        </button>
                      </div>
                      <div className="max-h-64 overflow-y-auto space-y-1 border border-slate-700 rounded-lg p-2">
                        {wizardItems.map((item) => (
                          <label
                            key={item.id}
                            className="flex items-center gap-2 px-2 py-1.5 hover:bg-navy-700 rounded cursor-pointer"
                          >
                            <input
                              type="checkbox"
                              checked={selectedItems.includes(item.id)}
                              onChange={(e) =>
                                setSelectedItems((prev) =>
                                  e.target.checked
                                    ? [...prev, item.id]
                                    : prev.filter((x) => x !== item.id),
                                )
                              }
                              className="accent-blue-500"
                            />
                            <span className="text-xs font-mono text-slate-300 truncate">
                              {item.relative_path}
                            </span>
                            {!item.content_available && (
                              <span
                                className="text-[11px] font-mono bg-slate-800 text-slate-300 border border-slate-600 rounded px-1.5 py-0.5 flex-shrink-0"
                                title="Cannot be downloaded or restored using the current connector"
                              >
                                UNSUPPORTED (cannot download)
                              </span>
                            )}
                            <span className="text-xs text-slate-500 ml-auto flex-shrink-0">
                              {item.content_available ? formatBytes(item.size_bytes) : 'Native doc'}
                            </span>
                          </label>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Step 3: Manifest */}
              {step === 'manifest' && (
                <div>
                  <h4 className="font-semibold text-white mb-1">3. Trusted Reference Manifest</h4>
                  <p className="text-xs text-slate-400 mb-3">
                    Optional: select a manifest for SHA-256 comparison. Without one, restored files
                    will be marked UNKNOWN.
                  </p>
                  <label className="flex items-center gap-3 p-3 card cursor-pointer hover:border-blue-600 mb-2">
                    <input
                      type="radio"
                      name="drill-manifest"
                      value=""
                      checked={selectedManifestId === ''}
                      onChange={() => setSelectedManifestId('')}
                      className="accent-blue-500"
                    />
                    <span className="text-sm text-slate-300">
                      No manifest — results will be UNKNOWN
                    </span>
                  </label>
                  {manifestsQuery.isLoading ? (
                    <Spinner label="Loading manifests…" />
                  ) : manifestsQuery.error ? (
                    <ErrorMessage
                      message={formatApiError('Failed to load manifests', manifestsQuery.error)}
                      onRetry={() => manifestsQuery.refetch()}
                    />
                  ) : (
                    (manifestsQuery.data ?? []).map((m) => (
                      <label
                        key={m.id}
                        className="flex items-center gap-3 p-3 card cursor-pointer hover:border-blue-600 mb-2"
                      >
                        <input
                          type="radio"
                          name="drill-manifest"
                          value={m.id}
                          checked={selectedManifestId === m.id}
                          onChange={() => setSelectedManifestId(m.id)}
                          className="accent-blue-500"
                        />
                        <div>
                          <div className="text-sm text-white">{m.name}</div>
                          <div className="text-xs text-slate-400">
                            {m.entry_count} entries · {formatDate(m.created_at)}
                          </div>
                        </div>
                      </label>
                    ))
                  )}
                </div>
              )}

              {/* Step 4: Confirm */}
              {step === 'confirm' && (
                <div>
                  <h4 className="font-semibold text-white mb-3">4. Confirm &amp; Start</h4>
                  <div className="card p-4 mb-4 border-yellow-800 bg-yellow-900/20">
                    <p className="text-xs text-yellow-300">
                      <strong>Safety:</strong>{' '}
                      {sourceList.find((s) => s.id === selectedSourceId)?.provider === 'gdrive' ? (
                        <>
                          Supported files will be <em>downloaded</em> (read-only) into a unique
                          isolated RECOVERX test directory; native Google Workspace documents will be
                          marked UNSUPPORTED. Original Google Drive files are never modified,
                          overwritten, executed, or deleted.
                        </>
                      ) : (
                        <>
                          Files will be <em>copied</em> into a unique isolated RECOVERX test
                          directory. Original backup files are never modified, overwritten, executed,
                          or deleted.
                        </>
                      )}
                    </p>
                  </div>
                  <div className="text-sm text-slate-300 space-y-1">
                    <div>
                      <span className="text-slate-500">Source:</span>{' '}
                      {sourceList.find((s) => s.id === selectedSourceId)?.name}
                    </div>
                    <div>
                      <span className="text-slate-500">Scan ID:</span>{' '}
                      <span className="font-mono text-xs">{selectedScanId || 'None'}</span>
                    </div>
                    <div>
                      <span className="text-slate-500">Files:</span> {selectedItems.length} selected
                    </div>
                    <div>
                      <span className="text-slate-500">Manifest:</span>{' '}
                      {selectedManifestId
                        ? ((manifestsQuery.data ?? []).find((m) => m.id === selectedManifestId)
                            ?.name ?? selectedManifestId)
                        : 'None (UNKNOWN results)'}
                    </div>
                  </div>
                  {wizardError && (
                    <p className="text-xs text-red-400 mt-3" role="alert">
                      {wizardError}
                    </p>
                  )}
                </div>
              )}
            </div>

            {/* Wizard footer */}
            <div className="flex justify-between p-5 border-t border-slate-700">
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  const steps: WizardStep[] = ['source', 'items', 'manifest', 'confirm']
                  const idx = steps.indexOf(step)
                  if (idx === 0) {
                    setShowWizard(false)
                    resetWizard()
                  } else {
                    setStep(steps[idx - 1])
                  }
                }}
              >
                {step === 'source' ? 'Cancel' : '← Back'}
              </button>
              {step !== 'confirm' ? (
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => {
                    const steps: WizardStep[] = ['source', 'items', 'manifest', 'confirm']
                    const idx = steps.indexOf(step)
                    setStep(steps[idx + 1])
                  }}
                  disabled={
                    (step === 'source' && !selectedSourceId) ||
                    (step === 'items' && (selectedItems.length === 0 || !selectedScanId))
                  }
                >
                  Next →
                </button>
              ) : (
                <button
                  type="button"
                  className="btn-primary bg-green-700 hover:bg-green-600"
                  onClick={() => startDrillMutation.mutate()}
                  disabled={startDrillMutation.isPending || !selectedScanId}
                >
                  {startDrillMutation.isPending ? '⟳ Starting…' : '▶ Start Drill'}
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Drill list */}
      {drills.isLoading ? (
        <Spinner label="Loading drills…" />
      ) : drills.error ? (
        <ErrorMessage
          message={formatApiError('Failed to load drills', drills.error)}
          onRetry={() => drills.refetch()}
        />
      ) : drillList.length === 0 ? (
        <EmptyState
          icon="▶"
          title="No recovery drills yet"
          description="Run a drill to verify your backup files are readable and match your trusted hashes."
          action={
            <button
              className="btn-primary"
              onClick={() => {
                resetWizard()
                setShowWizard(true)
              }}
            >
              ▶ Run New Drill
            </button>
          }
        />
      ) : (
        <div className="card">
          <table className="w-full" aria-label="Recovery drills">
            <thead className="bg-navy-700">
              <tr>
                <th scope="col" className="table-header">
                  Started
                </th>
                <th scope="col" className="table-header">
                  Status
                </th>
                <th scope="col" className="table-header">
                  Files
                </th>
                <th scope="col" className="table-header">
                  Pass
                </th>
                <th scope="col" className="table-header">
                  Fail
                </th>
                <th scope="col" className="table-header">
                  Unknown
                </th>
                <th scope="col" className="table-header">
                  Error
                </th>
                <th scope="col" className="table-header">
                  Duration
                </th>
                <th scope="col" className="table-header">
                  Bytes
                </th>
                <th scope="col" className="table-header"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-700/40">
              {drillList.map((drill) => (
                <tr key={drill.id} className="hover:bg-navy-700/30">
                  <td className="table-cell text-xs font-mono text-slate-300">
                    {formatDate(drill.started_at)}
                  </td>
                  <td className="table-cell">
                    <StatusBadge status={drill.status as ItemStatus} size="sm" />
                  </td>
                  <td className="table-cell font-mono">{drill.total_files}</td>
                  <td className="table-cell font-mono text-green-400">{drill.pass_count}</td>
                  <td className="table-cell font-mono text-red-400">{drill.fail_count}</td>
                  <td className="table-cell font-mono text-yellow-400">{drill.unknown_count}</td>
                  <td className="table-cell font-mono text-orange-400">{drill.error_count}</td>
                  <td className="table-cell font-mono text-xs text-slate-400">
                    {formatDuration(drill.elapsed_seconds)}
                  </td>
                  <td className="table-cell font-mono text-xs">
                    {formatBytes(drill.bytes_restored)}
                  </td>
                  <td className="table-cell">
                    <Link to={`/drills/${drill.id}`} className="text-blue-400 hover:underline text-xs">
                      View →
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {drills.data && (
            <Pagination
              page={page}
              pages={drills.data.pages}
              total={drills.data.total}
              perPage={20}
              onPage={setPage}
            />
          )}
        </div>
      )}
    </div>
  )
}
