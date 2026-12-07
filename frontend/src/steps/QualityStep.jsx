import { useCallback, useEffect, useRef, useState } from 'react'
import { Button, Card, Col, Collapse, Empty, Progress, Row, Spin, Table, Tag, Typography } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { errorMessage, getQuality } from '../api'
import ExampleList from '../components/ExampleList'
import KpiCard from '../components/KpiCard'
import PlotlyChart from '../components/PlotlyChart'
import { RATING_COLORS, SEVERITY_COLORS } from '../constants'
import { formatNumber, formatPercent } from '../format'

const { Text, Paragraph } = Typography

const ENGINE_LABELS = { great_expectations: 'Great Expectations', pandas_fallback: 'Pandas (fallback)' }
const SOURCE_LABELS = { great_expectations: 'Great Expectations', pandas_fallback: 'Pandas', pandas: 'Pandas' }

const SUB_SCORES = [
  { key: 'completeness', label: 'Completeness', hint: 'Share of all cells that are filled in.' },
  { key: 'uniqueness', label: 'Uniqueness', hint: 'Share of rows that are not exact copies of another row.' },
  {
    key: 'validity',
    label: 'Validity',
    hint: 'Share of rows without an impossible value (such as a negative price) or a far-out value.',
  },
]

function yesTag(value, color = 'blue') {
  return value ? <Tag color={color}>yes</Tag> : <span className="muted">—</span>
}

// Spells out the rating rule for the score card: a high issue sets it, a medium caps it at Fair, a low at Good.
function ratingReason(issues) {
  const counts = { high: 0, medium: 0, low: 0 }
  for (const issue of issues ?? []) {
    if (counts[issue.severity] !== undefined) counts[issue.severity] += 1
  }
  if (counts.high > 0) {
    return counts.high === 1
      ? '1 high-severity issue sets the rating'
      : `${counts.high} high-severity issues set the rating`
  }
  if (counts.medium > 0) {
    return counts.medium === 1
      ? '1 medium issue keeps the rating at Fair'
      : `${counts.medium} medium issues keep the rating at Fair`
  }
  if (counts.low > 0) {
    return counts.low === 1
      ? '1 low-severity issue keeps the rating at Good'
      : `${counts.low} low-severity issues keep the rating at Good`
  }
  return 'No issues found'
}

function ScoreBar({ label, hint, value }) {
  return (
    <div className="score-row">
      <div className="score-row-head">
        <span className="score-row-title">{label}</span>
        <span className="score-row-value">{formatPercent(value)}</span>
      </div>
      <div className="score-row-hint">{hint}</div>
      <Progress percent={value} showInfo={false} strokeColor="#1f6feb" />
    </div>
  )
}

