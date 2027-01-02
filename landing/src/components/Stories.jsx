import React, { useState } from 'react'
import { ArrowUpRight, Check, Copy, FileCode2, GitBranch, RotateCcw, Search, Sparkles, CornerDownRight, Folder, BookOpen } from 'lucide-react'
import '../styles/stories.css'

const changes = [
  ['src/theme.ts', 'Keep saved preferences first.', [
    ' export function initialTheme() {',
    '   const saved = readTheme()',
    '-  return saved ?? "light"',
    '+  const system = systemTheme()',
    '+  return saved ?? system',
    ' }'
  ]],
  ['src/theme.test.ts', 'Cover a first visit in dark mode.', [
    ' describe("initialTheme", () => {',
    '+  it("follows the system on first visit", () => {',
    '+    mockSavedTheme(null)',
    '+    mockSystemTheme("dark")',
    '+    expect(initialTheme()).toBe("dark")',
    '+  })',
    ' })'
  ]],
  ['README.md', 'Tell people what changes on first launch.', [
    ' ## Appearance',
    ' ',
    '-Light mode is the default.',
    '+Atlas starts with your system theme.',
    '+Choose Light or Dark in Settings to override it.'
  ]]
]

export function Review() {
  const [file, setFile] = useState(0)
  const [query, setQuery] = useState('')
  const matches = changes.filter(([path]) => path.toLowerCase().includes(query.trim().toLowerCase()))
  const selected = matches.includes(changes[file]) ? changes[file] : matches[0]
  return <section className="story review" id="review">
    <small>01　/　GIT REVIEW</small>
    <h2>See what changed.<br/><em>Line by line.</em></h2>
    <p>Follow a change from the implementation to the tests and the release notes. Search the sample project or choose a file to inspect its diff.</p>
    <div className="stage">
      <div className="repo">
        <div className="repoTop"><GitBranch size={16}/> atlas / main <span>Example · 3 changed files</span></div>
        <div className="tree">
          <label><Search size={15}/><input type="search" placeholder="Filter files" aria-label="Filter example files" value={query} onChange={e=>setQuery(e.target.value)}/></label>
          {matches.map(entry => <button key={entry[0]} aria-pressed={entry===selected} onClick={()=>setFile(changes.indexOf(entry))}>
            <FileCode2 size={16}/>{entry[0]}<span>M</span></button>)}
        </div>
        <div className="patch" aria-live="polite">
          {selected ? <>
            <strong>{selected[1]}</strong>
            {selected[2].map((line,i)=><div key={i} className={line.startsWith('+')?'added':line.startsWith('-')?'removed':''}>
              <span>{i+1}</span>{line}</div>)}
          </> : <button onClick={()=>setQuery('')}>No files found. Clear search ↗</button>}
        </div>
      </div>
    </div>
  </section>
}

const skills = [
  ['Explain a concept', 'Walk me through the theme fallback.', 'Start with the user-visible behavior. Trace one example through the code. End with the edge case most likely to surprise a new contributor.'],
  ['Summarize notes', 'Turn these release notes into a handoff.', 'Separate decisions from open questions. For each action item, include its owner and deadline only if the notes specify them.'],
  ['Draft a short email', 'Tell beta testers about the theme change.', 'Lead with what changed. Include the setting that overrides it. Close with one specific request for feedback.']
]

