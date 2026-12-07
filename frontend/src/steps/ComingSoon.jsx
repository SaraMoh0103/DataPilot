import { Button, Card, Typography } from 'antd'

const { Paragraph } = Typography

export default function ComingSoon({ icon, description, onBack }) {
  return (
    <Card>
      <div className="centered">
        <div className="coming-icon">{icon}</div>
        <Paragraph type="secondary" style={{ maxWidth: 520, margin: 0 }}>
          {description}
        </Paragraph>
        <Paragraph type="secondary" className="small" style={{ margin: 0 }}>
          This step is built in a later block.
        </Paragraph>
        <Button onClick={onBack}>← Back</Button>
      </div>
    </Card>
  )
}