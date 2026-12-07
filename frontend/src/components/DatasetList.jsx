import { Skeleton, Tooltip } from 'antd'
import { FileExcelOutlined, FileTextOutlined, LoadingOutlined } from '@ant-design/icons'
import { RATING_COLORS } from '../constants'
import { formatNumber, formatRelativeTime } from '../format'

function FileIcon({ name }) {
  return /\.xlsx$/i.test(name) ? <FileExcelOutlined /> : <FileTextOutlined />
}

export default function DatasetList({ datasets, loading, activeId, loadingId, collapsed, onSelect }) {
  if (loading && datasets.length === 0) {
    return (
      <div className="dataset-skeleton">
        <Skeleton active title={false} paragraph={{ rows: 3 }} />
      </div>
    )
  }

  if (datasets.length === 0) {
    return collapsed ? null : (
      <div className="sider-empty">No datasets yet. Upload one and it will appear here, ready to reopen any time.</div>
    )
  }

  return (
    <div className="dataset-list">
      {datasets.map((item) => {
        const active = item.dataset_id === activeId
        const missing = !item.available
        const meta = `${formatNumber(item.n_rows, 0)} rows · ${item.n_cols} cols`
        const badgeColor = RATING_COLORS[item.quality_rating] ?? '#64748b'

        const button = (
          <button
            type="button"
            className={`dataset-item${active ? ' active' : ''}${collapsed ? ' collapsed' : ''}`}
            disabled={missing}
            onClick={() => onSelect(item.dataset_id)}
          >
            <span className="dataset-icon">
              {loadingId === item.dataset_id ? <LoadingOutlined /> : <FileIcon name={item.name} />}
            </span>
            {!collapsed && (
              <span className="dataset-text">
                <span className="dataset-name">{item.name}</span>
                <span className="dataset-meta">{meta}</span>
                <span className="dataset-meta">
                  {missing ? 'File missing' : `Uploaded ${formatRelativeTime(item.created_at)}`}
                </span>
              </span>
            )}
            {!collapsed && item.quality_score !== null && (
              <Tooltip title={`Quality score ${formatNumber(item.quality_score, 1)} / 100`}>
                <span className="dataset-score" style={{ background: badgeColor }}>
                  {formatNumber(item.quality_score, 1)}
                </span>
              </Tooltip>
            )}
          </button>
        )

        if (!collapsed) return <div key={item.dataset_id}>{button}</div>

        return (
          <Tooltip
            key={item.dataset_id}
            placement="right"
            title={
              <div>
                <strong>{item.name}</strong>
                <div>{meta}</div>
                {item.quality_score !== null && <div>Quality {formatNumber(item.quality_score, 1)}</div>}
              </div>
            }
          >
            {button}
          </Tooltip>
        )
      })}
    </div>
  )
}