import { useEffect, useState } from 'react'
import { CheckIcon, CopyIcon } from './Icons'
import styles from './CopyButton.module.css'

export function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (!copied) return
    const id = window.setTimeout(() => setCopied(false), 1400)
    return () => window.clearTimeout(id)
  }, [copied])

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
    } catch {
      /* clipboard blocked */
    }
  }

  return (
    <button
      type="button"
      className={styles.copy}
      data-copied={copied || undefined}
      onClick={(e) => {
        e.stopPropagation()
        void copy()
      }}
      aria-label={copied ? 'Copied' : label}
      title={copied ? 'Copied' : label}
    >
      <span className={styles.icon}>{copied ? <CheckIcon size={14} /> : <CopyIcon size={14} />}</span>
    </button>
  )
}
