import { Card } from 'antd'
import { InfoCircleOutlined } from '@ant-design/icons'
import PlotlyChart from '../PlotlyChart'
import { formatNumber } from '../../format'

const PALETTE = ['#1f6feb', '#13c2c2', '#fa8c16', '#722ed1', '#52c41a', '#eb2f96', '#faad14', '#2f54eb']
const HEIGHT = 340

function metricLabel(chart) {
  const metric = chart.metric
  if (typeof metric === 'string') return metric
  return metric?.label ?? metric?.column ?? ''
}

// Accepts labels/values, or x/y where one of the two is numeric.
function readSeries(chart) {
  if (Array.isArray(chart.labels) && Array.isArray(chart.values)) {
    return { categories: chart.labels, numbers: chart.values }
  }
  if (Array.isArray(chart.x) && Array.isArray(chart.y)) {
    const yIsNumeric = chart.y.every((item) => item === null || typeof item === 'number')
    return yIsNumeric ? { categories: chart.x, numbers: chart.y } : { categories: chart.y, numbers: chart.x }
  }
  return null
}

function describeCount(value, singular, plural) {
  if (typeof value === 'number' && value > 0) return `${formatNumber(value, 0)} ${value === 1 ? singular : plural}`
  if (value === true) return `Some ${plural}`
  return null
}

function describeObjectOrNumber(value, noun) {
  if (typeof value === 'number') return value > 0 ? `${formatNumber(value, 0)} ${noun}` : null
  if (value && typeof value === 'object') {
    const parts = Object.entries(value)
      .filter(([, count]) => typeof count === 'number' && count > 0)
      .map(([key, count]) => `${formatNumber(count, 0)} ${key.replace(/_/g, ' ')}`)
    return parts.length ? parts.join(', ') : null
  }
  return value ? noun : null
}

function LineOrBar({ chart }) {
  const series = readSeries(chart)
  if (!series) return null
  const { categories, numbers } = series
  const horizontal = chart.type === 'bar' && chart.orientation === 'h'
  const counts = Array.isArray(chart.counts) ? chart.counts : null
  const title = metricLabel(chart)

  if (chart.type === 'line') {
    return (
      <PlotlyChart
        height={HEIGHT}
        data={[
          {
            type: 'scatter',
            mode: 'lines+markers',
            x: categories,
            y: numbers,
            line: { color: PALETTE[0], width: 2 },
            marker: { size: 6 },
            hovertemplate: '%{x}<br>%{y:,.2f}<extra></extra>',
          },
        ]}
        layout={{
          xaxis: { type: 'category', automargin: true, tickangle: -30 },
          yaxis: { title: { text: title }, automargin: true },
        }}
      />
    )
  }

  const hover = counts
    ? `${horizontal ? '%{y}<br>%{x:,.2f}' : '%{x}<br>%{y:,.2f}'}<br>%{customdata:,} records<extra></extra>`
    : `${horizontal ? '%{y}<br>%{x:,.2f}' : '%{x}<br>%{y:,.2f}'}<extra></extra>`

  return (
    <PlotlyChart
      height={HEIGHT}
      data={[
        {
          type: 'bar',
          orientation: horizontal ? 'h' : 'v',
          x: horizontal ? numbers : categories,
          y: horizontal ? categories : numbers,
          customdata: counts ?? undefined,
          marker: { color: PALETTE[0] },
          hovertemplate: hover,
        },
      ]}
      layout={
        horizontal
          ? {
              margin: { l: 150, r: 20, t: 10, b: 50 },
              xaxis: { title: { text: title } },
              yaxis: { type: 'category', autorange: 'reversed', automargin: true },
            }
          : {
              xaxis: { type: 'category', automargin: true, tickangle: -30 },
              yaxis: { title: { text: title }, automargin: true },
            }
      }
    />
  )
}

function Donut({ chart }) {
  if (!Array.isArray(chart.labels) || !Array.isArray(chart.values)) return null
  return (
    <PlotlyChart
      height={HEIGHT}
      data={[
        {
          type: 'pie',
          labels: chart.labels,
          values: chart.values,
          hole: 0.55,
          sort: false,
          marker: { colors: PALETTE },
          textinfo: 'percent',
          hovertemplate: '%{label}<br>%{value:,.2f} (%{percent})<extra></extra>',
        },
      ]}
      layout={{ showlegend: true, legend: { orientation: 'h' }, margin: { l: 20, r: 20, t: 10, b: 10 } }}
    />
  )
}

