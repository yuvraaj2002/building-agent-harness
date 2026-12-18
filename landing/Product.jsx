import React, { useState } from 'react'
import MascotEyes from './MascotEyes'
import { BookOpen, Check, FileSearch, FolderOpen, Gauge, GitCompare, ListChecks, Route, SlidersHorizontal, SquarePen } from 'lucide-react'

const icons = [FolderOpen, FileSearch, SquarePen, GitCompare, SlidersHorizontal, Gauge]

export function Toolkit({ features }) {
  return <section id="features">
    <small>THE TOOLKIT</small>
    <h2>One place to follow<br/>every <em>change.</em></h2>
    <div className="grid">{features.map(([title, body, sample], i) => {
      const Icon = icons[i]
      return <article key={title}>
        <code><Icon size={22} strokeWidth={1.5}/>{sample}</code>
        <h3>{title}</h3><p>{body}</p>
      </article>
    })}</div>
  </section>
}

import deepseek from '@lobehub/icons-static-svg/icons/deepseek.svg'
import groq from '@lobehub/icons-static-svg/icons/groq.svg'
import openrouter from '@lobehub/icons-static-svg/icons/openrouter.svg'
import qwen from '@lobehub/icons-static-svg/icons/qwen.svg'
import openai from '@lobehub/icons-static-svg/icons/openai.svg'
import claude from '@lobehub/icons-static-svg/icons/claude.svg'
const logos = [deepseek, groq, openrouter, qwen, openai, claude]
const models = [
  ['DeepSeek', 'Desktop', 'DeepSeek Flash', 'Add your DeepSeek key in Settings and select DeepSeek Flash when you start a chat.'],
  ['Groq', 'Desktop', 'GPT-OSS 20B or 120B', 'Connect Groq with an API key, then choose the smaller or larger GPT-OSS model for a new conversation.'],
  ['OpenRouter', 'Harness API', 'Bring a model ID', 'Set up your OpenRouter key and pass a supported model ID when creating a session through the Harness API.'],
  ['Qwen', 'Via OpenRouter', 'Qwen models', 'Use the Harness API with OpenRouter and a Qwen model ID that supports tool calling. Availability depends on your provider. Qwen isn’t a separate desktop sign-in.'],
  ['ChatGPT', 'Planned', 'ChatGPT subscription', 'Sign-in with your OpenAI account is planned. A ChatGPT subscription can’t be used in Harness today.'],
  ['Claude', 'Planned', 'Claude subscription', 'Sign-in with your Anthropic account is planned. A Claude subscription can’t be used in Harness today.']
]

export function Providers() {
  const [selected, select] = useState(0)
  const [name, channel, title, description] = models[selected]
  const [paused, pause] = useState(false)
  return <section id="models">
    <h2>One workspace.<br/><em>Your choice of model.</em></h2>
    <p>Start each chat with the model you want. Your files, tools and local history stay in the same workspace.</p>
    <div className="observatory">
      <div className={'orbit' + (paused ? ' stopped' : '')}>
        <div className="buddy" key={name} aria-hidden="true">
          <img src="/harness-mascot.webp" alt=""/>
          <MascotEyes/>
        </div>
        {models.map(([label,status],i)=>
          <div className="satellite" key={label} style={{'--phase':(-12*i)+'s'}}>
            <button aria-pressed={selected===i} onClick={()=>select(i)}>
              <i className="keycap"><img alt="" src={logos[i]}/></i>
              {label}{status==='Planned' && <span>Planned</span>}
            </button>
          </div>)}
      </div>
      <div className="modelDetail">
        <div aria-live="polite" aria-atomic="true">
          <small>{channel}</small><h3>{title}</h3><p>{description}</p>
        </div>
        <button className="motion" onClick={()=>pause(!paused)}>{paused?'Resume':'Pause'} orbit</button>
      </div>
    </div>
    <div className="connections">
      {[[0,1,'Desktop','Use a DeepSeek or Groq API key in Settings.'],
        [2,3,'Harness API','Use OpenRouter to reach tool-capable models, including Qwen when available.'],
        [4,5,'Subscriptions · Planned','ChatGPT and Claude subscription sign-in isn’t available yet.']
      ].map(([a,b,heading,copy])=>
        <div key={heading}>
          <span className="showcase">{[a,b].map(i=><i key={i} className="keycap"><img src={logos[i]} alt={models[i][0]}/></i>)}</span>
          <strong>{heading}</strong>{copy}
        </div>)}
    </div>
  </section>
}

const roles = [
  [Route, 'Code explorer', 'Trace the theme preference', 'The app reads the saved theme in theme.ts. The hard-coded light fallback is the only path that ignores the system setting.'],
  [ListChecks, 'Test reviewer', 'Find missing test cases', 'Cover a first visit on a dark system, then confirm an explicit light preference wins after a reload.'],
  [BookOpen, 'Documentation', 'Draft the release note', 'On your first visit, Atlas now matches your system appearance. Choosing Light or Dark in Settings still overrides it.']
]

export function Agents() {
  const [selected, select] = useState(0)
  const [, name, task, report] = roles[selected]
  return <section id="agents" className="split">
    <div><small>SUBAGENTS · DESIGN PREVIEW</small>
      <h2>One request.<br/><em>Three perspectives.</em></h2>
      <p>Imagine handing a change to a code explorer, a test reviewer and a documentation writer. Select a role to see what each would bring back.</p>
      <p className="note">Illustrative reports only. Harness doesn’t run subagents yet.</p>
    </div>
    <div className="panel team">
      <div className="brief"><img src="/mascot-icon.png" width="42" height="42" alt=""/>Help me ship system themes in Atlas.</div>
      <div className="roles">{roles.map(([Icon, label], index) =>
        <button key={label} aria-pressed={selected === index} onClick={() => select(index)}>
          <Icon size={21} strokeWidth={1.6}/>{label}
        </button>
      )}</div>
      <div className="report" aria-live="polite" key={name}>
        <small><Check size={14}/> {name} · Sample report</small>
        <h3>{task}</h3><p>{report}</p>
      </div>
    </div>
  </section>
}
