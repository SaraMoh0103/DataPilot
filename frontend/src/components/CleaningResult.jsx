import { Button, Card, Col, Empty, Row, Table, Tag, Typography } from 'antd'
import { DownloadOutlined } from '@ant-design/icons'
import Notice from './Notice'
import KpiCard from './KpiCard'
import { RATING_COLORS, SEVERITY_COLORS } from '../constants'
import { formatNumber } from '../format'

const { Text } = Typography

// better: which direction is an improvement (null = neither, just informational)
const METRICS = [
  { label: 'Quality score', get: (s) => s.score, better: 'higher', decimals: 1 },
  { label: 'Completeness', get: (s) => s.sub_scores?.completeness, better: 'higher', decimals: 1, suffix: '%' },
  { label: 'Uniqueness', get: (s) => s.sub_scores?.uniqueness, better: 'higher', decimals: 1, suffix: '%' },
  { label: 'Validity', get: (s) => s.sub_scores?.validity, better: 'higher', decimals: 1, suffix: '%' },
  { label: 'Rows', get: (s) => s.rows, better: null, decimals: 0 },
  { label: 'Columns', get: (s) => s.columns, better: null, decimals: 0 },
  { label: 'Empty cells', get: (s) => s.missing_cells, better: 'lower', decimals: 0 },
  { label: 'Duplicate rows', get: (s) => s.duplicate_rows, better: 'lower', decimals: 0 },
  { label: 'Rows with invalid values', get: (s) => s.rows_with_invalid_or_extreme_values, better: 'lower', decimals: 0 },
  { label: 'Issues found', get: (s) => s.issue_count, better: 'lower', decimals: 0 },
]

const isNumber = (value) => typeof value === 'number' && !Number.isNaN(value)

function Value({ value, decimals, suffix = '' }) {
  return isNumber(value) ? <span>{formatNumber(value, decimals)}{suffix}</span> : <span className="muted">—</span>
}

function Change({ row }) {
  if (!isNumber(row.before) || !isNumber(row.after)) return <span className="muted">—</span>
  const delta = Math.round((row.after - row.before) * 100) / 100
  if (delta === 0) return <span className="muted">no change</span>
  const text = `${delta > 0 ? '+' : '−'}${formatNumber(Math.abs(delta), row.decimals)}${row.suffix ?? ''}`
  if (row.better === null) return <Text type="secondary">{text}</Text>
  const improved = row.better === 'higher' ? delta > 0 : delta < 0
  return <Text type={improved ? 'success' : 'danger'}>{text}</Text>
}

