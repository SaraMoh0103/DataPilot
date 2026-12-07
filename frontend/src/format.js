export function formatNumber(value, maxDecimals = 2) {
  if (value === null || value === undefined) return '—'
  if (typeof value !== 'number') return String(value)
  if (Number.isNaN(value)) return '—'
  return value.toLocaleString('en-US', { maximumFractionDigits: maxDecimals })
}

export function formatPercent(value, decimals = 1) {
  // A tiny non-zero share would otherwise print "0%", which reads as "none".
  if (typeof value === 'number' && value > 0 && value < 0.5 * 10 ** -decimals) {
    return `<${(10 ** -decimals).toFixed(decimals)}%`
  }
  return `${formatNumber(value, decimals)}%`
}

const UNITS = [
  ['year', 31536000],
  ['month', 2592000],
  ['day', 86400],
  ['hour', 3600],
  ['minute', 60],
]

export function formatRelativeTime(iso) {
  if (!iso) return ''
  const seconds = Math.round((new Date(iso).getTime() - Date.now()) / 1000)
  const formatter = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) return formatter.format(Math.round(seconds / size), unit)
  }
  return 'just now'
}