import { Button, Menu, Tooltip } from 'antd'
import { CheckCircleFilled, MenuFoldOutlined, MenuUnfoldOutlined, PlusOutlined } from '@ant-design/icons'
import { STEPS } from '../stepsConfig'
import DatasetList from './DatasetList'
import lockupLogo from '../assets/datapilot-lockup.png'
import markLogo from '../assets/datapilot-mark.png'

export default function Sidebar({
  collapsed,
  onToggle,
  step,
  unlocked,
  completed,
  onStepChange,
  datasets,
  datasetsLoading,
  activeId,
  loadingId,
  deletingId,
  onSelectDataset,
  onDeleteDataset,
  onNewDataset,
  newDatasetDisabled,
}) {
  const items = STEPS.map((item, index) => ({
    key: String(index),
    icon: completed[index] ? <CheckCircleFilled style={{ color: '#22c55e' }} /> : item.icon,
    label: item.title,
    disabled: !unlocked[index],
  }))

  return (
    <div className="sider-inner">
      <div className={`sider-brand${collapsed ? ' collapsed' : ''}`}>
        <img className="brand-logo brand-logo-lockup" src={lockupLogo} alt="DataPilot" />
        <img className="brand-logo brand-logo-mark" src={markLogo} alt="DataPilot" />
        {!collapsed && <span className="brand-tagline">From Raw Data to Real Decisions</span>}
      </div>

      <Menu
        theme="light"
        mode="inline"
        selectedKeys={[String(step)]}
        items={items}
        onClick={({ key }) => onStepChange(Number(key))}
      />

      <div className="sider-gap" />

      <div className="sider-section-title">{!collapsed && <span>Your datasets ({datasets.length})</span>}</div>

      <div className="sider-new">
        {collapsed ? (
          <Tooltip title="New dataset" placement="right">
            <Button type="primary" shape="circle" icon={<PlusOutlined />} onClick={onNewDataset} disabled={newDatasetDisabled} />
          </Tooltip>
        ) : (
          <Button type="primary" icon={<PlusOutlined />} block onClick={onNewDataset} disabled={newDatasetDisabled}>
            New dataset
          </Button>
        )}
      </div>

      <div className="sider-datasets">
        <DatasetList
          datasets={datasets}
          loading={datasetsLoading}
          activeId={activeId}
          loadingId={loadingId}
          deletingId={deletingId}
          collapsed={collapsed}
          onSelect={onSelectDataset}
          onDelete={onDeleteDataset}
        />
      </div>

      <button type="button" className={`sider-toggle${collapsed ? ' collapsed' : ''}`} onClick={onToggle}>
        {collapsed ? (
          <MenuUnfoldOutlined />
        ) : (
          <>
            <MenuFoldOutlined />
            <span>Collapse</span>
          </>
        )}
      </button>
    </div>
  )
}
