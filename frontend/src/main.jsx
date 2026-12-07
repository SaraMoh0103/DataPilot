import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ConfigProvider } from 'antd'
import App from './App.jsx'
import './index.css'

const theme = {
  token: {
    colorPrimary: '#1f6feb',
    borderRadius: 8,
    borderRadiusLG: 12,
    fontFamily:
      "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, 'Noto Sans', sans-serif",
  },
  components: {
    Layout: { siderBg: '#ffffff', lightSiderBg: '#ffffff', bodyBg: '#f4f6fa' },
    Menu: {
      itemBg: 'transparent',
      itemColor: '#475569',
      itemHoverBg: '#f8fafc',
      itemHoverColor: '#0f172a',
      itemSelectedBg: '#eff6ff',
      itemSelectedColor: '#1f6feb',
    },
  },
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ConfigProvider theme={theme}>
      <App />
    </ConfigProvider>
  </StrictMode>,
)