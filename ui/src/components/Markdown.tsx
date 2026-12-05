import type { ReactNode } from 'react'
import { CopyButton } from './CopyButton'
import styles from './Markdown.module.css'

type Block =
  | { kind: 'p'; text: string }
  | { kind: 'code'; lang: string; text: string }
  | { kind: 'ul' | 'ol'; items: string[] }

const LIST_ITEM = /^\s*(?:([-*])|(\d+)\.)\s+(.*)$/

function parseBlocks(source: string): Block[] {
  const lines = source.split('\n')
  const blocks: Block[] = []
  let para: string[] = []

  const flushPara = () => {
    if (para.length) blocks.push({ kind: 'p', text: para.join(' ') })
    para = []
  }

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]

    const fence = line.match(/^```(\w*)\s*$/)
    if (fence) {
      flushPara()
      const body: string[] = []
      i++
      while (i < lines.length && !/^```\s*$/.test(lines[i])) body.push(lines[i++])
      blocks.push({ kind: 'code', lang: fence[1] || 'text', text: body.join('\n') })
      continue
    }

    const item = line.match(LIST_ITEM)
    if (item) {
      flushPara()
      const kind = item[1] ? 'ul' : 'ol'
      const last = blocks[blocks.length - 1]
      if (last && last.kind === kind) last.items.push(item[3])
      else blocks.push({ kind, items: [item[3]] })
      continue
    }

    if (!line.trim()) flushPara()
    else para.push(line.trim())
  }
  flushPara()
  return blocks
}

function inline(text: string): ReactNode[] {
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).map((part, i) => {
    if (part.startsWith('`') && part.endsWith('`') && part.length > 1) {
      return (
        <code key={i} className={styles.inlineCode}>
          {part.slice(1, -1)}
        </code>
      )
    }
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={i}>{part.slice(2, -2)}</strong>
    }
    return part
  })
}

export function Markdown({ source, streaming }: { source: string; streaming?: boolean }) {
  const blocks = parseBlocks(source)

  return (
    <div className={styles.md} data-streaming={streaming || undefined}>
      {blocks.map((block, i) => {
        switch (block.kind) {
          case 'p':
            return <p key={i}>{inline(block.text)}</p>
          case 'ul':
            return (
              <ul key={i}>
                {block.items.map((it, j) => (
                  <li key={j}>{inline(it)}</li>
                ))}
              </ul>
            )
          case 'ol':
            return (
              <ol key={i}>
                {block.items.map((it, j) => (
                  <li key={j}>{inline(it)}</li>
                ))}
              </ol>
            )
          case 'code':
            return (
              <figure key={i} className={styles.codeBlock}>
                <figcaption className={styles.codeHead}>
                  <span>{block.lang}</span>
                  <CopyButton text={block.text} label="Copy code" />
                </figcaption>
                <pre>
                  <code>{block.text}</code>
                </pre>
              </figure>
            )
        }
      })}
      {streaming && blocks.length === 0 && <p />}
    </div>
  )
}
