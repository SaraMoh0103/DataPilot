import { useEffect, useMemo, useRef, useState } from 'react'
import { Alert, Avatar, Button, Empty, Input, Select, Spin, Table, Tabs, Tag, Tooltip, Typography, message } from 'antd'
import { DatabaseOutlined, MessageOutlined, ReloadOutlined, RobotOutlined, SendOutlined, UserOutlined } from '@ant-design/icons'
import { errorMessage, getChatConversations, getChatHistory, sendChatMessage } from '../api'
import PlotlyChart from '../components/PlotlyChart'
import './ChatStep.css'

const { Text } = Typography

function timeLabel(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' }).format(date)
}

function tableEvidence(table) {
  if (!table?.columns || !table?.rows) return null
  const columns = table.columns.map((name, index) => ({
    title: name,
    dataIndex: `value_${index}`,
    key: `column_${index}`,
    ellipsis: true,
    render: (value) => value === null || value === undefined ? <Text type="secondary">—</Text> : String(value),
  }))
  const dataSource = table.rows.map((row, rowIndex) => {
    const values = Object.fromEntries(row.map((value, index) => [`value_${index}`, value]))
    return { key: rowIndex, ...values }
  })
  return (
    <>
      <div className="chat-evidence-meta">
        <Tag icon={<DatabaseOutlined />}>{table.rows.length}{table.truncated ? '+' : ''} rows shown</Tag>
        <Text type="secondary">{table.columns.length} columns</Text>
      </div>
      <Table
        size="small"
        columns={columns}
        dataSource={dataSource}
        pagination={false}
        scroll={{ x: true, y: 360 }}
      />
    </>
  )
}

