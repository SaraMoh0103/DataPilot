import axios from 'axios'

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || 'http://localhost:8000',
  timeout: 120000, // the first quality report can take a few seconds
})

// Turn any error into a message a person can read.
export function errorMessage(error) {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string') return detail // our own FastAPI messages
  if (Array.isArray(detail)) return detail.map((item) => item.msg).join('; ')
  if (error?.code === 'ERR_NETWORK') {
    return 'Cannot reach the DataPilot server. Is the backend running on port 8000?'
  }
  return error?.message || 'Something went wrong.'
}

export async function uploadDataset(file) {
  const form = new FormData()
  form.append('file', file) // the field name must match the backend parameter: file
  const { data } = await api.post('/datasets/upload', form)
  return data
}

export async function listDatasets() {
  const { data } = await api.get('/datasets')
  return data
}

export async function getDataset(datasetId) {
  const { data } = await api.get(`/datasets/${datasetId}`)
  return data
}

export async function getProfile(datasetId) {
  const { data } = await api.get(`/datasets/${datasetId}/profile`)
  return data
}

export async function getQuality(datasetId, refreshHints = false) {
  const { data } = await api.get(`/datasets/${datasetId}/quality`, {
    params: refreshHints ? { refresh_hints: true } : {},
  })
  return data
}