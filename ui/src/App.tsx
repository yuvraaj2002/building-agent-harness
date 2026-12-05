import { useState } from 'react'
import { Composer } from './components/Composer'
import { EmptyState } from './components/EmptyState'
import { Sidebar } from './components/Sidebar'
import { Transcript } from './components/Transcript'
import { SidebarIcon } from './components/Icons'
import { useHarness } from './hooks/useHarness'
import { useMediaQuery } from './hooks/useMediaQuery'
import { useTheme } from './hooks/useTheme'
import styles from './App.module.css'

export default function App() {
  const { theme, toggleTheme } = useTheme()
  const { sessions, activeSession, activeRun, selectSession, newSession, send, stop } =
    useHarness()
  const compact = useMediaQuery('(max-width: 860px)')
  const [navOpen, setNavOpen] = useState(false)
  const [draft, setDraft] = useState('')

  const busy = Boolean(activeRun)
  const empty = (activeSession?.messages.length ?? 0) === 0

  const pickSession = (id: string) => {
    selectSession(id)
    setNavOpen(false)
  }

  const startNew = () => {
    newSession()
    setNavOpen(false)
  }

  return (
    <div className={styles.shell}>
      <Sidebar
        sessions={sessions}
        activeId={activeSession?.id ?? ''}
        theme={theme}
        open={!compact || navOpen}
        onSelect={pickSession}
        onNew={startNew}
        onToggleTheme={toggleTheme}
      />

      {compact && navOpen ? (
        <button
          type="button"
          className={styles.scrim}
          aria-label="Close sidebar"
          onClick={() => setNavOpen(false)}
        />
      ) : null}

      <main className={styles.main}>
        <header className={styles.topbar}>
          <div className={styles.topLeft}>
            <button
              type="button"
              className={styles.menuBtn}
              aria-label="Open sidebar"
              onClick={() => setNavOpen(true)}
            >
              <SidebarIcon size={18} />
            </button>
            <div className={styles.titleBlock}>
              <div className={styles.title}>{activeSession?.title ?? 'Harness'}</div>
              <div className={styles.status}>
                {busy ? `running · step ${activeRun?.step ?? 1}` : 'ready'} ·{' '}
                {activeSession?.model ?? 'fake-model'}
              </div>
            </div>
          </div>
          <div className={styles.badge}>
            <span className={`${styles.dot} ${busy ? styles.dotBusy : ''}`} />
            {busy ? 'live' : 'mock'}
          </div>
        </header>

        {empty ? (
          <EmptyState
            onSuggest={(prompt) => {
              setDraft(prompt)
              send(prompt)
              setDraft('')
            }}
          />
        ) : (
          activeSession && <Transcript session={activeSession} run={activeRun} />
        )}

        <Composer
          busy={busy}
          draft={draft}
          setDraft={setDraft}
          onSend={send}
          onStop={stop}
        />
      </main>
    </div>
  )
}
