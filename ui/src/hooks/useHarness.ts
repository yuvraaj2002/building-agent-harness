import { useCallback, useEffect, useRef, useState } from 'react'
import { createSession, getSession, postMessageStream } from '../api/client'
import { mapApiSession, optimisticUserMessage, stripLeakedThinking } from '../api/map'
import { DEFAULT_MODEL, uid } from '../data/mock'
import type { Message, RunState, Session, ToolCall, ToolResult } from '../types'
import type { SseEvent } from '../api/types'

function deriveTitle(text: string): string {
  const line = text.replace(/\s+/g, ' ').trim()
  return line.length > 44 ? `${line.slice(0, 43).trimEnd()}…` : line
}

/** Re-attach client-only thinking after GET /sessions replaces the transcript. */
function mergeAssistantThinking(previous: Message[], next: Message[]): Message[] {
  const prior = previous.filter((m) => m.role === 'assistant' && m.thinking?.trim()).map((m) => m.thinking!.trim())
  if (prior.length === 0) return next
  let i = 0
  return next.map((message) => {
    if (message.role !== 'assistant') return message
    const thinking = prior[i++]
    return thinking ? { ...message, thinking } : message
  })
}

export function useHarness(repo: string) {
  const [sessions, setSessions] = useState<Session[]>([])
  const [activeId, setActiveId] = useState('')
  const [runs, setRuns] = useState<Record<string, RunState | undefined>>({})
  const [bootError, setBootError] = useState<string | null>(null)
  const [booting, setBooting] = useState(true)
  const [sendError, setSendError] = useState<string | null>(null)

  const repoRef = useRef(repo)
  repoRef.current = repo
  const abortRef = useRef<AbortController | null>(null)
  const sessionsRef = useRef(sessions)
  sessionsRef.current = sessions
  const activeIdRef = useRef(activeId)
  activeIdRef.current = activeId
  const runsRef = useRef(runs)
  runsRef.current = runs

  const setRun = useCallback((sid: string, run: RunState | undefined) => {
    setRuns((prev) => ({ ...prev, [sid]: run }))
  }, [])

  const replaceSession = useCallback((next: Session) => {
    setSessions((prev) => {
      const idx = prev.findIndex((s) => s.id === next.id)
      if (idx < 0) return [next, ...prev]
      const copy = [...prev]
      copy[idx] = next
      return copy
    })
  }, [])

  const appendMessages = useCallback((sid: string, messages: Message[], patch?: Partial<Session>) => {
    setSessions((prev) =>
      prev.map((s) =>
        s.id === sid
          ? {
              ...s,
              ...patch,
              messages: [...s.messages, ...messages],
              updated_at: messages[messages.length - 1]?.created_at ?? Date.now(),
            }
          : s,
      ),
    )
  }, [])

  const createRemoteSession = useCallback(async (): Promise<Session> => {
    const api = await createSession({
      repo: repoRef.current,
      model: DEFAULT_MODEL,
    })
    return mapApiSession(api)
  }, [])

  // Strict Mode runs effect → cleanup → effect on the same instance. Do not gate with a
  // sticky bootOnce ref or the second pass skips boot and leaves booting=true forever.
  useEffect(() => {
    let alive = true
    setBooting(true)
    ;(async () => {
      try {
        const session = await createRemoteSession()
        if (!alive) return
        setSessions([session])
        setActiveId(session.id)
        setBootError(null)
      } catch (err) {
        if (alive) {
          setBootError(err instanceof Error ? err.message : String(err))
        }
      } finally {
        if (alive) setBooting(false)
      }
    })()
    return () => {
      alive = false
    }
  }, [createRemoteSession])

  const takeThinking = useCallback((sid: string): string | undefined => {
    const text = runsRef.current[sid]?.thinking?.trim()
    if (!text) return undefined
    setRuns((prev) => {
      const cur = prev[sid]
      if (!cur) return prev
      return { ...prev, [sid]: { ...cur, thinking: undefined } }
    })
    return text
  }, [])

  const applySseEvent = useCallback(
    (sid: string, event: SseEvent) => {
      const now = Date.now()
      if (event.event === 'budget_exhausted') {
        appendMessages(sid, [{
          id: uid('budget'),
          role: 'assistant',
          stop_reason: 'budget_exhausted',
          content: String(event.data.message ?? 'Stopped: model step limit reached. Requested tools were not executed.'),
          created_at: now,
        }])
        return
      }
      if (event.event === 'thinking') {
        setRuns((prev) => {
          const cur = prev[sid]
          const delta = event.data.delta
          const thinking =
            delta != null
              ? `${cur?.thinking ?? ''}${String(delta)}`
              : String(event.data.text ?? cur?.thinking ?? '')
          return {
            ...prev,
            [sid]: { phase: 'thinking', step: cur?.step ?? 1, thinking },
          }
        })
        return
      }
      if (event.event === 'tool_call') {
        const pinnedThinking = takeThinking(sid)
        setRuns((prev) => {
          const cur = prev[sid]
          return {
            ...prev,
            [sid]: { phase: 'tool', step: cur?.step ?? 1, thinking: cur?.thinking },
          }
        })
        const call: ToolCall = {
          id: String(event.data.id ?? uid('c')),
          name: String(event.data.name ?? 'tool'),
          arguments: (event.data.arguments as Record<string, unknown>) ?? {},
        }
        setSessions((prev) =>
          prev.map((s) => {
            if (s.id !== sid) return s
            const messages = [...s.messages]
            const last = messages[messages.length - 1]
            if (last?.role === 'assistant' && (last.tool_calls?.length ?? 0) > 0 && !last.content) {
              messages[messages.length - 1] = {
                ...last,
                thinking: last.thinking ?? pinnedThinking,
                tool_calls: [...(last.tool_calls ?? []), call],
              }
            } else {
              messages.push({
                id: uid('a'),
                role: 'assistant',
                content: '',
                thinking: pinnedThinking,
                tool_calls: [call],
                created_at: now,
              })
            }
            return { ...s, messages, updated_at: now }
          }),
        )
        return
      }
      if (event.event === 'tool_result') {
        const tool_result: ToolResult = {
          tool_call_id: String(event.data.tool_call_id ?? ''),
          result: event.data.result,
          error: event.data.error != null ? String(event.data.error) : undefined,
        }
        const content =
          tool_result.error != null
            ? tool_result.error
            : typeof tool_result.result === 'string'
              ? tool_result.result
              : JSON.stringify(tool_result.result)
        appendMessages(sid, [
          {
            id: uid('t'),
            role: 'tool',
            content,
            tool_result,
            created_at: now,
          },
        ])
        return
      }
      if (event.event === 'assistant') {
        const delta = event.data.delta
        if (delta != null) {
          const chunk = String(delta)
          const pinnedThinking = takeThinking(sid)
          setRuns((prev) => {
            const cur = prev[sid]
            return {
              ...prev,
              [sid]: { phase: 'streaming', step: cur?.step ?? 1, thinking: cur?.thinking },
            }
          })
          setSessions((prev) =>
            prev.map((s) => {
              if (s.id !== sid) return s
              const messages = [...s.messages]
              const last = messages[messages.length - 1]
              if (last?.role === 'assistant' && last.streaming && !last.tool_calls?.length) {
                messages[messages.length - 1] = {
                  ...last,
                  content: last.content + chunk,
                  thinking: last.thinking ?? pinnedThinking,
                }
              } else {
                messages.push({
                  id: uid('a'),
                  role: 'assistant',
                  content: chunk,
                  thinking: pinnedThinking,
                  streaming: true,
                  created_at: now,
                })
              }
              return { ...s, messages, updated_at: now }
            }),
          )
          return
        }

        const content = stripLeakedThinking(String(event.data.content ?? ''))
        const pinnedThinking = takeThinking(sid)
        setRuns((prev) => {
          const cur = prev[sid]
          return {
            ...prev,
            [sid]: { phase: 'streaming', step: cur?.step ?? 1, thinking: cur?.thinking },
          }
        })
        setSessions((prev) =>
          prev.map((s) => {
            if (s.id !== sid) return s
            const messages = [...s.messages]
            const last = messages[messages.length - 1]
            if (last?.role === 'assistant' && (last.streaming || (!last.tool_calls?.length && last.content))) {
              messages[messages.length - 1] = {
                ...last,
                content,
                thinking: last.thinking ?? pinnedThinking,
                streaming: false,
              }
            } else {
              messages.push({
                id: uid('a'),
                role: 'assistant',
                content,
                thinking: pinnedThinking,
                created_at: now,
              })
            }
            return { ...s, messages, updated_at: now }
          }),
        )
      }
    },
    [appendMessages, takeThinking],
  )

  const send = useCallback(
    async (raw: string) => {
      const text = raw.trim()
      if (!text) return

      const sid = activeIdRef.current
      const session = sessionsRef.current.find((s) => s.id === sid) ?? sessionsRef.current[0]
      if (!session) {
        setSendError('No session yet — wait for Connecting to finish, or click New session.')
        return
      }
      if (runsRef.current[session.id]) return

      setSendError(null)
      const userMsg = optimisticUserMessage(text)
      appendMessages(
        session.id,
        [userMsg],
        session.messages.length === 0 ? { title: deriveTitle(text) } : undefined,
      )
      if (activeIdRef.current !== session.id) setActiveId(session.id)
      setRun(session.id, { phase: 'thinking', step: 1 })

      const ac = new AbortController()
      abortRef.current = ac

      try {
        await postMessageStream(session.id, text, {
          signal: ac.signal,
          onEvent: (event) => {
            if (event.event === 'error') {
              appendMessages(session.id, [
                {
                  id: uid('sys'),
                  role: 'system',
                  content: `Error: ${String(event.data.message ?? 'run failed')}`,
                  created_at: Date.now(),
                },
              ])
              return
            }
            if (event.event === 'done' || event.event === 'run_started') return
            applySseEvent(session.id, event)
          },
        })
        try {
          const api = await getSession(session.id)
          const title =
            session.messages.length === 0 ? deriveTitle(text) : session.title
          const mapped = mapApiSession(api, title === 'New session' ? deriveTitle(text) : title)
          const previous = sessionsRef.current.find((s) => s.id === session.id)?.messages ?? []
          replaceSession({
            ...mapped,
            messages: mergeAssistantThinking(previous, mapped.messages),
          })
        } catch {
          /* keep streamed transcript */
        }
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err)
        if (ac.signal.aborted) {
          appendMessages(session.id, [
            {
              id: uid('sys'),
              role: 'system',
              content: 'Run stopped (client aborted stream). Server cancel is not wired yet.',
              created_at: Date.now(),
            },
          ])
        } else {
          setSendError(message)
          appendMessages(session.id, [
            {
              id: uid('sys'),
              role: 'system',
              content: `Error: ${message}`,
              created_at: Date.now(),
            },
          ])
        }
      } finally {
        if (abortRef.current === ac) abortRef.current = null
        setRun(session.id, undefined)
      }
    },
    [appendMessages, applySseEvent, replaceSession, setRun],
  )

  const stop = useCallback(() => {
    abortRef.current?.abort()
  }, [])

  const newSession = useCallback(async () => {
    const empty = sessionsRef.current.find((s) => s.messages.length === 0)
    if (empty) {
      setActiveId(empty.id)
      return
    }
    try {
      const session = await createRemoteSession()
      setSessions((prev) => [session, ...prev])
      setActiveId(session.id)
      setBootError(null)
      setSendError(null)
    } catch (err) {
      setBootError(err instanceof Error ? err.message : String(err))
    }
  }, [createRemoteSession])

  const resetForWorkspace = useCallback(async () => {
    try {
      const session = await createRemoteSession()
      setSessions((prev) => [session, ...prev])
      setActiveId(session.id)
      setBootError(null)
      setSendError(null)
    } catch (err) {
      setBootError(err instanceof Error ? err.message : String(err))
    }
  }, [createRemoteSession])

  const activeSession = sessions.find((s) => s.id === activeId) ?? sessions[0]

  return {
    sessions,
    activeSession,
    activeRun: activeSession ? runs[activeSession.id] : undefined,
    runs,
    booting,
    bootError,
    sendError,
    selectSession: setActiveId,
    newSession,
    resetForWorkspace,
    send,
    stop,
  }
}
