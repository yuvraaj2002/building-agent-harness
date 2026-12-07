import { useEffect, useRef, type FormEvent, type KeyboardEvent } from 'react'
import type { Workspace } from '../data/mock'
import { ArrowUpIcon, FolderIcon, StopCircleIcon } from './Icons'
import styles from './Composer.module.css'

export function Composer({
  busy,
  workspace,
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
  const ref = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = '0px'
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`
  }, [draft])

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
      <form className={styles.box} onSubmit={submit}>
        <label htmlFor="cinder-query" className="sr-only">
          Enter a query for Cinder
        </label>
        <textarea
          id="cinder-query"
          ref={ref}
          className={styles.field}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={`Ask Cinder to inspect, patch, or test in ${workspace.path}...`}
          rows={2}
        />

        <div className={styles.bar}>
          <div className={styles.chips}>
            <span className={styles.chip}>
              <FolderIcon size={15} className={styles.chipTeal} />
              {workspace.name}
            </span>
            <span className={styles.chip}>
              <span className={styles.chipCopper} aria-hidden="true">
                ◇
              </span>
              Thinking: On
            </span>
          </div>

          <div className={styles.actions}>
            {busy ? (
              <button type="button" className={styles.stop} onClick={onStop}>
                <StopCircleIcon size={16} />
                Stop run
              </button>
            ) : null}
            <button type="submit" className={styles.run} disabled={busy || !draft.trim()}>
              Run query
              <ArrowUpIcon size={16} />
            </button>
          </div>
        </div>
      </form>
    </footer>
  )
}
