interface Props {
  page: number
  pages: number
  total: number
  perPage: number
  onPage: (p: number) => void
}

export default function Pagination({ page, pages, total, perPage, onPage }: Props) {
  if (pages <= 1) return null
  const start = (page - 1) * perPage + 1
  const end = Math.min(page * perPage, total)
  return (
    <div className="flex items-center justify-between px-4 py-3 border-t border-slate-700 text-sm text-slate-400">
      <span>
        {start}–{end} of {total}
      </span>
      <div className="flex gap-1" role="navigation" aria-label="Pagination">
        <button
          onClick={() => onPage(page - 1)}
          disabled={page <= 1}
          className="btn-secondary px-2 py-1 text-xs disabled:opacity-30"
          aria-label="Previous page"
        >
          ‹ Prev
        </button>
        {Array.from({ length: Math.min(pages, 7) }, (_, i) => {
          const p = i + 1
          return (
            <button
              key={p}
              onClick={() => onPage(p)}
              className={`px-2 py-1 rounded text-xs ${
                p === page
                  ? 'bg-blue-600 text-white'
                  : 'bg-slate-700 hover:bg-slate-600 text-slate-300'
              }`}
              aria-current={p === page ? 'page' : undefined}
            >
              {p}
            </button>
          )
        })}
        <button
          onClick={() => onPage(page + 1)}
          disabled={page >= pages}
          className="btn-secondary px-2 py-1 text-xs disabled:opacity-30"
          aria-label="Next page"
        >
          Next ›
        </button>
      </div>
    </div>
  )
}
