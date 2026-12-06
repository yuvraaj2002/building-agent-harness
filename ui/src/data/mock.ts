import type { Message, Session } from '../types'

export const MODEL_NAME = 'fake-model'
export const REGISTERED_TOOLS = ['list_files', 'read_file']

let counter = 0
export function uid(prefix = 'm'): string {
  counter += 1
  return `${prefix}_${Date.now().toString(36)}${counter.toString(36)}`
}

type Draft = Omit<Message, 'id' | 'created_at'> & { at: number }

function build(start: number, drafts: Draft[]): Message[] {
  return drafts.map(({ at, ...rest }) => ({ id: uid(), created_at: start + at, ...rest }))
}

const CALCULATOR_SOURCE = `"""Minimal calculator used as an agent workspace fixture."""


def add(a: float, b: float) -> float:
    return a + b


def subtract(a: float, b: float) -> float:
    return a - b


def multiply(a: float, b: float) -> float:
    return a * b


def divide(a: float, b: float) -> float:
    # Intentionally unsafe: division by zero is not handled.
    return a / b`

const PATCH = `--- a/calculator.py
+++ b/calculator.py
@@ -17,3 +17,5 @@
 def divide(a: float, b: float) -> float:
-    # Intentionally unsafe: division by zero is not handled.
+    if b == 0:
+        raise ValueError("Cannot divide by zero.")
     return a / b`

