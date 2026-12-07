import { useCallback, useEffect, useState } from 'react'
import { flushSync } from 'react-dom'

export type Theme = 'light' | 'dark'

const STORAGE_KEY = 'cinder-theme'
const LEGACY_KEY = 'harness-theme'
const THEME_COLOR: Record<Theme, string> = { dark: '#1a110f', light: '#fff8f6' }

function isTheme(value: unknown): value is Theme {
  return value === 'light' || value === 'dark'
}

function initialTheme(): Theme {
  const fromDom = document.documentElement.dataset.theme
  if (isTheme(fromDom)) return fromDom
  try {
    const stored = localStorage.getItem(STORAGE_KEY) ?? localStorage.getItem(LEGACY_KEY)
    if (isTheme(stored)) return stored
  } catch {
    /* storage unavailable */
  }
  return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
}

function applyToDocument(theme: Theme) {
  const root = document.documentElement
  root.dataset.theme = theme
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', THEME_COLOR[theme])
}

type ViewTransitionDocument = Document & {
  startViewTransition?: (update: () => void) => unknown
}

export function useTheme() {
  const [theme, setThemeState] = useState<Theme>(initialTheme)

  useEffect(() => {
    applyToDocument(theme)
    try {
      localStorage.setItem(STORAGE_KEY, theme)
    } catch {
      /* storage unavailable */
    }
  }, [theme])

  const setTheme = useCallback((next: Theme) => {
    const commit = () => {
      applyToDocument(next)
      flushSync(() => setThemeState(next))
    }

    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const doc = document as ViewTransitionDocument

    if (reduceMotion) {
      commit()
    } else if (typeof doc.startViewTransition === 'function') {
      doc.startViewTransition(commit)
    } else {
      const root = document.documentElement
      root.classList.add('theme-fading')
      commit()
      window.setTimeout(() => root.classList.remove('theme-fading'), 420)
    }
  }, [])

  const toggleTheme = useCallback(() => {
    setTheme(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light')
  }, [setTheme])

  return { theme, setTheme, toggleTheme }
}
