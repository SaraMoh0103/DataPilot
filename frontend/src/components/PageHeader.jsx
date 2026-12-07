import { DatabaseOutlined } from '@ant-design/icons'
import { formatNumber } from '../format'

export default function PageHeader({ title, subtitle, dataset }) {
  return (
    <div className="page-header">
      <div>
        <h2>{title}</h2>
        <p>{subtitle}</p>
      </div>
      {dataset && (
        <div className="page-header-chip">
          <DatabaseOutlined />
          <strong>{dataset.name}</strong>
          <span>
            {formatNumber(dataset.n_rows, 0)} rows · {dataset.n_cols} columns
          </span>
        </div>
      )}
    </div>
  )
}