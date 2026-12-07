import { useEffect, useMemo, useRef, useState } from 'react'
import { CodingPanel } from './components/CodingPanel'
import { Composer } from './components/Composer'
import { EmptyState } from './components/EmptyState'
import { Sidebar } from './components/Sidebar'
import { Transcript } from './components/Transcript'
import { ChatIcon, CodeIcon, MoonIcon, SidebarIcon, SunIcon } from './components/Icons'
import { GlassAlert } from '@/components/glassyui/glass-alert'
import { GlassSpinner } from '@/components/glassyui/glass-spinner'
import { WORKSPACES } from './data/mock'
import { useHarness } from './hooks/useHarness'
import { useMediaQuery } from './hooks/useMediaQuery'
import { useTheme } from './hooks/useTheme'
import styles from './App.module.css'

type MainTab = 'agent' | 'coding'

export default function App() {
  const { theme, toggleTheme } = useTheme()
  const compact = useMediaQuery('(max-width: 860px)')
  const [navOpen, setNavOpen] = useState(false)
  const [draft, setDraft] = useState('')
  const [workspaceId, setWorkspaceId] = useState(WORKSPACES[0].id)
  const [tab, setTab] = useState<MainTab>('agent')
  const [sendErrorDismissed, setSendErrorDismissed] = useState(false)

  const workspace = useMemo(
    () => WORKSPACES.find((w) => w.id === workspaceId) ?? WORKSPACES[0],
    [workspaceId],
  )

  const {
    sessions,
    activeSession,
    activeRun,
    selectSession,
    newSession,
    resetForWorkspace,
    send,
    stop,
    booting,
    bootError,
    sendError,
  } = useHarness(workspace.path)

  const workspaceBoot = useRef(workspace.id)
  useEffect(() => {
    if (workspaceBoot.current === workspace.id) return
    workspaceBoot.current = workspace.id
    void resetForWorkspace()
  }, [workspace.id, resetForWorkspace])

  useEffect(() => {
    setSendErrorDismissed(false)
  }, [sendError])

  const busy = Boolean(activeRun)
  const empty = (activeSession?.messages.length ?? 0) === 0
  const statusLabel = busy
    ? activeRun?.phase === 'tool'
      ? 'Running tools'
      : activeRun?.phase === 'streaming'
        ? 'Streaming'
        : activeRun?.phase === 'thinking'
          ? 'Thinking'
          : 'Running'
    : booting
      ? 'Connecting'
      : bootError
        ? 'API error'
        : 'Ready'

  const pickSession = (id: string) => {
    selectSession(id)
    setNavOpen(false)
    setTab('agent')
  }

  const startNew = () => {
    void newSession()
    setNavOpen(false)
    setTab('agent')
  }

  return (
    <div className={styles.shell}>
      <Sidebar
        sessions={sessions}
        activeId={activeSession?.id ?? ''}
        busyId={busy ? activeSession?.id : undefined}
        open={!compact || navOpen}
        workspaces={WORKSPACES}
        workspace={workspace}
        onSelectWorkspace={setWorkspaceId}
        onSelect={pickSession}
        onNew={startNew}
      />

      {compact && navOpen ? (
        <button
          type="button"
          className={styles.scrim}
          aria-label="Close sidebar"
          onClick={() => setNavOpen(false)}
        />
      ) : null}

      <div className={styles.main}>
        <header className={styles.topbar}>
          <div className={styles.topLeft}>
            <button
              type="button"
              className={styles.iconBtn}
              aria-label="Open sidebar"
              onClick={() => setNavOpen(true)}
              data-mobile-only
            >
              <SidebarIcon size={18} />
            </button>
            <div className={styles.tabs} role="tablist" aria-label="Main views">
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'agent'}
                className={`${styles.tab} ${tab === 'agent' ? styles.tabActive : ''}`}
                onClick={() => setTab('agent')}
              >
                <ChatIcon size={14} />
                Chat
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'coding'}
                className={`${styles.tab} ${tab === 'coding' ? styles.tabActive : ''}`}
                onClick={() => setTab('coding')}
              >
                <CodeIcon size={14} />
                Files
              </button>
            </div>
          </div>

          <div className={styles.topRight}>
            <span
              className={styles.signal}
              role="status"
              aria-label={
                busy && activeRun
                  ? `${statusLabel}, step ${activeRun.step}`
                  : statusLabel
              }
              data-tone={busy ? 'live' : bootError ? 'error' : booting ? 'boot' : 'ok'}
              title={statusLabel}
            >
              <span className={styles.signalMark} aria-hidden="true">
                <span className={styles.signalRing} />
                <span className={styles.signalRing} />
                <span className={styles.signalCore} />
              </span>
              {(busy || bootError || booting) && (
                <span className={styles.signalLabel}>
                  {booting && !busy ? <GlassSpinner size="sm" label={statusLabel} /> : null}
                  {statusLabel}
                  {busy && activeRun ? ` · ${activeRun.step}` : null}
                </span>
              )}
            </span>

            <button
              type="button"
              className={styles.iconBtn}
              aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
              onClick={toggleTheme}
            >
              {theme === 'dark' ? <SunIcon size={16} /> : <MoonIcon size={16} />}
            </button>
          </div>
        </header>

        <div className={styles.stage}>
          {bootError ? (
            <div className={styles.alertWrap}>
              <GlassAlert tone="danger" title="Harness API unreachable">
                Start it from the repo root with <code>uv run harness</code>, then reload.
                <p className={styles.alertDetail}>{bootError}</p>
              </GlassAlert>
            </div>
          ) : tab === 'agent' ? (
            <>
              {sendError && !sendErrorDismissed ? (
                <div className={styles.banner} role="status">
                  <span>{sendError}</span>
                  <button type="button" className={styles.bannerDismiss} onClick={() => setSendErrorDismissed(true)}>
                    Dismiss
                  </button>
                </div>
              ) : null}
              {booting && empty ? (
                <div className={styles.boot} aria-busy="true">
                  <GlassSpinner size="md" label="Connecting" />
                  <p>Connecting to harness API…</p>
                </div>
              ) : empty && !busy ? (
                <EmptyState
                  workspace={workspace}
                  onSuggest={(prompt) => {
                    setDraft('')
                    void send(prompt)
                  }}
                />
              ) : (
                activeSession && <Transcript session={activeSession} run={activeRun} />
              )}
              <Composer
                busy={busy || booting}
                workspace={workspace}
                draft={draft}
                setDraft={setDraft}
                onSend={(text) => void send(text)}
                onStop={stop}
              />
            </>
          ) : (
            <CodingPanel session={activeSession} workspace={workspace} />
          )}
        </div>
      </div>
    </div>
  )
}

