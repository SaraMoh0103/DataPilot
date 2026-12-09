import { useCallback, useEffect, useRef, useState } from 'react'
import { Button, Card, Col, Collapse, Empty, Modal, Progress, Row, Spin, Tabs, Tag, Tooltip, Typography, message } from 'antd'
import { DownloadOutlined, ReloadOutlined, ThunderboltOutlined } from '@ant-design/icons'
import {
  downloadCleaned,
  downloadReport,
  errorMessage,
  getCleaningHistory,
  getRecommendations,
  runCleaning,
  updateRecommendation,
} from '../api'
import CleaningResult from '../components/CleaningResult'
import RecommendationCard from '../components/RecommendationCard'
import './CleanStep.css'

const { Text } = Typography

export default function CleanStep({ dataset, result, onCleaned, onBack, onNext }) {
  const [recs, setRecs] = useState(null)
  const [skippedIssues, setSkippedIssues] = useState([])
  const [history, setHistory] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState({})
  const [applying, setApplying] = useState(false)
  const [downloading, setDownloading] = useState(null)
  const [reportDownloading, setReportDownloading] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [activeTab, setActiveTab] = useState(result ? 'result' : 'review')
  const requested = useRef(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [recData, historyData] = await Promise.all([
        getRecommendations(dataset.id),
        getCleaningHistory(dataset.id),
      ])
      setRecs(recData.recommendations)
      setSkippedIssues(recData.skipped ?? [])
      setHistory(historyData)
      if (historyData.cleaned) setActiveTab('result')
    } catch (err) {
      setError({ message: errorMessage(err), needsQuality: err?.response?.status === 409 })
    } finally {
      setLoading(false)
    }
  }, [dataset.id])

  useEffect(() => {
    if (requested.current) return
    requested.current = true // StrictMode runs effects twice in development; ask only once
    load()
  }, [load])

  const hasResult = Boolean(result) || Boolean(history?.cleaned)

  // ----- decisions -----
  const decide = async (rec, changes) => {
    setBusy((current) => ({ ...current, [rec.id]: true }))
    try {
      const updated = await updateRecommendation(rec.id, changes)
      setRecs((list) => list.map((item) => (item.id === rec.id ? updated : item)))
      if (hasResult) setDirty(true)
    } catch (err) {
      message.error(errorMessage(err))
      if (err?.response?.status === 404) load() // pending ids change when the list is rebuilt
    } finally {
      setBusy((current) => {
        const next = { ...current }
        delete next[rec.id]
        return next
      })
    }
  }

  // ----- applying -----
  const apply = async () => {
    setApplying(true)
    try {
      const data = await runCleaning(dataset.id)
      onCleaned(data)
      setDirty(false)
      try {
        setHistory(await getCleaningHistory(dataset.id))
      } catch {
        // the result itself is already available; history is only needed after a reload
      }
      message.success('Cleaning applied.')
      setActiveTab('result')
    } catch (err) {
      message.error(errorMessage(err))
    } finally {
      setApplying(false)
    }
  }

  const confirmAndApply = () => {
    const approved = recs.filter((rec) => rec.status === 'approved')
    const pending = recs.filter((rec) => rec.status === 'pending')

    if (recs.length > 0 && approved.length === 0) {
      Modal.confirm({
        title: 'Nothing is approved yet',
        content: 'No changes will be made: the cleaned data will be identical to the original. Continue anyway?',
        okText: 'Continue without changes',
        onOk: apply,
      })
    } else if (pending.length > 0) {
      Modal.confirm({
        title: `${pending.length} ${pending.length === 1 ? 'suggestion is' : 'suggestions are'} still pending`,
        content: `Pending suggestions are not applied. Apply only the ${approved.length} approved ${approved.length === 1 ? 'one' : 'ones'}?`,
        okText: 'Apply approved only',
        onOk: apply,
      })
    } else {
      apply()
    }
  }

  const download = async (format) => {
    setDownloading(format)
    try {
      const stem = dataset.name.replace(/\.[^.]+$/, '')
      await downloadCleaned(dataset.id, format, `${stem}_cleaned.${format}`)
    } catch (err) {
      message.error(errorMessage(err))
    } finally {
      setDownloading(null)
    }
  }

  const downloadWorkbook = async () => {
    setReportDownloading(true)
    try {
      const stem = dataset.name.replace(/\.[^.]+$/, '')
      await downloadReport(dataset.id, `${stem}_report.xlsx`)
    } catch (err) {
      message.error(errorMessage(err))
    } finally {
      setReportDownloading(false)
    }
  }

  // ----- loading and error states -----
  if (!recs) {
    return (
      <Card>
        {error ? (
          <div className="centered">
            <Text type="danger">{error.message}</Text>
            {error.needsQuality ? (
              <Button onClick={onBack}>← Go to the quality check</Button>
            ) : (
              <Button icon={<ReloadOutlined />} onClick={load} loading={loading}>
                Try again
              </Button>
            )}
          </div>
        ) : (
          <div className="centered">
            <Spin size="large" />
            <Text type="secondary">Preparing suggestions… the first time this can take a few seconds.</Text>
          </div>
        )}
      </Card>
    )
  }

  const approved = recs.filter((rec) => rec.status === 'approved')
  const rejected = recs.filter((rec) => rec.status === 'rejected')
  const pending = recs.filter((rec) => rec.status === 'pending')
  const willChange = approved.filter((rec) => rec.action !== 'keep').length
  const anyBusy = Object.keys(busy).length > 0
  const decided = approved.length + rejected.length

  const reviewTab = (
    <Row gutter={[24, 24]} className="clean-layout">
      <Col xs={24} lg={16}>
        {recs.length === 0 ? (
          <Card>
            <Empty description="No fixes are needed. DataPilot found nothing it can fix automatically." />
          </Card>
        ) : (
          <div className="rec-list">
            {recs.map((rec) => (
              <RecommendationCard
                key={rec.id}
                rec={rec}
                busy={Boolean(busy[rec.id])}
                onSetStatus={(status) => decide(rec, { status, action: rec.action })}
                onChangeAction={(action) => decide(rec, { status: rec.status, action })}
                onSetCustomValue={(custom_value) => decide(rec, { status: rec.status, action: rec.action, custom_value })}
              />
            ))}
          </div>
        )}

        {skippedIssues.length > 0 && (
          <Collapse
            className="section"
            items={[
              {
                key: 'skipped',
                label: `Issues with no suggested fix (${skippedIssues.length})`,
                children: (
                  <ul className="skipped-list">
                    {skippedIssues.map((item, index) => (
                      <li key={item.issue_id ?? index}>
                        {item.column && <Tag className="mono">{item.column}</Tag>}
                        <Text type="secondary">{item.reason}</Text>
                      </li>
                    ))}
                  </ul>
                ),
              },
            ]}
          />
        )}
      </Col>

      <Col xs={24} lg={8}>
        <Card title="Your decisions" className="decision-panel">
          <Progress
            percent={recs.length ? Math.round((decided / recs.length) * 100) : 100}
            showInfo={false}
            strokeColor="#1f6feb"
          />
          <div className="decision-caption">
            {decided} of {recs.length} suggestions decided
          </div>

          <div className="decision-count">
            <span>
              <span className="dot dot-approved" /> Approved
            </span>
            <strong>{approved.length}</strong>
          </div>
          <div className="decision-count">
            <span>
              <span className="dot dot-rejected" /> Rejected
            </span>
            <strong>{rejected.length}</strong>
          </div>
          <div className="decision-count">
            <span>
              <span className="dot dot-pending" /> Pending
            </span>
            <strong>{pending.length}</strong>
          </div>

          <div className="decision-note">
            {recs.length === 0
              ? 'Nothing to fix. You can continue with the original data.'
              : `${willChange} approved ${willChange === 1 ? 'fix' : 'fixes'} will change your data.${
                  pending.length > 0 ? ` ${pending.length} pending ${pending.length === 1 ? 'suggestion is' : 'suggestions are'} not applied.` : ''
                }`}
          </div>

          <Button
            type="primary"
            block
            icon={<ThunderboltOutlined />}
            loading={applying}
            disabled={anyBusy}
            onClick={confirmAndApply}
          >
            {recs.length === 0 ? 'Continue with the original data' : 'Apply cleaning'}
          </Button>
          <div className="decision-hint">Only approved fixes change your data. Your original file is never modified.</div>
        </Card>
      </Col>
    </Row>
  )

  return (
    <div>
      <div className="clean-report-toolbar">
        <Text type="secondary">Download a workbook with quality, cleaning history and EDA results.</Text>
        <Tooltip title={hasResult ? '' : 'Apply cleaning first to create the report.'}>
          <Button icon={<DownloadOutlined />} loading={reportDownloading} disabled={!hasResult} onClick={downloadWorkbook}>
            Download report
          </Button>
        </Tooltip>
      </div>
      <Tabs
        className="clean-tabs"
        activeKey={activeTab}
        onChange={setActiveTab}
        items={[
          { key: 'review', label: '1. Review suggestions', children: reviewTab },
          {
            key: 'result',
            label: '2. Result',
            disabled: !hasResult,
            children: hasResult ? (
              <CleaningResult
                result={result}
                history={history}
                stale={dirty}
                downloading={downloading}
                onDownload={download}
              />
            ) : null,
          },
        ]}
      />

      <div className="actions">
        <Button onClick={onBack}>← Back</Button>
        {activeTab === 'result' && hasResult ? (
          <div className="actions-right">
            <Button onClick={() => setActiveTab('review')}>Review decisions</Button>
            <Button type="primary" onClick={onNext}>
              Continue →
            </Button>
          </div>
        ) : (
          <span />
        )}
      </div>
    </div>
  )
}
