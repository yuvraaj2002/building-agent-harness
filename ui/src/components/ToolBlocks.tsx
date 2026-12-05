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
    <div className={styles.call} data-open={open || undefined}>
      <div className={styles.head}>
        <button
          type="button"
          className={styles.toggle}
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-controls={bodyId}
        >
          <span className={styles.glyph}>
            <ToolIcon size={14} />
          </span>
          <span className={styles.kind}>call</span>
          <span className={styles.name}>{call.name}</span>
          <span className={styles.preview}>{open ? `${argCount} arg${argCount === 1 ? '' : 's'}` : previewArgs(call.arguments)}</span>
          <span className={styles.callId}>{call.id}</span>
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
    </div>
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
  const [expanded, setExpanded] = useState(false)

  if (state === 'pending') {
    return (
      <div className={styles.result} data-tone="pending" aria-live="polite">
        <div className={styles.resultHead}>
          <span className={styles.spinner} aria-hidden="true" />
          <span className={styles.kind}>running</span>
          <span className={styles.callId}>{callId}</span>
        </div>
        <div className={styles.shimmer} aria-hidden="true">
          <span />
          <span />
        </div>
      </div>
    )
  }

  if (state === 'interrupted' || !result) {
    return (
      <div className={styles.result} data-tone="muted">
        <div className={styles.resultHead}>
          <span className={styles.kind}>no result</span>
          <span className={styles.meta}>interrupted before execution</span>
          <span className={styles.callId}>{callId}</span>
        </div>
      </div>
    )
  }

  const isError = result.error != null
  const payload = isError ? result.error : result.result
  const isText = typeof payload === 'string'
  const text = isText ? (payload as string) : toJsonText(payload)
  const lineCount = text.split('\n').length
  const clampable = lineCount > CLAMP_LINES
  const clamped = clampable && !expanded

  return (
    <div className={styles.result} data-tone={isError ? 'error' : 'ok'}>
      <div className={styles.resultHead}>
        <span className={styles.status}>{isError ? <AlertIcon size={14} /> : <CheckIcon size={14} />}</span>
        <span className={styles.kind}>{isError ? 'error' : 'result'}</span>
        {durationMs != null && <span className={styles.meta}>{formatDuration(durationMs)}</span>}
        <span className={styles.callId}>{result.tool_call_id}</span>
        <CopyButton text={text} label="Copy result" />
      </div>
      <div className={styles.resultBody} data-clamped={clamped || undefined}>
        <pre className={styles.body}>{isText ? <code>{text}</code> : <JsonView value={payload} />}</pre>
      </div>
      {clampable && (
        <button type="button" className={styles.more} onClick={() => setExpanded((e) => !e)}>
          {expanded ? 'Collapse' : `Show all ${lineCount} lines`}
          <ChevronIcon size={14} className={styles.moreChevron} data-up={expanded || undefined} />
        </button>
      )}
    </div>
  )
}
