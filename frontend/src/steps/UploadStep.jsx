import { Button, Card, Col, Row, Spin, Table, Tag, Typography, Upload, message } from 'antd'
import { CloseCircleFilled, CloudUploadOutlined } from '@ant-design/icons'
import ColumnDetail from '../components/ColumnDetail'
import KpiCard from '../components/KpiCard'
import { KIND_COLORS } from '../constants'
import { formatNumber, formatPercent } from '../format'

const { Dragger } = Upload
const { Text } = Typography

const MAX_FILE_MB = 20

function renderCell(value) {
  if (value === null || value === undefined) return <span className="muted">empty</span>
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function summarize(column) {
  switch (column.kind) {
    case 'numeric':
      return `${formatNumber(column.min)} to ${formatNumber(column.max)} · average ${formatNumber(column.mean)}`
    case 'datetime':
      return column.stored_as_text
        ? 'Dates stored as text'
        : `${String(column.min).slice(0, 10)} to ${String(column.max).slice(0, 10)}`
    case 'categorical': {
      const top = column.top_values?.[0]
      return top
        ? `${column.unique_count} values · most common ${JSON.stringify(top.value)} (${formatNumber(top.percent, 1)}%)`
        : `${column.unique_count} values`
    }
    case 'boolean':
      return `true ${formatNumber(column.true_count)} · false ${formatNumber(column.false_count)}`
    case 'text':
      return `${formatNumber(column.unique_count)} distinct values`
    default:
      return 'Empty column'
  }
}

export default function UploadStep({ dataset, profile, uploading, onFileSelected, onRemoveDataset, onNext }) {

  const beforeUpload = (file) => {
    if (!/\.(csv|xlsx)$/i.test(file.name)) {
      message.error('Please choose a .csv or .xlsx file.')
      return Upload.LIST_IGNORE
    }
    if (file.size > MAX_FILE_MB * 1024 * 1024) {
      message.error(`The file is larger than ${MAX_FILE_MB} MB.`)
      return Upload.LIST_IGNORE
    }
    return true
  }

  const handleUpload = ({ file, onSuccess, onError }) => {
    onFileSelected(file).then(() => onSuccess?.('ok')).catch((error) => onError?.(error))
  }

  const previewColumns = (dataset?.columns ?? []).map((column) => ({
    title: column.name,
    dataIndex: [column.name],
    key: column.name,
    ellipsis: true,
    render: renderCell,
  }))

  const profileColumns = [
    {
      title: 'Column',
      dataIndex: 'name',
      key: 'name',
      render: (name) => <strong>{name}</strong>,
    },
    {
      title: 'Type',
      key: 'kind',
      width: 200,
      render: (_, column) => (
        <>
          <Tag color={KIND_COLORS[column.kind]}>{column.kind}</Tag>
          {column.stored_as_text && <Tag>stored as text</Tag>}
        </>
      ),
    },
    {
      title: 'Missing',
      key: 'missing',
      width: 160,
      render: (_, column) =>
        column.missing_count > 0 ? (
          <Text type="warning">
            {formatNumber(column.missing_count)} ({formatPercent(column.missing_pct)})
          </Text>
        ) : (
          <span className="muted">none</span>
        ),
    },
    {
      title: 'Distinct values',
      dataIndex: 'unique_count',
      key: 'unique_count',
      width: 150,
      align: 'right',
      render: (value) => formatNumber(value, 0),
    },
    {
      title: 'Summary',
      key: 'summary',
      render: (_, column) => <Text type="secondary">{summarize(column)}</Text>,
    },
  ]

  const totalCells = profile ? profile.n_rows * profile.n_cols : 0
  const columnsWithGaps = profile ? profile.columns.filter((column) => column.missing_count > 0).length : 0

  return (
    <div>
      <div className="upload-zone">
        <Spin spinning={uploading}>
          <Dragger
            accept=".csv,.xlsx"
            multiple={false}
            showUploadList={false}
            disabled={uploading}
            beforeUpload={beforeUpload}
            customRequest={handleUpload}
          >
            {dataset ? (
              <div className="upload-file-display">
                <CloudUploadOutlined className="upload-file-icon" />
                <span className="upload-file-name" title={dataset.name}>{dataset.name}</span>
                <button
                  type="button"
                  className="upload-file-remove"
                  aria-label="Remove selected dataset"
                  title="Remove dataset"
                  onClick={(event) => {
                    event.preventDefault()
                    event.stopPropagation()
                    onRemoveDataset()
                  }}
                >
                  <CloseCircleFilled />
                </button>
              </div>
            ) : (
              <>
                <p className="ant-upload-drag-icon"><CloudUploadOutlined /></p>
                <p className="ant-upload-text">Click or drag a CSV or Excel (.xlsx) file here</p>
                <p className="ant-upload-hint">
                  Up to {MAX_FILE_MB} MB. Your original file is stored untouched; DataPilot only works on a copy.
                </p>
              </>
            )}
          </Dragger>
        </Spin>
      </div>

      {dataset && profile && (
        <>
          <Row gutter={[24, 24]} className="section equal-row">
            <Col xs={12} lg={6}>
              <KpiCard label="Rows" value={profile.n_rows} sub="records in the file" />
            </Col>
            <Col xs={12} lg={6}>
              <KpiCard label="Columns" value={profile.n_cols} sub="fields per record" />
            </Col>
            <Col xs={12} lg={6}>
              <KpiCard
                label="Empty cells"
                value={profile.total_missing_cells}
                sub={`${formatPercent(totalCells ? (profile.total_missing_cells / totalCells) * 100 : 0, 2)} of all cells`}
              />
            </Col>
            <Col xs={12} lg={6}>
              <KpiCard label="Columns with gaps" value={columnsWithGaps} sub={`of ${profile.n_cols} columns`} />
            </Col>
          </Row>

          <Card title="Preview (first 20 rows)" className="section">
            <Table
              size="small"
              columns={previewColumns}
              dataSource={dataset.preview.map((row, index) => ({ ...row, __row: index }))}
              rowKey="__row"
              pagination={false}
              scroll={{ x: 'max-content' }}
            />
          </Card>

          <Card title="What DataPilot found in each column" className="section">
            <Text type="secondary">Click the arrow on a row to see how its values are distributed.</Text>
            <Table
              style={{ marginTop: 12 }}
              size="small"
              columns={profileColumns}
              dataSource={profile.columns}
              rowKey="name"
              pagination={{ pageSize: 12, hideOnSinglePage: true }}
              expandable={{
                expandedRowRender: (column) => <ColumnDetail column={column} />,
                rowExpandable: (column) => column.kind !== 'text' && column.kind !== 'empty',
              }}
            />
          </Card>

          <div className="actions">
            <span />
            <Button type="primary" onClick={onNext}>
              Check data quality →
            </Button>
          </div>
        </>
      )}
    </div>
  )
}
