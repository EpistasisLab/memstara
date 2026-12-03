// To trace how this module is used, follow its import in main.tsx.
import {useEffect, useMemo, useState} from 'react';
import {ReactFlow, Background, Controls, MarkerType, type Node, type Edge} from '@xyflow/react';
import {ArrowUpRight, ArrowRight, Braces, Check, Copy, FileCode2, GitBranch, Layers3, Search, Waypoints, X} from 'lucide-react';
import '@xyflow/react/dist/style.css';
import './atlas.css';
import inventory from './inventory.json';
import {layers, journeys} from './architecture';
import PipelineExplorer from './PipelineExplorer';
import AgentExplorer from './AgentExplorer';
import MatcherGuide from './MatcherGuide';
import SystemWalkthrough from './SystemWalkthrough';
type AtlasMode = 'overview'|'dependencies'|'journeys'|'pipeline'|'agents';
const views: AtlasMode[] = ['overview','dependencies','journeys','pipeline','agents'];
const requestedView = new URLSearchParams(location.search).get('view');

type FileRecord = typeof inventory.files[number];
const files = inventory.files;
const byPath = new Map(files.map(f=>[f.path,f]));
const layerById = new Map(layers.map(l=>[l.id,l]));
const initial = new URLSearchParams(location.search).get('file');
const github = `https://github.com/HyunjunA/memstara/blob/${inventory.revision}/`;

