import { useCallback, useEffect, useRef, useState } from 'react'
import { Button, Card, Col, Empty, Row, Spin, Tag, Typography, message } from 'antd'
import { DownloadOutlined, ReloadOutlined, SyncOutlined } from '@ant-design/icons'
import axios from 'axios'
import Plotly from 'plotly.js-dist-min'
import { downloadBlob, errorMessage, getDashboard } from '../api'
import DashboardChart from '../components/dashboard/DashboardChart'
import DashboardControls from '../components/dashboard/DashboardControls'
import DashboardKpis from '../components/dashboard/DashboardKpis'
import DetectedInfo from '../components/dashboard/DetectedInfo'
import { configKey, dateOnly } from '../components/dashboard/dashboardUtils'
import { dashboardExportHtml } from '../components/dashboard/dashboardExport'
import '../components/dashboard/dashboard.css'
import { formatNumber } from '../format'

const { Text } = Typography
const REFRESH_DELAY_MS = 400
const WIDE_CHARTS = new Set(['line']) // everything else takes half the width

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function DashboardError({ error, onRetry, onReset, onGoToClean }) {
  const { status, message } = error
  let title = 'The dashboard could not be built'
  let body = message
  let action = (
    <Button icon={<ReloadOutlined />} onClick={onRetry}>
      Try again
    </Button>
  )

  if (status === 404) {
    title = 'Dataset not found'
    body = 'This dataset no longer exists. It may have been deleted.'
    action = null
  } else if (status === 409) {
    title = 'Clean the data first'
    body = 'The dashboard is built from the cleaned data, and this dataset has not been cleaned yet.'
    action = <Button type="primary" onClick={onGoToClean}>Go to cleaning</Button>
  } else if (status === 422) {
    title = 'Some selections are not valid'
    action = <Button onClick={onReset}>Reset selections</Button>
  }

  return (
    <Card>
      <div className="centered">
        <Text strong style={{ fontSize: 16 }}>
          {title}
        </Text>
        <Text type="secondary" style={{ maxWidth: 520 }}>
          {body}
        </Text>
        {action}
      </div>
    </Card>
  )
}

