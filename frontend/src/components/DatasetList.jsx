import { Button, Popconfirm, Skeleton, Tooltip } from 'antd'
import { DeleteOutlined, FileExcelOutlined, FileTextOutlined, LoadingOutlined } from '@ant-design/icons'
import { RATING_COLORS } from '../constants'
import { formatNumber, formatRelativeTime } from '../format'

function FileIcon({ name }) {
  return /\.xlsx$/i.test(name) ? <FileExcelOutlined /> : <FileTextOutlined />
}

export default function DatasetList({ datasets, loading, activeId, loadingId, deletingId, collapsed, onSelect, onDelete }) {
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
            disabled={missing || deletingId === item.dataset_id}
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

        const deleteButton = (
          <Popconfirm
            title="Delete this dataset?"
            description="This permanently removes the dataset and its saved files."
            okText="Delete"
            okButtonProps={{ danger: true, loading: deletingId === item.dataset_id }}
            cancelText="Cancel"
            onConfirm={() => onDelete(item.dataset_id)}
          >
            <Button
              className="dataset-delete"
              type="text"
              danger
              size="small"
              aria-label={`Delete ${item.name}`}
              title={collapsed ? `Delete ${item.name}` : undefined}
              icon={<DeleteOutlined />}
              loading={deletingId === item.dataset_id}
              onClick={(event) => event.stopPropagation()}
            />
          </Popconfirm>
        )

        if (!collapsed) return <div className="dataset-entry" key={item.dataset_id}>{button}{deleteButton}</div>

        return (
          <div className="dataset-entry collapsed" key={item.dataset_id}>
            <Tooltip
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
            {deleteButton}
          </div>
        )
      })}
    </div>
  )
}
