import { Button, Card, DatePicker, Select, Typography } from 'antd'
import dayjs from 'dayjs'
import { formatNumber } from '../../format'
import {
  AGG_LABELS,
  hasSelections,
  labelOf,
  normalizeAggregations,
  normalizeDates,
  normalizeMetrics,
} from './dashboardUtils'

const { RangePicker } = DatePicker
const { Text } = Typography
const DATE_FORMAT = 'YYYY-MM-DD'

function Field({ label, hint, wide, children }) {
  return (
    <div className={`dash-field${wide ? ' dash-field-wide' : ''}`}>
      <div className="dash-field-label">{label}</div>
      {children}
      {hint && <div className="dash-field-hint">{hint}</div>}
    </div>
  )
}

export default function DashboardControls({ data, config, onChange, onReset }) {
  const metrics = normalizeMetrics(data.options)
  const dates = normalizeDates(data.options)
  const aggregations = normalizeAggregations(data.options)
  const dateInfo = data.filters?.date ?? null
  const dimensions = data.filters?.dimensions ?? []
  const detected = data.detected ?? {}

  const autoAgg = detected.metric?.aggregation
  const aggOptions = [
    { value: 'auto', label: `Automatic${autoAgg ? ` (${AGG_LABELS[autoAgg] ?? autoAgg})` : ''}` },
    ...aggregations,
  ]

  const minDate = dateInfo?.min ? dayjs(dateInfo.min) : null
  const maxDate = dateInfo?.max ? dayjs(dateInfo.max) : null
  const rangeValue = [config.from ? dayjs(config.from) : null, config.to ? dayjs(config.to) : null]

  return (
    <Card
      title="Controls"
      extra={
        <Button size="small" onClick={onReset} disabled={!hasSelections(config)}>
          Reset all
        </Button>
      }
    >
      <div className="dash-controls">
        <Field label="Metric" hint={metrics.length === 0 ? 'No numeric column was found, so records are counted.' : null}>
          {metrics.length > 0 ? (
            <Select
              style={{ width: '100%' }}
              value={config.metric ?? detected.metric?.column}
              options={metrics}
              onChange={(value) => onChange({ metric: value })}
            />
          ) : (
            <Text type="secondary">Record count</Text>
          )}
        </Field>

        <Field label="Aggregation">
          <Select
            style={{ width: '100%' }}
            disabled={metrics.length === 0}
            value={config.agg ?? 'auto'}
            options={aggOptions}
            onChange={(value) => onChange({ agg: value === 'auto' ? undefined : value })}
          />
        </Field>

        <Field label="Date column" hint={dates.length === 0 ? 'This dataset has no date column, so there is no time view.' : null}>
          {dates.length > 0 ? (
            <Select
              style={{ width: '100%' }}
              value={config.date ?? detected.date?.column}
              options={dates}
              onChange={(value) => onChange({ date: value })}
            />
          ) : (
            <Text type="secondary">None</Text>
          )}
        </Field>

        <Field
          label="Date range"
          wide
          hint={minDate && maxDate ? `Data available from ${minDate.format(DATE_FORMAT)} to ${maxDate.format(DATE_FORMAT)}.` : null}
        >
          <RangePicker
            style={{ width: '100%' }}
            allowClear
            allowEmpty={[true, true]}
            disabled={!dateInfo}
            value={rangeValue}
            disabledDate={(current) =>
              Boolean(current && ((minDate && current.isBefore(minDate, 'day')) || (maxDate && current.isAfter(maxDate, 'day'))))
            }
            onChange={(values) =>
              onChange({
                from: values?.[0] ? values[0].format(DATE_FORMAT) : undefined,
                to: values?.[1] ? values[1].format(DATE_FORMAT) : undefined,
              })
            }
          />
        </Field>

        {dimensions.map((dimension) => (
          <Field
            key={dimension.column}
            label={dimension.label ?? labelOf(dimension)}
            hint={
              dimension.truncated
                ? `Showing the ${dimension.values?.length ?? 0} most common of ${formatNumber(dimension.levels, 0)} values.`
                : `${formatNumber(dimension.levels ?? dimension.values?.length ?? 0, 0)} values`
            }
          >
            <Select
              mode="multiple"
              allowClear
              showSearch
              optionFilterProp="label"
              maxTagCount="responsive"
              style={{ width: '100%' }}
              placeholder="All values"
              value={config.filters?.[dimension.column] ?? []}
              options={(dimension.values ?? []).map((item) => ({
                value: item.value,
                label: `${item.value} (${formatNumber(item.count, 0)})`,
              }))}
              onChange={(values) =>
                onChange((previous) => ({ filters: { ...previous.filters, [dimension.column]: values } }))
              }
            />
          </Field>
        ))}
      </div>
    </Card>
  )
}