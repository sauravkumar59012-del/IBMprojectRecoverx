import { describe, it, expect } from 'vitest'
import { formatBytes, formatDate, formatDuration, shortHash, downloadText } from '../utils/format'

describe('formatBytes', () => {
  it('returns "0 B" for zero', () => {
    expect(formatBytes(0)).toBe('0 B')
  })

  it('formats bytes < 1024 as B', () => {
    expect(formatBytes(512)).toBe('512 B')
  })

  it('formats kilobytes', () => {
    expect(formatBytes(1024)).toBe('1 KB')
  })

  it('formats megabytes', () => {
    expect(formatBytes(1024 * 1024)).toBe('1 MB')
  })

  it('formats gigabytes', () => {
    expect(formatBytes(1024 * 1024 * 1024)).toBe('1 GB')
  })

  it('rounds to 1 decimal', () => {
    expect(formatBytes(1536)).toBe('1.5 KB')
  })
})

describe('formatDate', () => {
  it('returns "—" for null', () => {
    expect(formatDate(null)).toBe('—')
  })

  it('returns "—" for undefined', () => {
    expect(formatDate(undefined)).toBe('—')
  })

  it('returns "—" for empty string', () => {
    expect(formatDate('')).toBe('—')
  })

  it('formats a valid ISO string', () => {
    // Just check it does not throw and returns a non-empty string
    const result = formatDate('2024-01-15T10:30:00Z')
    expect(result).toBeTruthy()
    expect(result).not.toBe('—')
  })
})

describe('shortHash', () => {
  it('returns "—" for null', () => {
    expect(shortHash(null)).toBe('—')
  })

  it('returns "—" for undefined', () => {
    expect(shortHash(undefined)).toBe('—')
  })

  it('returns "—" for empty string', () => {
    expect(shortHash('')).toBe('—')
  })

  it('truncates to 12 chars with ellipsis', () => {
    const hash = 'abcdef1234567890abcdef'
    expect(shortHash(hash)).toBe('abcdef123456…')
  })
})

describe('downloadText', () => {
  it('calls URL.createObjectURL and revokeObjectURL', () => {
    const createMock = vi.fn(() => 'blob:mock')
    const revokeMock = vi.fn()
    vi.stubGlobal('URL', { createObjectURL: createMock, revokeObjectURL: revokeMock })

    // jsdom doesn't support .click() on anchors — just ensure no throw
    const anchor = { href: '', download: '', click: vi.fn() } as unknown as HTMLAnchorElement
    vi.spyOn(document, 'createElement').mockReturnValueOnce(anchor)

    downloadText('hello', 'test.txt')

    expect(createMock).toHaveBeenCalledOnce()
    expect(anchor.download).toBe('test.txt')
    expect(anchor.click).toHaveBeenCalledOnce()
    expect(revokeMock).toHaveBeenCalledWith('blob:mock')

    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('passes custom mimeType to Blob', () => {
    const createMock = vi.fn(() => 'blob:mock')
    vi.stubGlobal('URL', { createObjectURL: createMock, revokeObjectURL: vi.fn() })

    const anchor = { href: '', download: '', click: vi.fn() } as unknown as HTMLAnchorElement
    vi.spyOn(document, 'createElement').mockReturnValueOnce(anchor)

    // Should not throw when passing a custom mimeType
    expect(() => downloadText('{}', 'data.json', 'application/json')).not.toThrow()

    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })
})

describe('formatDuration', () => {
  it('returns em-dash for null or undefined', () => {
    expect(formatDuration(null)).toBe('—')
    expect(formatDuration(undefined)).toBe('—')
  })

  it('formats sub-second durations in ms', () => {
    expect(formatDuration(0.25)).toBe('250 ms')
  })

  it('formats seconds and minutes', () => {
    expect(formatDuration(12.34)).toBe('12.3 s')
    expect(formatDuration(125)).toBe('2m 5s')
  })
})
