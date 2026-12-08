import { Col, Row } from 'antd'
import KpiCard from '../KpiCard'
import { formatNumber } from '../../format'
import { formatKpi } from './dashboardUtils'

export default function DashboardKpis({ kpis }) {
  if (!kpis || kpis.length === 0) return null

  return (
    <Row gutter={[24, 24]} className="equal-row">
      {kpis.map((kpi, index) => {
        const { text, numeric, tone } = formatKpi(kpi)
        const classes = [numeric ? '' : 'kpi-text', tone ? `kpi-${tone}` : ''].filter(Boolean).join(' ')
        const sub =
          kpi.detail ?? (typeof kpi.metric_value === 'number' ? formatNumber(kpi.metric_value, 2) : undefined)

        return (
          <Col xs={12} lg={6} key={kpi.id ?? index}>
            <KpiCard label={kpi.label} value={<span className={classes} title={text}>{text}</span>} sub={sub} />
          </Col>
        )
      })}
    </Row>
  )
}