export default function QualityStep({ dataset, report, onReport, onBack, onNext }) {
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const requested = useRef(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await getQuality(dataset.id)
      onReport(data.report)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [dataset.id, onReport])

  useEffect(() => {
    if (report || requested.current) return
    requested.current = true // StrictMode runs effects twice in development; ask only once
    load()
  }, [report, load])

  if (!report) {
    return (
      <Card>
        {error ? (
          <div className="centered">
            <Text type="danger">{error}</Text>
            <Button icon={<ReloadOutlined />} onClick={load} loading={loading}>
              Try again
            </Button>
          </div>
        ) : (
          <div className="centered">
            <Spin size="large" />
            <Text type="secondary">Running quality checks…</Text>
          </div>
        )}
      </Card>
    )
  }

  const { summary, issues, sub_scores: subScores } = report
  const ratingColor = RATING_COLORS[report.rating] ?? '#1f6feb'
  const share = (count) => formatPercent(summary.n_rows ? (count / summary.n_rows) * 100 : 0)

  const missing = report.checks
    .filter((check) => check.check === 'missing' && check.unexpected_count > 0)
    .sort((a, b) => b.unexpected_percent - a.unexpected_percent)

  const issueColumns = [
    {
      title: 'Severity',
      dataIndex: 'severity',
      key: 'severity',
      width: 110,
      filters: [
        { text: 'High', value: 'high' },
        { text: 'Medium', value: 'medium' },
        { text: 'Low', value: 'low' },
      ],
      onFilter: (value, record) => record.severity === value,
      render: (severity) => <Tag color={SEVERITY_COLORS[severity]}>{severity.toUpperCase()}</Tag>,
    },
    {
      title: 'Issue',
      dataIndex: 'title',
      key: 'title',
      render: (title) => <strong>{title}</strong>,
    },
    {
      title: 'Column',
      dataIndex: 'column',
      key: 'column',
      width: 170,
      render: (column) => (column ? <Tag className="mono">{column}</Tag> : <span className="muted">whole table</span>),
    },
    {
      title: 'Affected',
      key: 'affected',
      width: 150,
      align: 'right',
      render: (_, issue) => `${formatNumber(issue.count)} (${formatPercent(issue.percent)})`,
    },
  ]

  const roleRows = Object.entries(report.column_roles ?? {}).map(([name, role]) => ({ name, ...role }))
  const roleColumns = [
    { title: 'Column', dataIndex: 'name', key: 'name', render: (name) => <strong>{name}</strong> },
    { title: 'Unique key', key: 'is_key', width: 110, render: (_, role) => yesTag(role.is_key) },
    {
      title: 'Identifier or code',
      key: 'is_identifier',
      width: 160,
      render: (_, role) => yesTag(role.is_identifier, 'geekblue'),
    },
    {
      title: 'Never negative',
      key: 'non_negative',
      width: 140,
      render: (_, role) =>
        role.non_negative === 'high' ? (
          <Tag color="green">yes</Tag>
        ) : role.non_negative === 'suspected' ? (
          <Tag color="gold">suspected</Tag>
        ) : (
          <span className="muted">—</span>
        ),
    },
    {
      title: 'Why',
      key: 'reasons',
      render: (_, role) =>
        role.reasons.length ? <Text type="secondary">{role.reasons.join(' ')}</Text> : <span className="muted">—</span>,
    },
  ]

  return (
    <Spin spinning={loading}>
      <Row gutter={[24, 24]} className="equal-row">
        <Col xs={24} lg={8}>
          <Card title="Data quality score">
            <div className="score-card-body">
              <Progress
                type="circle"
                percent={report.score}
                size={150}
                strokeColor={ratingColor}
                format={() => <span className="score-number">{report.score}</span>}
              />
              <Tag color={ratingColor} style={{ fontSize: 14, padding: '2px 14px', margin: 0 }}>
                {report.rating}
              </Tag>
              <Text type="secondary" className="score-reason">
                {ratingReason(issues)}
              </Text>
            </div>
          </Card>
        </Col>

        <Col xs={24} lg={16}>
          <Card title="What the score is made of">
            {SUB_SCORES.map((item) => (
              <ScoreBar key={item.key} label={item.label} hint={item.hint} value={subScores[item.key]} />
            ))}
          </Card>
        </Col>
      </Row>

      <Row gutter={[24, 24]} className="section equal-row">
        <Col xs={12} lg={6}>
          <KpiCard
            label="Issues found"
            value={summary.issue_count}
            sub={
              <>
                <Tag color="red">{summary.issues_by_severity.high} high</Tag>
                <Tag color="orange">{summary.issues_by_severity.medium} medium</Tag>
                <Tag color="blue">{summary.issues_by_severity.low} low</Tag>
              </>
            }
          />
        </Col>
        <Col xs={12} lg={6}>
          <KpiCard
            label="Rows with empty cells"
            value={summary.rows_with_missing}
            sub={`${share(summary.rows_with_missing)} of rows`}
            tooltip="Rows where at least one cell is empty."
          />
        </Col>
        <Col xs={12} lg={6}>
          <KpiCard
            label="Duplicate rows"
            value={summary.duplicate_rows}
            sub={`${share(summary.duplicate_rows)} of rows`}
            tooltip="Extra copies of rows that already appear elsewhere. Keeping one copy of each would remove this many rows."
          />
        </Col>
        <Col xs={12} lg={6}>
          <KpiCard
            label="Rows with invalid values"
            value={summary.rows_with_invalid_or_extreme_values}
            sub={`${share(summary.rows_with_invalid_or_extreme_values)} of rows`}
            tooltip="Rows with an impossible value (for example a negative price) or a value far outside the normal range."
          />
        </Col>
      </Row>

      <Card title="Issues found" className="section">
        {issues.length === 0 ? (
          <Empty description="No issues found. Your data looks clean." />
        ) : (
          <>
            <Text type="secondary">Click the arrow on a row for the explanation and examples.</Text>
            <Table
              style={{ marginTop: 12 }}
              size="middle"
              columns={issueColumns}
              dataSource={issues}
              rowKey="id"
              pagination={{ pageSize: 10, hideOnSinglePage: true }}
              expandable={{
                expandedRowRender: (issue) => (
                  <div>
                    <Paragraph>{issue.detail}</Paragraph>
                    <ExampleList examples={issue.examples} />
                    <div className="small muted" style={{ marginTop: 8 }}>
                      Found by {SOURCE_LABELS[issue.source] ?? issue.source}
                    </div>
                  </div>
                ),
              }}
            />
          </>
        )}
      </Card>

      <Card title="Missing values by column" className="section">
        {missing.length === 0 ? (
          <Empty description="No missing values." />
        ) : (
          <PlotlyChart
            height={Math.max(240, 90 + missing.length * 36)}
            data={[
              {
                type: 'bar',
                orientation: 'h',
                x: missing.map((check) => check.unexpected_percent),
                y: missing.map((check) => check.column),
                text: missing.map((check) => `${formatNumber(check.unexpected_count)} rows`),
                textposition: 'outside',
                marker: { color: '#fa8c16' },
                hovertemplate: '%{y}<br>%{x:.1f}% of rows (%{text})<extra></extra>',
              },
            ]}
            layout={{
              margin: { l: 140, r: 70, t: 10, b: 50 },
              xaxis: {
                title: { text: '% of rows with an empty cell' },
                range: [0, Math.max(...missing.map((check) => check.unexpected_percent)) * 1.25],
              },
              yaxis: { type: 'category', autorange: 'reversed', automargin: true },
            }}
          />
        )}
      </Card>

      <Collapse
        className="section"
        items={[
          {
            key: 'score',
            label: 'How the score is calculated',
            children: (
              <div>
                <Paragraph>
                  <strong>Score = 100 × (0.4 × Completeness + 0.3 × Uniqueness + 0.3 × Validity)</strong>
                </Paragraph>
                <Paragraph type="secondary">
                  Completeness counts empty cells. Uniqueness counts exact duplicate rows. Validity counts rows with an
                  impossible value (such as a negative price) or a value far outside the normal range (more than 3 × the
                  interquartile range). Ordinary unusual values are listed but never lower the score or get deleted,
                  because an unusual value can be a genuine transaction.
                </Paragraph>
                <Paragraph type="secondary" style={{ marginBottom: 0 }}>
                  The rating also looks at the issues: any high-severity issue means "Needs attention", any medium issue
                  means "Fair", and any low issue means "Good". Dirty data can therefore never be called "Excellent".
                </Paragraph>
              </div>
            ),
          },
          {
            key: 'roles',
            label: 'How DataPilot understood each column',
            children: (
              <Table
                size="small"
                columns={roleColumns}
                dataSource={roleRows}
                rowKey="name"
                pagination={false}
                scroll={{ x: 'max-content' }}
              />
            ),
          },
        ]}
      />

      <div className="actions">
        <Button onClick={onBack}>← Back</Button>
        <div className="actions-right">
          <Button icon={<ReloadOutlined />} onClick={load}>
            Re-run checks
          </Button>
          <Button type="primary" onClick={onNext}>
            Continue to cleaning →
          </Button>
        </div>
      </div>

      <div className="footer-note">
        Checks ran with {ENGINE_LABELS[report.engine.validation] ?? report.engine.validation} in {report.engine.total_ms} ms.
      </div>
    </Spin>
  )
}