function Histogram({ chart }) {
  const edges = chart.bin_edges
  const counts = chart.counts
  if (!Array.isArray(edges) || !Array.isArray(counts) || edges.length < 2) return null

  const centers = counts.map((_, i) => (edges[i] + edges[i + 1]) / 2)
  const widths = counts.map((_, i) => edges[i + 1] - edges[i])
  const ranges = counts.map((_, i) => `${formatNumber(edges[i])} to ${formatNumber(edges[i + 1])}`)

  return (
    <PlotlyChart
      height={HEIGHT}
      data={[
        {
          type: 'bar',
          x: centers,
          y: counts,
          width: widths,
          customdata: ranges,
          marker: { color: PALETTE[0] },
          hovertemplate: '%{customdata}<br>%{y:,} records<extra></extra>',
        },
      ]}
      layout={{
        bargap: 0.05,
        xaxis: { title: { text: metricLabel(chart) || 'Value' } },
        yaxis: { title: { text: 'Records' } },
      }}
    />
  )
}

function Scatter({ chart }) {
  if (!Array.isArray(chart.x) || !Array.isArray(chart.y)) return null
  return (
    <PlotlyChart
      height={HEIGHT}
      data={[
        {
          type: 'scatter',
          mode: 'markers',
          x: chart.x,
          y: chart.y,
          marker: { color: PALETTE[0], size: 6, opacity: 0.55 },
          hovertemplate: `${chart.x_title ?? 'x'}: %{x:,.2f}<br>${chart.y_title ?? 'y'}: %{y:,.2f}<extra></extra>`,
        },
      ]}
      layout={{
        xaxis: { title: { text: chart.x_title ?? '' }, automargin: true },
        yaxis: { title: { text: chart.y_title ?? '' }, automargin: true },
      }}
    />
  )
}

function footnoteFor(chart) {
  const parts = []
  if (chart.type === 'bar') {
    const more = describeCount(chart.more_levels, 'more category is', 'more categories are')
    if (more) parts.push(`${more} not shown. Only the largest are displayed.`)
  }
  if (chart.type === 'histogram') {
    const clipped = describeObjectOrNumber(chart.clipped, 'Extreme values')
    if (clipped) {
      parts.push(`The most extreme values at each end are not drawn (${clipped}), but they are included in every total.`)
    }
  }
  if (chart.type === 'scatter') {
    if (typeof chart.spearman === 'number') parts.push(`Spearman rank correlation: ${formatNumber(chart.spearman, 2)}.`)
    if (typeof chart.points_shown === 'number') parts.push(`Showing ${formatNumber(chart.points_shown, 0)} points.`)
    const excluded = describeObjectOrNumber(chart.excluded, 'Some points')
    if (excluded) parts.push(`Not shown: ${excluded}.`)
    parts.push('A relationship between two columns does not prove that one causes the other.')
  }
  return parts.join(' ')
}

export default function DashboardChart({ chart }) {
  let body
  switch (chart.type) {
    case 'line':
    case 'bar':
      body = <LineOrBar chart={chart} />
      break
    case 'donut':
      body = <Donut chart={chart} />
      break
    case 'histogram':
      body = <Histogram chart={chart} />
      break
    case 'scatter':
      body = <Scatter chart={chart} />
      break
    default:
      body = <div className="chart-missing">This chart type ({String(chart.type)}) is not supported by this version of the screen.</div>
  }

  const footnote = footnoteFor(chart)

  return (
    <Card className="chart-card" title={chart.title}>
      {chart.why && (
        <div className="chart-why">
          <InfoCircleOutlined />
          <span>
            <strong>Why this chart:</strong> {chart.why}
          </span>
        </div>
      )}
      <div className="chart-body">{body ?? <div className="chart-missing">This chart has no data to display.</div>}</div>
      {footnote && <div className="chart-footnote">{footnote}</div>}
    </Card>
  )
}
