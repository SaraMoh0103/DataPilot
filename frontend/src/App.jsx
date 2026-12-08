import { useCallback, useEffect, useState } from 'react'
import { Layout, message } from 'antd'
import { errorMessage, getDataset, getProfile, listDatasets } from './api'
import PageHeader from './components/PageHeader.jsx'
import Sidebar from './components/Sidebar.jsx'
import { COMING_SOON, STEPS } from './stepsConfig.jsx'
import CleanStep from './steps/CleanStep.jsx'
import ComingSoon from './steps/ComingSoon.jsx'
import QualityStep from './steps/QualityStep.jsx'
import UploadStep from './steps/UploadStep.jsx'

const { Sider, Content } = Layout
const COLLAPSE_KEY = 'datapilot.sidebar.collapsed'

export default function App() {
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(COLLAPSE_KEY) === 'true'
    } catch {
      return false
    }
  })
  const [step, setStep] = useState(0)
  const [dataset, setDataset] = useState(null)
  const [profile, setProfile] = useState(null)
  const [quality, setQuality] = useState(null)
  const [cleaned, setCleaned] = useState(false) // becomes true in the cleaning block (B7)
  const [cleanResult, setCleanResult] = useState(null)
  const [datasets, setDatasets] = useState([])
  const [datasetsLoading, setDatasetsLoading] = useState(true)
  const [loadingId, setLoadingId] = useState(null)

  const refreshDatasets = useCallback(async () => {
    try {
      const data = await listDatasets()
      setDatasets(data.datasets)
    } catch {
      // The history list is a convenience; the rest of the page works without it.
    } finally {
      setDatasetsLoading(false)
    }
  }, [])

  useEffect(() => {
    refreshDatasets()
  }, [refreshDatasets])

  const toggleCollapsed = () => {
    const next = !collapsed
    setCollapsed(next)
    try {
      localStorage.setItem(COLLAPSE_KEY, String(next))
    } catch {
      // storage can be blocked; the choice then simply is not remembered
    }
  }

  const handleUploaded = (uploaded) => {
    // A new file means everything computed for the old one is no longer valid.
    setDataset(uploaded)
    setProfile(null)
    setQuality(null)
    setCleaned(false)
    setCleanResult(null)
    refreshDatasets()
  }

  const handleReport = useCallback(
    (report) => {
      setQuality(report)
      refreshDatasets() // so the score badge in the sidebar updates
    },
    [refreshDatasets],
  )

  const handleCleaned = useCallback(
    (data) => {
      setCleanResult(data)
      setCleaned(true) // unlocks the steps that need cleaned data
      refreshDatasets()
    },
    [refreshDatasets],
  )

  const handleSelectDataset = async (id) => {
    if (id === dataset?.id) {
      setStep(0)
      return
    }
    setLoadingId(id)
    try {
      const [detail, profileData] = await Promise.all([getDataset(id), getProfile(id)])
      setDataset({
        id: detail.dataset_id,
        name: detail.name,
        n_rows: detail.n_rows,
        n_cols: detail.n_cols,
        columns: detail.columns,
        preview: detail.preview,
      })
      setProfile(profileData.profile)
      setQuality(null)
      setCleaned(detail.status === 'cleaned')
      setCleanResult(null)
      setStep(0)
    } catch (error) {
      message.error(errorMessage(error))
      refreshDatasets()
    } finally {
      setLoadingId(null)
    }
  }

  const handleNewDataset = () => {
    setStep(0)
    setDataset(null)
    setProfile(null)
    setQuality(null)
    setCleaned(false)
    setCleanResult(null)
  }

  const activeSummary = datasets.find((item) => item.dataset_id === dataset?.id)
  const hasDataset = Boolean(dataset)
  const qualityKnown = hasDataset && (Boolean(quality) || (activeSummary?.quality_score ?? null) !== null)

  const unlocked = [true, hasDataset && Boolean(profile), qualityKnown, hasDataset && cleaned, hasDataset && cleaned, hasDataset && cleaned]
  const completed = [hasDataset && Boolean(profile), qualityKnown, hasDataset && cleaned, false, false, false]

  return (
    <Layout className="app-layout">
      <Sider
        className="app-sider"
        theme="light"
        collapsible
        trigger={null}
        collapsed={collapsed}
        width={288}
        collapsedWidth={76}
        breakpoint="lg"
        onBreakpoint={(broken) => {
          if (broken) setCollapsed(true)
        }}
      >
        <Sidebar
          collapsed={collapsed}
          onToggle={toggleCollapsed}
          step={step}
          unlocked={unlocked}
          completed={completed}
          onStepChange={(next) => {
            if (unlocked[next]) setStep(next)
          }}
          datasets={datasets}
          datasetsLoading={datasetsLoading}
          activeId={dataset?.id}
          loadingId={loadingId}
          onSelectDataset={handleSelectDataset}
          onNewDataset={handleNewDataset}
        />
      </Sider>

      <Layout className="app-main">
        <Content>
          <div className="main-inner">
            <PageHeader title={STEPS[step].title} subtitle={STEPS[step].subtitle} dataset={dataset} />

            {step === 0 && (
              <UploadStep
                dataset={dataset}
                profile={profile}
                onUploaded={handleUploaded}
                onProfile={setProfile}
                onNext={() => setStep(1)}
              />
            )}

            {step === 1 && dataset && (
              <QualityStep
                key={dataset.id}
                dataset={dataset}
                report={quality}
                onReport={handleReport}
                onBack={() => setStep(0)}
                onNext={() => setStep(2)}
              />
            )}

             {step === 2 && dataset && (
              <CleanStep
                key={dataset.id}
                dataset={dataset}
                result={cleanResult}
                onCleaned={handleCleaned}
                onBack={() => setStep(1)}
                onNext={() => setStep(3)}
              />
            )}

            {step >= 3 && COMING_SOON[step] && (
              <ComingSoon icon={STEPS[step].icon} description={COMING_SOON[step]} onBack={() => setStep(step - 1)} />
            )}
          </div>
        </Content>
      </Layout>
    </Layout>
  )
}