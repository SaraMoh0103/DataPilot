import { Table, Tag } from 'antd'
import { formatNumber } from '../format'

export default function ExampleList({ examples }) {
  if (!examples || examples.length === 0) return null

  // Whole rows (used for duplicate rows): show a small table.
  if (typeof examples[0] === 'object' && examples[0] !== null) {
    const keys = Object.keys(examples[0])
    const columns = keys.map((key) => ({
      title: key,
      dataIndex: [key], // an array avoids treating dots in column names as paths
      key,
      render: (value) => (value === null ? <span className="muted">empty</span> : String(value)),
    }))
    return (
      <Table
        size="small"
        pagination={false}
        columns={columns}
        dataSource={examples.map((row, index) => ({ ...row, __row: index }))}
        rowKey="__row"
        scroll={{ x: 'max-content' }}
      />
    )
  }

  // Single values: show chips.
  return (
    <div>
      {examples.map((example, index) => (
        <Tag key={index} className="mono">
          {typeof example === 'number' ? formatNumber(example) : String(example)}
        </Tag>
      ))}
    </div>
  )
}