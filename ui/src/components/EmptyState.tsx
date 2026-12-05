import { SUGGESTIONS } from '../data/mock'
import { BrandMark } from './BrandMark'
import styles from './EmptyState.module.css'

export function EmptyState({ onSuggest }: { onSuggest: (prompt: string) => void }) {
  return (
    <div className={styles.empty}>
      <div className={`${styles.card} enter`}>
        <BrandMark size={42} />
        <h1 className={styles.title}>Harness</h1>
        <p className={styles.lead}>
          A coding-agent runtime UI. The model proposes; the harness validates and runs tools.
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
