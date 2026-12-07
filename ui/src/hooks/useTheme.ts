import { useCallback, useEffect, useState } from 'react'
import { useOptionalPreferences } from '@/components/glassyui/glass-provider'

export type Theme = 'light' | 'dark'

const STORAGE_KEY = 'cinder-theme'

const THEME_COLORS: Record<Theme, string> = {
  light: '#f4f5f7',
  dark: '#0c0f14',
}

function readStoredTheme(): Theme | null {
  try {
    const value = localStorage.getItem(STORAGE_KEY)
    if (value === 'light' || value === 'dark') return value
  } catch {
    /* storage unavailable */
  }
  return null
}

function systemTheme(): Theme {
  if (typeof window === 'undefined') return 'light'
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

function applyTheme(theme: Theme) {
  const root = document.documentElement
  root.dataset.theme = theme
  root.dataset.lgTheme = theme
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', THEME_COLORS[theme])
  try {
    localStorage.setItem(STORAGE_KEY, theme)
  } catch {
    /* storage unavailable */
  }
}

export function useTheme() {
  const [theme, setThemeState] = useState<Theme>(() => readStoredTheme() ?? systemTheme())
  const { setPreferences } = useOptionalPreferences()

  useEffect(() => {
    applyTheme(theme)
    setPreferences({ theme })
  }, [theme, setPreferences])

  const setTheme = useCallback((next: Theme) => {
    setThemeState(next)
  }, [])

  const toggleTheme = useCallback(() => {
    setThemeState((prev) => (prev === 'light' ? 'dark' : 'light'))
  }, [])

  return { theme, setTheme, toggleTheme }
}
