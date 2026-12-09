import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Card, Col, Empty, Row, Select, Segmented, Spin, Tag, Tooltip, Typography, message } from 'antd'
import { DownloadOutlined, InfoCircleOutlined } from '@ant-design/icons'
import Plot from 'react-plotly.js'
import { downloadReport, getEda, getEdaTrend, errorMessage } from '../api'
import { formatNumber } from '../format'
import './ExploreStep.css'

const { Text } = Typography
const COLORS = ['#2673df', '#5143d8', '#17b6b1']
const plotConfig = { displayModeBar: false, responsive: true }
const labelFor = (column) => column?.label || column?.column || 'Column'

export default function ExploreStep({ dataset, onBack, onNext }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [tab, setTab] = useState('Automatic Insights')
  const [metric, setMetric] = useState()
  const [date, setDate] = useState()
  const [aggregate, setAggregate] = useState('sum')
  const [period, setPeriod] = useState('Monthly')
  const [trend, setTrend] = useState(null)
  const [trendError, setTrendError] = useState('')
  const [category, setCategory] = useState()
  const [reportDownloading, setReportDownloading] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    getEda(dataset.id, controller.signal).then((value) => {
      setData(value); setMetric(value.metric?.column || value.numeric[0]?.column); setDate(value.date?.column)
      setCategory(value.categorical?.[0]?.column)
    }).catch((e) => { if (!controller.signal.aborted) setError(errorMessage(e)) })
    return () => controller.abort()
  }, [dataset.id])
  const trendKey = `${date || ''}|${metric || ''}|${aggregate}`
  useEffect(() => {
    if (!date || !data) return undefined
    const controller = new AbortController()
    getEdaTrend(dataset.id, { date, metric, aggregation: aggregate }, controller.signal)
      .then((result) => { setTrend({ key: trendKey, result }); setTrendError('') }).catch((e) => { if (!controller.signal.aborted) setTrendError(errorMessage(e)) })
    return () => controller.abort()
  }, [dataset.id, data, date, metric, aggregate, trendKey])

  const numeric = data?.numeric || []
  const categorical = data?.categorical || []
  const current = numeric.find((item) => item.column === metric) || numeric[0]
  const distribution = data?.distributions?.find((item) => item.column === current?.column)
  const categorySummary = categorical.find((item) => item.column === category) || categorical[0]
  const correlations = data?.correlations
  const activeTrend = trend?.key === trendKey ? trend.result : null
  const periodRows = useMemo(() => period === 'Weekly' ? (activeTrend?.weekly || []) : (activeTrend?.monthly || []), [period, activeTrend])
  const trendFigure = useMemo(() => ({
    data: [{ x: periodRows.map((x) => x.label), y: periodRows.map((x) => x.value), type: 'scatter', mode: 'lines+markers', line: { color: COLORS[0], width: 3 }, marker: { size: 7 }, connectgaps: false }],
    layout: { autosize: true, margin: { l: 65, r: 20, t: 20, b: 60 }, paper_bgcolor: 'white', plot_bgcolor: 'white',
      xaxis: { title: labelFor(data?.dates?.find((x) => x.column === date)), gridcolor: '#edf0f5' },
      yaxis: { title: metric ? `${aggregate} ${labelFor(current)}` : 'Number of records', gridcolor: '#edf0f5' }, showlegend: false },
  }), [periodRows, date, data, current, aggregate, metric])
  const downloadWorkbook = async () => {
    setReportDownloading(true)
    try {
      const stem = dataset.name.replace(/\.[^.]+$/, '')
      await downloadReport(dataset.id, `${stem}_report.xlsx`)
    } catch (err) {
      message.error(errorMessage(err))
    } finally {
      setReportDownloading(false)
    }
  }
  if (error) return <Card><Text type="danger">{error}</Text><Button onClick={onBack}>Back</Button></Card>
  if (!data) return <Card><div className="centered"><Spin /><Text type="secondary">Exploring cleaned data…</Text></div></Card>
  const histogram = distribution?.histogram
  const histFigure = histogram ? { data: [{ x: histogram.edges.slice(0, -1).map((edge, i) => `${formatNumber(edge)}–${formatNumber(histogram.edges[i + 1])}`), y: histogram.counts, type: 'bar', marker: { color: COLORS[0] }, hovertemplate: '%{x}<br>%{y} rows<extra></extra>' }], layout: { autosize: true, margin: { l: 55, r: 10, t: 15, b: 105 }, paper_bgcolor: 'white', plot_bgcolor: 'white', xaxis: { title: labelFor(current), tickangle: -40 }, yaxis: { title: 'Rows', gridcolor: '#edf0f5' } } } : null
  const box = distribution?.boxplot
  const boxFigure = box ? { data: [{ type: 'box', name: labelFor(current), q1: [box.q1], median: [box.median], q3: [box.q3], lowerfence: [box.lower_whisker], upperfence: [box.upper_whisker], mean: [box.mean], boxpoints: false, marker: { color: COLORS[1] }, hovertemplate: 'Low: %{lowerfence}<br>Q1: %{q1}<br>Median: %{median}<br>Q3: %{q3}<br>High: %{upperfence}<extra></extra>' }], layout: { autosize: true, margin: { l: 55, r: 20, t: 15, b: 55 }, paper_bgcolor: 'white', plot_bgcolor: 'white', yaxis: { title: labelFor(current), gridcolor: '#edf0f5' }, xaxis: { showticklabels: false } } } : null
  const frequencyFigure = categorySummary?.top?.length ? { data: [{ x: categorySummary.top.map((x) => x.value), y: categorySummary.top.map((x) => x.count), type: 'bar', marker: { color: COLORS[2] }, hovertemplate: '%{x}<br>%{y} values<extra></extra>' }], layout: { autosize: true, margin: { l: 55, r: 15, t: 15, b: 80 }, paper_bgcolor: 'white', plot_bgcolor: 'white', xaxis: { title: labelFor(categorySummary), tickangle: -35 }, yaxis: { title: 'Rows', gridcolor: '#edf0f5' } } } : null
  const metricOptions = [{ value: '', label: 'Count records' }, ...numeric.map((x) => ({ value: x.column, label: x.label }))]
  return <div className="explore-page">
    <Card className="explore-controls"><div className="explore-control-row">
      <Segmented value={tab} onChange={setTab} options={['Automatic Insights', 'Trend Analysis', 'Distribution Analysis', 'Correlation Analysis']} />
      {tab === 'Trend Analysis' && <><label><small>DATE</small><Select value={date} onChange={setDate} options={(data.dates || []).map((x) => ({ value: x.column, label: x.label }))} placeholder="Choose date" allowClear /></label>
        <label><small>MEASURE</small><Select value={metric || ''} onChange={(value) => setMetric(value || undefined)} options={metricOptions} /></label>
        {metric && <label><small>CALCULATION</small><Select value={aggregate} onChange={setAggregate} options={['sum', 'mean', 'median'].map((x) => ({ value: x, label: x[0].toUpperCase() + x.slice(1) }))} /></label>}
        <Segmented value={period} onChange={setPeriod} options={['Monthly', 'Weekly']} />
      </>}
      {tab === 'Distribution Analysis' && <>{numeric.length > 0 && <label><small>NUMBER</small><Select value={current?.column} onChange={setMetric} options={numeric.map((x) => ({ value: x.column, label: x.label }))} /></label>}{categorical.length > 0 && <label><small>CATEGORY</small><Select value={category} onChange={setCategory} options={categorical.map((x) => ({ value: x.column, label: x.label }))} /></label>}</>}
    </div><div className="explore-control-footer"><Text type="secondary">{data.n_rows.toLocaleString()} rows across {data.n_cols} columns · Analysis uses cleaned “{data.name}”.</Text><Button icon={<DownloadOutlined />} loading={reportDownloading} onClick={downloadWorkbook}>Download report</Button></div></Card>

    {tab === 'Automatic Insights' && <>
      <Card title={<SectionHeading title="Automatic Insights" note="Dataset-specific findings selected from calculated patterns, changes and concentrations." />} className="explore-insights">{data.insights?.length ? <div className="insight-grid">{data.insights.map((item, i) => <article key={`${item.kind}-${i}`}><Tag color="blue">{item.title}</Tag><p>{item.text}</p></article>)}</div> : <Empty description="No standout patterns were strong enough to report in this dataset." />}</Card>
      {data.ai_summary && <Alert type="info" showIcon message="A plain language summary" description={data.ai_summary} />}
      {current && <NumericStats item={current} />}{categorySummary && <Card title={<SectionHeading title="Frequency Distribution" note={`The most common values in ${labelFor(categorySummary)} and how often each appears.`} />}><Frequency summary={categorySummary} /></Card>}
    </>}

    {tab === 'Trend Analysis' && <Card title={<SectionHeading title="Trend Analysis" note="Tracks how a selected measure changes across weeks or months." />} extra={<Tooltip title={activeTrend?.seasonality_note || 'Seasonality needs at least two years of complete monthly data.'}><InfoCircleOutlined /></Tooltip>}>
      {trendError && <Alert type="warning" message={trendError} />}{!date ? <Empty description="Choose a date column to explore trends." /> : !activeTrend ? <Spin /> : periodRows.length ? <><Plot data={trendFigure.data} layout={trendFigure.layout} config={plotConfig} useResizeHandler style={{ width: '100%', height: 420 }} />
        {activeTrend.highlights?.latest_change && <Text type="secondary">Latest complete month: {activeTrend.highlights.latest_change.change_pct >= 0 ? 'up' : 'down'} {Math.abs(activeTrend.highlights.latest_change.change_pct).toFixed(1)}% from the month before. Partial months are excluded.</Text>}
        {activeTrend.seasonality && <Text type="secondary"> Seasonal averages: {Object.entries(activeTrend.seasonality.index_by_month).map(([m, index]) => `${new Date(2000, Number(m) - 1).toLocaleString('en', { month: 'short' })} ${index >= 1 ? '+' : ''}${((index - 1) * 100).toFixed(0)}%`).join(' · ')}</Text>}
      </> : <Empty description="There is not enough date coverage to show this trend." />}</Card>}

    {tab === 'Distribution Analysis' && <Row gutter={[20, 20]}>
      <Col xs={24} xl={14}><Card title={<SectionHeading title="Distribution Analysis" note={histogram ? `Observed range: ${formatNumber(histogram.min)} to ${formatNumber(histogram.max)}. Bars count values within each interval.` : 'Shows how numerical values are spread across ranges.'} />}>{histFigure ? <Plot data={histFigure.data} layout={histFigure.layout} config={plotConfig} useResizeHandler style={{ width: '100%', height: 360 }} /> : <Empty description="A numeric distribution is not available." />}</Card></Col>
      <Col xs={24} xl={10}><Card title={<SectionHeading title="Box Plot" note="Summarizes the middle half, overall spread and potential outliers." />}>{boxFigure ? <><Plot data={boxFigure.data} layout={boxFigure.layout} config={plotConfig} useResizeHandler style={{ width: '100%', height: 240 }} /><Text type="secondary">Values beyond the whiskers may be unusually high or low. {box?.outliers?.count || 0} flagged ({box?.outliers?.share_pct || 0}%).</Text></> : <Empty description="No numeric range to show." />}</Card></Col>
      {frequencyFigure && <Col span={24}><Card title={<SectionHeading title="Frequency Distribution" note="Counts how often each category appears in the dataset." />}><Plot data={frequencyFigure.data} layout={frequencyFigure.layout} config={plotConfig} useResizeHandler style={{ width: '100%', height: 350 }} /><Text type="secondary">Top values use non-empty rows. {categorySummary.other_count} other values are grouped together.</Text></Card></Col>}
      {current && <Col span={24}><NumericStats item={current} /></Col>}
    </Row>}

    {tab === 'Correlation Analysis' && <Row gutter={[20, 20]}><Col span={24}><Card title={<SectionHeading title="Correlation Analysis" note="Shows how strongly numerical columns are related and whether they tend to increase or decrease together." />}>
      {correlations?.top_pairs?.length ? correlations.top_pairs.map((pair) => <article className="explore-corr" key={`${pair.a}-${pair.b}`}><strong>{pair.a} and {pair.b} <Tag color={pair.direction === 'positive' ? 'green' : 'volcano'}>{pair.direction}</Tag><span>{pair.strength} · {pair.pearson > 0 ? '+' : ''}{pair.pearson}</span></strong><Text>{pair.text}</Text></article>) : <Empty description="No clear numeric relationships found. We show only patterns with at least 10 rows and a correlation of 0.30 or more." />}</Card></Col></Row>}

    <Card title="Columns in this analysis" className="explore-columns"><Text type="secondary">Names are simplified for readability. IDs and codes are left out of pattern analysis.</Text><div className="column-groups"><section><b>Numbers</b><div>{numeric.map((item) => <Tag.CheckableTag checked={metric === item.column} key={item.column} onChange={() => setMetric(item.column)}>{item.label}</Tag.CheckableTag>)}</div></section><section><b>Categories</b><div>{categorical.map((item) => <Tag.CheckableTag checked={category === item.column} key={item.column} onChange={() => setCategory(item.column)}>{item.label} <small>({item.distinct} values)</small></Tag.CheckableTag>)}</div></section><section><b>Dates</b><div>{(data.dates || []).map((item) => <Tag.CheckableTag checked={date === item.column} key={item.column} onChange={() => setDate(item.column)}>{item.label}</Tag.CheckableTag>)}</div></section></div></Card>
    <div className="explore-footer"><Button onClick={onBack}>Back</Button><Button type="primary" onClick={onNext}>Dashboard</Button></div>
  </div>
}

