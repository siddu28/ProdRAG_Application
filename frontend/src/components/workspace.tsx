"use client";
import {useEffect,useState} from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {ArrowUpRight,ArrowLeft,ChevronRight,ChartNoAxesColumn,CheckCheck,ClipboardCheck,Compass,FileText,Files,Layers3,LoaderCircle,LogOut,Menu,MessageSquare,Monitor,PanelLeft,Search,ShieldCheck,UserRound,UsersRound,X, type LucideIcon} from "lucide-react";
import {Account,Entry,Message,api,ApiError,errorText} from "@/lib/atlas";
import {Button} from "./ui/button";
import {Brand,ThemeButton} from "./brand";

type Props={account: Account;refresh:()=>Promise<void>;signOut:()=>void};
const menu:[string,string,LucideIcon,string?][]=[
 ["home","Overview",Compass],["chats","Conversations",MessageSquare,"chat.ask"],
 ["documents","Documents",Files,"documents.read"],["memories","Memory",Layers3],
 ["reviews","Approvals",ClipboardCheck,"documents.review"],["users","Administration",UsersRound,"users.manage"],
 ["audit","Audit log",ShieldCheck,"audit.read"],["profile","My account",UserRound]
];
const original:Record<string,string>={chats:"",documents:"documents",memories:"memories",reviews:"documents",users:"administration",audit:"administration",evaluation:"evaluation"};
function legacy(view:string){
 const host=window.location.hostname==="localhost"?"localhost":"127.0.0.1";
 return "http://"+host+":8501/"+original[view]
}
function openView(){return new URLSearchParams(window.location.search).get("view")||"home"}

