interface Props {
  message: string
  onRetry?: () => void
}

export default function ErrorMessage({ message, onRetry }: Props) {
  return (
    <div
      className="flex flex-col items-center justify-center py-16 text-center px-6"
      role="alert"
      aria-live="assertive"
    >
      <div className="text-4xl text-red-500 mb-3" aria-hidden="true">⚠</div>
      <p className="text-sm text-red-400 max-w-md mb-4">{message}</p>
      {onRetry && (
        <button onClick={onRetry} className="btn-secondary text-xs">
          Retry
        </button>
      )}
    </div>
  )
}
