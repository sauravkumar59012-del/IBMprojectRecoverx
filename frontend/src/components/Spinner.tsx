export default function Spinner({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="flex items-center justify-center py-16" role="status" aria-live="polite">
      <div
        className="w-8 h-8 border-2 border-slate-600 border-t-blue-400 rounded-full animate-spin"
        aria-hidden="true"
      />
      <span className="ml-3 text-slate-400 text-sm">{label}</span>
    </div>
  )
}