export default function Atlas(){
 const [selected,setSelected]=useState(initial&&byPath.has(initial)?initial:'viewer/web/src/App.tsx');
 const [query,setQuery]=useState('');
 const [scope,setScope]=useState('all');
 const [mode,setMode]=useState<AtlasMode>(views.includes(requestedView as AtlasMode)?requestedView as AtlasMode:'overview');
 const [journey,setJourney]=useState(0);
 const [pipelineView,setPipelineView]=useState<'map'|'execution'>('map');
 const [copied,setCopied]=useState(false);
 const current=byPath.get(selected)!;
 const incoming=useMemo(()=>files.filter(f=>f.imports.some(i=>i.target===selected)),[selected]);
 const outgoing=useMemo(()=>[...new Set(current.imports.map(i=>i.target))].map(p=>byPath.get(p)!),[current]);
 const filtered=useMemo(()=>{const q=query.trim().toLowerCase();return files.filter(f=>(scope==='all'||scope===f.layer)&&(!q||f.path.toLowerCase().includes(q)||f.symbols.some(s=>s.name.toLowerCase().includes(q))||f.routes.some(r=>r.name.toLowerCase().includes(q))));},[query,scope]);
 const counts=useMemo(()=>new Map(layers.map(l=>[l.id,files.filter(f=>f.layer===l.id).length])),[]);
 useEffect(()=>{const url=new URL(location.href);url.searchParams.set('file',selected);url.searchParams.set('view',mode==='overview'?'walkthrough':mode);history.replaceState(null,'',url);},[selected,mode]);
 useEffect(()=>{if(mode==='dependencies' && location.hash==='#learn-knowledge') document.getElementById('learn-knowledge')?.scrollIntoView({block:'start'});},[mode]);
 const choose=(path:string)=>{if(byPath.has(path)){setSelected(path);setCopied(false);}};
 const graph=useMemo(()=>{
  const before=incoming.slice(0,12), after=outgoing.slice(0,12);
  const centerY=Math.max(before.length,after.length,1)*45;
  const node=(f:FileRecord,x:number,y:number):Node=>({id:f.path,position:{x,y},data:{label:<><b>{f.path.split('/').at(-1)}</b><span>{f.path.substring(0,f.path.lastIndexOf('/'))}</span></>},sourcePosition:'right' as Node['sourcePosition'],targetPosition:'left' as Node['targetPosition'],style:{borderColor:layerById.get(f.layer)?.color},className:f.path===selected?'atlas-node selected':'atlas-node'});
  const nodes=[node(current,330,centerY),...before.map((f,i)=>node(f,0,i*90)),...after.filter(f=>!before.some(b=>b.path===f.path)).map((f,i)=>node(f,660,i*90))];
  const edges:Edge[]=[...before.map(f=>({id:f.path+'->'+selected,source:f.path,target:selected})),...after.map(f=>({id:selected+'->'+f.path,source:selected,target:f.path}))].map(e=>({...e,markerEnd:{type:MarkerType.ArrowClosed,color:'#7186a7'},style:{stroke:'#7186a7',strokeWidth:1.3}}));
  return {nodes,edges,hidden:Math.max(0,incoming.length-12)+Math.max(0,outgoing.length-12)};
 },[current,incoming,outgoing,selected]);
 const openFile=(f:FileRecord)=>{choose(f.path);setMode('dependencies');};
 if(mode==='overview') return <SystemWalkthrough onExplore={path=>{if(path)choose(path);setMode('dependencies');const url=new URL(location.href);url.hash='';history.replaceState(null,'',url);window.scrollTo({top:0});}}/>;
 return <div className="atlas">
  <header className="atlas-header"><a className="brand" href="/developer.html"><span className="brand-icon"><Waypoints size={23}/></span><span>Memstara <b>Code Atlas</b></span></a><div className="header-right"><span className="snapshot-dot"/> Source snapshot <code>{inventory.fingerprint.slice(0,8)}</code><a href="/" className="workspace-link">Open workspace <ArrowUpRight size={15}/></a></div></header>
  <section className="atlas-intro"><div><p className="eyebrow">DEVELOPER WORKSPACE / SYSTEM EXPLORER</p><h1>Follow the code.<br/><span>Understand the system.</span></h1><p className="intro-copy">From research workspace to model execution. Explore the architecture,<br className="desktop-break"/> inspect dependencies, and find the source behind every layer.</p></div><div className="atlas-metrics"><div><strong>{files.length}</strong><span>source files</span></div><div><strong>{layers.length}</strong><span>system layers</span></div><div><strong>{files.reduce((n,f)=>n+new Set(f.imports.map(i=>i.target)).size,0)}</strong><span>import links</span></div></div></section>
  <main className={`atlas-workbench ${mode==='agents'?'agent-mode':''}`}>
   <aside className="atlas-explorer" aria-label="Source explorer"><div className="panel-heading"><span><FileCode2 size={16}/> Source explorer</span><small>{filtered.length}</small></div><div className="explorer-tools"><label className="search-box"><Search size={16}/><input aria-label="Search files, symbols or endpoints" value={query} onChange={e=>setQuery(e.target.value)} placeholder="File, symbol, or endpoint…"/>{query&&<button aria-label="Clear search" onClick={()=>setQuery('')}><X size={14}/></button>}</label><select aria-label="Filter by layer" value={scope} onChange={e=>setScope(e.target.value)}><option value="all">All system layers</option>{layers.map(l=><option key={l.id} value={l.id}>{l.name} ({counts.get(l.id)})</option>)}</select></div><div className="file-list">{filtered.map(f=><button key={f.path} aria-pressed={selected===f.path} onClick={()=>choose(f.path)} title={f.path}><span className="file-dot" style={{background:layerById.get(f.layer)?.color}}/><span><b>{f.path.split('/').at(-1)}</b><small>{f.path.slice(0,f.path.lastIndexOf('/'))}</small></span>{f.localChanges&&<i title="Local changes">●</i>}</button>)}{!filtered.length&&<p className="empty">No matching source files.<br/>Try another symbol or layer.</p>}</div><div className="explorer-foot">● Local changes · metadata only<br/>Credentials and run artifacts are not indexed.</div></aside>
   <section className="atlas-center" aria-label="Architecture explorer"><nav className="atlas-tabs" aria-label="Atlas views">{([{id:'overview',name:'Start here',icon:Layers3},{id:'dependencies',name:'Dependencies',icon:GitBranch},{id:'journeys',name:'Reading paths',icon:Waypoints},{id:'pipeline',name:'Pipeline internals',icon:Waypoints},{id:'agents',name:'Agent Explorer',icon:Waypoints}] as const).map(t=><button key={t.id} aria-pressed={mode===t.id} onClick={()=>setMode(t.id)}><t.icon size={16}/>{t.name}</button>)}</nav>
    {mode==='agents'?<AgentExplorer onSource={path=>{choose(path);setMode('dependencies');}} onRecords={()=>{setPipelineView('execution');setMode('pipeline');}}/>:mode==='pipeline'?<PipelineExplorer onSource={choose} initialView={pipelineView}/>:mode==='dependencies'?<div className="dependency-view">{(selected==='src/memstara/mcp_servers/matcher.py'||selected.startsWith('src/memstara/matcher/')||selected==='src/memstara/pipeline/selection_search.py')&&<MatcherGuide onSource={choose}/>}<div className="map-heading"><div><p className="eyebrow">02 / STATIC IMPORTS</p><h2>{current.path.split('/').at(-1)}</h2></div><span className="tag">One-hop neighborhood</span></div><p className="muted graph-note">Arrow: importer → imported file. Includes type-only and conditional imports; this is not a runtime call graph. Python uses AST; JS/TS uses literal import scanning.</p><div className="graph-captions"><span>Imported by · {incoming.length}</span><span>Selected file</span><span>Imports · {outgoing.length}</span></div><div className="dependency-canvas"><ReactFlow key={selected} nodes={graph.nodes} edges={graph.edges} fitView fitViewOptions={{padding:.2,maxZoom:1}} minZoom={.15} maxZoom={1.6} nodesDraggable={false} nodesConnectable={false} onNodeClick={(_,node)=>choose(node.id)} colorMode="dark" proOptions={{hideAttribution:true}}><Background gap={24} color="#25354c"/><Controls showInteractive={false}/></ReactFlow></div>{graph.hidden>0&&<p className="muted graph-note">{graph.hidden} additional connections are listed in the inspector. The diagram limits each side to 12 files for readability.</p>}{!incoming.length&&!outgoing.length&&<p className="muted graph-note">No resolved imports. This file can still be loaded by a prompt loader, CLI, HTTP request or runtime registry.</p>}</div>:<div className="reading-paths"><p className="eyebrow">03 / GUIDED CODE READING</p><h2>Trace a feature end to end.</h2><div className="journey-tabs">{journeys.map((j,i)=><button key={j.name} aria-pressed={journey===i} onClick={()=>setJourney(i)}>{j.name}</button>)}</div><p className="muted">{journeys[journey].description}</p><ol>{journeys[journey].files.map(([path,caption],i)=><li key={path}><button onClick={()=>choose(path)} aria-pressed={path===selected}><span>{String(i+1).padStart(2,'0')}</span><div><b>{caption}</b><code>{path}</code></div><ArrowUpRight size={17}/></button></li>)}</ol><p className="muted">Curated reading order. Arrows do not claim direct function calls.</p></div>}
   </section>
   <aside className="atlas-inspector" aria-label="File inspector"><div className="panel-heading"><span><Braces size={17}/> File inspector</span><span className="tag">{current.path.split('.').at(-1)}</span></div><div className="inspector-body"><p className="eyebrow" style={{color:layerById.get(current.layer)?.color}}>{layerById.get(current.layer)?.name}</p><h2>{current.path.split('/').at(-1)}</h2><code className="source-path">{current.path}</code><p className="muted">{layerById.get(current.layer)?.description}</p><div className="file-stats"><span>{current.lines.toLocaleString()} lines</span><span>{current.symbols.length} symbols</span></div><div className="source-actions"><a href={github+current.path} target="_blank" rel="noreferrer">Source at commit <ArrowUpRight size={14}/></a><button aria-label="Copy source path" onClick={()=>{void navigator.clipboard.writeText(current.path).then(()=>setCopied(true)).catch(()=>setCopied(false));}}>{copied?<Check size={15}/>:<Copy size={15}/>}</button></div>{current.localChanges&&<p className="local-note">Local edits are indexed. The GitHub link shows the base commit and may differ or be unavailable for a new file. Copy the path to open your working copy.</p>}<p className="source-revision">Base {inventory.revision.slice(0,8)} · file {current.hash}</p><button className="dependency-shortcut" onClick={()=>setMode('dependencies')}><GitBranch size={15}/> Explore dependencies <ArrowRight size={15}/></button>
   <details open><summary>Symbols <span>{current.symbols.length}</span></summary><ul className="symbol-list">{current.symbols.map((s,i)=><li key={i}><span title={s.kind}>{s.kind==='function'?'ƒ':s.kind==='class'?'C':'·'}</span><a href={github+current.path+(current.localChanges?'':`#L${s.line}`)} target="_blank" rel="noreferrer">{s.name}</a><small>L{s.line}</small></li>)}</ul>{!current.symbols.length&&<p className="muted">No extracted declarations.</p>}</details>
   <details><summary>Endpoints & path references <span>{current.routes.length}</span></summary><p className="muted">Decorated routes are labeled with HTTP methods. Other entries are literal path references, not verified routes.</p>{current.routes.map((r,i)=><div className="endpoint" key={i}><code>{r.name}</code><small>{r.kind} · L{r.line}</small></div>)}</details>
   <details><summary>Imports <span>{outgoing.length}</span></summary>{outgoing.map(f=><button className="connection" key={f.path} onClick={()=>openFile(f)}>{f.path}<ArrowUpRight size={13}/></button>)}</details>
   <details><summary>Imported by <span>{incoming.length}</span></summary>{incoming.map(f=><button className="connection" key={f.path} onClick={()=>openFile(f)}>{f.path}<ArrowUpRight size={13}/></button>)}</details>
   </div></aside>
  </main><footer className="atlas-footer"><div><b>Source map and read-only execution inspection.</b><p>Coverage: Memstara runtime, viewer, prompts, tests and scripts. External library source, private notes and deployment configuration are outside this inventory. Execution records load only after selection in Pipeline internals.</p></div><div><span>Refresh after code changes</span><code>.venv/bin/python scripts/build_code_atlas.py</code><small>Rebuild the web app afterward. Verify freshness with --check.</small></div></footer>
 </div>;
}