export default function Workspace({account,refresh,signOut}:Props){
 const [view,setView]=useState(openView);
 const [small,setSmall]=useState(false);
 const [drawer,setDrawer]=useState(false);
 const [busy,setBusy]=useState(false);
 const [message,setMessage]=useState("");
 const [confirm,setConfirm]=useState(false);
 const allowed=menu.filter(([, , ,permission])=>!permission||account.permissions.includes(permission));
 const active=allowed.find(([id])=>id===view)||menu[0];
 const [section,title]=active;
 useEffect(()=>{
   const back=()=>setView(openView());window.addEventListener("popstate",back);
   return ()=>window.removeEventListener("popstate",back);
 },[]);
 function go(id:string){
   window.history.pushState(null,"",id==="home"?"/":"?view="+id);setView(id);setMessage("");setDrawer(false);
   window.scrollTo(0,0);
 }
 async function logout(others=false){
   setBusy(true);setMessage("");
   try{
     const result=await api<{removed:number}>(others?"logout-others":"logout",{});
     if(!others)return signOut();
     setMessage("Other sessions signed out · "+result.removed);await refresh()
   }catch(err){if(err instanceof ApiError && err.status===401)signOut();else setMessage(errorText(err))}
   finally{setBusy(false);setConfirm(false)}
 }
 const initials=account.username.slice(0,2).toUpperCase();
 const sidebar=<>
   <div className="sidebrand"><Brand/><button aria-label="Close navigation" className="mobile" onClick={()=>setDrawer(false)}><X/></button></div>
   <nav aria-label="Workspace">
    {allowed.map(([id,name,Icon])=><button key={id} title={name} aria-label={name} aria-current={section===id?"page":undefined} onClick={()=>go(id)}><Icon/><span>{name}</span></button>)}
    <a href={legacy("evaluation")} target="_blank" rel="noreferrer" title="Evaluation in Streamlit"><ChartNoAxesColumn/><span>Evaluation</span><ArrowUpRight className="ml-auto external"/></a>
   </nav>
   <div className="sidefoot">
    <button className="person" onClick={()=>go("profile")} title="My account"><b>{initials}</b><span>{account.username}<small>{account.role_name}</small></span></button>
    <Button variant="ghost" size="icon" aria-label="Sign out" title="Sign out" disabled={busy} onClick={()=>logout()}><LogOut size={19}/></Button>
   </div>
 </>;
 const chats=account.chats.map(c=>({title:c.title,detail:"",tag:"",id:c.id}));
 const files=account.files.map(f=>({title:f.filename,detail:f.chunks+" chunks",tag:""}));
 return <div className={"shell"+(small?" compact":"")}>
  <aside>{sidebar}</aside>
  <Dialog.Root open={drawer} onOpenChange={setDrawer}>
   <Dialog.Portal><Dialog.Overlay className="shade"/><Dialog.Content aria-describedby={undefined} className="drawer"><Dialog.Title className="sr-only">Navigation</Dialog.Title>{sidebar}</Dialog.Content></Dialog.Portal>
  </Dialog.Root>
  <div className="desk">
   <header><Button aria-label="Toggle sidebar" onClick={()=>setSmall(!small)} variant="ghost" size="icon" className="desktop"><PanelLeft size={20}/></Button>
    <Button aria-label="Open navigation" onClick={()=>setDrawer(true)} variant="ghost" size="icon" className="mobile"><Menu size={21}/></Button>
    <span>Workspace</span><ChevronRight size={14}/><strong>{title}</strong><div className="ml-auto"><ThemeButton/></div>
   </header>
   <main className="content" key={section}>
   {message && <div className="notice" role="status">{message}</div>}
   {section==="home"?<>
    <section className="hero">
      <div className="eyebrow"><span/>Atlas · Enterprise RAG</div>
      <h1>Welcome, <em>{account.username}.</em></h1>
      <p>{account.departments.join(" · ")||"Personal workspace"} <span>/</span> <strong>{account.role_name}</strong></p>
    </section>
    <div className="stats">
     {[[MessageSquare,"Conversations",chats.length,"chats"],[FileText,"Your uploads",files.length,"documents"],[Monitor,"Active sessions",account.active_session_count,"profile"]].map(v=>{
       const [Icon,label,count,id]=v as [LucideIcon,string,number,string];
       if(!allowed.some(a=>a[0]===id))return null;
       return <button key={id} onClick={()=>go(id)}><Icon size={21}/><span>{label}</span><strong>{count}</strong><ChevronRight size={16}/></button>
     })}
    </div>
    <div className="panes">
      {allowed.some(a=>a[0]==="chats")&&<section className="box"><div className="boxhead"><h2>Recent conversations</h2><button onClick={()=>go("chats")}>View all</button></div><Rows entries={chats.slice(0,5)} type="chats" refresh={refresh}/></section>}
      {allowed.some(a=>a[0]==="documents")&&<section className="box"><div className="boxhead"><h2>Your uploads</h2><button onClick={()=>go("documents")}>View library</button></div><Rows entries={files.slice(0,5)} type="documents" refresh={refresh}/></section>}
    </div>
    <p className="hint">For new chats and edits, <a href={legacy("chats")} target="_blank" rel="noreferrer">open Streamlit <ArrowUpRight size={14}/></a></p>
   </>:section==="profile"?<>
     <h1>My account</h1>
     <section className="box profile"><div className="person"><b>{initials}</b><span>{account.username}<small>{account.role_name}</small></span></div>
       <dl><dt>Departments</dt><dd>{account.departments.join(", ")||"None assigned"}</dd><dt>Automatic memory</dt><dd>{account.auto_memory?"On":"Off"}</dd><dt>Active sessions</dt><dd>{account.active_session_count}</dd></dl>
       <div className="flex flex-wrap gap-3">
       <Button disabled={busy} onClick={()=>logout()}><LogOut size={16}/>Sign out</Button>
       {account.active_session_count>1&&<Button variant="outline" onClick={()=>setConfirm(true)}>Sign out other sessions</Button>}
       </div>
     </section>
   </>:<>
    <div className="sectiontitle"><h1>{title}</h1><Button asChild variant="outline"><a href={legacy(section)} target="_blank" rel="noreferrer">Open in Streamlit <ArrowUpRight size={16}/></a></Button></div>
    <Library key={section} section={section} chats={chats} refresh={refresh}/>
   </>}
   </main>
  </div>
  <Dialog.Root open={confirm} onOpenChange={setConfirm}>
   <Dialog.Portal><Dialog.Overlay className="shade"/><Dialog.Content className="modal"><Dialog.Title>Sign out other sessions?</Dialog.Title>
    <Dialog.Description>This will also sign you out of Streamlit and any other devices. This window will stay signed in.</Dialog.Description>
    <div className="flex gap-3 justify-end"><Dialog.Close asChild><Button variant="outline">Cancel</Button></Dialog.Close><Button disabled={busy} onClick={()=>logout(true)}>Confirm</Button></div>
   </Dialog.Content></Dialog.Portal>
  </Dialog.Root>
 </div>
}

