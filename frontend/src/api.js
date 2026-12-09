import axios from 'axios'

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || 'http://localhost:8000',
  timeout: 120000, // quality reports and the first suggestions can take a few seconds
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

export async function deleteDataset(datasetId) {
  await api.delete(`/datasets/${datasetId}`)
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

// ---------- Cleaning ----------
export async function getRecommendations(datasetId) {
  const { data } = await api.get(`/datasets/${datasetId}/recommendations`)
  return data
}

export async function updateRecommendation(recommendationId, changes) {
  const { data } = await api.patch(`/recommendations/${recommendationId}`, changes)
  return data
}

export async function runCleaning(datasetId) {
  const { data } = await api.post(`/datasets/${datasetId}/clean`)
  return data
}

export async function getCleaningHistory(datasetId) {
  const { data } = await api.get(`/datasets/${datasetId}/cleaning-history`)
  return data
}

// Use the same browser download flow for generated reports and server files.
export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

// Downloads the cleaned file. fallbackName is used when the server does not expose its file name.
export async function downloadCleaned(datasetId, format, fallbackName) {
  let response
  try {
    response = await api.get(`/datasets/${datasetId}/download`, {
      params: { format },
      responseType: 'blob',
    })
  } catch (error) {
    // With responseType "blob", error bodies arrive as a Blob too: read the JSON message out of it.
    const body = error?.response?.data
    if (body instanceof Blob) {
      try {
        const parsed = JSON.parse(await body.text())
        if (parsed?.detail) error.response.data = parsed
      } catch {
        // keep the original error
      }
    }
    throw error
  }

  const disposition = response.headers?.['content-disposition'] ?? ''
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition)
  const filename = match ? decodeURIComponent(match[1]) : fallbackName

  downloadBlob(response.data, filename)
}

export async function downloadReport(datasetId, fallbackName) {
  let response
  try {
    response = await api.get(`/datasets/${datasetId}/report.xlsx`, { responseType: 'blob' })
  } catch (error) {
    const body = error?.response?.data
    if (body instanceof Blob) {
      try {
        const parsed = JSON.parse(await body.text())
        if (parsed?.detail) error.response.data = parsed
      } catch {
        // Keep the original server error if the response body is not JSON.
      }
    }
    throw error
  }
  const disposition = response.headers?.['content-disposition'] ?? ''
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition)
  const filename = match ? decodeURIComponent(match[1]) : fallbackName
  downloadBlob(response.data, filename)
}
// ---------- Dashboard ----------
// config holds only what the user explicitly chose; anything missing is left to the backend.
export async function getDashboard(datasetId, config = {}, signal) {
  const params = {}
  if (config.metric) params.metric = config.metric
  if (config.date) params.date = config.date
  if (config.agg) params.agg = config.agg
  if (config.from) params.from = config.from
  if (config.to) params.to = config.to

  const filters = {}
  Object.entries(config.filters ?? {}).forEach(([column, values]) => {
    if (Array.isArray(values) && values.length > 0) filters[column] = values
  })
  if (Object.keys(filters).length > 0) params.filters = JSON.stringify(filters) // Axios encodes it

  const { data } = await api.get(`/datasets/${datasetId}/dashboard`, { params, signal })
  return data
}

export async function getEda(datasetId, signal) {
  const { data } = await api.get(`/datasets/${datasetId}/eda`, { params: { summary: false }, signal })
  return data
}

export async function getEdaTrend(datasetId, { date, metric, aggregation }, signal) {
  const params = { date, aggregation }
  if (metric) params.metric = metric
  const { data } = await api.get(`/datasets/${datasetId}/eda/trends`, { params, signal })
  return data.trends
}

// ---------- DataPilot Chatbot ----------
export async function getChatConversations(datasetId) {
  const { data } = await api.get(`/datasets/${datasetId}/chat/conversations`)
  return data
}

export async function getChatHistory(datasetId, conversationId) {
  const { data } = await api.get(`/datasets/${datasetId}/chat/history`, {
    params: { conversation_id: conversationId },
  })
  return data
}

export async function sendChatMessage(datasetId, question, conversationId) {
  const { data } = await api.post(`/datasets/${datasetId}/chat`, {
    question,
    conversation_id: conversationId,
  })
  return data
}