function NumericStats({ item }) {
  const rows = [['Average', item.mean], ['Middle value', item.median], ['Most common', item.mode], ['Lowest', item.min], ['Highest', item.max], ['Typical variation', item.std]]
  return <Card title={<SectionHeading title="Descriptive Statistics" note={`A summary of ${labelFor(item)}, including typical values, range and missing data.`} />} className="explore-stats"><div className="explore-stat-grid">{rows.map(([label, value]) => <div key={label}><Text type="secondary">{label}</Text><strong>{value == null ? 'Not available' : formatNumber(value)}</strong></div>)}</div>
    <Text type="secondary">{item.missing.toLocaleString()} empty ({item.missing_pct}%) · {item.distinct.toLocaleString()} unique values. {item.skew == null ? 'Not enough values to describe the shape.' : item.skew > 0.5 ? 'A few higher values stretch the distribution to the right.' : item.skew < -0.5 ? 'A few lower values stretch the distribution to the left.' : 'Values are fairly balanced around the middle.'}</Text></Card>
}

function SectionHeading({ title, note }) {
  return <div className="explore-section-heading"><strong>{title}</strong><small>{note}</small></div>
}

function Frequency({ summary }) {
  return <div className="frequency-list">{summary.top.slice(0, 5).map((item) => <div key={item.value}><b>{item.value || '(empty)'}</b><span>{item.count.toLocaleString()} rows · {item.share_pct}%</span></div>)}</div>
}