type Row=Entry&{id?:string};
type Refresh=Pick<Props,"refresh">;
function useList<T,>(path:string,refresh:Props["refresh"]){
 const [data,setData]=useState<T[]>();
 const [error,setError]=useState("");
 const [retry,setRetry]=useState(0);
 useEffect(()=>{
   if(!path)return;
   const controller=new AbortController();
   setError("");
   api<T[]>(path,undefined,controller.signal).then(setData).catch(err=>{
     if(controller.signal.aborted)return;
     if(err instanceof ApiError && err.status===401) void refresh();
     else setError(errorText(err));
   });
   return ()=>controller.abort();
 },[path,retry,refresh]);
 const state=error?<div className="notice" role="alert">{error} <button onClick={()=>setRetry(n=>n+1)}>Retry</button></div>:!data?<LoaderCircle className="animate-spin m-6" aria-label="Loading"/>:null;
 return {data,state};
}
function Library({section,chats,refresh}:{section:string;chats:Row[]}&Refresh){
 const [query,setQuery]=useState("");
 const {data,state}=useList<Row>(section==="chats"?"":section,refresh);
 const rows=section==="chats"?chats:data;
 return <section className="box">
   <div className="input"><Search/><input type="search" aria-label="Filter list" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Filter this list"/></div>
   {rows?<Rows type={section} entries={rows.filter(r=>[r.title,r.detail,r.tag].join(" ").toLowerCase().includes(query.trim().toLowerCase()))} filtered={!!query} refresh={refresh}/>:state}
 </section>
}
function Rows({entries,type,filtered,refresh}:{entries:Row[];type:string;filtered?:boolean}&Refresh){
 const [thread,setThread]=useState<Row>();
 if(!entries.length)return <div className="empty"><CheckCheck size={24}/>{filtered?"No results for this search.":"Nothing here yet."}</div>
 const Icon=menu.find(([id])=>id===type)?.[2]||Files;
 return <>{entries.map((r,i)=>{
   const line=<><Icon size={18}/><div>{r.title}{r.detail&&<small>{r.detail}</small>}</div>{r.id?<ChevronRight size={16}/>:r.tag&&<span>{r.tag}</span>}</>;
   return r.id?<button key={r.id} className="row" onClick={()=>setThread(r)}>{line}</button>:<div key={i} className="row">{line}</div>
 })}
 <Dialog.Root open={!!thread} onOpenChange={o=>{if(!o)setThread(undefined)}}>
  <Dialog.Portal><Dialog.Overlay className="shade"/><Dialog.Content className="reader" aria-describedby={undefined}>
    <Dialog.Close asChild><Button variant="outline"><ArrowLeft size={16}/>Back</Button></Dialog.Close>
    <Dialog.Title>{thread?.title}</Dialog.Title>
    {thread?.id && <Thread id={thread.id} refresh={refresh}/>}
  </Dialog.Content></Dialog.Portal>
 </Dialog.Root></>
}
function Thread({id,refresh}:{id:string}&Refresh){
 const {data,state}=useList<Message>("thread?id="+id,refresh);
 return state||<>{data?.length?data.map((m,i)=><article key={i}><strong>{m.role==="user"?"You":"Atlas"}</strong><p>{m.content}</p></article>):<p>No messages yet.</p>}</>
}
