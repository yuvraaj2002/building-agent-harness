import { type FormEvent, type KeyboardEvent } from 'react'
import type { Workspace } from '../data/mock'
import { ArrowUpIcon, StopIcon } from './Icons'
import styles from './Composer.module.css'

export function Composer({
  busy,
  onSend,
  onStop,
  draft,
  setDraft,
}: {
  busy: boolean
  workspace: Workspace
  onSend: (text: string) => void
  onStop: () => void
  draft: string
  setDraft: (value: string) => void
}) {
  const canSend = Boolean(draft.trim()) && !busy

  const submit = (event?: FormEvent) => {
    event?.preventDefault()
    const text = draft.trim()
    if (!text || busy) return
    onSend(text)
    setDraft('')
  }

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      submit()
    }
  }

  return (
    <footer className={styles.wrap}>
      <div className={styles.box}>
        <form className={styles.form} onSubmit={submit}>
          <textarea
            id="cinder-query"
            className={styles.field}
            aria-label="Message Cinder"
            rows={1}
            value={draft}
            onChange={(e) => {
              setDraft(e.target.value)
              const el = e.currentTarget
              el.style.height = 'auto'
              el.style.height = `${Math.min(el.scrollHeight, 180)}px`
            }}
            onKeyDown={onKeyDown}
            placeholder="Message Cinder…"
          />

          <div className={styles.actions}>
            {busy ? (
              <button
                type="button"
                className={`${styles.action} ${styles.stop}`}
                onClick={onStop}
                aria-label="Stop run"
              >
                <StopIcon size={12} />
              </button>
            ) : (
              <button
                type="submit"
                className={`${styles.action} ${styles.send}`}
                disabled={!canSend}
                aria-label="Send message"
              >
                <ArrowUpIcon size={16} />
              </button>
            )}
          </div>
        </form>
      </div>
    </footer>
  )
}
