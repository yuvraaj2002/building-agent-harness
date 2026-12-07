import { useCallback, useEffect, useRef, useState } from 'react'
import { MODEL_NAME, uid } from '../data/mock'
import { scriptFor, type ScriptStep } from '../lib/fakeModel'
import type { Message, RunState, Session } from '../types'

function emptySession(): Session {
  return {
    id: uid('s'),
    title: 'New session',
    model: MODEL_NAME,
    messages: [],
    updated_at: Date.now(),
  }
}

function deriveTitle(text: string): string {
  const line = text.replace(/\s+/g, ' ').trim()
  return line.length > 44 ? `${line.slice(0, 43).trimEnd()}…` : line
}

function countToolCalls(session: Session | undefined): number {
  return session?.messages.reduce((n, m) => n + (m.tool_calls?.length ?? 0), 0) ?? 0
}

export function useHarness() {
  const [boot] = useState(() => {
    const session = emptySession()
    return { sessions: [session], activeId: session.id }
  })
  const [sessions, setSessions] = useState<Session[]>(boot.sessions)
  const [activeId, setActiveId] = useState(boot.activeId)
  const [runs, setRuns] = useState<Record<string, RunState | undefined>>({})

  const timers = useRef(new Map<string, Set<number>>())

  const later = useCallback((sid: string, ms: number, fn: () => void) => {
    const bucket = timers.current.get(sid) ?? new Set<number>()
    timers.current.set(sid, bucket)
    const id = window.setTimeout(() => {
      bucket.delete(id)
      fn()
    }, ms)
    bucket.add(id)
  }, [])

  const clearTimers = useCallback((sid: string) => {
    timers.current.get(sid)?.forEach((id) => window.clearTimeout(id))
    timers.current.delete(sid)
  }, [])

  useEffect(() => {
    const all = timers.current
    return () => {
      all.forEach((bucket) => bucket.forEach((id) => window.clearTimeout(id)))
      all.clear()
    }
  }, [])

  const setRun = useCallback((sid: string, run: RunState | undefined) => {
    setRuns((prev) => ({ ...prev, [sid]: run }))
  }, [])

  const append = useCallback((sid: string, message: Message, patch?: Partial<Session>) => {
    setSessions((prev) =>
      prev.map((s) =>
        s.id === sid ? { ...s, ...patch, messages: [...s.messages, message], updated_at: message.created_at } : s,
      ),
    )
  }, [])

  const patchMessage = useCallback((sid: string, mid: string, patch: Partial<Message>) => {
    setSessions((prev) =>
      prev.map((s) =>
        s.id === sid ? { ...s, messages: s.messages.map((m) => (m.id === mid ? { ...m, ...patch } : m)) } : s,
      ),
    )
  }, [])

  const stream = useCallback(
    (sid: string, mid: string, full: string, done: () => void) => {
      const tokens = full.match(/\S+\s*/g) ?? [full]
      let shown = 0
      const tick = () => {
        shown = Math.min(tokens.length, shown + (shown % 3 === 0 ? 2 : 1))
        const finished = shown >= tokens.length
        patchMessage(sid, mid, { content: tokens.slice(0, shown).join(''), streaming: !finished })
        if (finished) done()
        else later(sid, 42, tick)
      }
      later(sid, 42, tick)
    },
    [later, patchMessage],
  )

  const runSteps = useCallback(
    (sid: string, steps: ScriptStep[], index: number, modelStep: number) => {
      const step = steps[index]
      if (!step) {
        setRun(sid, undefined)
        return
      }

      setRun(sid, { phase: step.kind === 'tool' ? 'tool' : 'thinking', step: modelStep })

      later(sid, step.delay, () => {
        if (step.kind === 'tool') {
          append(sid, {
            id: uid(),
            role: 'tool',
            content: step.result.error ?? String(step.result.result ?? ''),
            tool_result: step.result,
            duration_ms: step.duration_ms,
            created_at: Date.now(),
          })
          runSteps(sid, steps, index + 1, modelStep)
          return
        }

        const message: Message = {
          id: uid(),
          role: 'assistant',
          content: step.stream ? '' : step.content,
          tool_calls: step.tool_calls,
          streaming: step.stream,
          created_at: Date.now(),
        }
        append(sid, message)

        if (step.stream) {
          setRun(sid, { phase: 'streaming', step: modelStep })
          stream(sid, message.id, step.content, () => runSteps(sid, steps, index + 1, modelStep + 1))
        } else {
          runSteps(sid, steps, index + 1, modelStep + 1)
        }
      })
    },
    [append, later, setRun, stream],
  )

  const send = useCallback(
    (raw: string) => {
      const text = raw.trim()
      const sid = activeId
      const session = sessions.find((s) => s.id === sid)
      if (!text || !session || runs[sid]) return

      append(
        sid,
        { id: uid(), role: 'user', content: text, created_at: Date.now() },
        session.messages.length === 0 ? { title: deriveTitle(text) } : undefined,
      )
      runSteps(sid, scriptFor(text, countToolCalls(session) + 1), 0, 1)
    },
    [activeId, append, runSteps, runs, sessions],
  )

  const stop = useCallback(() => {
    const sid = activeId
    const run = runs[sid]
    if (!run) return
    clearTimers(sid)
    setSessions((prev) =>
      prev.map((s) =>
        s.id === sid ? { ...s, messages: s.messages.map((m) => (m.streaming ? { ...m, streaming: false } : m)) } : s,
      ),
    )
    append(sid, {
      id: uid(),
      role: 'system',
      content: `Run stopped at step ${run.step}`,
      created_at: Date.now(),
    })
    setRun(sid, undefined)
  }, [activeId, append, clearTimers, runs, setRun])

  const newSession = useCallback(() => {
    const empty = sessions.find((s) => s.messages.length === 0)
    if (empty) {
      setActiveId(empty.id)
      return
    }
    const session: Session = {
      id: uid('s'),
      title: 'New session',
      model: MODEL_NAME,
      messages: [],
      updated_at: Date.now(),
    }
    setSessions((prev) => [session, ...prev])
    setActiveId(session.id)
  }, [sessions])

  const activeSession = sessions.find((s) => s.id === activeId) ?? sessions[0]

  return {
    sessions,
    activeSession,
    activeRun: activeSession ? runs[activeSession.id] : undefined,
    runs,
    selectSession: setActiveId,
    newSession,
    send,
    stop,
  }
}
