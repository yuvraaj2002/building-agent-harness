import { useLayoutEffect, useRef, type CSSProperties } from 'react'
import type { RunState, Session } from '../types'
import { groupTurns } from '../lib/transcript'
import { AgentRun } from './AgentRun'
import styles from './Transcript.module.css'

export function Transcript({ session, run }: { session: Session; run?: RunState }) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)
  const turns = groupTurns(session.messages)
  const lastTurn = turns[turns.length - 1]

  useLayoutEffect(() => {
    const el = scrollRef.current
    if (!el) return
    if (lastTurn?.kind === 'user') pinned.current = true
    if (pinned.current) el.scrollTop = el.scrollHeight
  }, [session.messages, run, lastTurn])

  const onScroll = () => {
    const el = scrollRef.current
    if (el) pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 140
  }

  return (
    <div ref={scrollRef} className={styles.scroller} onScroll={onScroll}>
      <div className={styles.column} role="log" aria-live="polite" aria-label="Session transcript">
        {turns.map((turn, i) => {
          const isLast = i === turns.length - 1
          const style = { '--i': Math.min(i, 6) } as CSSProperties

          if (turn.kind === 'user') {
            return (
              <div key={turn.key} className={`${styles.userRow} enter`} style={style}>
                <div className={styles.userBubble}>
                  <p className={styles.userText}>{turn.message.content}</p>
                </div>
              </div>
            )
          }

          if (turn.kind === 'notice') {
            return (
              <div key={turn.key} className={`${styles.notice} enter`} style={style} role="status">
                <span>{turn.message.content}</span>
              </div>
            )
          }

          const prev = turns[i - 1]
          return (
            <div key={turn.key} className={`${styles.runRow} enter`} style={style}>
              <AgentRun
                messages={turn.messages}
                live={isLast ? run : undefined}
                model={session.model}
                startedAt={prev?.kind === 'user' ? prev.message.created_at : undefined}
              />
            </div>
          )
        })}

        {run && lastTurn?.kind === 'user' && (
          <div className={`${styles.runRow} enter`}>
            <AgentRun messages={[]} live={run} model={session.model} />
          </div>
        )}
      </div>
    </div>
  )
}
