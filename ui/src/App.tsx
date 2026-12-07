import { useEffect, useMemo, useRef, useState } from 'react'
import { CodingPanel } from './components/CodingPanel'
import { Composer } from './components/Composer'
import { EmptyState } from './components/EmptyState'
import { Sidebar } from './components/Sidebar'
import { Transcript } from './components/Transcript'
import { ChatIcon, CodeIcon, CommitIcon, MoonIcon, SidebarIcon, SunIcon } from './components/Icons'
import { WORKSPACES } from './data/mock'
import { useHarness } from './hooks/useHarness'
import { useMediaQuery } from './hooks/useMediaQuery'
import { useTheme } from './hooks/useTheme'
import styles from './App.module.css'

type MainTab = 'agent' | 'coding'

export default function App() {
  const { theme, setTheme } = useTheme()
  const compact = useMediaQuery('(max-width: 860px)')
  const [navOpen, setNavOpen] = useState(false)
  const [draft, setDraft] = useState('')
  const [workspaceId, setWorkspaceId] = useState(WORKSPACES[0].id)
  const [tab, setTab] = useState<MainTab>('agent')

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
              className={styles.menuBtn}
              aria-label="Open sidebar"
              onClick={() => setNavOpen(true)}
            >
              <SidebarIcon size={18} />
            </button>
            <h1 className={styles.title}>{activeSession?.title ?? 'New session'}</h1>
            <span className={styles.branch}>
              <CommitIcon size={14} />
              <span>{workspace.branch}</span>
            </span>
          </div>

          <div className={styles.topRight}>
            <span className={`${styles.statusBadge} ${busy ? styles.statusLive : ''}`} role="status">
              <span className={styles.statusDot} aria-hidden="true" />
              {statusLabel}
              {busy && activeRun ? ` · step ${activeRun.step}` : null}
            </span>

            <span className={styles.modelPill}>{activeSession?.model ?? DEFAULT_FALLBACK_MODEL}</span>

            <div className={styles.themeSwitch} role="group" aria-label="Color theme">
              <button
                type="button"
                className={styles.themeBtn}
                aria-pressed={theme === 'light'}
                data-active={theme === 'light' || undefined}
                onClick={() => setTheme('light')}
              >
                <SunIcon size={15} />
                Light
              </button>
              <button
                type="button"
                className={styles.themeBtn}
                aria-pressed={theme === 'dark'}
                data-active={theme === 'dark' || undefined}
                onClick={() => setTheme('dark')}
              >
                <MoonIcon size={15} />
                Dark
              </button>
            </div>
          </div>
        </header>

        <div className={styles.tabs} role="tablist" aria-label="Main views">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'agent'}
            className={`${styles.tab} ${tab === 'agent' ? styles.tabActive : ''}`}
            onClick={() => setTab('agent')}
          >
            <ChatIcon size={16} />
            Agent
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'coding'}
            className={`${styles.tab} ${tab === 'coding' ? styles.tabActive : ''}`}
            onClick={() => setTab('coding')}
          >
            <CodeIcon size={16} />
            Coding
          </button>
        </div>

        {bootError ? (
          <div style={{ padding: '2rem', maxWidth: '40rem' }} role="alert">
            <p>
              Cannot reach the harness API. Start it from the repo root with{' '}
              <code>uv run harness</code> (or <code>uv run python -m harness.api</code>), then
              reload.
            </p>
            <p style={{ opacity: 0.7, fontSize: '0.9em' }}>{bootError}</p>
          </div>
        ) : tab === 'agent' ? (
          <>
            {sendError ? (
              <div style={{ padding: '0.75rem 1.25rem', color: 'var(--text-muted)' }} role="status">
                {sendError}
              </div>
            ) : null}
            {booting && empty ? (
              <div style={{ padding: '2rem', opacity: 0.7 }}>Connecting to harness API…</div>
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
  )
}

const DEFAULT_FALLBACK_MODEL = 'qwen3:4b'
