import type { CSSProperties } from 'react'
import { SUGGESTIONS, type Workspace } from '../data/mock'
import { BrandMark } from './BrandMark'
import styles from './EmptyState.module.css'

export function EmptyState({
  onSuggest,
}: {
  workspace: Workspace
  onSuggest: (prompt: string) => void
}) {
  return (
    <div className={styles.empty}>
      <div className={`${styles.inner} enter`}>
        <div className={styles.mark}>
          <BrandMark size={22} />
        </div>
        <h1 className={styles.title}>Cinder</h1>
        <p className={styles.lead}>
          A coding-agent harness. You propose the work; the runtime validates and runs tools.
        </p>
        <div className={styles.chips} role="list">
          {SUGGESTIONS.map((item, i) => (
            <button
              key={item.label}
              type="button"
              className={styles.chip}
              style={{ '--i': i } as CSSProperties}
              onClick={() => onSuggest(item.prompt)}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
