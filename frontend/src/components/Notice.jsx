import { CheckCircleFilled, InfoCircleFilled, WarningFilled } from '@ant-design/icons'

const ICONS = {
  warning: <WarningFilled />,
  success: <CheckCircleFilled />,
  info: <InfoCircleFilled />,
}

export default function Notice({ tone = 'info', title, children }) {
  return (
    <div className={`notice notice-${tone}`}>
      <span className="notice-icon">{ICONS[tone]}</span>
      <div className="notice-body">
        {title && <strong>{title}</strong>}
        {children}
      </div>
    </div>
  )
}