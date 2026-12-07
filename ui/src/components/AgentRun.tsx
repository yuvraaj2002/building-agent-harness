import { useEffect, useId, useState, type CSSProperties } from 'react'
import type { Message, RunState, ToolCall } from '../types'
import { formatDuration } from '../lib/transcript'
import { CheckIcon, ChevronIcon } from './Icons'
import { Markdown } from './Markdown'
import { ToolCallBlock, ToolResultBlock } from './ToolBlocks'
import styles from './AgentRun.module.css'

type Node = 'text' | 'call' | 'ok' | 'error' | 'pending' | 'muted'

type Step =
  | { kind: 'text'; key: string; node: Node; message: Message }
  | { kind: 'call'; key: string; node: Node; call: ToolCall }
  | { kind: 'result'; key: string; node: Node; callId: string; tool?: Message; state: 'done' | 'pending' | 'interrupted' }
  | { kind: 'thinking'; key: string; node: Node; text: string; live: boolean }

function buildSteps(messages: Message[], live?: RunState): Step[] {
  const results = new Map<string, Message>()
  for (const m of messages) if (m.role === 'tool' && m.tool_result) results.set(m.tool_result.tool_call_id, m)

  const steps: Step[] = []
  const liveThinking = live?.thinking?.trim()
  const pinnedThinking = new Set(
    messages.filter((m) => m.role === 'assistant' && m.thinking?.trim()).map((m) => m.thinking!.trim()),
  )
  if (liveThinking && !pinnedThinking.has(liveThinking)) {
    steps.push({ kind: 'thinking', key: 'thinking-live', node: 'pending', text: liveThinking, live: true })
  }

  for (const m of messages) {
    if (m.role !== 'assistant') continue
    if (m.thinking?.trim()) {
      steps.push({
        kind: 'thinking',
        key: `${m.id}:thinking`,
        node: 'muted',
        text: m.thinking,
        live: Boolean(live && m.streaming),
      })
    }
    if (m.content || m.streaming) steps.push({ kind: 'text', key: `${m.id}:text`, node: 'text', message: m })
    for (const call of m.tool_calls ?? []) {
      steps.push({ kind: 'call', key: `${m.id}:${call.id}`, node: 'call', call })
      const tool = results.get(call.id)
      const state = tool ? 'done' : live ? 'pending' : 'interrupted'
      const node: Node = tool ? (tool.tool_result?.error != null ? 'error' : 'ok') : live ? 'pending' : 'muted'
      steps.push({ kind: 'result', key: `${m.id}:${call.id}:result`, node, callId: call.id, tool, state })
    }
  }
  return steps
}

function ThinkingBlock({ text, live }: { text: string; live: boolean }) {
  const [open, setOpen] = useState(live)
  const bodyId = useId()

  useEffect(() => {
    if (live) setOpen(true)
  }, [live])

  return (
    <div
      className={styles.thinking}
      aria-label="Model thinking"
      data-live={live || undefined}
      data-open={open || undefined}
    >
      <button
        type="button"
        className={styles.thinkingToggle}
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-controls={bodyId}
      >
        <span className={styles.thinkingIcon} aria-hidden="true">
          ◇
        </span>
        <span className={styles.thinkingLabel}>{live ? 'Thinking' : 'Thought'}</span>
        <span className={styles.thinkingMeta}>{open ? 'Hide' : 'Show'}</span>
        <ChevronIcon size={16} className={styles.thinkingChevron} />
      </button>
      {open ? (
        <pre className={styles.thinkingBody} id={bodyId}>
          {text}
        </pre>
      ) : null}
    </div>
  )
}

export function AgentRun({
  messages,
  live,
  model,
  startedAt,
}: {
  messages: Message[]
  live?: RunState
  model: string
  startedAt?: number
}) {
  const steps = buildSteps(messages, live)
  const [initialCount] = useState(steps.length)

  const budgetExhausted = messages.some((m) => m.stop_reason === 'budget_exhausted')
  const modelSteps = messages.filter((m) => m.role === 'assistant' &&
    !(m.stop_reason === 'budget_exhausted' && !m.skipped_tool_calls?.length)).length
  const toolCalls = messages.reduce((n, m) => n + (m.tool_calls?.length ?? 0), 0)
  const errors = messages.filter((m) => m.tool_result?.error != null).length
  const last = messages[messages.length - 1]
  const elapsed = startedAt != null && last ? last.created_at - startedAt : undefined

  const phaseLabel =
    live?.phase === 'tool'
      ? 'Executing tools'
      : live?.phase === 'streaming'
        ? 'Streaming response'
        : live?.phase === 'thinking'
          ? 'Thinking'
          : 'Running'

  return (
    <article className={styles.run} aria-busy={live ? true : undefined}>
      <header className={styles.header}>
        <span className={styles.who}>Cinder</span>
        <span className={styles.model}>{live ? phaseLabel : model}</span>
      </header>

      <div className={styles.stack}>
        {steps.map((step, i) => (
          <div
            key={step.key}
            className={`${styles.step} enter`}
            data-kind={step.kind}
            style={{ '--i': i < initialCount ? i : 0 } as CSSProperties}
          >
            {step.kind === 'thinking' && <ThinkingBlock text={step.text} live={step.live} />}
            {step.kind === 'text' && (
              <div className={styles.response}>
                <Markdown source={step.message.content} streaming={step.message.streaming} />
              </div>
            )}
            {step.kind === 'call' && <ToolCallBlock call={step.call} />}
            {step.kind === 'result' && (
              <ToolResultBlock
                callId={step.callId}
                result={step.tool?.tool_result}
                durationMs={step.tool?.duration_ms}
                state={step.state}
              />
            )}
          </div>
        ))}
      </div>

      {!live && modelSteps > 0 && (
        <footer className={styles.footer} aria-label="Run summary">
          <span className={styles.footerDone}>
            {!budgetExhausted && <CheckIcon size={12} />}
            {budgetExhausted ? 'Step limit reached' : 'Done'}
          </span>
          <span className={styles.stat}>
            <strong>{modelSteps}</strong>
            <span>step{modelSteps === 1 ? '' : 's'}</span>
          </span>
          <span className={styles.stat}>
            <strong>{toolCalls}</strong>
            <span>tool{toolCalls === 1 ? '' : 's'}</span>
          </span>
          {elapsed != null && (
            <span className={styles.stat}>
              <strong>{formatDuration(elapsed)}</strong>
            </span>
          )}
          {errors > 0 && (
            <span className={`${styles.stat} ${styles.footerError}`}>
              <strong>{errors}</strong>
              <span>error{errors === 1 ? '' : 's'}</span>
            </span>
          )}
        </footer>
      )}
    </article>
  )
}
