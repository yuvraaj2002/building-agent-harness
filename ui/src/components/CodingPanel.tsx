import { useMemo, useState } from 'react'
import { WORKSPACE_FILES, type Workspace } from '../data/mock'
import type { Session } from '../types'
import { FileIcon } from './Icons'
import styles from './CodingPanel.module.css'

type CodeFile = { path: string; language: string; content: string; source: 'workspace' | 'tool' }

function collectFiles(session: Session | undefined, workspace: Workspace): CodeFile[] {
  const seeded: CodeFile[] = (WORKSPACE_FILES[workspace.id] ?? []).map((f) => ({
    ...f,
    source: 'workspace',
  }))
  const byPath = new Map<string, CodeFile>(seeded.map((f) => [f.path, f]))

  for (const message of session?.messages ?? []) {
    if (message.role === 'assistant') {
      for (const call of message.tool_calls ?? []) {
        if (call.name === 'read_file' && typeof call.arguments.path === 'string') {
          const path = call.arguments.path
          if (!byPath.has(path)) {
            byPath.set(path, {
              path,
              language: guessLanguage(path),
              content: '// Awaiting file contents from tool result…',
              source: 'tool',
            })
          }
        }
      }
    }
    if (message.role === 'tool' && message.tool_result && !message.tool_result.error) {
      const result = message.tool_result.result
      if (Array.isArray(result)) {
        for (const entry of result) {
          if (typeof entry !== 'string') continue
          if (!byPath.has(entry)) {
            byPath.set(entry, {
              path: entry,
              language: guessLanguage(entry),
              content: `// Listed by list_files\n// Open via read_file to load contents.`,
              source: 'tool',
            })
          }
        }
      }
    }
  }

  return [...byPath.values()].sort((a, b) => a.path.localeCompare(b.path))
}

function guessLanguage(path: string): string {
  if (path.endsWith('.rs')) return 'rust'
  if (path.endsWith('.go')) return 'go'
  if (path.endsWith('.ts') || path.endsWith('.tsx')) return 'typescript'
  if (path.endsWith('.py')) return 'python'
  if (path.endsWith('.md')) return 'markdown'
  return 'text'
}

export function CodingPanel({ session, workspace }: { session?: Session; workspace: Workspace }) {
  const files = useMemo(() => collectFiles(session, workspace), [session, workspace])
  const [selectedPath, setSelectedPath] = useState<string | null>(null)
  const activePath =
    selectedPath && files.some((f) => f.path === selectedPath) ? selectedPath : (files[0]?.path ?? '')
  const active = files.find((f) => f.path === activePath)

  return (
    <div className={styles.panel}>
      <aside className={styles.tree} aria-label="Workspace files">
        <div className={styles.treeHead}>
          <span className={styles.treeTitle}>{workspace.name}</span>
          <span className={styles.treeMeta}>{files.length} files</span>
        </div>
        <ul className={styles.fileList}>
          {files.map((file) => {
            const selected = file.path === active?.path
            return (
              <li key={file.path}>
                <button
                  type="button"
                  className={`${styles.fileBtn} ${selected ? styles.fileBtnActive : ''}`}
                  onClick={() => setSelectedPath(file.path)}
                  aria-current={selected ? 'page' : undefined}
                >
                  <FileIcon size={15} />
                  <span className={styles.fileName}>{file.path}</span>
                  {file.source === 'tool' ? <span className={styles.badge}>tool</span> : null}
                </button>
              </li>
            )
          })}
        </ul>
      </aside>

      <section className={styles.editor} aria-label="Code preview">
        {active ? (
          <>
            <header className={styles.editorHead}>
              <span className={styles.editorPath}>{active.path}</span>
              <span className={styles.editorLang}>{active.language}</span>
            </header>
            <pre className={styles.code}>
              <code>
                {active.content.split('\n').map((line, i) => (
                  <div key={i} className={styles.line}>
                    <span className={styles.lineNo}>{i + 1}</span>
                    <span className={styles.lineText}>{line || ' '}</span>
                  </div>
                ))}
              </code>
            </pre>
          </>
        ) : (
          <div className={styles.empty}>No files in this workspace yet.</div>
        )}
      </section>
    </div>
  )
}
