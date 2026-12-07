import {
  BarChartOutlined,
  ClearOutlined,
  DashboardOutlined,
  RobotOutlined,
  SafetyCertificateOutlined,
  UploadOutlined,
} from '@ant-design/icons'

export const STEPS = [
  {
    title: 'Upload',
    subtitle: 'Add a dataset or open one you already uploaded, and see what is inside it.',
    icon: <UploadOutlined />,
  },
  {
    title: 'Quality',
    subtitle: 'Find missing values, duplicates, impossible values and other problems, summarised in one score.',
    icon: <SafetyCertificateOutlined />,
  },
  {
    title: 'Clean',
    subtitle: 'Review the suggested fixes, approve or reject each one, and compare the data before and after.',
    icon: <ClearOutlined />,
  },
  {
    title: 'Explore',
    subtitle: 'Statistics, distributions, correlations and trends, generated from your cleaned data.',
    icon: <BarChartOutlined />,
  },
  {
    title: 'Dashboard',
    subtitle: 'The key business numbers and interactive charts, built for your dataset.',
    icon: <DashboardOutlined />,
  },
  {
    title: 'Ask',
    subtitle: 'Ask business questions in plain language and get answers backed by real calculations.',
    icon: <RobotOutlined />,
  },
]

export const COMING_SOON = {
  2: 'Review DataPilot’s suggested fixes, approve or reject each one, apply them, and compare the data before and after.',
  3: 'Statistics, distributions, correlations and trends, generated automatically from your cleaned data.',
  4: 'Key business numbers and interactive charts with filters, built for your dataset.',
  5: 'Ask business questions in plain language, for example “Why did sales decrease in March?”, and get answers backed by real calculations.',
}