export default function DashboardStep({ dataset, onBack, onNext, onGoToClean }) {
  const [config, setConfig] = useState({ filters: {} })
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [saving, setSaving] = useState(false)

  const controllerRef = useRef(null)
  const chartGridRef = useRef(null)
  const sequenceRef = useRef(0)
  const loadedOnce = useRef(false)

  const key = configKey(config)

  const load = useCallback(
    async (requestConfig, sentKey) => {
      controllerRef.current?.abort() // a newer request replaces the old one
      const controller = new AbortController()
      controllerRef.current = controller
      const sequence = ++sequenceRef.current

      setLoading(true)
      setError(null)
      try {
        const result = await getDashboard(dataset.id, requestConfig, controller.signal)
        if (sequence !== sequenceRef.current) return // a newer request has been made meanwhile

        setData(result)
        loadedOnce.current = true

        // Bring the date range and filters in line with what the backend actually applied,
        // unless the user has already changed something since this request was sent.
        const applied = result.applied ?? {}
        const synced = { from: dateOnly(applied.from), to: dateOnly(applied.to) }
        if (isPlainObject(applied.filters)) synced.filters = applied.filters
        setConfig((previous) => {
          if (configKey(previous) !== sentKey) return previous
          const next = { ...previous, ...synced }
          return configKey(next) === sentKey ? previous : next
        })
      } catch (err) {
        if (axios.isCancel(err) || sequence !== sequenceRef.current) return
        loadedOnce.current = true
        setError({ status: err?.response?.status ?? null, message: errorMessage(err) })
      } finally {
        if (sequence === sequenceRef.current) setLoading(false)
      }
    },
    [dataset.id],
  )

  // Refresh whenever the selections change. The timer also collapses React's double start in development.
  useEffect(() => {
    const timer = setTimeout(() => load(config, key), loadedOnce.current ? REFRESH_DELAY_MS : 0)
    return () => clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, load])

  useEffect(() => () => controllerRef.current?.abort(), [])

  const updateConfig = (patch) =>
    setConfig((previous) => ({ ...previous, ...(typeof patch === 'function' ? patch(previous) : patch) }))

  const resetConfig = () => setConfig({ filters: {} })
  const retry = () => load(config, key)

  const saveDashboard = async () => {
    setSaving(true)
    try {
      const chartCards = Array.from(chartGridRef.current?.querySelectorAll('.chart-card') ?? [])
      const chartImages = await Promise.all(chartCards.map(async (card) => {
        const title = card.querySelector('.ant-card-head-title')?.textContent ?? 'Chart'
        const plot = card.querySelector('.js-plotly-plot')
        const footnote = card.querySelector('.chart-footnote')?.textContent ?? ''
        const image = plot ? await Plotly.toImage(plot, { format: 'svg', width: 1200, height: 540 }) : null
        return { title, image, footnote }
      }))
      const html = dashboardExportHtml(data, chartImages)
      const filename = (data.name ?? 'dashboard').replace(/\.[^.]+$/, '').replace(/[^\w.-]+/g, '_')
      downloadBlob(new Blob([html], { type: 'text/html;charset=utf-8' }), `${filename}_dashboard.html`)
      message.success('Dashboard saved.')
    } catch {
      message.error('The dashboard could not be exported. Please try again.')
    } finally {
      setSaving(false)
    }
  }

  // ----- first load -----
  if (!data && !error) {
    return (
      <Card>
        <div className="centered">
          <Spin size="large" />
          <Text type="secondary">Building your dashboard…</Text>
        </div>
      </Card>
    )
  }

  if (!data && error) {
    return <DashboardError error={error} onRetry={retry} onReset={resetConfig} onGoToClean={onGoToClean} />
  }

  // ----- dashboard (the controls always stay available) -----
  const overview = data.overview ?? {}
  const filtered = typeof overview.rows === 'number' && overview.rows !== overview.rows_total
  const charts = data.charts ?? []

  return (
    <div>
      <div className="dash-header">
        <div>
          <Text strong>{data.name ?? dataset.name}</Text>
          <div className="muted small">
            Generated automatically from your cleaned data. Every number is calculated by the backend from the dataset.
          </div>
        </div>
        <div className="dash-header-actions">
          <Button
            icon={<DownloadOutlined />}
            loading={saving}
            disabled={loading || Boolean(error) || data.empty}
            onClick={saveDashboard}
          >
            Save dashboard
          </Button>
          <div className="dash-header-tags">
            <Tag>
              {filtered
                ? `${formatNumber(overview.rows, 0)} of ${formatNumber(overview.rows_total, 0)} rows`
                : `${formatNumber(overview.rows ?? overview.rows_total, 0)} rows`}
            </Tag>
            <Tag>{formatNumber(overview.columns, 0)} columns</Tag>
            {loading && (
              <Tag color="blue" icon={<SyncOutlined spin />}>
                Updating…
              </Tag>
            )}
          </div>
        </div>
      </div>

      <DashboardControls data={data} config={config} onChange={updateConfig} onReset={resetConfig} />

      <div className="section">
        {error ? (
          <DashboardError error={error} onRetry={retry} onReset={resetConfig} onGoToClean={onGoToClean} />
        ) : data.empty ? (
          <Card>
            <Empty description="No rows match your current selection. Widen the date range or remove a filter.">
              <Button type="primary" onClick={resetConfig}>
                Clear all selections
              </Button>
            </Empty>
          </Card>
        ) : (
          <Spin spinning={loading}>
            <DashboardKpis kpis={data.kpis} />

            {charts.length === 0 ? (
              <Card className="section">
                <Empty description="No charts could be generated for this dataset and selection." />
              </Card>
            ) : (
              <Row ref={chartGridRef} gutter={[24, 24]} className="section equal-row dashboard-chart-grid">
                {charts.map((chart, index) => (
                  <Col xs={24} lg={WIDE_CHARTS.has(chart.type) ? 24 : 12} key={chart.id ?? index}>
                    <DashboardChart chart={chart} />
                  </Col>
                ))}
              </Row>
            )}
          </Spin>
        )}
      </div>

      <DetectedInfo detected={data.detected} className="dash-detected" />

      <div className="actions">
        <Button onClick={onBack}>← Back</Button>
        <Button type="primary" onClick={onNext}>
          Continue to Ask →
        </Button>
      </div>
    </div>
  )
}
