import { Collapse, Descriptions, Tag, Typography } from 'antd'
import { AGG_LABELS, SOURCE_LABELS, labelOf } from './dashboardUtils'

const { Text } = Typography

export default function DetectedInfo({ detected, className = 'section' }) {
  if (!detected) return null
  const metric = detected.metric
  const dimensions = detected.dimensions ?? []

  const items = [
    {
      key: 'metric',
      label: 'Main metric',
      span: 2,
      children: metric ? (
        <div>
          <strong>{metric.label ?? metric.column}</strong>
          {metric.aggregation && <Tag style={{ marginLeft: 8 }}>{AGG_LABELS[metric.aggregation] ?? metric.aggregation}</Tag>}
          {metric.source && <Tag color="blue">{SOURCE_LABELS[metric.source] ?? metric.source}</Tag>}
          {metric.reason && (
            <div>
              <Text type="secondary">Why: {metric.reason}</Text>
            </div>
          )}
        </div>
      ) : (
        <Text type="secondary">No numeric column was found, so records are counted.</Text>
      ),
    },
    {
      key: 'date',
      label: 'Time axis',
      children: detected.date ? (
        <span>
          {labelOf(detected.date)}
          {detected.granularity && <Tag style={{ marginLeft: 8 }}>by {detected.granularity}</Tag>}
        </span>
      ) : (
        <Text type="secondary">No date column</Text>
      ),
    },
    {
      key: 'entity',
      label: 'Entity',
      children: detected.entity ? labelOf(detected.entity) : <Text type="secondary">None detected</Text>,
    },
    {
      key: 'order',
      label: 'Record identifier',
      children: detected.order_key ? labelOf(detected.order_key) : <Text type="secondary">None detected</Text>,
    },
    {
      key: 'dimensions',
      label: 'Categories used for comparison',
      span: 2,
      children:
        dimensions.length > 0 ? (
          dimensions.map((dimension, index) => <Tag key={labelOf(dimension) || index}>{labelOf(dimension)}</Tag>)
        ) : (
          <Text type="secondary">None</Text>
        ),
    },
  ]

  return (
    <Collapse
      className={className}
      items={[
        {
          key: 'detected',
          label: 'How DataPilot read your data',
          children: <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} items={items} />,
        },
      ]}
    />
  )
}