export default function CleaningResult({ result, history, stale, downloading, onDownload }) {
  const before = result?.before ?? history?.before ?? null
  const after = result?.after ?? history?.after ?? null
  const steps = (result?.applied ?? history?.operations ?? []).map((item, index) => ({ key: index, ...item }))
  const skipped = result?.skipped ?? []
  const leftAsIs = result?.left_as_is ?? []
  const remaining = result?.remaining_issues ?? []
  const hasDetails = steps.some((step) => step.detail)

  const metricRows =
    before && after
      ? METRICS.map((metric) => ({
          key: metric.label,
          ...metric,
          before: metric.get(before),
          after: metric.get(after),
        })).filter((row) => isNumber(row.before) || isNumber(row.after))
      : []

  const metricColumns = [
    { title: 'Measure', dataIndex: 'label', key: 'label', render: (label) => <strong>{label}</strong> },
    {
      title: 'Before',
      key: 'before',
      align: 'right',
      width: 140,
      render: (_, row) => <Value value={row.before} decimals={row.decimals} suffix={row.suffix} />,
    },
    {
      title: 'After',
      key: 'after',
      align: 'right',
      width: 140,
      render: (_, row) => <Value value={row.after} decimals={row.decimals} suffix={row.suffix} />,
    },
    { title: 'Change', key: 'change', align: 'right', width: 140, render: (_, row) => <Change row={row} /> },
  ]

  const stepColumns = [
    { title: 'Step', dataIndex: 'step', key: 'step', width: 70 },
    { title: 'What was done', dataIndex: 'label', key: 'label', render: (label) => <strong>{label}</strong> },
    {
      title: 'Column',
      dataIndex: 'column',
      key: 'column',
      width: 170,
      render: (column) => (column ? <Tag className="mono">{column}</Tag> : <span className="muted">whole table</span>),
    },
    {
      title: 'Rows changed',
      dataIndex: 'rows_affected',
      key: 'rows_affected',
      width: 130,
      align: 'right',
      render: (value) => (isNumber(value) ? formatNumber(value, 0) : <span className="muted">—</span>),
    },
    ...(hasDetails
      ? [
          {
            title: 'Details',
            key: 'detail',
            render: (_, step) => (
              <div>
                {step.detail}
                {isNumber(step.empty_before) && isNumber(step.empty_after) && (
                  <div className="small muted">
                    empty cells: {formatNumber(step.empty_before, 0)} → {formatNumber(step.empty_after, 0)}
                  </div>
                )}
              </div>
            ),
          },
        ]
      : []),
  ]

  return (
    <div>
      {stale && (
        <Notice tone="warning" title="Your decisions changed after the last cleaning run.">
          Apply cleaning again to update this result and the downloads.
        </Notice>
      )}
      {!result && (
        <Notice tone="info" title="Showing the saved summary of the last cleaning run.">
          Apply cleaning again to see every step in detail.
        </Notice>
      )}

      {before && after && (
        <Row gutter={[24, 24]} className="equal-row">
          <Col xs={12} lg={6}>
            <KpiCard
              label="Quality score"
              value={formatNumber(after.score, 1)}
              sub={
                <>
                  <Tag color={RATING_COLORS[after.rating]}>{after.rating}</Tag>
                  <span>was {formatNumber(before.score, 1)}</span>
                </>
              }
            />
          </Col>
          <Col xs={12} lg={6}>
            <KpiCard label="Rows" value={after.rows} sub={`was ${formatNumber(before.rows, 0)}`} />
          </Col>
          <Col xs={12} lg={6}>
            <KpiCard label="Empty cells" value={after.missing_cells} sub={`was ${formatNumber(before.missing_cells, 0)}`} />
          </Col>
          <Col xs={12} lg={6}>
            <KpiCard label="Issues found" value={after.issue_count} sub={`was ${formatNumber(before.issue_count, 0)}`} />
          </Col>
        </Row>
      )}

      <Card title="Before and after" className="section">
        {metricRows.length === 0 ? (
          <Empty description="No before/after numbers are available yet." />
        ) : (
          <Table size="middle" columns={metricColumns} dataSource={metricRows} pagination={false} />
        )}
      </Card>

      <Card title="What was changed" className="section">
        {steps.length === 0 ? (
          <Empty description="No changes were applied. The cleaned data is identical to the original." />
        ) : (
          <Table
            size="middle"
            columns={stepColumns}
            dataSource={steps}
            pagination={false}
            scroll={{ x: 'max-content' }}
          />
        )}
      </Card>

      {skipped.length > 0 && (
        <div className="section">
          <Notice tone="warning" title={`${skipped.length} approved ${skipped.length === 1 ? 'fix' : 'fixes'} did not run`}>
            <ul>
              {skipped.map((item, index) => (
                <li key={item.recommendation_id ?? index}>
                  <strong>{item.label}</strong>
                  {item.column ? <> on <span className="mono">{item.column}</span></> : null}: {item.reason}
                </li>
              ))}
            </ul>
          </Notice>
        </div>
      )}

      {remaining.length > 0 && (
        <Card title="Still flagged after cleaning" className="section">
          <Text type="secondary">
            These were kept on purpose or still need your review. Unusual values are never deleted automatically.
          </Text>
          <div className="remaining-list">
            {remaining.map((issue) => (
              <div key={issue.id} className="remaining-item">
                <Tag color={SEVERITY_COLORS[issue.severity]}>{String(issue.severity).toUpperCase()}</Tag>
                <span>{issue.title}</span>
              </div>
            ))}
          </div>
        </Card>
      )}

      {leftAsIs.length > 0 && (
        <div className="section">
          <Notice tone="info" title={`${leftAsIs.length} ${leftAsIs.length === 1 ? 'item was' : 'items were'} left as is`}>
            <ul>
              {leftAsIs.map((item, index) => (
                <li key={item.recommendation_id ?? index}>
                  {item.label}
                  {item.column ? <> (<span className="mono">{item.column}</span>)</> : null}
                </li>
              ))}
            </ul>
          </Notice>
        </div>
      )}

      <Card title="Download the cleaned data" className="section">
        <div className="download-row">
          <Text type="secondary">
            CSV opens correctly in Excel, including Arabic text. Your original file is never changed.
          </Text>
          <div className="download-buttons">
            <Button icon={<DownloadOutlined />} loading={downloading === 'csv'} onClick={() => onDownload('csv')}>
              Download CSV
            </Button>
            <Button icon={<DownloadOutlined />} loading={downloading === 'xlsx'} onClick={() => onDownload('xlsx')}>
              Download Excel
            </Button>
          </div>
        </div>
      </Card>
    </div>
  )
}