"use client";
import {useEffect,useRef,useState} from "react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import * as Dialog from "@radix-ui/react-dialog";
import {ArrowLeft,ArrowUp,Check,Copy,FileText,History,Layers,LoaderCircle,BookOpen,X,Trash2} from "lucide-react";
import {Account,api,ApiError,errorText,Message} from "@/lib/atlas";
import {Button} from "./ui/button";
import {Mark} from "./brand";
import "./chat.css";

type Turn=Message & {id?:number;conflict?:boolean;status?:string;steps?:string[];sources?:string[];seconds?:number;calls?:number;tokens?:number;cache?:string;trace_id?:string;reference_note?:string};
type Result=Turn & {question:string;answer:string};
async function ask(thread_id:string,q:string,signal:AbortSignal,progress:(s:string)=>void):Promise<Result>{
 const response=await fetch("/api/atlas/ask",{method:"POST",signal,headers:{"Content-Type":"application/json"},body:JSON.stringify({q,thread_id})});
 if(!response.ok)throw new ApiError((await response.json()).error,response.status);
 const reader=response.body!.pipeThrough(new TextDecoderStream()).getReader();
 let pending="";
 while(true){
  const {value,done}=await reader.read();
  if(done)break;
  const lines=(pending+value).split("\n");
  pending=lines.pop()!;
  for(const line of lines){
   if(!line.trim())continue;
   const event=JSON.parse(line);
   if(event.result?.status==="error"){
     const ref=event.result.trace_id?" · Trace "+event.result.trace_id:"";
     throw new ApiError(event.result.answer+ref,event.result.retry_after?429:503);
   }
   if(event.result)return event.result;
   if(event.progress)progress(event.progress);
  }
 }
 throw new Error("Incomplete response");
}

function sourceName(chunk:string){
 return chunk.replace(/^CONTENT:\s*/,"").split("\n")[0].trim()||"Unnamed document";
}

function Evidence({chunks,focus,question,close}:{chunks:string[];focus?:string;question?:string;close:()=>void}){
 const groups=new Map<string,string[]>();
 for(const chunk of chunks){
  const name=sourceName(chunk);
  if(!groups.has(name))groups.set(name,[]);
  groups.get(name)!.push(chunk.slice(chunk.indexOf("\n")+1));
 }
 const [expanded,expand]=useState<string|null>(focus??sourceName(chunks[0]));
 const active=useRef<HTMLButtonElement>(null);
 useEffect(()=>{if(focus)active.current?.scrollIntoView({block:"nearest"})},[focus]);
 return <div className="evidence">
  <div className="source-title"><BookOpen size={19}/>Sources<Button size="icon" variant="ghost" aria-label="Close sources" onClick={close}><X size={17}/></Button></div>
  <div className="source-summary">{groups.size} {groups.size===1?"document":"documents"} · {chunks.length} {chunks.length===1?"passage":"passages"}</div>
  <p>{question}</p>
  <div className="eyebrow">Retrieved documents</div>
  {[...groups].map(([name,parts])=><article key={name}>
   <button ref={name===focus?active:null} aria-expanded={expanded===name} onClick={()=>expand(expanded===name?null:name)}>
    <FileText size={18}/><span>{name}</span><small>{parts.length}</small>
   </button>
   {expanded===name&&parts.map((text,i)=><blockquote key={i}>{text}</blockquote>)}
  </article>)}
 </div>
}

