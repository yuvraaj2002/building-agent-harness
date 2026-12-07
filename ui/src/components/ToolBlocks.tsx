import { useId, useState } from 'react'
import type { ToolCall, ToolResult } from '../types'
import { formatDuration, toJsonText } from '../lib/transcript'
import { CopyButton } from './CopyButton'
import { AlertIcon, CheckIcon, ChevronIcon, ToolIcon } from './Icons'
import { JsonView } from './JsonView'
import styles from './ToolBlocks.module.css'

const CLAMP_LINES = 10

function previewArgs(args: Record<string, unknown>): string {
  return Object.entries(args)
    .map(([k, v]) => `${k}=${typeof v === 'string' ? JSON.stringify(v.split('\n')[0]) : JSON.stringify(v)}`)
    .join('  ')
}

export function ToolCallBlock({ call }: { call: ToolCall }) {
  const [open, setOpen] = useState(true)
  const bodyId = useId()
  const argCount = Object.keys(call.arguments).length

  return (
    <article className={styles.call} data-open={open || undefined}>
      <div className={styles.head}>
        <button
          type="button"
          className={styles.toggle}
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-controls={bodyId}
        >
          <span className={styles.glyph}>
            <ToolIcon size={16} />
          </span>
          <span className={styles.name}>{call.name}</span>
          <span className={styles.preview}>
            {open ? `${argCount} arg${argCount === 1 ? '' : 's'}` : previewArgs(call.arguments)}
          </span>
          <ChevronIcon size={16} className={styles.chevron} />
        </button>
        <CopyButton text={toJsonText(call.arguments)} label="Copy arguments" />
      </div>
      <div className={styles.collapse} id={bodyId}>
        <div className={styles.collapseInner}>
          <pre className={styles.body}>
            <JsonView value={call.arguments} />
          </pre>
        </div>
      </div>
    </article>
  )
}

type ResultState = 'done' | 'pending' | 'interrupted'

export function ToolResultBlock({
  callId,
  result,
  durationMs,
  state,
}: {
  callId: string
  result?: ToolResult
  durationMs?: number
  state: ResultState
}) {
  const [expanded, setExpanded] = useState(true)
  const [showAll, setShowAll] = useState(false)
  const bodyId = useId()

  if (state === 'pending') {
    return (
      <article className={styles.call} data-running>
        <div className={styles.head}>
          <div className={styles.toggleStatic}>
            <span className={styles.glyphHot}>
              <ToolIcon size={16} />
            </span>
            <span className={styles.name}>running</span>
            <span className={styles.badgeHot}>Running</span>
            <span className={styles.meta}>{callId}</span>
          </div>
        </div>
        <div className={styles.shimmer} aria-hidden="true">
          <span />
          <span />
        </div>
      </article>
    )
  }

  if (state === 'interrupted' || !result) {
    return (
      <article className={styles.call}>
        <div className={styles.head}>
          <div className={styles.toggleStatic}>
            <span className={styles.glyphMuted}>
              <AlertIcon size={16} />
            </span>
            <span className={styles.name}>no result</span>
            <span className={styles.preview}>interrupted before execution</span>
            <span className={styles.meta}>{callId}</span>
          </div>
        </div>
      </article>
    )
  }

  const isError = result.error != null
  const payload = isError ? result.error : result.result
  const isText = typeof payload === 'string'
  const text = isText ? (payload as string) : toJsonText(payload)
  const lineCount = text.split('\n').length
  const clampable = lineCount > CLAMP_LINES
  const clamped = clampable && !showAll
  const badge = isError ? 'Error' : Array.isArray(payload) ? `${payload.length} hits` : 'Done'

  return (
    <article className={styles.call} data-open={expanded || undefined} data-tone={isError ? 'error' : 'ok'}>
      <div className={styles.head}>
        <button
          type="button"
          className={styles.toggle}
          onClick={() => setExpanded((o) => !o)}
          aria-expanded={expanded}
          aria-controls={bodyId}
        >
          <span className={isError ? styles.glyphError : styles.glyphOk}>
            {isError ? <AlertIcon size={16} /> : <CheckIcon size={16} />}
          </span>
          <span className={styles.name}>result</span>
          <span className={isError ? styles.badgeError : styles.badgeOk}>{badge}</span>
          {durationMs != null && <span className={styles.meta}>{formatDuration(durationMs)}</span>}
          <ChevronIcon size={16} className={styles.chevron} />
        </button>
        <CopyButton text={text} label="Copy result" />
      </div>
      <div className={styles.collapse} id={bodyId}>
        <div className={styles.collapseInner}>
          <div className={styles.resultBody} data-clamped={clamped || undefined}>
            <pre className={styles.body}>{isText ? <code>{text}</code> : <JsonView value={payload} />}</pre>
          </div>
          {clampable && (
            <button type="button" className={styles.more} onClick={() => setShowAll((e) => !e)}>
              {showAll ? 'Collapse' : `Show all ${lineCount} lines`}
              <ChevronIcon size={14} className={styles.moreChevron} data-up={showAll || undefined} />
            </button>
          )}
        </div>
      </div>
    </article>
  )
}
