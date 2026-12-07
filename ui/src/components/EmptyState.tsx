import { SUGGESTIONS, type Workspace } from '../data/mock'
import { BrandMark } from './BrandMark'
import styles from './EmptyState.module.css'

export function EmptyState({
  workspace,
  onSuggest,
}: {
  workspace: Workspace
  onSuggest: (prompt: string) => void
}) {
  return (
    <div className={styles.empty}>
      <div className={`${styles.card} enter`}>
        <div className={styles.mark}>
          <BrandMark size={22} />
        </div>
        <h1 className={styles.title}>Cinder</h1>
        <p className={styles.lead}>
          Coding-agent harness for {workspace.name}. The model proposes; the runtime validates and
          runs tools.
        </p>
        <div className={styles.chips}>
          {SUGGESTIONS.map((item) => (
            <button
              key={item.label}
              type="button"
              className={styles.chip}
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
