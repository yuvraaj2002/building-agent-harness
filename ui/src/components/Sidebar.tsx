import type { Workspace } from '../data/mock'
import type { Session } from '../types'
import { BrandMark } from './BrandMark'
import { ExpandIcon, FolderIcon, PlusIcon } from './Icons'
import {
  GlassMenu,
  GlassMenuContent,
  GlassMenuLabel,
  GlassMenuRadioGroup,
  GlassMenuRadioItem,
  GlassMenuTrigger,
} from '@/components/glassyui/glass-menu'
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
  return (
    <aside
      className={`${styles.sidebar} ${open ? styles.sidebarOpen : ''}`}
      aria-label="Workspace"
    >
      <header className={styles.brand}>
        <div className={styles.brandMarkWrap}>
          <BrandMark size={16} className={styles.brandMark} />
        </div>
        <span className={styles.brandName}>Cinder</span>
      </header>

      <button type="button" className={styles.newChat} onClick={onNew}>
        <PlusIcon size={16} />
        New session
      </button>

      <section className={styles.section} aria-label="Workspace">
        <span className={styles.sectionLabel}>Workspace</span>
        <GlassMenu>
          <GlassMenuTrigger asChild>
            <button type="button" className={styles.wsTrigger}>
              <span className={styles.wsIconWrap}>
                <FolderIcon size={14} className={styles.wsIcon} />
              </span>
              <span className={styles.wsCopy}>
                <span className={styles.wsName}>{workspace.name}</span>
                <span className={styles.wsBranch}>{workspace.branch}</span>
              </span>
              <ExpandIcon size={14} className={styles.wsChevron} />
            </button>
          </GlassMenuTrigger>
          <GlassMenuContent align="start" className={styles.wsMenu}>
            <GlassMenuLabel>Workspaces</GlassMenuLabel>
            <GlassMenuRadioGroup value={workspace.id} onValueChange={onSelectWorkspace}>
              {workspaces.map((ws) => (
                <GlassMenuRadioItem key={ws.id} value={ws.id}>
                  <span className={styles.wsOptionName}>{ws.name}</span>
                  <span className={styles.wsOptionPath}>{ws.path}</span>
                </GlassMenuRadioItem>
              ))}
            </GlassMenuRadioGroup>
          </GlassMenuContent>
        </GlassMenu>
      </section>

      <nav className={styles.nav} aria-label="Recent sessions">
        <div className={styles.navHead}>
          <span className={styles.sectionLabel}>Recent</span>
          {sessions.length > 0 ? <span className={styles.sectionCount}>{sessions.length}</span> : null}
        </div>

        <div className={styles.scroll}>
          {sessions.length === 0 ? (
            <p className={styles.empty}>No sessions yet</p>
          ) : (
            sessions.map((session) => {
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
                  <span className={styles.itemRail} aria-hidden="true" />
                  <span className={styles.itemBody}>
                    <span className={styles.itemTitle}>{session.title}</span>
                    <span className={styles.itemMeta}>
                      {streaming ? (
                        <>
                          <span className={styles.liveDot} aria-hidden="true" />
                          active
                        </>
                      ) : (
                        relativeTime(session.updated_at)
                      )}
                    </span>
                  </span>
                </button>
              )
            })
          )}
        </div>
      </nav>
    </aside>
  )
}
