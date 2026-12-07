import { useEffect, useRef, useState } from 'react'
import { APP_VERSION, type Workspace } from '../data/mock'
import type { Session } from '../types'
import { BrandMark } from './BrandMark'
import { CheckCircleIcon, CheckIcon, ExpandIcon, FolderIcon, PlusIcon } from './Icons'
import styles from './Sidebar.module.css'

function relativeTime(ts: number): string {
  const delta = Math.max(0, Date.now() - ts)
  const minute = 60_000
  const hour = 60 * minute
  if (delta < minute) return 'just now'
  if (delta < hour) return `${Math.floor(delta / minute)}m ago`
  if (delta < 24 * hour) return `${Math.floor(delta / hour)}h ago`
  return `${Math.floor(delta / (24 * hour))}d ago`
}

export function Sidebar({
  sessions,
  activeId,
  busyId,
  open,
  workspaces,
  workspace,
  onSelectWorkspace,
  onSelect,
  onNew,
}: {
  sessions: Session[]
  activeId: string
  busyId?: string
  open: boolean
  workspaces: Workspace[]
  workspace: Workspace
  onSelectWorkspace: (id: string) => void
  onSelect: (id: string) => void
  onNew: () => void
}) {
  const [menuOpen, setMenuOpen] = useState(false)
  const pickerRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!menuOpen) return
    const onPointer = (event: MouseEvent) => {
      if (!pickerRef.current?.contains(event.target as Node)) setMenuOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMenuOpen(false)
    }
    document.addEventListener('mousedown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [menuOpen])

  return (
    <aside className={`${styles.sidebar} ${open ? styles.sidebarOpen : ''}`} aria-label="Workspace">
      <div className={styles.top}>
        <div className={styles.brand}>
          <div className={styles.brandMark}>
            <BrandMark size={16} />
          </div>
          <span className={styles.brandName}>Cinder</span>
          <span className={styles.version}>{APP_VERSION}</span>
        </div>

        <div className={styles.workspace} ref={pickerRef}>
          <span className={styles.sectionLabel}>Workspace</span>
          <button
            type="button"
            className={styles.wsTrigger}
            aria-expanded={menuOpen}
            aria-haspopup="listbox"
            onClick={() => setMenuOpen((v) => !v)}
          >
            <div className={styles.wsCurrent}>
              <FolderIcon size={18} className={styles.wsIcon} />
              <div className={styles.wsText}>
                <span className={styles.wsName}>{workspace.name}</span>
                <span className={styles.wsPath}>{workspace.path}</span>
              </div>
            </div>
            <ExpandIcon size={18} className={styles.wsChevron} />
          </button>

          {menuOpen ? (
            <div className={styles.wsMenu} role="listbox" aria-label="Workspaces">
              {workspaces.map((ws) => {
                const selected = ws.id === workspace.id
                return (
                  <button
                    key={ws.id}
                    type="button"
                    role="option"
                    aria-selected={selected}
                    className={styles.wsOption}
                    onClick={() => {
                      onSelectWorkspace(ws.id)
                      setMenuOpen(false)
                    }}
                  >
                    <div className={styles.wsText}>
                      <span className={styles.wsName}>{ws.name}</span>
                      <span className={styles.wsPath}>{ws.path}</span>
                    </div>
                    {selected ? <CheckIcon size={16} className={styles.wsCheck} /> : null}
                  </button>
                )
              })}
            </div>
          ) : null}
        </div>

        <button type="button" className={styles.newChat} onClick={onNew}>
          <PlusIcon size={18} />
          New session
        </button>

        <nav className={styles.list} aria-label="Recent sessions">
          <span className={styles.sectionLabel}>Recent runs</span>
          {sessions.map((session) => {
            const active = session.id === activeId
            const streaming = session.id === busyId
            return (
              <button
                key={session.id}
                type="button"
                className={`${styles.item} ${active ? styles.itemActive : ''}`}
                onClick={() => onSelect(session.id)}
                aria-current={active ? 'page' : undefined}
              >
                <header className={styles.itemHead}>
                  <span className={styles.itemTitle}>{session.title}</span>
                  {streaming ? <span className={styles.liveDot} aria-label="Streaming" /> : null}
                </header>
                <span className={styles.itemMeta}>
                  {workspace.name} · {streaming ? 'active' : relativeTime(session.updated_at)}
                </span>
              </button>
            )
          })}
        </nav>
      </div>

      <div className={styles.footer}>
        <span className={styles.footerMeta}>{workspace.meta}</span>
        <CheckCircleIcon size={16} className={styles.footerOk} />
      </div>
    </aside>
  )
}