export function createMockSessions(): Session[] {
  const now = Date.now()
  const minute = 60_000
  const hour = 60 * minute

  const listStart = now - 45 * minute
  const listFiles: Session = {
    id: 'demo-list-files',
    title: 'List workspace files',
    model: MODEL_NAME,
    updated_at: listStart + 1_900,
    messages: build(listStart, [
      { at: 0, role: 'user', content: 'What files are in the workspace?' },
      {
        at: 420,
        role: 'assistant',
        content: '',
        tool_calls: [{ id: 'call_1', name: 'list_files', arguments: { path: '.' } }],
      },
      {
        at: 431,
        role: 'tool',
        content: 'README.md, calculator.py, test_calculator.py',
        tool_result: {
          tool_call_id: 'call_1',
          result: ['README.md', 'calculator.py', 'test_calculator.py'],
        },
        duration_ms: 3,
      },
      {
        at: 1_900,
        role: 'assistant',
        content: 'Finished. Tool reported: README.md, calculator.py, test_calculator.py',
      },
    ]),
  }

  const calcStart = now - 3 * minute
  const calculator: Session = {
    id: 'demo-calculator',
    title: 'Fix calculator divide-by-zero',
    model: `${MODEL_NAME} · scripted`,
    updated_at: calcStart + 9_400,
    messages: build(calcStart, [
      {
        at: 0,
        role: 'user',
        content:
          'Run the calculator fixture and fix the divide-by-zero bug. Keep the change minimal and prove it with tests.',
      },
      {
        at: 640,
        role: 'assistant',
        content: "I'll inspect the fixture before touching anything.",
        tool_calls: [{ id: 'call_1', name: 'list_files', arguments: { path: 'fixtures/calculator' } }],
      },
      {
        at: 655,
        role: 'tool',
        content: '',
        tool_result: { tool_call_id: 'call_1', result: ['README.md', 'calculator.py', 'test_calculator.py'] },
        duration_ms: 2,
      },
      {
        at: 1_480,
        role: 'assistant',
        content: '',
        tool_calls: [
          { id: 'call_2', name: 'read_file', arguments: { path: 'fixtures/calculator/calculator.py' } },
        ],
      },
      {
        at: 1_492,
        role: 'tool',
        content: CALCULATOR_SOURCE,
        tool_result: { tool_call_id: 'call_2', result: CALCULATOR_SOURCE },
        duration_ms: 1,
      },
      {
        at: 3_100,
        role: 'assistant',
        content: '`divide` passes `b` straight through. Patching it to raise a `ValueError` instead.',
        tool_calls: [
          {
            id: 'call_3',
            name: 'apply_patch',
            arguments: { path: 'fixtures/calculator/calculator.py', patch: PATCH.replace('@@ -17,3', '@@ -15,3') },
          },
        ],
      },
      {
        at: 3_118,
        role: 'tool',
        content: '',
        tool_result: {
          tool_call_id: 'call_3',
          error: 'patch rejected: hunk 1 does not apply at calculator.py:15 (context mismatch)',
        },
        duration_ms: 6,
      },
      {
        at: 4_620,
        role: 'assistant',
        content: 'Context offset was wrong. Retrying with the hunk anchored at line 17.',
        tool_calls: [
          { id: 'call_4', name: 'apply_patch', arguments: { path: 'fixtures/calculator/calculator.py', patch: PATCH } },
        ],
      },
      {
        at: 4_633,
        role: 'tool',
        content: '',
        tool_result: { tool_call_id: 'call_4', result: { applied: true, files_changed: 1, insertions: 2, deletions: 1 } },
        duration_ms: 5,
      },
      {
        at: 6_050,
        role: 'assistant',
        content: '',
        tool_calls: [{ id: 'call_5', name: 'run_tests', arguments: { command: 'pytest -q', cwd: 'fixtures/calculator' } }],
      },
      {
        at: 6_870,
        role: 'tool',
        content: '',
        tool_result: { tool_call_id: 'call_5', result: '.....\n5 passed in 0.02s' },
        duration_ms: 812,
      },
      {
        at: 9_400,
        role: 'assistant',
        content: [
          'Fixed. `divide` now raises a `ValueError` with a clear message instead of leaking a raw `ZeroDivisionError`, and `test_divide_by_zero` asserts the new contract.',
          '',
          '```python',
          'def divide(a: float, b: float) -> float:',
          '    if b == 0:',
          '        raise ValueError("Cannot divide by zero.")',
          '    return a / b',
          '```',
          '',
          '**Verification**',
          '- `pytest -q` reports 5 passed',
          '- Changed files: `calculator.py`, `test_calculator.py`',
          '- One rejected patch, recovered on retry',
        ].join('\n'),
      },
    ]),
  }

  const unknownStart = now - 26 * hour
  const unknown: Session = {
    id: 'demo-unknown-tool',
    title: 'Registry rejects unknown tool',
    model: MODEL_NAME,
    updated_at: unknownStart + 2_300,
    messages: build(unknownStart, [
      { at: 0, role: 'user', content: 'Write a short summary of the loop to notes.md.' },
      {
        at: 510,
        role: 'assistant',
        content: '',
        tool_calls: [
          {
            id: 'call_1',
            name: 'write_file',
            arguments: { path: 'notes.md', content: '# Harness loop\n\nuser → model → tool → model' },
          },
        ],
      },
      {
        at: 514,
        role: 'tool',
        content: "unknown tool 'write_file'",
        tool_result: { tool_call_id: 'call_1', error: "unknown tool 'write_file'" },
        duration_ms: 0,
      },
      {
        at: 2_300,
        role: 'assistant',
        content:
          "The registry only exposes `list_files` and `read_file`, so `write_file` was refused before anything touched disk. That's the contract: the model proposes, the runtime validates.\n\nHere's the summary inline instead:\n\n1. The user message enters the session.\n2. The model proposes a tool call.\n3. The registry executes it and returns a `ToolResult`.\n4. The result goes back as a `tool` message and the model answers.",
      },
    ]),
  }

  return [listFiles, calculator, unknown]
}

export const SUGGESTIONS: { label: string; prompt: string }[] = [
  { label: 'list', prompt: 'What files are in the workspace?' },
  { label: 'loop', prompt: 'The model proposes. The runtime validates.' },
  { label: 'policy', prompt: 'Try an unregistered tool: write notes.md' },
]
