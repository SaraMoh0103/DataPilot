import { Card, Tooltip } from 'antd'
import { InfoCircleOutlined } from '@ant-design/icons'
import { formatNumber } from '../format'

export default function KpiCard({ label, value, sub, tooltip }) {
  return (
    <Card className="kpi-card">
      <div className="kpi-label">
        <span>{label}</span>
        {tooltip && (
          <Tooltip title={tooltip}>
            <InfoCircleOutlined />
          </Tooltip>
        )}
      </div>
      <div className="kpi-value">{typeof value === 'number' ? formatNumber(value, 0) : value}</div>
      <div className="kpi-sub">{sub ?? '\u00A0'}</div>
    </Card>
  )
}