function EvidencePanel({ selectedMessage, question }) {
  const evidence = selectedMessage?.evidence
  const table = tableEvidence(evidence?.table)
  const chart = evidence?.chart
  const chartTitle = typeof chart?.layout?.title === 'string'
    ? chart.layout.title
    : chart?.layout?.title?.text
  const chartXaxis = chart?.layout?.xaxis || {}
  const axisTitle = chartXaxis.title
  const chartLayout = chart?.layout ? {
    ...chart.layout,
    title: { text: '' },
    margin: { ...chart.layout.margin, b: Math.max(chart.layout.margin?.b || 0, 118) },
    xaxis: {
      ...chartXaxis,
      automargin: true,
      ...(axisTitle ? {
        title: typeof axisTitle === 'string'
          ? { text: axisTitle, standoff: 22 }
          : { ...axisTitle, standoff: Math.max(axisTitle.standoff || 0, 22) },
      } : {}),
    },
  } : undefined
  const sql = evidence?.sql
  const insights = evidence?.insights
  // Older saved answers may contain the former dataset-wide list without relevance metadata.
  const edaInsights = (evidence?.eda_insights || []).filter((item) => Array.isArray(item.columns))
  const hasInsights = Boolean(evidence?.method || insights?.observed?.length || insights?.possible_causes?.length || edaInsights.length)
  const tabs = [
    {
      key: 'table',
      label: 'Table',
      disabled: !table,
      children: table ?? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No table evidence for this answer." />,
    },
    {
      key: 'chart',
      label: 'Chart',
      disabled: !chart?.data?.length,
      children: chart?.data?.length
        ? <div className="chat-evidence-chart">
            {chartTitle && <h3 className="chat-evidence-chart-title">{chartTitle}</h3>}
            <PlotlyChart data={chart.data} layout={chartLayout} height={340} />
          </div>
        : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No chart for this answer." />,
    },
    {
      key: 'sql',
      label: 'SQL',
      disabled: !sql,
      children: sql
        ? <pre className="chat-sql">{sql}</pre>
        : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="This answer did not use a SQL query." />,
    },
    {
      key: 'insights',
      label: 'Insights',
      disabled: !hasInsights,
      children: hasInsights ? (
        <div className="chat-insights">
          {edaInsights.length > 0 && <section><strong>Related dataset findings</strong><ul>{edaInsights.map((item, index) => <li key={`${item.kind}-${index}`}><b>{item.title}:</b> {item.text}</li>)}</ul></section>}
          {evidence.method && <section><strong>How this was answered</strong><p>{evidence.method}</p></section>}
          {insights?.observed?.length > 0 && <section><strong>What the data shows</strong><ul>{insights.observed.map((item, index) => <li key={index}>{item}</li>)}</ul></section>}
          {insights?.possible_causes?.length > 0 && <section><strong>Possible explanations</strong><ul>{insights.possible_causes.map((item, index) => <li key={index}>{item}</li>)}</ul></section>}
          {insights?.limitations?.length > 0 && <section><strong>What the data cannot tell</strong><ul>{insights.limitations.map((item, index) => <li key={index}>{item}</li>)}</ul></section>}
          {insights?.recommendations?.length > 0 && <section><strong>Suggested next steps</strong><ul>{insights.recommendations.map((item, index) => <li key={index}>{typeof item === 'string' ? item : item.text}</li>)}</ul></section>}
        </div>
      ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No additional insights for this answer." />,
    },
  ]
  const noEvidence = !table && !chart?.data?.length && !sql && !hasInsights

  return (
    <aside className="chat-evidence-card">
      <div className="chat-evidence-heading">
        <div className="chat-evidence-title"><DatabaseOutlined /> <strong>Evidence</strong></div>
        <Text type="secondary" className="chat-evidence-question">
          {selectedMessage ? `Answer · ${question || 'Selected response'}` : 'Select an answer to inspect its evidence.'}
        </Text>
      </div>
      {selectedMessage && !noEvidence ? (
        <Tabs key={selectedMessage.id} defaultActiveKey={table ? 'table' : chart?.data?.length ? 'chart' : sql ? 'sql' : 'insights'} items={tabs} />
      ) : selectedMessage ? (
        <div className="chat-evidence-empty"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No calculation evidence is available for this answer." /></div>
      ) : (
        <div className="chat-evidence-empty"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Evidence appears here when you select an answer." /></div>
      )}
    </aside>
  )
}

export default function ChatStep({ dataset }) {
  const [conversations, setConversations] = useState([])
  const [conversationId, setConversationId] = useState(null)
  const [messages, setMessages] = useState([])
  const [selectedId, setSelectedId] = useState(null)
  const [draft, setDraft] = useState('')
  const [loadingHistory, setLoadingHistory] = useState(true)
  const [sending, setSending] = useState(false)
  const [historyError, setHistoryError] = useState('')
  const threadRef = useRef(null)
  const historyRequestRef = useRef(0)
  const localMessageSequenceRef = useRef(0)

  const selectedMessage = useMemo(
    () => messages.find((item) => item.id === selectedId && item.role === 'assistant') ?? null,
    [messages, selectedId],
  )
  const selectedIndex = selectedMessage ? messages.findIndex((item) => item.id === selectedMessage.id) : -1
  const selectedQuestion = selectedIndex > 0 ? messages.slice(0, selectedIndex).reverse().find((item) => item.role === 'user')?.content : ''
  const legacyReadOnly = conversationId === 'legacy'

  useEffect(() => {
    let active = true
    getChatConversations(dataset.id)
      .then((items) => {
        if (active) setConversations(items)
      })
      .catch((error) => {
        if (active) setHistoryError(errorMessage(error))
      })
      .finally(() => {
        if (active) setLoadingHistory(false)
      })
    return () => { active = false }
  }, [dataset.id])

  useEffect(() => {
    const thread = threadRef.current
    if (thread) thread.scrollTo({ top: thread.scrollHeight, behavior: 'smooth' })
  }, [messages, sending])

  const startNewChat = () => {
    historyRequestRef.current += 1
    setConversationId(null)
    setMessages([])
    setSelectedId(null)
    setDraft('')
    setHistoryError('')
  }

  const openConversation = async (id) => {
    const requestId = ++historyRequestRef.current
    setConversationId(id)
    setMessages([])
    setSelectedId(null)
    setHistoryError('')
    setLoadingHistory(true)
    try {
      const history = await getChatHistory(dataset.id, id)
      if (requestId !== historyRequestRef.current) return
      setMessages(history)
      const lastAnswer = [...history].reverse().find((item) => item.role === 'assistant')
      setSelectedId(lastAnswer?.id ?? null)
    } catch (error) {
      if (requestId === historyRequestRef.current) setHistoryError(errorMessage(error))
    } finally {
      if (requestId === historyRequestRef.current) setLoadingHistory(false)
    }
  }

  const submitQuestion = async (question, optimisticId = null) => {
    if (!question || sending || legacyReadOnly) return
    const localId = optimisticId ?? `pending-${++localMessageSequenceRef.current}`
    if (!optimisticId) {
      setMessages((current) => [...current, {
        id: localId,
        role: 'user',
        content: question,
        created_at: new Date().toISOString(),
        pending: true,
      }])
      setDraft('')
    } else {
      setMessages((current) => current.map((item) => item.id === localId
        ? { ...item, pending: true, failed: false, error: null }
        : item))
    }
    setSending(true)
    try {
      const result = await sendChatMessage(dataset.id, question, conversationId)
      const evidence = Object.fromEntries(Object.entries(result).filter(([key]) => !['answer', 'message_id', 'user_message_id', 'conversation_id'].includes(key)))
      const now = new Date().toISOString()
      const assistantId = result.message_id ?? `assistant-${++localMessageSequenceRef.current}`
      const assistantMessage = {
        id: assistantId,
        role: 'assistant', content: result.answer, evidence, created_at: now,
      }
      setConversationId(result.conversation_id)
      setMessages((current) => [
        ...current.map((item) => item.id === localId
          ? { ...item, id: result.user_message_id ?? item.id, pending: false, failed: false, error: null }
          : item),
        assistantMessage,
      ])
      setSelectedId(assistantMessage.id)
      getChatConversations(dataset.id).then(setConversations).catch(() => {})
    } catch (error) {
      const detail = errorMessage(error)
      setMessages((current) => current.map((item) => item.id === localId
        ? { ...item, pending: false, failed: true, error: detail }
        : item))
      message.error(errorMessage(error))
    } finally {
      setSending(false)
    }
  }

  const send = () => {
    const question = draft.trim()
    if (question) submitQuestion(question)
  }

  const retryQuestion = (item) => submitQuestion(item.content, item.id)

  return (
    <div className="chat-workspace">
      <section className="chat-main-card" aria-label="Conversation">
        <header className="chat-thread-header">
          <div className="chat-thread-dataset">
            <Avatar shape="square" icon={<RobotOutlined />} />
            <div>
              <strong>Ask about {dataset.name}</strong>
              <div className="chat-thread-subtitle">
                Cleaned data · {dataset.n_rows?.toLocaleString()} rows · {dataset.n_cols} columns · answers are calculated from your data
              </div>
            </div>
          </div>
          <div className="chat-thread-actions">
            <Select
              className="chat-conversation-select"
              placeholder="Previous chats"
              value={conversationId ?? undefined}
              loading={loadingHistory}
              disabled={sending}
              options={conversations.map((item) => ({ value: item.conversation_id, label: item.title }))}
              onChange={openConversation}
              aria-label="Open a previous chat"
            />
            <Button icon={<MessageOutlined />} onClick={startNewChat} disabled={sending}>New Chat</Button>
          </div>
        </header>

        {historyError && <Alert className="chat-history-error" type="error" showIcon message="Chat history is unavailable" description={historyError} />}
        {legacyReadOnly && (
          <Alert className="chat-history-error" type="info" showIcon message="This is older chat history" description="It can be reviewed here. Start a new chat to ask another question." />
        )}

        <main className="chat-thread" ref={threadRef} aria-live="polite">
          {loadingHistory ? (
            <div className="chat-centered"><Spin /><Text type="secondary">Loading conversations…</Text></div>
          ) : messages.length === 0 ? (
            <div className="chat-welcome">
              <strong>Ask a question about your data.</strong>
            </div>
          ) : messages.map((item) => {
            const user = item.role === 'user'
            const bubble = (
              <div
                className={`chat-message ${user ? 'chat-message-user' : 'chat-message-assistant'}${item.id === selectedId ? ' selected' : ''}`}
                onClick={() => !user && setSelectedId(item.id)}
                onKeyDown={(event) => {
                  if (!user && (event.key === 'Enter' || event.key === ' ')) {
                    event.preventDefault()
                    setSelectedId(item.id)
                  }
                }}
                role={user ? undefined : 'button'}
                tabIndex={user ? undefined : 0}
                aria-label={user ? undefined : 'Select this response to view its evidence'}
              >
                <span className="chat-message-byline">
                  <strong>{user ? 'You' : 'DataPilot'}</strong>
                  <time>{timeLabel(item.created_at)}</time>
                </span>
                <span className="chat-message-content">{item.content}</span>
                {!user && item.evidence && (
                  <span className="chat-evidence-link">
                    <DatabaseOutlined /> Evidence · {[item.evidence.table && 'table', item.evidence.chart && 'chart', item.evidence.sql && 'SQL', item.evidence.insights && 'insights'].filter(Boolean).join(' + ') || 'details'}
                    <span> shown in the panel →</span>
                  </span>
                )}
              </div>
            )
            return (
              <div key={item.id} className={`chat-message-row ${user ? 'user' : 'assistant'}`}>
                {!user && <Avatar className="chat-message-avatar" icon={<RobotOutlined />} />}
                {user ? (
                  <div className="chat-user-stack">
                    {bubble}
                    {item.failed && (
                      <div className="chat-message-failure">
                        <span>{item.error || 'This question was not sent.'}</span>
                        <Button size="small" type="link" icon={<ReloadOutlined />} disabled={sending} onClick={() => retryQuestion(item)}>Retry</Button>
                      </div>
                    )}
                  </div>
                ) : bubble}
                {user && <Avatar className="chat-message-avatar chat-user-avatar" icon={<UserOutlined />} />}
              </div>
            )
          })}
          {sending && (
            <div className="chat-message-row assistant">
              <Avatar className="chat-message-avatar" icon={<RobotOutlined />} />
              <div className="chat-typing"><Spin size="small" /> <span>DataPilot is calculating an answer…</span></div>
            </div>
          )}
        </main>

        <footer className="chat-composer">
          <Input.TextArea
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onPressEnter={(event) => {
              if (!event.shiftKey) {
                event.preventDefault()
                send()
              }
            }}
            placeholder={legacyReadOnly ? 'Start a new chat to ask a question…' : `Ask about ${dataset.name}…`}
            autoSize={{ minRows: 1, maxRows: 4 }}
            disabled={sending || legacyReadOnly}
            aria-label="Your question"
          />
          <Tooltip title="Send question">
            <Button type="primary" icon={<SendOutlined />} aria-label="Send question" onClick={send} disabled={!draft.trim() || sending || legacyReadOnly} loading={sending} />
          </Tooltip>
          <Text type="secondary">Every answer shows the rows and calculations it was based on.</Text>
        </footer>
      </section>

      <EvidencePanel selectedMessage={selectedMessage} question={selectedQuestion} />
    </div>
  )
}