function Answer({turn:t,thread,refresh,onSources}:{onSources:(name?:string)=>void;turn:Turn;thread:string;refresh:()=>Promise<void>}){
 const [copy,setCopy]=useState("Copy answer");
 const [saving,setSaving]=useState(false);
 const [saved,setSaved]=useState(false);
 const [error,setError]=useState("");
 async function remember(){
  if(saving||saved)return;
  setSaving(true);setError("");
  try{
   let id=t.id;
   // The stream has no database ID. Resolve it only on demand from the saved transcript.
   if(!id){
    const rows=await api<Turn[]>("thread?id="+encodeURIComponent(thread));
    const matches=rows.filter(row=>row.role==="assistant"&&row.content===t.content&&(!t.trace_id||row.trace_id===t.trace_id));
    if(matches.length===1)id=matches[0].id;
   }
   if(!id){setError("Reopen this chat and select the saved answer to try again.");return}
   await api("memories",{operation:"episode",id});setSaved(true);
  }catch(err){
   setError(errorText(err));
   if(err instanceof ApiError&&err.status===401)void refresh()
  }finally{setSaving(false)}
 }
 const chunks=t.sources||[];
 const names=[...new Set(chunks.map(sourceName))];
 const stats=[t.status,t.cache&&t.cache+" cache",t.seconds!=null&&t.seconds+" s",t.calls!=null&&t.calls+(t.calls===1?" model call":" model calls"),t.tokens!=null&&t.tokens.toLocaleString()+" tokens"].filter(Boolean);
 return <div className="reply">
  <div className="speaker"><Mark/> Synaptra
   {!!names.length&&<button className="source-count" onClick={()=>onSources()}><BookOpen size={14}/>{names.length} {names.length===1?"source":"sources"}</button>}
   <button title={copy} aria-label={copy} onClick={async()=>{
    try{await navigator.clipboard.writeText(t.content);setCopy("Copied")}catch{setCopy("Copy unavailable")}
    setTimeout(()=>setCopy("Copy answer"),1800)
   }}>{copy==="Copied"?<Check size={16}/>:<Copy size={16}/>}</button>
  </div>
  <div className="prose" role={t.status==="error"?"alert":undefined}>
   <Markdown remarkPlugins={[gfm]} skipHtml components={{img:()=>null,a:({href,children})=>href&&/^https?:\/\//i.test(href)?<a href={href} target="_blank" rel="noopener noreferrer">{children}</a>:<>{children}</>}}>{t.content}</Markdown>
  </div>
  {typeof t.reference_note==="string"&&t.reference_note&&<p className="notice">{t.reference_note}</p>}
  <div className="metrics">{stats.join("  ·  ")}</div>
  {!!chunks.length&&!t.conflict&&<Button variant="outline" className="mb-3 text-xs" disabled={saving||saved} onClick={remember}>
   {saved?<Check size={15}/>:<History size={15}/>}{saved?"Saved to memory":saving?"Saving…":"Save as experience"}
  </Button>}
  {error&&<p className="notice" role="alert">{error}</p>}
  {!!chunks.length&&<div className="filenames">{names.map(n=><button key={n} onClick={()=>onSources(n)}><FileText size={14}/>{n}</button>)}</div>}
  {!!t.steps?.length&&<details><summary>How this answer was found · {t.steps.length} {t.steps.length===1?"step":"steps"}</summary>
   <ol>{t.steps.map((s,i)=><li key={i}>{s}</li>)}</ol>
   {t.trace_id&&<small>Logfire trace ID · {t.trace_id}</small>}
  </details>}
  {!!chunks.length&&<details><summary>Retrieved chunks ({chunks.length})</summary>
   {chunks.map((s,i)=><div className="passage" key={i}><strong>{i+1}. {sourceName(s)}</strong><p>{s.slice(s.indexOf("\n")+1)}</p></div>)}
  </details>}
 </div>
}

const examples=[
 [FileText,"Explore a policy","How many days of annual leave are employees entitled to?"],
 [Layers,"Compare concepts","How do Kubernetes HPA and VPA differ?"],
 [History,"Recall a discussion","Have we previously discussed troubleshooting pods?"]
] as const;

type Props={initial:string;account:Account;refresh:()=>Promise<void>;close:()=>void};
export default function Chat({initial,account,refresh,close}:Props){
 const [id,setId]=useState(initial==="new"?"":initial);
 const [turns,setTurns]=useState<Turn[]>([]);
 const [loading,setLoading]=useState(Boolean(id));
 const [draft,setDraft]=useState("");
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState("");
 const [steps,setSteps]=useState<string[]>([]);
 const [confirm,setConfirm]=useState(false);
 const input=useRef<HTMLTextAreaElement>(null);
 const scroll=useRef<HTMLDivElement>(null);
 const controller=useRef<AbortController|null>(null);
 const [selection,select]=useState<{index:number;name?:string}|null>(null);
 const [hidden,hide]=useState(false);
 const [dialog,showDialog]=useState(false);
 const index=selection?.index??turns.length-1;
 const sources=turns[index]?.sources;
 function reveal(index:number,name?:string){
  select({index,name});hide(false);
  showDialog(window.matchMedia("(max-width:1140px)").matches);
 }
 const evidence=sources?.length?<Evidence key={index+":"+selection?.name} chunks={sources} focus={selection?.name} question={turns[index-1]?.content} close={()=>{hide(true);showDialog(false)}}/>:null;
 const title=account.chats.find(c=>c.id===id)?.title||"New conversation";
 useEffect(()=>{
  const request=controller.current=new AbortController();
  if(initial!=="new")api<Turn[]>("thread?id="+encodeURIComponent(initial),undefined,request.signal)
   .then(data=>{setTurns(data);setLoading(false)})
   .catch(err=>{if(!request.signal.aborted){setError(errorText(err));if(err.status===401)void refresh()}});
  return ()=>request.abort();
 },[initial,refresh]);
 useEffect(()=>{
  if(scroll.current)scroll.current.scrollTop=scroll.current.scrollHeight;
 },[loading,turns,busy]);
 useEffect(()=>{
  if(input.current){input.current.style.height="auto";input.current.style.height=input.current.scrollHeight+"px"}
 },[draft]);
 async function send(){
  const q=draft.trim(),signal=controller.current?.signal;
  if(!q||busy||loading||!signal)return;
  select(null);hide(false);showDialog(false);
  setBusy(true);setError("");setDraft("");setSteps([]);
  setTurns(old=>[...old,{role:"user",content:q}]);
  try{
   let thread=id;
   if(!thread){
    thread=(await api<{id:string}>("create",{},signal)).id;
    if(signal.aborted)return;
    setId(thread);
    history.replaceState(null,"","?view=chats&thread="+thread);
   }
   const result=await ask(thread,q,signal,s=>setSteps(old=>[...old,s]));
   if(signal.aborted)return;
   setTurns(old=>[...old.slice(0,-1),{role:"user",content:result.question??q},{...result,role:"assistant",content:result.answer}]);
   await refresh();
  }catch(err){
   if(signal.aborted)return;
   setTurns(old=>old.slice(0,-1));
   setDraft(q);
   setError(err instanceof ApiError?errorText(err):"The connection was interrupted. Reopen the chat to check whether the answer was saved before resending.");
   if(err instanceof ApiError&&err.status===401)await refresh();
  }finally{setBusy(false);requestAnimationFrame(()=>input.current?.focus())}
 }
 async function remove(){
  setBusy(true);setConfirm(false);
  try{await api("remove",{thread_id:id});close();await refresh()}
  catch(err){setError(errorText(err));setBusy(false);if(err instanceof ApiError&&err.status===401)await refresh()}
 }
 return <>
  <div className="conversation"><div className="thread-body">
  <div className="chatbar">
   <button aria-label="All conversations" onClick={close}><ArrowLeft size={18}/></button>
   <strong>{title}</strong>
   {id&&<button disabled={busy||loading} aria-label="Delete conversation" onClick={()=>setConfirm(true)}><Trash2 size={17}/></button>}
  </div>
  <div className="timeline" ref={scroll}>
   <div className="measure">
    {loading&&!error?<LoaderCircle className="animate-spin mx-auto"/>:!loading&&!turns.length?<div className="starter">
     <div className="vista"><Mark/></div>
     <h1>What would you like to <em>explore?</em></h1>
     <p>Ask about your documents, shared knowledge or past conversations.</p>
     <div className="prompts">{examples.map(([Icon,label,q])=><button key={label} onClick={()=>{setDraft(q);input.current?.focus()}}><Icon size={19}/><strong>{label}</strong>{q}</button>)}</div>
    </div>:turns.map((t,i)=>t.role==="user"?<div key={i} className="question">{t.content}</div>:<Answer key={i} turn={t} onSources={name=>reveal(i,name)} thread={id} refresh={refresh}/>)}
    {busy&&<div role="status" className="working"><LoaderCircle size={18} className="animate-spin"/>{steps.length?steps.length+" · "+steps.at(-1):"Connecting to Synaptra…"}</div>}
   </div>
  </div>
  <div className="measure compose">
   {error&&<div role="alert" className="notice">{error} {loading&&<button onClick={()=>location.reload()}>Retry</button>}</div>}
   {!loading&&<><form onSubmit={e=>{e.preventDefault();void send()}}>
    <textarea ref={input} readOnly={busy} rows={1} aria-label="Message Synaptra" placeholder={turns.length?"Ask a follow-up…":"Ask Synaptra a question…"} maxLength={16000} value={draft} onChange={e=>setDraft(e.target.value)} onKeyDown={e=>{
     if(e.key==="Enter"&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();void send()}
    }}/>
    <Button type="submit" size="icon" aria-label="Send message" disabled={busy||!draft.trim()}><ArrowUp size={21}/></Button>
   </form><small>Enter to send · Shift + Enter for a new line</small></>}
  </div>
  </div>
  {evidence&&!hidden&&!dialog&&<section className="source-rail" aria-label="Sources">{evidence}</section>}
  </div>
  <Dialog.Root open={dialog} onOpenChange={showDialog}><Dialog.Portal><Dialog.Overlay className="shade"/>
   <Dialog.Content className="reader" aria-describedby={undefined}><Dialog.Title className="sr-only">Retrieved sources</Dialog.Title>{evidence}</Dialog.Content>
  </Dialog.Portal></Dialog.Root>
  <Dialog.Root open={confirm} onOpenChange={setConfirm}><Dialog.Portal><Dialog.Overlay className="shade"/><Dialog.Content className="modal">
   <Dialog.Title>Delete conversation?</Dialog.Title><Dialog.Description>This permanently removes “{title}” from your account in both frontends. Saved memories are managed separately.</Dialog.Description>
   <div className="flex gap-3 justify-end"><Dialog.Close asChild><Button variant="outline">Cancel</Button></Dialog.Close><Button onClick={remove}>Delete</Button></div>
  </Dialog.Content></Dialog.Portal></Dialog.Root>
 </>
}
