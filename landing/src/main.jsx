import React from 'react'
import MascotEyes from './components/MascotEyes'
import Demo from './components/Desktop'
import {createRoot} from 'react-dom/client'
import { Agents, Providers, Toolkit } from './components/Product'
import './styles/style.css'
import './styles/product.css'
import { Review, Workflow, Memory, Prompts } from './components/Stories'
import './styles/orbit.css'

const download = import.meta.env.VITE_DMG_URL
const features = [
 ['Workspaces & chats','Open a folder, even without Git. Keep separate conversations for each task and pick them up again from local history.','atlas / 3 chats'],
 ['File explorer','Search paths, browse directories and preview code, Markdown and images alongside the conversation.','src / theme.ts'],
 ['Direct edits','Let the agent edit the selected folder directly. Follow tool calls and their results as the answer streams in.','read_file → edit_file'],
 ['Git review','Inspect working changes, compare diffs and explore commits without leaving your chat.','+ 12  − 4'],
 ['Steering & skills','Send a correction while a run is active. Reuse project or personal instructions as skills across conversations.','/ explain-concept'],
 ['Context & limits','Track token usage, compact long chats into summaries and set limits on steps and runtime.','Context  ▰▰▰▱▱  60%']
]
function Brand(){
 return <a className="brand" href="#top"><img src="/mascot-icon.png" width="34" height="34" alt=""/>Vire</a>
}
function Landscape(){
 return <svg className="sky" viewBox="0 0 1440 640" preserveAspectRatio="none" aria-hidden="true">
 {Array.from({length:160},(_,i)=><circle key={i} cx={i*719.13%1440} cy={i*i*3.73%450} r={i%4===0?1.1:.65} fill="white" opacity={.2+i%6/12}/>)}
 {['var(--soft)','var(--ink)','var(--sidebar)','var(--bg)','var(--night)'].map((color,i)=>{
 const points=Array.from({length:361},(_,j)=>{
 const y=315+i*46+140*Math.sin(j*Math.PI/360)+27*Math.sin(j/24+i*7)+12*Math.sin(j/6+i)+5*Math.sin(j*7.8+i)
 return j*4+','+y.toFixed(1)
 })
 return <polygon key={color} points={'0,640 '+points.join(' ')+' 1440,640'} fill={color}/>
 })}
 </svg>
}
function App(){
 return <main id="top">
 <header><Brand/><nav><a href="#demo">Preview</a><a href="#review">Features</a><a href="#models">Models</a><a href="#agents">Subagents</a><a href="#prompts">Prompts</a><a href="#faq">FAQ</a></nav><a className="pill" href="#mac">For macOS ↗</a></header>
 <div className="hero"><Landscape/>
 <div className="intro"><small className="badge">✦　 VIRE FOR MACOS</small>
 <h1>From question<br/>to <em>working code.</em></h1>
 <p>A desktop coding agent that works in your project. Explore files, steer edits and review the diff, all in one conversation.</p>
 <a className="primary" href="#demo">Try the preview　↓</a></div>
 <Demo/></div>
 <Providers/>
 <Review/>
 <Workflow/>
 <Toolkit features={features}/>
 <Memory/>
 <Agents/>
 <Prompts/>
 <section id="faq"><h2>Before you start.</h2>
 {[
 ['What can I try on this page?', 'Explore a sample project, inspect a diff, steer an example task and try context compaction. These demos don’t connect to a model or read files on your Mac.'],
 ['How do I continue a previous task?', 'Reopen the conversation in its workspace. Vire rebuilds the chat from your local event history, including saved messages and tool results.'],
 ['Can I change models mid-conversation?', 'Start a new chat in the same workspace to switch models. The old conversation stays with the model you originally chose.'],
 ['Does Vire run multiple subagents?', 'Not yet. The subagent panel is a design preview with example reports. You can already keep separate chats for different tasks.'],
 ['Does Vire change my actual files?', 'Yes. Edits happen directly in the selected folder. Commit or back up important work before starting, then review the changes in the Git panel.'],
 ['Where does my data go?', 'Vire stores session history on your computer. Model requests send prompts and relevant context, which can include code and tool output, to your chosen provider.'],
 ['Do I need a subscription?', 'You need a supported provider API key. Usage and billing depend on the provider and model you choose.'],
 ['Can I use a folder without Git?', 'Yes. File browsing, chat and editing work without a repository. Git views require a Git workspace.']
 ].map(([q,a])=><details key={q}><summary>{q}</summary><p>{a}</p></details>)}</section>
 <section id="mac"><div className="footerMascot" role="img" aria-label="Vire mascot"><img loading="lazy" src="/harness-mascot.webp" alt=""/><MascotEyes/></div><div><small>VIRE FOR MACOS</small><h2>{download?'Ready to build?':'Coming to Mac.'}</h2>
 {download?<a href={download} className="primary" download>↓　Download for macOS</a>:<p>The Mac installer isn’t available yet.<br/><a href="#demo">Explore the interactive preview ↑</a></p>}</div></section>
 <footer><Brand/><a href="#top">Back to top ↑</a></footer></main>
}
createRoot(document.getElementById('root')).render(<App/>)
