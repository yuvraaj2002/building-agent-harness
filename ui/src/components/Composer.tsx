import { useEffect, useRef, type FormEvent, type KeyboardEvent } from 'react'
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
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`
  }, [draft])

  const submit = (event?: FormEvent) => {
    event?.preventDefault()
    if (busy) {
      onStop()
      return
    }
    const text = draft.trim()
    if (!text) return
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
    <form className={styles.wrap} onSubmit={submit}>
      <div className={styles.inner}>
        <div className={styles.box}>
          <textarea
            ref={ref}
            className={styles.field}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Message the harness…"
            rows={1}
            aria-label="Message"
          />
          <button
            type="submit"
            className={`${styles.send} ${busy ? styles.sendStop : ''}`}
            disabled={!busy && !draft.trim()}
            aria-label={busy ? 'Stop' : 'Send'}
          >
            {busy ? <StopIcon size={15} /> : <ArrowUpIcon size={16} />}
          </button>
        </div>
        <p className={styles.hint}>Enter to send · Shift+Enter for newline · mock loop only</p>
      </div>
    </form>
  )
}
