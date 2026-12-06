import type { ToolCall, ToolResult } from '../types'
import { REGISTERED_TOOLS } from '../data/mock'

export type ScriptStep =
  | { kind: 'assistant'; delay: number; content: string; tool_calls?: ToolCall[]; stream?: boolean }
  | { kind: 'tool'; delay: number; result: ToolResult; duration_ms: number }

const WANTS_UNREGISTERED_TOOL = /\b(write|unregistered|unknown tool|save to)\b/i

// Client-side mirror of src/harness/providers/fake_model.py plus the
// registry's unknown-tool path, so the UI can rehearse both outcomes.
export function scriptFor(text: string, nextCallNumber: number): ScriptStep[] {
  const callId = `call_${nextCallNumber}`

  if (WANTS_UNREGISTERED_TOOL.test(text)) {
    const error = `unknown tool 'write_file'`
    return [
      {
        kind: 'assistant',
        delay: 620,
        content: '',
        tool_calls: [{ id: callId, name: 'write_file', arguments: { path: 'notes.md', content: text } }],
      },
      { kind: 'tool', delay: 380, result: { tool_call_id: callId, error }, duration_ms: 0 },
      {
        kind: 'assistant',
        delay: 520,
        stream: true,
        content: `The registry refused \`write_file\`, so nothing touched disk. Registered tools: ${REGISTERED_TOOLS.map((t) => `\`${t}\``).join(', ')}.`,
      },
    ]
  }

  const listing = ['README.md', 'calculator.py', 'test_calculator.py']
  return [
    {
      kind: 'assistant',
      delay: 620,
      content: '',
      tool_calls: [{ id: callId, name: 'list_files', arguments: { path: '.' } }],
    },
    {
      kind: 'tool',
      delay: 420,
      result: { tool_call_id: callId, result: listing },
      duration_ms: 2 + (text.length % 5),
    },
    {
      kind: 'assistant',
      delay: 520,
      stream: true,
      content: `Finished. Tool reported: ${listing.join(', ')}`,
    },
  ]
}
