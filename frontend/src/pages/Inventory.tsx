import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ApiException, api, formatApiError } from '../api/client'
import EmptyState from '../components/EmptyState'
import ErrorMessage from '../components/ErrorMessage'
import Pagination from '../components/Pagination'
import Spinner from '../components/Spinner'
import StatusBadge from '../components/StatusBadge'
import type { CoverageCheckResponse, ManifestEntryInput } from '../types/api'
import { formatBytes, formatDate, formatDuration, shortHash } from '../utils/format'

type SortField = 'relative_path' | 'size_bytes' | 'modified_at'

function itemAgeLabel(iso: string): { text: string; isStale: boolean } {
  const ts = Date.parse(iso)
  if (Number.isNaN(ts)) return { text: '—', isStale: false }
  const ageSeconds = Math.max(0, (Date.now() - ts) / 1000)
  const isStale = ageSeconds > 30 * 86_400
  return { text: `${formatDuration(ageSeconds)} ago`, isStale }
}

export default function Inventory() {
  const qc = useQueryClient()
  const [sourceId, setSourceId] = useState('')
  const [search, setSearch] = useState('')
  const [searchInput, setSearchInput] = useState('')
  const [availableFilter, setAvailableFilter] = useState<'all' | 'true' | 'false'>('all')
  const [sortBy, setSortBy] = useState<SortField>('relative_path')
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc')
  const [page, setPage] = useState(1)
  const perPage = 50

  // Manifest & coverage state
  const [manifestName, setManifestName] = useState('')
  const [manifestError, setManifestError] = useState('')
  const [importName, setImportName] = useState('')
  const [importError, setImportError] = useState('')
  const [selectedManifestId, setSelectedManifestId] = useState('')
  const [coverageResult, setCoverageResult] = useState<CoverageCheckResponse | null>(null)
  const [coverageError, setCoverageError] = useState('')

  const sources = useQuery({ queryKey: ['sources'], queryFn: api.sources.list })

  const items = useQuery({
    queryKey: ['inventory', sourceId, search, availableFilter, sortBy, sortDir, page],
    queryFn: () =>
      api.inventory.list(sourceId, {
        page,
        per_page: perPage,
        search: search || undefined,
        available: availableFilter === 'all' ? undefined : availableFilter === 'true',
        sort_by: sortBy,
        sort_dir: sortDir,
      }),
    enabled: !!sourceId,
  })

  const freshness = useQuery({
    queryKey: ['freshness', sourceId],
    queryFn: () => api.inventory.freshness(sourceId),
    enabled: !!sourceId,
  })

  const manifests = useQuery({
    queryKey: ['manifests', sourceId],
    queryFn: () => api.manifests.list(sourceId),
    enabled: !!sourceId,
  })

  const activeScanId = items.data?.scan_id ?? items.data?.items[0]?.scan_id ?? ''

  const createManifestMutation = useMutation({
    mutationFn: () =>
      api.manifests.create({
        source_id: sourceId,
        scan_id: activeScanId,
        name: manifestName.trim() || `Manifest ${new Date().toISOString().slice(0, 10)}`,
      }),
    onSuccess: (m) => {
      setManifestName('')
      setManifestError('')
      setSelectedManifestId(m.id)
      qc.invalidateQueries({ queryKey: ['manifests', sourceId] })
      qc.invalidateQueries({ queryKey: ['overview'] })
    },
    onError: (e) =>
      setManifestError(e instanceof ApiException ? e.message : 'Failed to create manifest.'),
  })

  const importManifestMutation = useMutation({
    mutationFn: (payload: { name: string; entries: ManifestEntryInput[] }) =>
      api.manifests.import({
        source_id: sourceId,
        name: payload.name,
        entries: payload.entries,
      }),
    onSuccess: (m) => {
      setImportName('')
      setImportError('')
      setSelectedManifestId(m.id)
      qc.invalidateQueries({ queryKey: ['manifests', sourceId] })
      qc.invalidateQueries({ queryKey: ['overview'] })
    },
    onError: (e) =>
      setImportError(e instanceof ApiException ? e.message : 'Failed to import manifest.'),
  })

  const deleteManifestMutation = useMutation({
    mutationFn: (id: string) => api.manifests.remove(id),
    onSuccess: (_data, deletedId) => {
      setCoverageError('')
      if (selectedManifestId === deletedId) {
        setSelectedManifestId('')
        setCoverageResult(null)
      }
      qc.invalidateQueries({ queryKey: ['manifests', sourceId] })
      qc.invalidateQueries({ queryKey: ['overview'] })
    },
    onError: (e) =>
      setCoverageError(e instanceof ApiException ? e.message : 'Failed to delete manifest.'),
  })

  const coverageMutation = useMutation({
    mutationFn: () =>
      api.coverage.check({ source_id: sourceId, manifest_id: selectedManifestId }),
    onSuccess: (res) => {
      setCoverageError('')
      setCoverageResult(res)
    },
    onError: (e) => {
      setCoverageResult(null)
      setCoverageError(e instanceof ApiException ? e.message : 'Coverage check failed.')
    },
  })

  const sourceList = sources.data ?? []

  function handleSearch(e: React.FormEvent) {
    e.preventDefault()
    setSearch(searchInput)
    setPage(1)
  }

  function handleSort(field: SortField) {
    if (sortBy === field) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'))
    } else {
      setSortBy(field)
      setSortDir('asc')
    }
    setPage(1)
  }

  async function handleImportFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setImportError('')
    try {
      const text = await file.text()
      const parsed = JSON.parse(text) as { entries?: ManifestEntryInput[] }
      if (!parsed || !Array.isArray(parsed.entries)) {
        setImportError('Manifest JSON must contain an "entries" array.')
        return
      }
      importManifestMutation.mutate({
        name: importName.trim() || file.name.replace(/\.json$/i, ''),
        entries: parsed.entries,
      })
    } catch {
      setImportError('Invalid JSON file. Could not parse manifest.')
    }
  }

  const sortArrow = (field: SortField) =>
    sortBy === field ? (sortDir === 'asc' ? ' ▲' : ' ▼') : ''

  if (sources.isLoading) return <Spinner label="Loading sources…" />
  if (sources.error) {
    return (
      <ErrorMessage
        message={formatApiError('Failed to load backup sources', sources.error)}
        onRetry={() => sources.refetch()}
      />
    )
  }

  return (
    <div className="p-6 max-w-6xl">
      <div className="mb-6">
        <h2 className="text-2xl font-bold text-white">File Inventory &amp; Coverage Analysis</h2>
        <p className="text-sm text-slate-400 mt-0.5">
          Browse scanned files, inspect timestamp freshness, create or import reference manifests,
          and check backup coverage.
        </p>
      </div>

      {/* Controls */}
      <div className="flex flex-wrap gap-4 mb-6 items-end">
        <div>
          <label htmlFor="inv-source" className="label">
            Source
          </label>
          <select
            id="inv-source"
            className="input w-56"
            value={sourceId}
            onChange={(e) => {
              setSourceId(e.target.value)
              setPage(1)
              setSearch('')
              setSearchInput('')
              setSelectedManifestId('')
              setCoverageResult(null)
              setCoverageError('')
              setManifestError('')
              setImportError('')
            }}
          >
            <option value="">Select a source…</option>
            {sourceList.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>

        {sourceId && (
          <>
            <form onSubmit={handleSearch} className="flex gap-2 items-end">
              <div>
                <label htmlFor="inv-search" className="label">
                  Search
                </label>
                <input
                  id="inv-search"
                  className="input w-56"
                  placeholder="Filter by filename…"
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                />
              </div>
              <button type="submit" className="btn-secondary">
                Search
              </button>
              {search && (
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => {
                    setSearch('')
                    setSearchInput('')
                    setPage(1)
                  }}
                >
                  Clear
                </button>
              )}
            </form>

            <div>
              <label htmlFor="inv-avail" className="label">
                Availability
              </label>
              <select
                id="inv-avail"
                className="input w-40"
                value={availableFilter}
                onChange={(e) => {
                  setAvailableFilter(e.target.value as 'all' | 'true' | 'false')
                  setPage(1)
                }}
              >
                <option value="all">All items</option>
                <option value="true">Available only</option>
                <option value="false">Unavailable only</option>
              </select>
            </div>
          </>
        )}
      </div>

      {!sourceId ? (
        <EmptyState
          icon="☰"
          title="Select a source"
          description="Choose a backup source above to browse its inventory, freshness, manifests, and coverage."
        />
      ) : (
        <>
          {/* Freshness summary */}
          {freshness.error ? (
            <div className="mb-6">
              <ErrorMessage
                message={formatApiError('Failed to load backup freshness', freshness.error)}
                onRetry={() => freshness.refetch()}
              />
            </div>
          ) : freshness.data && (
            <div className="card p-4 mb-6">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                <h3 className="text-sm font-semibold text-white">Backup Freshness</h3>
                <span className="text-xs text-slate-400">
                  Stale threshold: {freshness.data.stale_threshold_days} days
                </span>
              </div>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs mb-3">
                <div>
                  <div className="text-slate-400">Last Scan Age</div>
                  <div className="text-white font-mono">
                    {formatDuration(freshness.data.scan_age_seconds)}
                  </div>
                </div>
                <div>
                  <div className="text-slate-400">Newest File Modified</div>
                  <div className="text-white font-mono">
                    {formatDuration(freshness.data.newest_item_age_seconds)} ago
                  </div>
                </div>
                <div>
                  <div className="text-slate-400">Oldest File Modified</div>
                  <div className="text-white">
                    {formatDate(freshness.data.oldest_item_modified_at)}
                  </div>
                </div>
                <div>
                  <div className="text-slate-400">
                    Stale Files (&gt;{freshness.data.stale_threshold_days}d)
                  </div>
                  <div
                    className={`font-mono font-semibold ${
                      freshness.data.stale_item_count > 0 ? 'text-yellow-400' : 'text-green-400'
                    }`}
                  >
                    {freshness.data.stale_item_count} / {freshness.data.total_items}
                  </div>
                </div>
              </div>
              <p className="text-xs text-yellow-300/90 bg-yellow-900/20 border border-yellow-800/60 rounded px-3 py-2">
                <strong>Note:</strong> {freshness.data.disclaimer}
              </p>
            </div>
          )}

          {/* Inventory Table */}
          {items.isLoading ? (
            <Spinner label="Loading inventory…" />
          ) : items.error ? (
            <ErrorMessage
              message={formatApiError('Failed to load inventory', items.error)}
              onRetry={() => items.refetch()}
            />
          ) : items.data?.total === 0 ? (
            <EmptyState
              icon="📂"
              title="No items found"
              description={
                search || availableFilter !== 'all'
                  ? 'No files match the current search/filter criteria.'
                  : 'This source has no scanned items. Run a scan first on the Sources page.'
              }
            />
          ) : (
            <div className="card mb-8">
              <div className="px-5 py-3 border-b border-slate-700 text-xs text-slate-400 flex flex-wrap justify-between gap-2">
                <span>
                  {items.data?.total} file{items.data?.total !== 1 ? 's' : ''} found
                  {search && ` matching "${search}"`}
                </span>
                <span>
                  Sorted by <span className="font-mono text-slate-300">{sortBy}</span> ({sortDir})
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full" aria-label="Backup inventory">
                  <thead className="bg-navy-700">
                    <tr>
                      <th scope="col" className="table-header">
                        <button
                          type="button"
                          onClick={() => handleSort('relative_path')}
                          className="hover:text-white uppercase tracking-wider"
                        >
                          Path{sortArrow('relative_path')}
                        </button>
                      </th>
                      <th scope="col" className="table-header">
                        <button
                          type="button"
                          onClick={() => handleSort('size_bytes')}
                          className="hover:text-white uppercase tracking-wider"
                        >
                          Size{sortArrow('size_bytes')}
                        </button>
                      </th>
                      <th scope="col" className="table-header">
                        <button
                          type="button"
                          onClick={() => handleSort('modified_at')}
                          className="hover:text-white uppercase tracking-wider"
                        >
                          Modified{sortArrow('modified_at')}
                        </button>
                      </th>
                      <th scope="col" className="table-header">
                        Age
                      </th>
                      <th scope="col" className="table-header">
                        Available
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-700/40">
                    {items.data?.items.map((item) => {
                      const age = itemAgeLabel(item.modified_at)
                      return (
                        <tr key={item.id} className="hover:bg-navy-700/30">
                          <td className="table-cell font-mono text-xs text-slate-300 max-w-md truncate">
                            {item.relative_path}
                          </td>
                          <td className="table-cell font-mono text-xs text-slate-400">
                            {formatBytes(item.size_bytes)}
                          </td>
                          <td className="table-cell text-xs text-slate-400">
                            {formatDate(item.modified_at)}
                          </td>
                          <td className="table-cell text-xs">
                            <span
                              className={
                                age.isStale
                                  ? 'text-yellow-300 font-mono'
                                  : 'text-slate-400 font-mono'
                              }
                            >
                              {age.text}
                              {age.isStale ? ' (stale)' : ''}
                            </span>
                          </td>
                          <td className="table-cell text-xs">
                            {item.content_available ? (
                              <span className="text-green-400">✓ Yes</span>
                            ) : (
                              <span className="text-slate-500">✗ No</span>
                            )}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              {items.data && (
                <Pagination
                  page={page}
                  pages={items.data.pages}
                  total={items.data.total}
                  perPage={perPage}
                  onPage={setPage}
                />
              )}
            </div>
          )}

          {/* Reference Manifests & Coverage Check */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
            {/* Create / Import Manifest */}
            <div className="card p-5">
              <h3 className="text-base font-semibold text-white mb-1">
                Trusted Reference Manifests
              </h3>
              <p className="text-xs text-slate-400 mb-4">
                Snapshot SHA-256 digests from the current scan or import an existing manifest JSON.
              </p>

              {/* Create from scan */}
              <div className="mb-4 pb-4 border-b border-slate-700">
                <label htmlFor="manifest-name" className="label text-xs">
                  Create from Latest Scan
                </label>
                <div className="flex gap-2">
                  <input
                    id="manifest-name"
                    className="input text-xs"
                    placeholder="Baseline Manifest v1"
                    value={manifestName}
                    onChange={(e) => setManifestName(e.target.value)}
                  />
                  <button
                    type="button"
                    className="btn-primary text-xs whitespace-nowrap"
                    disabled={!activeScanId || createManifestMutation.isPending}
                    onClick={() => createManifestMutation.mutate()}
                  >
                    {createManifestMutation.isPending ? 'Creating…' : '+ Create Manifest'}
                  </button>
                </div>
                {manifestError && (
                  <p className="text-xs text-red-400 mt-2" role="alert">
                    {manifestError}
                  </p>
                )}
              </div>

              {/* Import from JSON file */}
              <div>
                <label htmlFor="import-manifest-name" className="label text-xs">
                  Import Reference Manifest (.json)
                </label>
                <div className="flex flex-wrap gap-2 items-center">
                  <input
                    id="import-manifest-name"
                    className="input text-xs flex-1 min-w-[10rem]"
                    placeholder="Optional manifest name"
                    value={importName}
                    onChange={(e) => setImportName(e.target.value)}
                  />
                  <label className="btn-secondary text-xs cursor-pointer">
                    {importManifestMutation.isPending ? 'Importing…' : 'Upload JSON'}
                    <input
                      type="file"
                      accept=".json,application/json"
                      className="sr-only"
                      onChange={handleImportFile}
                    />
                  </label>
                </div>
                {importError && (
                  <p className="text-xs text-red-400 mt-2" role="alert">
                    {importError}
                  </p>
                )}
              </div>
            </div>

            {/* Manifest List & Coverage Trigger */}
            <div className="card p-5">
              <h3 className="text-base font-semibold text-white mb-1">Coverage Check</h3>
              <p className="text-xs text-slate-400 mb-4">
                Compare the latest scanned inventory against a trusted reference manifest.
              </p>

              {manifests.isLoading ? (
                <Spinner label="Loading manifests…" />
              ) : manifests.error ? (
                <ErrorMessage
                  message={formatApiError('Failed to load manifests', manifests.error)}
                  onRetry={() => manifests.refetch()}
                />
              ) : (manifests.data ?? []).length === 0 ? (
                <p className="text-xs text-slate-500 py-4">
                  No manifests for this source yet. Create or import one on the left.
                </p>
              ) : (
                <>
                  <div className="space-y-2 max-h-48 overflow-y-auto mb-4">
                    {(manifests.data ?? []).map((m) => (
                      <div
                        key={m.id}
                        className={`flex items-center justify-between gap-2 p-2.5 rounded border text-xs ${
                          selectedManifestId === m.id
                            ? 'border-blue-500 bg-blue-900/20'
                            : 'border-slate-700 bg-navy-900/40'
                        }`}
                      >
                        <label className="flex items-center gap-2 cursor-pointer min-w-0 flex-1">
                          <input
                            type="radio"
                            name="coverage-manifest"
                            checked={selectedManifestId === m.id}
                            onChange={() => setSelectedManifestId(m.id)}
                            className="accent-blue-500"
                          />
                          <div className="min-w-0">
                            <div className="text-slate-200 font-medium truncate">{m.name}</div>
                            <div className="text-slate-500 font-mono truncate">
                              {m.entry_count} entries · {shortHash(m.self_digest)} ·{' '}
                              {formatDate(m.created_at)}
                            </div>
                          </div>
                        </label>
                        <button
                          type="button"
                          className="text-red-400 hover:text-red-300 text-xs px-2 py-1"
                          onClick={() => deleteManifestMutation.mutate(m.id)}
                          aria-label={`Delete manifest ${m.name}`}
                        >
                          Delete
                        </button>
                      </div>
                    ))}
                  </div>

                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      className="btn-primary text-xs"
                      disabled={!selectedManifestId || coverageMutation.isPending}
                      onClick={() => coverageMutation.mutate()}
                    >
                      {coverageMutation.isPending ? 'Checking…' : 'Check Coverage'}
                    </button>
                    <Link
                      to={`/drills?sourceId=${encodeURIComponent(sourceId)}${
                        selectedManifestId
                          ? `&manifestId=${encodeURIComponent(selectedManifestId)}`
                          : ''
                      }`}
                      className="btn-secondary text-xs"
                    >
                      ▶ Run Recovery Drill
                    </Link>
                  </div>

                  {coverageError && (
                    <p className="text-xs text-red-400 mt-3" role="alert">
                      {coverageError}
                    </p>
                  )}
                </>
              )}
            </div>
          </div>

          {/* Coverage Results Table */}
          {coverageResult && (
            <div className="card">
              <div className="px-5 py-4 border-b border-slate-700 flex flex-wrap items-center justify-between gap-4">
                <div>
                  <h3 className="text-base font-semibold text-white">Coverage Results</h3>
                  <p className="text-xs text-slate-400">
                    Manifest items: {coverageResult.total_in_manifest} · Present:{' '}
                    <span className="text-green-400 font-mono">{coverageResult.present}</span> ·
                    Missing:{' '}
                    <span className="text-red-400 font-mono">{coverageResult.missing}</span> ·
                    Changed:{' '}
                    <span className="text-yellow-400 font-mono">
                      {coverageResult.metadata_differ}
                    </span>{' '}
                    · Extra:{' '}
                    <span className="text-slate-300 font-mono">
                      {coverageResult.extra_in_backup}
                    </span>
                  </p>
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full" aria-label="Coverage check results">
                  <thead className="bg-navy-700">
                    <tr>
                      <th scope="col" className="table-header">
                        Path
                      </th>
                      <th scope="col" className="table-header">
                        Status
                      </th>
                      <th scope="col" className="table-header">
                        Backup Size
                      </th>
                      <th scope="col" className="table-header">
                        Manifest Size
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-700/40">
                    {coverageResult.items.map((row) => (
                      <tr key={`${row.relative_path}-${row.status}`} className="hover:bg-navy-700/30">
                        <td className="table-cell font-mono text-xs text-slate-300">
                          {row.relative_path}
                        </td>
                        <td className="table-cell">
                          <StatusBadge status={row.status} size="sm" />
                        </td>
                        <td className="table-cell font-mono text-xs text-slate-400">
                          {row.backup_size_bytes != null
                            ? formatBytes(row.backup_size_bytes)
                            : '—'}
                        </td>
                        <td className="table-cell font-mono text-xs text-slate-400">
                          {row.manifest_size_bytes != null
                            ? formatBytes(row.manifest_size_bytes)
                            : '—'}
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
