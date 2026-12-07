/** Default model label sent on POST /sessions (Ollama unless set to fake-model). */
export const DEFAULT_MODEL =
  (import.meta.env.VITE_HARNESS_MODEL as string | undefined)?.trim() || 'qwen3:4b'

export const MODEL_NAME = DEFAULT_MODEL
export const APP_VERSION = 'v0.1.0'
export const REGISTERED_TOOLS = ['list_files', 'read_file', 'search_files', 'git_diff']

export interface Workspace {
  id: string
  name: string
  /** Path passed as `repo` to POST /sessions (resolved by the API process cwd). */
  path: string
  branch: string
}

export const WORKSPACES: Workspace[] = [
  {
    id: 'calculator',
    name: 'calculator',
    path: 'fixtures/calculator',
    branch: 'main',
  },
]

let counter = 0
export function uid(prefix = 'm'): string {
  counter += 1
  return `${prefix}_${Date.now().toString(36)}${counter.toString(36)}`
}

export const SUGGESTIONS: { label: string; prompt: string }[] = [
  { label: 'Explore the repo', prompt: 'List the top-level files and summarize what this project looks like.' },
  { label: 'Find open issues', prompt: 'Scan the repo for TODOs, FIXMEs, and known issues, then summarize them.' },
  { label: 'Review recent changes', prompt: 'Show a concise git diff summary of recent local changes.' },
]

/** Seed files for the Coding tab before any tool results arrive. */
export const WORKSPACE_FILES: Record<string, { path: string; language: string; content: string }[]> = {
  calculator: [
    {
      path: 'calculator.py',
      language: 'python',
      content: `def add(a: float, b: float) -> float:
    return a + b

def divide(a: float, b: float) -> float:
    # Intentionally unsafe: division by zero is not handled.
    return a / b
`,
    },
    {
      path: 'README.md',
      language: 'markdown',
      content: `# Calculator fixture\n\nTiny disposable repo for agent harness experiments.\n\n**Known issue:** \`divide(a, b)\` does not handle \`b == 0\` safely.\n`,
    },
    {
      path: 'test_calculator.py',
      language: 'python',
      content: `from calculator import add, divide

def test_add():
    assert add(2, 3) == 5
`,
    },
  ],
}
