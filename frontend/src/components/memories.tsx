"use client";
import {useEffect,useState} from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {ArrowUpRight,BookOpen,Brain,History,LoaderCircle,Pencil,Plus,RefreshCw,Search,SlidersHorizontal,Trash2,UserRound,X} from "lucide-react";
import {Account,api,ApiError,errorText} from "@/lib/atlas";
import {Button} from "./ui/button";
import "./documents.css";
import "./memories.css";

const kinds={
 name:{label:"Name",icon:UserRound},
 fact:{label:"Fact",icon:BookOpen},
 preference:{label:"Preference",icon:SlidersHorizontal},
 episode:{label:"Experience",icon:History}
};
type Kind=keyof typeof kinds;
type Memory={id:string;kind:Kind;body:string;updated_at:string;automatic:boolean;source_thread?:string};
type Task={operation:"add"|"edit"|"forget";item?:Memory};
type Props={account:Account;refresh:()=>Promise<void>;openChat:(id:string)=>void};

export default function Memories({account,refresh,openChat}:Props){
 const [items,setItems]=useState<Memory[]>([]);
 const [serial,reload]=useState(0);
 const [loading,setLoading]=useState(true);
 const [busy,setBusy]=useState(false);
 const [failure,setFailure]=useState("");
 const [notice,setNotice]=useState("");
 const [task,setTask]=useState<Task>();
 const [kind,setKind]=useState<Kind>("fact");
 const [filter,setFilter]=useState("All");
 const [search,setSearch]=useState("");
 const [body,setBody]=useState("");
 useEffect(()=>{
  const ctrl=new AbortController();
  setLoading(true);
  api<Memory[]>("memories",undefined,ctrl.signal).then(setItems).catch(err=>{
   if(ctrl.signal.aborted)return;
   setItems([]);setFailure(errorText(err));
   if(err instanceof ApiError&&err.status===401)void refresh()
  }).finally(()=>{if(!ctrl.signal.aborted)setLoading(false)});
  return ()=>ctrl.abort()
 },[serial,refresh]);
 function start(operation:Task["operation"],item?:Memory){
  setTask({operation,item});setBody(item?.body||"");setKind(item?.kind||"fact");setFailure("");setNotice("")
 }
 async function save(){
  if(busy)return;
  setBusy(true);setFailure("");setNotice("");
  try{
   if(task){
    await api("memories",{operation:task.operation,id:task.item?.id,kind,body:body.trim()});
    setNotice(task.operation==="forget"?"Memory deleted.":"Memory saved.");
    setTask(undefined);setFilter("All");setSearch("");reload(n=>n+1)
   }else{
    await api("memories",{operation:"automatic",enabled:!account.auto_memory});
    await refresh();
   }
  }catch(err){
   setFailure(errorText(err));
   if(err instanceof ApiError&&err.status===401)void refresh()
  }finally{setBusy(false)}
 }
 const tabs=["All","Profile","Preferences","Experiences"];
 const fits=(m:Memory,f:string)=>f==="All"||(f==="Profile"?["name","fact"].includes(m.kind):m.kind===(f==="Preferences"?"preference":"episode"));
 const visible=items.filter(m=>fits(m,filter)&&m.body.toLowerCase().includes(search.trim().toLowerCase()));
 const deleting=task?.operation==="forget";
 const hasName=items.some(m=>m.kind==="name");
 return <div className="library memories">
  <div className="sectiontitle"><div><h1>Memory</h1><p>What Synaptra remembers across your conversations.</p></div>
   <div className="actions">
    <Button size="icon" aria-label="Refresh memories" variant="outline" disabled={loading||busy} onClick={()=>{setFailure("");reload(n=>n+1)}}><RefreshCw size={17}/></Button>
    <Button disabled={busy||loading} onClick={()=>start("add")}><Plus size={18}/>Add memory</Button>
   </div>
  </div>
  <section className="memory-switch">
   <Brain size={30}/>
   <div><h2>Automatic memory</h2><p>{account.auto_memory?"Synaptra can save useful details and experiences as you chat.":"Automatic saving is off. Existing memories remain available."}</p></div>
   <button role="switch" aria-label="Automatic memory" aria-checked={account.auto_memory} disabled={busy} onClick={()=>void save()}><span/></button>
  </section>
  {notice&&<div className="receipt" role="status">{notice}<button aria-label="Dismiss" onClick={()=>setNotice("")}><X size={17}/></button></div>}
  {failure&&!task&&<p role="alert" className="notice">{failure}</p>}
  <section className="box">
   <div className="tools">
    <div className="actions">{tabs.map(t=><button key={t} aria-pressed={filter===t} onClick={()=>setFilter(t)}>{t} <b>{items.filter(m=>fits(m,t)).length}</b></button>)}</div>
    <div className="input"><Search/><input type="search" aria-label="Search memories" placeholder="Search memories" value={search} onChange={e=>setSearch(e.target.value)}/></div>
   </div>
   {loading?<LoaderCircle className="animate-spin m-6"/>:!visible.length?<div className="empty"><Brain/>{search?"No matching memories.":filter==="Experiences"?"Use Save as experience beneath a supported document answer.":"No memories here yet."}</div>:
    visible.map(m=>{
     const {icon:Icon,label}=kinds[m.kind];
     const source=account.permissions.includes("chat.ask")&&account.permissions.includes("documents.read")&&account.chats.find(c=>c.id===m.source_thread);
     return <article className="memory-item" key={m.id}>
      <span className="fileicon"><Icon size={20}/></span>
      <div><strong>{label}</strong><p>{m.automatic?"Automatically saved":"Manually saved"} · {new Date(m.updated_at).toLocaleDateString()}</p>
       {m.kind==="episode"&&m.body.includes("\n")?<details><summary>{m.body.split("\n")[0]}</summary><div>{m.body.split("\n").slice(1).join("\n")}</div></details>:<div className="memory-text">{m.body}</div>}
       {source&&<button className="origin" onClick={()=>openChat(source.id)}>Open source chat <ArrowUpRight size={14}/></button>}
      </div>
      <div className="actions">
       {m.kind!=="episode"&&<Button size="icon" variant="ghost" aria-label={"Edit "+label} disabled={busy} onClick={()=>start("edit",m)}><Pencil size={16}/></Button>}
       <Button size="icon" variant="ghost" aria-label={"Delete "+label} disabled={busy} onClick={()=>start("forget",m)}><Trash2 size={16}/></Button>
      </div>
     </article>
    })}
  </section>
  <Dialog.Root open={!!task} onOpenChange={open=>{if(!open&&!busy){setTask(undefined);setFailure("")}}}>
   <Dialog.Portal><Dialog.Overlay className="shade"/><Dialog.Content className="reader docpanel" aria-describedby={undefined}>
    <div className="boxhead"><Dialog.Title>{deleting?"Delete memory?":task?.item?"Edit memory":"Add memory"}</Dialog.Title><Dialog.Close asChild><Button size="icon" disabled={busy} variant="ghost" aria-label="Close"><X size={17}/></Button></Dialog.Close></div>
    <form onSubmit={e=>{e.preventDefault();void save()}}><fieldset disabled={busy}>
     {deleting?<><p>This removes the saved memory from your account. The original conversation will remain.</p><div className="preview">{task?.item?.body}</div></>:<>
      <label>Memory type<select disabled={!!task?.item} value={kind} onChange={e=>setKind(e.target.value as Kind)}>
       <option value="fact">Fact</option><option value="preference">Preference</option><option value="name">Name</option>
      </select></label>
      {kind==="name"&&hasName&&!task?.item&&<p>This replaces your saved name.</p>}
      <label>{kinds[kind].label}<textarea maxLength={500} required value={body} onChange={e=>setBody(e.target.value)} placeholder={kind==="name"?"Your name":kind==="preference"?"I prefer short answers with examples.":"I work in platform engineering."}/></label>
      <p>{body.length} / 500 characters</p>
     </>}
     {failure&&<div className="notice" role="alert">{failure}</div>}
     <div className="actions"><Dialog.Close asChild><Button type="button" variant="outline">Cancel</Button></Dialog.Close><Button type="submit" disabled={!deleting&&!body.trim()}>{deleting?"Delete memory":"Save memory"}</Button></div>
    </fieldset></form>
   </Dialog.Content></Dialog.Portal>
  </Dialog.Root>
 </div>
}
