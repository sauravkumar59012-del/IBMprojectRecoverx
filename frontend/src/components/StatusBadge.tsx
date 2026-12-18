import clsx from 'clsx'
import type { ItemStatus, TaskStatus } from '../types/api'

const CONFIG: Record<
  ItemStatus | TaskStatus | 'PRESENT' | 'MISSING' | 'METADATA_DIFFER' | 'EXTRA',
  { label: string; classes: string; icon: string }
> = {
  PASS:            { label: 'PASS',            icon: '✓', classes: 'bg-green-900/60 text-green-300 border-green-700' },
  FAIL:            { label: 'FAIL',            icon: '✗', classes: 'bg-red-900/60   text-red-300   border-red-700'   },
  UNKNOWN:         { label: 'UNKNOWN',         icon: '?', classes: 'bg-yellow-900/60 text-yellow-300 border-yellow-700' },
  NOT_TESTED:      { label: 'NOT TESTED',      icon: '—', classes: 'bg-slate-800     text-slate-400  border-slate-600' },
  UNSUPPORTED:     { label: 'UNSUPPORTED',     icon: '⊘', classes: 'bg-slate-800     text-slate-500  border-slate-600' },
  ERROR:           { label: 'ERROR',           icon: '⚠', classes: 'bg-orange-900/60 text-orange-300 border-orange-700' },
  PENDING:         { label: 'PENDING',         icon: '…', classes: 'bg-slate-800     text-slate-300  border-slate-600' },
  RUNNING:         { label: 'RUNNING',         icon: '⟳', classes: 'bg-blue-900/60   text-blue-300   border-blue-700' },
  COMPLETE:        { label: 'COMPLETE',        icon: '✓', classes: 'bg-green-900/60  text-green-300  border-green-700' },
  PARTIAL:         { label: 'PARTIAL',         icon: '⚠', classes: 'bg-yellow-900/60 text-yellow-300 border-yellow-700' },
  PRESENT:         { label: 'PRESENT',         icon: '✓', classes: 'bg-green-900/60 text-green-300 border-green-700'  },
  MISSING:         { label: 'MISSING',         icon: '✗', classes: 'bg-red-900/60   text-red-300   border-red-700'   },
  METADATA_DIFFER: { label: 'CHANGED',         icon: '~', classes: 'bg-yellow-900/60 text-yellow-300 border-yellow-700' },
  EXTRA:           { label: 'EXTRA',           icon: '+', classes: 'bg-slate-800     text-slate-400  border-slate-600' },
}

interface Props {
  status: keyof typeof CONFIG
  size?: 'sm' | 'md'
}

export default function StatusBadge({ status, size = 'md' }: Props) {
  const cfg = CONFIG[status] ?? CONFIG.UNKNOWN
  return (
    <span
      className={clsx(
        'inline-flex items-center gap-1 border rounded font-mono font-semibold',
        size === 'sm' ? 'px-1.5 py-0.5 text-xs' : 'px-2 py-0.5 text-xs',
        cfg.classes,
      )}
      aria-label={cfg.label}
    >
      <span aria-hidden="true">{cfg.icon}</span>
      {cfg.label}
    </span>
  )
}
