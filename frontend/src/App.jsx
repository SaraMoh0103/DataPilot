import { useCallback, useEffect, useRef, useState } from 'react'
import { Layout, message } from 'antd'
import { deleteDataset, errorMessage, getDataset, getProfile, listDatasets, uploadDataset } from './api'
import PageHeader from './components/PageHeader.jsx'
import Sidebar from './components/Sidebar.jsx'
import { COMING_SOON, STEPS } from './stepsConfig.jsx'
import CleanStep from './steps/CleanStep.jsx'
import ComingSoon from './steps/ComingSoon.jsx'
import DashboardStep from './steps/DashboardStep.jsx'
import ExploreStep from './steps/ExploreStep.jsx'
import ChatStep from './steps/ChatStep.jsx'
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
  const [deletingId, setDeletingId] = useState(null)
  const [uploading, setUploading] = useState(false)
  const fileInputRef = useRef(null)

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
    // Load the persisted dataset list when the app mounts.
    // eslint-disable-next-line react-hooks/set-state-in-effect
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

  const handleFileSelected = async (file) => {
    if (!/\.(csv|xlsx)$/i.test(file.name)) {
      message.error('Please choose a .csv or .xlsx file.')
      return
    }
    if (file.size > 20 * 1024 * 1024) {
      message.error('The file is larger than 20 MB.')
      return
    }

    setUploading(true)
    setStep(0)
    try {
      const uploaded = await uploadDataset(file)
      setDataset({
        id: uploaded.dataset_id,
        name: uploaded.name,
        n_rows: uploaded.n_rows,
        n_cols: uploaded.n_cols,
        columns: uploaded.columns,
        preview: uploaded.preview,
      })
      setProfile(null)
      setQuality(null)
      setCleaned(false)
      setCleanResult(null)
      refreshDatasets()
      const profileData = await getProfile(uploaded.dataset_id)
      setProfile(profileData.profile)
      message.success(`${uploaded.name} uploaded.`)
    } catch (error) {
      message.error(errorMessage(error))
      throw error
    } finally {
      setUploading(false)
    }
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
    if (!uploading) fileInputRef.current?.click()
  }

  const handleRemoveSelectedDataset = () => {
    setDataset(null)
    setProfile(null)
    setQuality(null)
    setCleaned(false)
    setCleanResult(null)
  }

  const handleDeleteDataset = async (id) => {
    setDeletingId(id)
    try {
      await deleteDataset(id)
      setDatasets((current) => current.filter((item) => item.dataset_id !== id))
      if (dataset?.id === id) {
        setStep(0)
        setDataset(null)
        setProfile(null)
        setQuality(null)
        setCleaned(false)
        setCleanResult(null)
      }
      message.success('Dataset deleted.')
    } catch (error) {
      message.error(errorMessage(error))
    } finally {
      setDeletingId(null)
    }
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
          deletingId={deletingId}
          onSelectDataset={handleSelectDataset}
          onDeleteDataset={handleDeleteDataset}
          onNewDataset={handleNewDataset}
          newDatasetDisabled={uploading}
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
                uploading={uploading}
                onFileSelected={handleFileSelected}
                onRemoveDataset={handleRemoveSelectedDataset}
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

            {step === 4 && dataset && (
              <DashboardStep
                key={dataset.id}
                dataset={dataset}
                onBack={() => setStep(3)}
                onNext={() => setStep(5)}
                onGoToClean={() => setStep(2)}
              />
            )}

            {step === 3 && dataset && cleaned && (
              <ExploreStep key={dataset.id} dataset={dataset} onBack={() => setStep(2)} onNext={() => setStep(4)} />
            )}

            {step === 5 && dataset && (
              <ChatStep key={dataset.id} dataset={dataset} />
            )}

            {step >= 3 && step !== 3 && step !== 4 && step !== 5 && COMING_SOON[step] && (
              <ComingSoon icon={STEPS[step].icon} description={COMING_SOON[step]} onBack={() => setStep(step - 1)} />
            )}
          </div>
        </Content>
      </Layout>
      <input
        ref={fileInputRef}
        className="native-dataset-picker"
        type="file"
        accept=".csv,.xlsx"
        disabled={uploading}
        onChange={async (event) => {
          const file = event.target.files?.[0]
          event.target.value = ''
          if (file) {
            try {
              await handleFileSelected(file)
            } catch {
              // The upload handler already displayed the error.
            }
          }
        }}
      />
    </Layout>
  )
}
