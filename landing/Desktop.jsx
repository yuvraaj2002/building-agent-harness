import React, {useState} from 'react'
import {PanelLeft,PanelRight,FolderOpen,ChevronRight,ChevronDown,GitBranch,FileCode2,Check,ArrowUp,Plus,Files,GitCompare,Image,CornerDownRight,MessageSquare,SlidersHorizontal} from 'lucide-react'
import './desktop.css'

const tasks = [
  {
    title:'Design the welcome card', file:'Welcome.css', prompt:'Give the welcome card a sunset glow. Keep the mascot front and center.',
    trace:'Read Welcome.tsx and Welcome.css', result:'I warmed up the sky and softened the corners. The mascot now sits above the horizon.',
    follow:'What about the text contrast?', answer:'I added a dark fade behind the title so it stays legible over the glow.',
    lines:[' .welcome {','   display: grid;','   position: relative;','-  background: #20212b;','-  border-radius: 8px;','+  background: var(--dusk);','+  border-radius: 20px;','+  overflow: hidden;',' }','',' .mascot {','-  width: 64px;','+  width: 108px;','+  place-self: center;','   z-index: 1;',' }','',' .title {','-  color: #eee;','+  color: #fff;','+  background: linear-gradient(','+    transparent, #17101ce6','+  );',' }']
  },
  {
    title:'Remember the theme',file:'theme.ts',prompt:'Respect the system theme on first launch. Don’t overwrite an existing choice.',
    trace:'Searched for readTheme · Read theme.ts',result:'The previous fallback always chose light mode. Now it checks the system when there’s no saved theme.',
    follow:'What if I picked light on a dark Mac?',answer:'Your saved preference still wins. The fallback only runs if readTheme returns null or undefined.',
    lines:[' export function initialTheme() {','   const saved = readTheme()','-  return saved ?? "light"','+  return saved ?? systemTheme()',' }','','+function systemTheme() {','+  const dark = matchMedia(','+    "(prefers-color-scheme: dark)"','+  )','+  return dark.matches','+    ? "dark"','+    : "light"','+}']
  },
  {
    title:'Write the release notes',file:'CHANGELOG.md',prompt:'Turn the changes in this branch into release notes for our beta testers.',
    trace:'Checked Git status · Read the diff',result:'I added the new welcome screen and theme behavior to the changelog, without the implementation details.',
    follow:'Include a quick way to change it back.',answer:'Added the path to Appearance in Settings and explained when the preference takes effect.',
    lines:[' # Atlas','','+## Next release','+','+### A warmer welcome','+Our mascot has a new home on','+the start screen.','+','+### Appearance','+Atlas follows your system theme','+on first launch.','+','+Prefer a fixed theme? Choose','+Light or Dark under Settings →','+Appearance. Your choice applies','+immediately and stays saved.','+',' ## Previous release']
  }
]

function Inspector({task,source,setSource}) {
  let oldLine=0, newLine=0
  return <div className="inspector">
    <div className="deskBar"><div className="viewModes">{['Changes','File'].map((label,i)=>
      <button key={label} aria-pressed={source===i} onClick={()=>setSource(i)}>{i?<Files/>:<GitCompare/>}{label}</button>)}</div><PanelRight/></div>
    <div className="listing">
      <div className="fileTitle"><FileCode2/>{task.file}<Stats task={task}/></div>
      {task.lines.map((line,i)=>{
        const add=line.startsWith('+'), remove=line.startsWith('-')
        if(!add) oldLine++
        if(!remove) newLine++
        if(source && remove) return null
        const body=line.slice(1)
        const colon=body.indexOf(':')
        return <div key={i} className={'row '+(source?'':add?'insert':remove?'erase':'')}>
          <span>{remove?oldLine:newLine}</span>
          <div>{!source && line[0]}{colon>0?<><b>{body.slice(0,colon)}</b>{body.slice(colon)}</>:body}</div>
        </div>
      })}
    </div>
  </div>
}

function Stats({task}) {
  const count = prefix => task.lines.filter(line=>line.startsWith(prefix)).length
  return <span className="stats">+{count('+')} <span>−{count('-')}</span></span>
}

export default function Demo(){
  const [selected,choose]=useState(0)
  const [source,setSource]=useState(0)
  const [showCode,toggle]=useState(false)
  const task=tasks[selected]
  function pick(i){choose(i);setSource(0);toggle(false)}
  return <section id="demo" aria-label="Interactive Harness product preview">
    <div className="deskModes">{['Design','Code','Document'].map((label,i)=><button key={label} aria-pressed={selected===i} onClick={()=>pick(i)}>{label}</button>)}</div>
    <div className={'desktop '+(showCode?'showCode':'')}>
      <div className="rail">
        <div className="deskBar"><div className="traffic"><i/><i/><i/></div><PanelLeft/></div>
        <div className="railLabel">Workspaces</div>
        <div className="folder"><FolderOpen/>Atlas<ChevronDown/></div>
        {tasks.map(({title},i)=><button key={title} aria-pressed={i===selected} onClick={()=>pick(i)}><MessageSquare/>{title}</button>)}
        <div className="folder"><FolderOpen/>Field Notes<ChevronRight/></div>
        <div className="folder"><FolderOpen/>Studio<ChevronRight/></div>
        <div className="railLabel">Recent chats</div>
        <div className="recent">Explore the API<br/>Fix the empty state<br/>Review keyboard shortcuts</div>
        <div className="identity"><img alt="" src="/mascot-icon.png"/>Harness<SlidersHorizontal/></div>
      </div>
      <div className="conversation">
        <div className="deskBar"><FolderOpen/>Atlas <ChevronRight/><strong>{task.title}</strong></div>
        <div key={selected} aria-live="polite" className="thread">
          {selected===0 && <div className="attachment"><div className="postcard"><img src="/harness-mascot.webp" alt="Harness mascot over a sunset"/>Welcome to Atlas</div><span><Image/>welcome.webp</span></div>}
          <div className="question">{task.prompt}</div>
          <div className="operation"><Check/>{task.trace}</div>
          <div className="answer"><img src="/mascot-icon.png" alt="Harness"/>{task.result}</div>
          <button className="changed" onClick={()=>{setSource(0);toggle(true)}}><FileCode2/>{task.file}<Stats task={task}/><ChevronRight/></button>
          <div className="question">{task.follow}</div>
          <div className="answer"><CornerDownRight/>{task.answer}</div>
        </div>
        <div className="draft"><Plus/>Ask a follow-up… <span>DeepSeek Flash</span><ArrowUp/></div>
      </div>
      <Inspector task={task} source={source} setSource={setSource}/>
    </div>
    <div className="demoCaption"><GitBranch/>Interactive example · Atlas / main
      <button onClick={()=>toggle(!showCode)}>{showCode?'View chat':'View diff'}</button>
    </div>
  </section>
}
