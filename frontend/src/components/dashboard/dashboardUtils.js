import { formatNumber } from '../../format'

// Does the backend send percentages as fractions (0.153) or as percent numbers (15.3)?
// If the growth card looks 100x too small, change this to true.
export const PERCENT_VALUES_ARE_FRACTIONS = false

export const AGG_LABELS = { sum: 'Sum', mean: 'Average', median: 'Median' }

export const SOURCE_LABELS = {
  rules: 'Detected from the data',
  ai: 'Suggested by AI and verified against the data',
  user: 'Chosen by you',
}

export const dateOnly = (value) => (value ? String(value).slice(0, 10) : undefined)

export function labelOf(item) {
  if (item === null || item === undefined) return ''
  if (typeof item === 'string') return item
  return item.label ?? item.column ?? item.name ?? ''
}

export function columnOf(item) {
  if (typeof item === 'string') return item
  return item?.column ?? item?.value ?? item?.name ?? null
}

// ---------- Options for the selectors (always taken from the response) ----------
export function normalizeMetrics(options) {
  return (options?.metrics ?? [])
    .map((item) => ({
      value: columnOf(item),
      label: labelOf(item) || columnOf(item),
      aggregation: typeof item === 'object' ? (item.aggregation ?? item.agg ?? null) : null,
    }))
    .filter((item) => item.value !== null && item.value !== undefined)
}

export function normalizeDates(options) {
  return (options?.dates ?? [])
    .map((item) => ({ value: columnOf(item), label: labelOf(item) || columnOf(item) }))
    .filter((item) => item.value !== null && item.value !== undefined)
}

export function normalizeAggregations(options) {
  return (options?.aggregations ?? [])
    .map((item) => {
      const value = typeof item === 'string' ? item : (item?.value ?? item?.key ?? item?.id ?? item?.aggregation)
      const label = typeof item === 'object' && item?.label ? item.label : (AGG_LABELS[value] ?? value)
      return { value, label }
    })
    .filter((item) => item.value)
}

// ---------- The single configuration object ----------
export function cleanFilters(filters) {
  const result = {}
  Object.keys(filters ?? {})
    .sort()
    .forEach((column) => {
      const values = filters[column]
      if (Array.isArray(values) && values.length > 0) result[column] = values
    })
  return result
}

// A stable text fingerprint of the selections. The screen refreshes only when this changes.
export function configKey(config) {
  const filters = cleanFilters(config.filters)
  const normalizedFilters = {}
  Object.keys(filters).forEach((column) => {
    normalizedFilters[column] = filters[column].map(String).sort()
  })
  return JSON.stringify({
    metric: config.metric ?? null,
    agg: config.agg ?? null,
    date: config.date ?? null,
    from: dateOnly(config.from) ?? null,
    to: dateOnly(config.to) ?? null,
    filters: normalizedFilters,
  })
}

export function hasSelections(config) {
  return (
    Boolean(config.metric || config.agg || config.date || config.from || config.to) ||
    Object.keys(cleanFilters(config.filters)).length > 0
  )
}

// ---------- KPI and note formatting ----------
export function formatKpi(kpi) {
  const { value } = kpi
  const format = String(kpi.format ?? '').toLowerCase()

  if (value === null || value === undefined) return { text: '—', numeric: false, tone: null }
  if (typeof value !== 'number') return { text: String(value), numeric: false, tone: null }
  if (!Number.isFinite(value)) return { text: '—', numeric: false, tone: null }

  if (format.startsWith('percent') || format === 'pct' || format === '%') {
    const percent = PERCENT_VALUES_ARE_FRACTIONS ? value * 100 : value
    const isGrowth = kpi.id === 'growth'
    const sign = isGrowth && percent > 0 ? '+' : ''
    const tone = isGrowth ? (percent > 0 ? 'up' : percent < 0 ? 'down' : null) : null
    return { text: `${sign}${formatNumber(percent, 1)}%`, numeric: true, tone }
  }

  return { text: formatNumber(value, Math.abs(value) >= 100 ? 0 : 2), numeric: true, tone: null }
}

export function noteText(note) {
  if (typeof note === 'string') return note
  return note?.message ?? note?.text ?? JSON.stringify(note)
}