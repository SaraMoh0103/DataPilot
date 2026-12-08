import { formatKpi } from './dashboardUtils'

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  })[character])
}

export function dashboardExportHtml(data, chartImages) {
  const overview = data.overview ?? {}
  const rows = typeof overview.rows === 'number' ? overview.rows : overview.rows_total
  const rowsLabel = typeof overview.rows === 'number'
    && typeof overview.rows_total === 'number'
    && overview.rows !== overview.rows_total
    ? `${rows} of ${overview.rows_total}`
    : rows
  const applied = data.applied ?? {}
  const selection = [
    applied.from ? `From ${applied.from}` : null,
    applied.to ? `To ${applied.to}` : null,
    ...Object.entries(applied.filters ?? {}).map(([column, values]) => `${column}: ${[].concat(values).join(', ')}`),
  ].filter(Boolean)
  const kpis = (data.kpis ?? []).map((kpi) => {
    const { text } = formatKpi(kpi)
    return `<article class="kpi"><div class="label">${escapeHtml(kpi.label)}</div><strong>${escapeHtml(text)}</strong>${kpi.detail ? `<div class="detail">${escapeHtml(kpi.detail)}</div>` : ''}</article>`
  }).join('\n')
  const charts = chartImages.map(({ title, image, footnote }) => `
    <article class="chart">
      <h2>${escapeHtml(title)}</h2>
      ${image ? `<img src="${escapeHtml(image)}" alt="${escapeHtml(title)} chart">` : '<p class="empty">Chart image unavailable.</p>'}
      ${footnote ? `<p class="footnote">${escapeHtml(footnote)}</p>` : ''}
    </article>`).join('\n')
  const chartContent = charts || '<p class="empty">No charts could be generated for this selection.</p>'
  const emptyState = data.empty ? '<p class="empty">No rows match the selected filters.</p>' : ''
  const title = data.name || 'DataPilot dashboard'

  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>${escapeHtml(title)} — Dashboard</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; padding: 32px; color: #111827; background: #f4f6fa; font: 15px/1.5 Arial, sans-serif; }
    main { max-width: 1200px; margin: 0 auto; }
    header { margin-bottom: 28px; padding: 24px; background: #fff; border: 1px solid #e5e7eb; border-radius: 12px; }
    h1 { margin: 0; font-size: 28px; }
    .subtitle, .meta, .detail, .footnote { color: #64748b; }
    .meta { margin-top: 12px; }
    section { margin-top: 28px; }
    section > h2 { font-size: 20px; }
    .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 16px; }
    .kpi, .chart { min-width: 0; padding: 20px; background: #fff; border: 1px solid #e5e7eb; border-radius: 12px; box-shadow: 0 1px 2px #1018280d; }
    .label { color: #64748b; font-size: 13px; }
    .kpi strong { display: block; margin-top: 8px; font-size: 24px; overflow-wrap: anywhere; }
    .detail, .footnote { margin: 8px 0 0; font-size: 13px; }
    .charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 440px), 1fr)); align-items: start; gap: 20px; }
    .chart h2 { margin: 0 0 14px; font-size: 18px; }
    .chart img { display: block; width: 100%; height: auto; }
    .empty { padding: 24px; color: #64748b; text-align: center; }
    @media (max-width: 600px) { body { padding: 16px; } header, .kpi, .chart { padding: 16px; } }
    @media print { body { padding: 0; background: #fff; } header, .kpi, .chart { box-shadow: none; break-inside: avoid; } }
  </style>
</head>
<body>
  <main>
    <header>
      <h1>${escapeHtml(title)}</h1>
      <div class="subtitle">DataPilot dashboard</div>
      <div class="meta">${escapeHtml(rowsLabel ?? '—')} rows · ${escapeHtml(overview.columns ?? '—')} columns${selection.length ? ` · ${escapeHtml(selection.join(' · '))}` : ''}</div>
    </header>
    ${emptyState}
    ${(data.kpis ?? []).length ? `<section><h2>Key results</h2><div class="kpis">${kpis}</div></section>` : ''}
    <section><h2>Charts</h2><div class="charts">${chartContent}</div></section>
  </main>
</body>
</html>`
}
