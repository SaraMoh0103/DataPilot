import { Typography } from 'antd'
import PlotlyChart from './PlotlyChart'
import { formatNumber } from '../format'

const { Text } = Typography
const BAR_COLOR = '#1f6feb'

function VerticalBars({ labels, counts, xTitle }) {
  return (
    <PlotlyChart
      height={260}
      data={[
        {
          type: 'bar',
          x: labels,
          y: counts,
          marker: { color: BAR_COLOR },
          hovertemplate: '%{x}<br>%{y:,} rows<extra></extra>',
        },
      ]}
      layout={{
        xaxis: { type: 'category', title: { text: xTitle } },
        yaxis: { title: { text: 'Rows' } },
      }}
    />
  )
}

function HorizontalBars({ labels, counts }) {
  return (
    <PlotlyChart
      height={Math.max(180, 70 + labels.length * 26)}
      data={[
        {
          type: 'bar',
          orientation: 'h',
          x: counts,
          y: labels,
          marker: { color: BAR_COLOR },
          hovertemplate: '%{y}<br>%{x:,} rows<extra></extra>',
        },
      ]}
      layout={{
        margin: { l: 140, r: 20, t: 10, b: 40 },
        xaxis: { title: { text: 'Rows' } },
        yaxis: { type: 'category', autorange: 'reversed', automargin: true },
      }}
    />
  )
}

function Histogram({ histogram }) {
  const edges = histogram.bin_edges
  const counts = histogram.counts
  const centers = counts.map((_, i) => (edges[i] + edges[i + 1]) / 2)
  const widths = counts.map((_, i) => edges[i + 1] - edges[i])
  const ranges = counts.map((_, i) => `${formatNumber(edges[i])} to ${formatNumber(edges[i + 1])}`)

  return (
    <PlotlyChart
      height={260}
      data={[
        {
          type: 'bar',
          x: centers,
          y: counts,
          width: widths,
          customdata: ranges,
          marker: { color: BAR_COLOR },
          hovertemplate: '%{customdata}<br>%{y:,} rows<extra></extra>',
        },
      ]}
      layout={{
        bargap: 0.05,
        xaxis: { title: { text: 'Value' } },
        yaxis: { title: { text: 'Rows' } },
      }}
    />
  )
}

export default function ColumnDetail({ column }) {
  if (column.kind === 'numeric') {
    if (column.distribution === 'value_counts' && column.value_counts) {
      return (
        <div>
          <Text type="secondary">Exact number of rows for each value.</Text>
          <VerticalBars
            labels={column.value_counts.map((item) => String(item.value))}
            counts={column.value_counts.map((item) => item.count)}
            xTitle="Value"
          />
        </div>
      )
    }
    if (column.histogram) {
      const { range_mode: rangeMode, below_range: below, above_range: above } = column.histogram
      return (
        <div>
          {rangeMode === 'p1_p99' ? (
            <Text type="secondary">
              A few very large or very small values stretch this column, so the chart shows the middle 98% of the
              values (1st to 99th percentile). {formatNumber(below)} values below and {formatNumber(above)} values
              above this range are not drawn. They are not necessarily errors: outliers are judged on the Quality
              step.
            </Text>
          ) : (
            <Text type="secondary">Distribution of all values.</Text>
          )}
          <Histogram histogram={column.histogram} />
        </div>
      )
    }
  }

  if (column.kind === 'categorical') {
    const rows = column.all_values ?? column.top_values ?? []
    return (
      <div>
        <Text type="secondary">
          {column.all_values
            ? 'Every distinct value is listed, in quotes, so spelling and spacing differences are visible.'
            : 'The most common values, in quotes.'}
        </Text>
        <HorizontalBars labels={rows.map((row) => JSON.stringify(row.value))} counts={rows.map((row) => row.count)} />
      </div>
    )
  }

  if (column.kind === 'boolean') {
    return <VerticalBars labels={['true', 'false']} counts={[column.true_count, column.false_count]} xTitle="Value" />
  }

  if (column.kind === 'datetime') {
    return (
      <Text type="secondary">
        {column.stored_as_text
          ? 'These dates are stored as text. Converting them to real dates is offered in the cleaning step.'
          : `Dates range from ${String(column.min).slice(0, 10)} to ${String(column.max).slice(0, 10)}.`}
      </Text>
    )
  }

  return <Text type="secondary">No chart for this kind of column.</Text>
}