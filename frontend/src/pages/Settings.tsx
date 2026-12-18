import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { ApiException, api } from '../api/client'

function SettingRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between py-3 border-b border-slate-700 last:border-0">
      <span className="text-sm text-slate-300 font-medium">{label}</span>
      <span className="text-sm text-slate-400 font-mono text-right break-all max-w-xs">{value}</span>
    </div>
  )
}

export default function Settings() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [demoNotice, setDemoNotice] = useState('')
  const [demoError, setDemoError] = useState('')

  const health = useQuery({
    queryKey: ['health'],
    queryFn: () => api.health.get(),
    staleTime: 60_000,
  })

  const resetDemoMutation = useMutation({
    mutationFn: () => api.demo.reset(),
    onSuccess: (res) => {
      setDemoError('')
      setDemoNotice(
        `Demo dataset reset under ${res.demo_dir} (${res.entry_count} manifest entries).`,
      )
      qc.invalidateQueries({ queryKey: ['sources'] })
      qc.invalidateQueries({ queryKey: ['overview'] })
      qc.invalidateQueries({ queryKey: ['manifests'] })
      qc.invalidateQueries({ queryKey: ['audit'] })
    },
    onError: (e) => {
      setDemoNotice('')
      setDemoError(e instanceof ApiException ? e.message : 'Failed to reset demo data.')
    },
  })

  const runDemoMutation = useMutation({
    mutationFn: () => api.demo.run(),
    onSuccess: (res) => {
      setDemoError('')
      qc.invalidateQueries({ queryKey: ['sources'] })
      qc.invalidateQueries({ queryKey: ['overview'] })
      qc.invalidateQueries({ queryKey: ['drills'] })
      qc.invalidateQueries({ queryKey: ['audit'] })
      navigate(`/drills/${res.drill_id}`)
    },
    onError: (e) => {
      setDemoNotice('')
      setDemoError(e instanceof ApiException ? e.message : 'Failed to run demo drill.')
    },
  })

  const apiBase =
    (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '(same origin)'

  return (
    <div className="p-6 max-w-2xl">
      <div className="mb-6">
        <h2 className="text-2xl font-bold text-white">Settings</h2>
        <p className="text-sm text-slate-400 mt-0.5">
          Runtime configuration, demo controls, and environment information for this RECOVERX instance.
        </p>
      </div>

      {/* Demo mode controls */}
      <div className="card mb-6 border-blue-800/70">
        <div className="px-5 py-3 border-b border-slate-700 text-sm font-semibold text-white">
          Demo Mode (Synthetic Dataset)
        </div>
        <div className="px-5 py-4 space-y-3">
          <p className="text-xs text-slate-400">
            Load deterministic synthetic files under <span className="font-mono text-slate-300">data/demo/</span> to
            demonstrate PASS, FAIL (altered file), UNKNOWN (missing hash / extra file), and MISSING
            coverage outcomes without touching any real user data.
          </p>
          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              className="btn-secondary text-xs"
              onClick={() => resetDemoMutation.mutate()}
              disabled={resetDemoMutation.isPending || runDemoMutation.isPending}
            >
              {resetDemoMutation.isPending ? '⟳ Resetting…' : '↺ Reset Demo Data'}
            </button>
            <button
              type="button"
              className="btn-primary text-xs"
              onClick={() => runDemoMutation.mutate()}
              disabled={resetDemoMutation.isPending || runDemoMutation.isPending}
            >
              {runDemoMutation.isPending ? '⟳ Running Demo…' : '▶ Run Demo Drill'}
            </button>
          </div>
          {demoNotice && (
            <p className="text-xs text-green-400" role="status">
              ✓ {demoNotice}
            </p>
          )}
          {demoError && (
            <p className="text-xs text-red-400" role="alert">
              {demoError}
            </p>
          )}
        </div>
      </div>

      {/* Backend */}
      <div className="card mb-6">
        <div className="px-5 py-3 border-b border-slate-700 text-sm font-semibold text-white">
          Backend
        </div>
        <div className="px-5 py-1">
          <SettingRow label="API base URL" value={apiBase} />
          <SettingRow
            label="API version"
            value={health.data?.version ?? (health.isLoading ? 'Loading…' : 'Unavailable')}
          />
          <SettingRow
            label="Health status"
            value={health.data?.status ?? (health.isLoading ? 'Checking…' : 'Unreachable')}
          />
        </div>
      </div>

      {/* Frontend */}
      <div className="card mb-6">
        <div className="px-5 py-3 border-b border-slate-700 text-sm font-semibold text-white">
          Frontend
        </div>
        <div className="px-5 py-1">
          <SettingRow label="Build mode" value={import.meta.env.MODE} />
          <SettingRow label="Prod build" value={import.meta.env.PROD ? 'Yes' : 'No'} />
        </div>
      </div>

      {/* V1 limitations notice */}
      <div className="card mb-6">
        <div className="px-5 py-3 border-b border-slate-700 text-sm font-semibold text-white">
          v1 Scope &amp; Limitations
        </div>
        <div className="px-5 py-4">
          <ul className="space-y-2 text-sm text-slate-400 list-disc list-inside">
            <li>
              <strong className="text-slate-200">Local folders &amp; Google Drive (read-only OAuth).</strong>{' '}
              Google Drive uses OAuth 2.0 PKCE with <code className="text-xs">drive.readonly</code>{' '}
              when configured on the backend; Microsoft OneDrive and Dropbox remain unsupported in v1.
            </li>
            <li>
              <strong className="text-slate-200">Single-process only.</strong> The background task
              queue uses in-process execution. Multi-worker deployments require Celery + Redis.
            </li>
            <li>
              <strong className="text-slate-200">SQLite database.</strong> Suitable for single-node
              installations. PostgreSQL is recommended for production scale.
            </li>
            <li>
              <strong className="text-slate-200">SHA-256 integrity only.</strong> Hash verification
              proves bit-perfect restoration but does not verify logical application correctness.
            </li>
            <li>
              <strong className="text-slate-200">Windows symlink tests skipped.</strong> Symlink
              escape checks require elevated privileges on Windows and are tested in Linux CI.
            </li>
          </ul>
        </div>
      </div>

      {/* Keyboard shortcuts */}
      <div className="card">
        <div className="px-5 py-3 border-b border-slate-700 text-sm font-semibold text-white">
          Navigation
        </div>
        <div className="px-5 py-4">
          <table className="w-full text-sm" aria-label="Navigation shortcuts">
            <tbody className="divide-y divide-slate-700/30">
              {[
                ['Overview',   '/overview'],
                ['Sources',    '/sources'],
                ['Inventory',  '/inventory'],
                ['Drills',     '/drills'],
                ['Reports',    '/reports'],
                ['Audit Log',  '/audit'],
                ['Settings',   '/settings'],
              ].map(([name, path]) => (
                <tr key={path}>
                  <td className="py-2 text-slate-300">{name}</td>
                  <td className="py-2 text-slate-400 font-mono">{path}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <p className="text-xs text-slate-600 mt-6 text-center">
        RECOVERX — Unified Backup Analysis &amp; Recovery Verification Platform · v1
        {health.data?.version ? ` · backend ${health.data.version}` : ''}
      </p>
    </div>
  )
}
