import { useState } from 'react'
import { Button, Card, Input, Select, Tag } from 'antd'
import { CheckOutlined, CloseOutlined } from '@ant-design/icons'
import { SEVERITY_COLORS } from '../constants'
import { formatNumber, formatPercent } from '../format'

const RISK_COLORS = { low: 'green', medium: 'orange', high: 'red' }
const STATUS_TAGS = {
  pending: { color: 'default', text: 'Pending' },
  approved: { color: 'green', text: 'Approved' },
  rejected: { color: 'red', text: 'Rejected' },
}

function quote(item) {
  if (typeof item === 'string') return JSON.stringify(item) // quotes make spaces visible
  if (item && typeof item === 'object') return item.display ?? JSON.stringify(item.value ?? item)
  return String(item)
}

function describeGroup(group) {
  const variants = group?.variants ?? group?.values ?? []
  return variants.length ? variants.map(quote).join(', ') : quote(group)
}

function shareText(value) {
  // The share may arrive as a fraction (0.62) or as a percent (62); handle both.
  return formatPercent(value <= 1 ? value * 100 : value, 0)
}

function buildFacts(rec) {
  const s = rec.settings ?? {}
  const has = (key) => s[key] !== undefined && s[key] !== null
  const facts = []

  if (has('preview_value')) {
    const shown = typeof s.preview_value === 'number' ? formatNumber(s.preview_value) : JSON.stringify(s.preview_value)
    facts.push(['Estimated fill value', `about ${shown}`])
  }
  if (rec.action === 'replace_custom' && has('custom_value')) {
    facts.push(['Replacement value', JSON.stringify(s.custom_value)])
  }
  if (has('fill_value')) facts.push(['Text used to fill gaps', JSON.stringify(s.fill_value)])
  if (has('mode_share')) facts.push(['Share of the most common value', shareText(s.mode_share)])
  if (has('skewness')) facts.push(['Skewness', `${formatNumber(s.skewness, 2)} (close to 0 means evenly spread)`])
  if (has('distinct_values')) facts.push(['Distinct values', formatNumber(s.distinct_values, 0)])
  if (has('min_value')) facts.push(['Lowest allowed value', formatNumber(s.min_value)])
  if (has('lower_bound') && has('upper_bound')) {
    facts.push(['Normal range', `${formatNumber(s.lower_bound)} to ${formatNumber(s.upper_bound)}`])
  }
  if (has('count')) facts.push(['Values outside the range', formatNumber(s.count, 0)])
  if (has('flag_column') && rec.action === 'flag') facts.push(['Column that will be added', s.flag_column])
  if (Array.isArray(s.same_rows_as) && s.same_rows_as.length) {
    facts.push(['Same rows also affect', s.same_rows_as.join(', ')])
  }
  if (has('target_type')) {
    const target = s.target_type === 'datetime' ? 'dates' : s.target_type === 'numeric' ? 'numbers' : String(s.target_type)
    facts.push(['Will be converted to', target])
  }
  if (has('non_numeric_values')) facts.push(['Values that are not numbers', formatNumber(s.non_numeric_values, 0)])
  if (Array.isArray(s.values) && s.values.length) facts.push(['Placeholders found', s.values.map(quote).join(', ')])
  if (Array.isArray(s.preview) && s.preview.length) facts.push(['Spellings found', s.preview.map(describeGroup).join('  |  ')])

  return facts
}

export default function RecommendationCard({ rec, busy, onSetStatus, onChangeAction, onSetCustomValue }) {
  const savedCustomValue = rec.settings?.custom_value
  const savedCustomValueText = savedCustomValue == null ? '' : String(savedCustomValue)
  const [customDraft, setCustomDraft] = useState({ id: rec.id, value: savedCustomValueText })
  const customValue = customDraft.id === rec.id ? customDraft.value : savedCustomValueText
  const customValueSaved = Boolean(savedCustomValueText.trim()) && customValue.trim() === savedCustomValueText.trim()
  const options = rec.options ?? []
  const recommended = options.find((option) => option.action === rec.recommended_action)
  const changed = rec.action !== rec.recommended_action
  const approved = rec.status === 'approved'
  const rejected = rec.status === 'rejected'
  const status = STATUS_TAGS[rec.status] ?? STATUS_TAGS.pending
  const facts = buildFacts(rec)

  return (
    <Card className={`rec-card status-${rec.status}`}>
      <div className="rec-head">
        <div className="rec-tags">
          <Tag color={SEVERITY_COLORS[rec.severity]}>Severity: {rec.severity}</Tag>
          <Tag color={RISK_COLORS[rec.risk] ?? 'default'}>Risk: {rec.risk}</Tag>
        </div>
        <Tag color={status.color}>{status.text}</Tag>
      </div>

      <div className="rec-title">{rec.issue}</div>

      <div>
        <div className="rec-label">Suggested fix</div>
        <Select
          style={{ width: '100%' }}
          value={rec.action}
          disabled={busy}
          onChange={(value) => onChangeAction(value)}
          options={options.map((option) => ({
            value: option.action,
            label: option.action === rec.recommended_action ? `${option.label} (recommended)` : option.label,
          }))}
        />
        {rec.action === 'replace_custom' && (
          <div className="rec-custom-value">
            <div className="rec-label">Replacement value</div>
            <div className="rec-custom-value-row">
              <Input
                value={customValue}
                maxLength={255}
                disabled={busy}
                placeholder={rec.settings?.target_type === 'numeric' ? 'For example, 0' : 'Enter a replacement value'}
                onChange={(event) => setCustomDraft({ id: rec.id, value: event.target.value })}
                onPressEnter={() => customValue.trim() && onSetCustomValue(customValue)}
              />
              <Button
                disabled={busy || !customValue.trim() || customValue.trim() === savedCustomValueText.trim()}
                loading={busy}
                onClick={() => onSetCustomValue(customValue)}
              >
                Save value
              </Button>
            </div>
            <div className="rec-note">
              The value is checked against the column type. It replaces only values affected by this issue. Save it
              before approving the fix.
            </div>
          </div>
        )}
        {rec.action === 'keep' && (
          <div className="rec-note">No change will be made to the data. Your decision is simply recorded.</div>
        )}
      </div>

      <div>
        <div className="rec-label">
          {changed && recommended ? `Why we recommended “${recommended.label}”` : 'Why we recommend this'}
        </div>
        <p className="rec-why">{rec.reason}</p>
      </div>

      {facts.length > 0 && (
        <dl className="rec-facts">
          {facts.map(([label, value]) => (
            <div key={label} className="rec-fact">
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}

      <div className="rec-actions">
        <Button
          type={approved ? 'primary' : 'default'}
          icon={<CheckOutlined />}
          loading={busy}
          disabled={busy || (rec.action === 'replace_custom' && !customValueSaved)}
          onClick={() => onSetStatus(approved ? 'pending' : 'approved')}
        >
          {approved ? 'Approved' : 'Approve'}
        </Button>
        <Button
          danger
          type={rejected ? 'primary' : 'default'}
          icon={<CloseOutlined />}
          loading={busy}
          onClick={() => onSetStatus(rejected ? 'pending' : 'rejected')}
        >
          {rejected ? 'Rejected' : 'Reject'}
        </Button>
      </div>
    </Card>
  )
}
