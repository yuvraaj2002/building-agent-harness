import type { ReactNode } from 'react'
import styles from './JsonView.module.css'

type Token = { kind: 'key' | 'str' | 'num' | 'lit' | 'punc' | 'plain'; text: string }

function tokenize(value: unknown, depth: number, out: Token[]) {
  const pad = '  '.repeat(depth)
  const inner = '  '.repeat(depth + 1)

  if (value === null || value === undefined) {
    out.push({ kind: 'lit', text: 'null' })
  } else if (typeof value === 'string') {
    // Keep real line breaks so patches and file bodies stay readable.
    const text = JSON.stringify(value).slice(1, -1).replace(/\\n/g, `\n${inner}`)
    out.push({ kind: 'str', text: `"${text}"` })
  } else if (typeof value === 'number') {
    out.push({ kind: 'num', text: String(value) })
  } else if (typeof value === 'boolean') {
    out.push({ kind: 'lit', text: String(value) })
  } else if (Array.isArray(value)) {
    if (value.length === 0) return void out.push({ kind: 'punc', text: '[]' })
    out.push({ kind: 'punc', text: '[' })
    value.forEach((item, i) => {
      out.push({ kind: 'plain', text: `\n${inner}` })
      tokenize(item, depth + 1, out)
      if (i < value.length - 1) out.push({ kind: 'punc', text: ',' })
    })
    out.push({ kind: 'plain', text: `\n${pad}` }, { kind: 'punc', text: ']' })
  } else if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>)
    if (entries.length === 0) return void out.push({ kind: 'punc', text: '{}' })
    out.push({ kind: 'punc', text: '{' })
    entries.forEach(([key, item], i) => {
      out.push({ kind: 'plain', text: `\n${inner}` }, { kind: 'key', text: JSON.stringify(key) }, { kind: 'punc', text: ': ' })
      tokenize(item, depth + 1, out)
      if (i < entries.length - 1) out.push({ kind: 'punc', text: ',' })
    })
    out.push({ kind: 'plain', text: `\n${pad}` }, { kind: 'punc', text: '}' })
  } else {
    out.push({ kind: 'plain', text: String(value) })
  }
}

export function JsonView({ value }: { value: unknown }) {
  const tokens: Token[] = []
  tokenize(value, 0, tokens)
  const nodes: ReactNode[] = tokens.map((t, i) =>
    t.kind === 'plain' ? t.text : (
      <span key={i} className={styles[t.kind]}>
        {t.text}
      </span>
    ),
  )
  return <code className={styles.json}>{nodes}</code>
}
