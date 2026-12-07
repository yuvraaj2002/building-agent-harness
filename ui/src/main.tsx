import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.tsx'
import { GlassProvider } from '@/components/glassyui/glass-provider'
import './styles/global.css'

const bootTheme =
  typeof document !== 'undefined' && document.documentElement.dataset.theme === 'dark'
    ? 'dark'
    : 'light'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <GlassProvider defaultTheme={bootTheme}>
      <App />
    </GlassProvider>
  </StrictMode>,
)
