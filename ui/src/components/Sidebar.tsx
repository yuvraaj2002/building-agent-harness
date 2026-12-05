import type { Session } from '../types'
import type { Theme } from '../hooks/useTheme'
import { BrandMark } from './BrandMark'
import { MoonIcon, PlusIcon, SunIcon } from './Icons'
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
  theme,
  open,
  onSelect,
  onNew,
  onToggleTheme,
}: {
  sessions: Session[]
  activeId: string
  theme: Theme
  open: boolean
  onSelect: (id: string) => void
  onNew: () => void
  onToggleTheme: () => void
}) {
  return (
    <aside className={`${styles.sidebar} ${open ? styles.sidebarOpen : ''}`} aria-label="Sessions">
      <div className={styles.brand}>
        <BrandMark size={26} />
        <div className={styles.brandText}>
          <span className={styles.brandName}>Harness</span>
          <span className={styles.brandSub}>Agent runtime</span>
        </div>
      </div>

      <button type="button" className={styles.newChat} onClick={onNew}>
        <PlusIcon size={16} />
        New session
      </button>

      <div className={styles.list}>
        <div className={styles.sectionLabel}>Sessions</div>
        {sessions.map((session) => {
          const active = session.id === activeId
          return (
            <button
              key={session.id}
              type="button"
              className={`${styles.item} ${active ? styles.itemActive : ''}`}
              onClick={() => onSelect(session.id)}
              aria-current={active ? 'page' : undefined}
            >
              <span className={styles.itemTitle}>{session.title}</span>
              <span className={styles.itemMeta}>
                {session.model} · {relativeTime(session.updated_at)}
              </span>
            </button>
          )
        })}
      </div>

      <div className={styles.footer}>
        <button type="button" className={styles.themeBtn} onClick={onToggleTheme}>
          {theme === 'dark' ? <SunIcon size={16} /> : <MoonIcon size={16} />}
          {theme === 'dark' ? 'Day' : 'Night'}
        </button>
      </div>
    </aside>
  )
}