export function Workflow() {
  const [steered, setSteered] = useState(false)
  const [index, setIndex] = useState(0)
  return <section className="story" id="workflow">
    <small>02　/　WORKING TOGETHER</small>
    <h2>Change direction<br/><em>mid-conversation.</em></h2>
    <div className="pair">
      <div className="tile">
        <h3>Steer a running task.</h3>
        <p>Remember an edge case after you hit send? Add it while the agent works. You can edit or withdraw a pending instruction.</p>
        <div className="mini">
          <small>STEERING DEMO</small>
          <div className="bubble">Update the theme defaults and docs.</div>
          <div className="reply"><img src="/mascot-icon.png" alt="" width="29"/>Reading theme.ts and README.md</div>
          <div aria-live="polite">{steered && <>
            <div className="bubble">Leave the docs alone for now.</div>
            <div className="reply"><Check size={17}/>Got it. I’ll only edit theme.ts.</div>
          </>}</div>
          <button className="action" onClick={()=>setSteered(!steered)}>{steered?<><RotateCcw size={16}/>Replay example</>:<>Steer: skip the docs <ArrowUpRight size={16}/></>}</button>
        </div>
      </div>
      <div className="tile">
        <h3>Teach it your routine.</h3>
        <p>Save repeatable instructions as skills. Keep them with a project or reuse personal skills across workspaces.</p>
        <div className="mini">
          <label className="skill"><Sparkles size={17}/><select aria-label="Example skill" value={index} onChange={e=>setIndex(Number(e.target.value))}>
            {skills.map(([name],i)=><option key={name} value={i}>{name}</option>)}
          </select></label>
          <div aria-live="polite">
            <div className="bubble">{skills[index][1]}</div>
            <small>SKILL.md　/　EXCERPT</small>
            <p>{skills[index][2]}</p>
          </div>
        </div>
      </div>
    </div>
  </section>
}

export function Memory() {
  const [compact, setCompact] = useState(false)
  return <section className="story split memory" id="context">
    <div><small>03　/　LONGER SESSIONS</small>
      <h2>Keep the decisions.<br/><em>Free up context.</em></h2>
      <p>See how much of the model’s context window you’re using. Compact earlier turns into a summary without deleting the conversation from disk.</p>
      <div className="local"><Folder size={18}/> Local history <CornerDownRight size={15}/> Workspace <CornerDownRight size={15}/> Chat</div>
    </div>
    <div className="panel">
      <small>CONTEXT WINDOW　/　SIMULATION</small>
      <div aria-live="polite">
        <div className="count">{compact?'24':'84'}% <span>{compact?'24,000':'84,000'} / 100,000 tokens</span></div>
        <div className="meter" aria-hidden="true">{Array.from({length:50},(_,i)=><i key={i} className={i<(compact?12:42)?'filled':''}/>)}</div>
        <div className="summary"><BookOpen size={20}/><div><strong>{compact?'Summary + recent messages':'Full conversation'}</strong>
          <p>{compact?'Keep saved themes. Use the system default on first visit. Next: verify the dark-mode test.':'Earlier turns include file reads, several proposed fixes, Git diffs and a decision about saved preferences.'}</p></div></div>
      </div>
      <button className="action" onClick={()=>setCompact(!compact)}>{compact?'Reset example':'Try compaction'} {compact?<RotateCcw size={16}/>:<ArrowUpRight size={16}/>}</button>
    </div>
  </section>
}

const prompts = [
  ['Onboard to a repo', 'Trace one request from the UI to storage. Name the files and functions involved, and explain where validation happens. Don’t edit anything.'],
  ['Review my changes', 'Read the working diff. Look for behavior changes, edge cases and missing tests. Rank findings by impact and cite the relevant files.'],
  ['Fix a regression', 'Compare the current implementation with the latest commit. Explain the likely regression, propose the smallest fix, then wait for approval before editing.'],
  ['Write a handoff', 'Summarize this session for the next developer. Include decisions, changed files, what was verified and the next unresolved question.']
]

export function Prompts(){
  const [copied, setCopied] = useState('')
  async function copy(title, prompt){
    try {
      await navigator.clipboard.writeText(prompt)
      setCopied(title)
    } catch {
      setCopied('Select the prompt text to copy it manually.')
    }
  }
  return <section className="story" id="prompts">
    <small>PROMPT LIBRARY</small><h2>Start with a <em>real task.</em></h2>
    <div className="pair">{prompts.map(([title, prompt])=>
      <div key={title} className="prompt"><h3>{title}</h3><p>{prompt}</p>
        <button onClick={()=>copy(title,prompt)} aria-label={'Copy prompt: '+title}>{copied===title?<><Check size={15}/>Copied</>:<><Copy size={15}/>Copy prompt</>}</button>
      </div>)}</div>
    <div role="status">{copied && (prompts.some(([title])=>title===copied)?'Copied: '+copied:copied)}</div>
  </section>
}
