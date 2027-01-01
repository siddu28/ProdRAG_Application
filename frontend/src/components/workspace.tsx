"use client";
import {useEffect,useState} from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {Plus,ChevronRight,ChartNoAxesColumn,CheckCheck,ClipboardCheck,Compass,FileText,Files,Layers3,LogOut,Menu,MessageSquare,Monitor,PanelLeft,Search,ShieldCheck,UserRound,UsersRound,X, type LucideIcon} from "lucide-react";
import {Account,Entry,api,ApiError,errorText} from "@/lib/atlas";
import {Button} from "./ui/button";
import {LinkedAccounts} from "./google";
import Chat from "./chat";
import Documents from "./documents";
import dynamic from "next/dynamic";
import Memories from "./memories";
import {Administration,AuditLog} from "./administration";
import {Brand,ThemeButton} from "./brand";

const Evaluation=dynamic(()=>import("./evaluation"),{loading:()=><p role="status">Loading evaluation...</p>});
type Props={account: Account;refresh:()=>Promise<void>;signOut:()=>void;connectionNotice:string};
const menu:[string,string,LucideIcon,string?][]=[
 ["home","Overview",Compass],["chats","Conversations",MessageSquare,"chat.ask"],
 ["documents","Documents",Files,"documents.read"],["memories","Memory",Layers3],
 ["reviews","Approvals",ClipboardCheck,"documents.review"],["users","Administration",UsersRound,"users.manage"],
 ["audit","Audit log",ShieldCheck,"audit.read"],["evaluation","Evaluation",ChartNoAxesColumn],["profile","My account",UserRound]
];
function openView(){return new URLSearchParams(window.location.search).get("view")||"home"}

export default function Workspace({account,refresh,signOut,connectionNotice}:Props){
 const [view,setView]=useState(openView);
 const [thread,setThread]=useState(()=>new URLSearchParams(location.search).get("thread"));
 const [generation,restart]=useState(0);
 const [small,setSmall]=useState(false);
 const [drawer,setDrawer]=useState(false);
 const [busy,setBusy]=useState(false);
 const [message,setMessage]=useState("");
 const [confirm,setConfirm]=useState(false);
 const allowed=menu.filter(([id])=>id!=="chats"||account.permissions.includes("documents.read")).filter(([, , ,permission])=>!permission||account.permissions.includes(permission));
 const active=allowed.find(([id])=>id===view)||menu[0];
 const [section,title]=active;
 useEffect(()=>{
   const back=()=>{setView(openView());setThread(new URLSearchParams(location.search).get("thread"))};window.addEventListener("popstate",back);
   return ()=>window.removeEventListener("popstate",back);
 },[]);
 function openChat(id="new"){go("chats",id)}
 function go(id:string,chat:string|null=null){
   if(chat==="new")restart(n=>n+1);setThread(chat);
   window.history.pushState(null,"",id==="home"?"/":"?view="+id+(chat?"&thread="+encodeURIComponent(chat):""));setView(id);setMessage("");setDrawer(false);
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
 const [search,setSearch]=useState(false);
 const name=account.display_name||account.username;
 const words=name.split(/\s+/);
 const initials=(words.length>1?Array.from(words[0])[0]+Array.from(words.at(-1)!)[0]:Array.from(name).slice(0,2).join("")).toUpperCase();
 const currentChat=thread==="new"?new URLSearchParams(location.search).get("thread"):thread;
 const sidebar=<>
   <div className="sidebrand"><Brand/><button aria-label="Close navigation" className="mobile" onClick={()=>setDrawer(false)}><X/></button></div>
   <nav aria-label="Workspace">
    {allowed.some(a=>a[0]==="chats")&&<button className="startchat" aria-label="New chat" title="New chat" onClick={()=>openChat()}><Plus/><span>New chat</span></button>}
    {allowed.map(([id,name,Icon])=><button key={id} title={name} aria-label={name} aria-current={section===id?"page":undefined} onClick={()=>go(id)}><Icon/><span>{name}</span></button>)}
   </nav>
   {section==="chats"&&thread&&account.chats.length>0&&<div className="recents">
    <div className="eyebrow">Recent chats</div>
    {account.chats.slice(0,4).map(c=><button key={c.id} title={c.title} aria-current={currentChat===c.id?"true":undefined} onClick={()=>openChat(c.id)}><MessageSquare size={15}/><span>{c.title}</span></button>)}
   </div>}
   <div className="sidefoot">
    <button className="person" onClick={()=>go("profile")} title="My account"><b>{initials}</b><span>{name}<small>{account.role_name}</small></span></button>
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
    <span>Workspace</span><ChevronRight size={14}/><strong>{title}</strong><div className="ml-auto flex gap-2">
     {allowed.some(a=>a[0]==="chats")&&<Dialog.Root open={search} onOpenChange={setSearch}>
      <Dialog.Trigger asChild><Button variant="ghost" size="icon" aria-label="Search conversations"><Search size={19}/></Button></Dialog.Trigger>
      <Dialog.Portal><Dialog.Overlay className="shade"/><Dialog.Content className="reader" aria-describedby={undefined}>
       <div className="flex justify-between items-center mb-4"><Dialog.Title>Search conversations</Dialog.Title><Dialog.Close aria-label="Close search"><X size={18}/></Dialog.Close></div>
       <Library chats={chats} openChat={id=>{setSearch(false);openChat(id)}}/>
      </Dialog.Content></Dialog.Portal>
     </Dialog.Root>}
     <ThemeButton/></div>
   </header>
   <main className={section==="chats"&&thread?"chatpage":"content"} key={section}>
   {connectionNotice&&<div className="notice" role="status">Connection interrupted. Showing the last loaded view. <button onClick={()=>void refresh()} className="underline">Reconnect</button></div>}
   {message && <div className="notice" role="status">{message}</div>}
   {section==="evaluation"?<Evaluation/>:section==="users"?<Administration refresh={refresh}/>:section==="audit"?<AuditLog refresh={refresh}/>:
   section==="memories"?<Memories account={account} refresh={refresh} openChat={openChat}/>:section==="documents"||section==="reviews"?<Documents account={account} refresh={refresh} reviews={section==="reviews"}/>:section==="home"?<>
    <section className="hero">
      <div className="eyebrow"><span/>Synaptra · Enterprise RAG</div>
      <h1>Welcome, <em>{name}.</em></h1>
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
      {allowed.some(a=>a[0]==="chats")&&<section className="box"><div className="boxhead"><h2>Recent conversations</h2><button onClick={()=>go("chats")}>View all</button></div><Rows openChat={openChat} entries={chats.slice(0,5)} type="chats"/></section>}
      {allowed.some(a=>a[0]==="documents")&&<section className="box"><div className="boxhead"><h2>Your uploads</h2><button onClick={()=>go("documents")}>View library</button></div><Rows entries={files.slice(0,5)} type="documents"/></section>}
    </div>
   </>:section==="chats"&&thread?<Chat key={thread+generation} initial={thread} account={account} refresh={refresh} close={()=>go("chats")} />:section==="profile"?<>
     <h1>My account</h1>
     <section className="box profile"><div className="person"><b>{initials}</b><span>{name}<small>{account.role_name}</small></span></div>
       <dl><dt>Departments</dt><dd>{account.departments.join(", ")||"None assigned"}</dd><dt>Automatic memory</dt><dd>{account.auto_memory?"On":"Off"}</dd><dt>Active sessions</dt><dd>{account.active_session_count}</dd></dl>
       <div className="flex flex-wrap gap-3">
       <Button disabled={busy} onClick={()=>logout()}><LogOut size={16}/>Sign out</Button>

       {account.permissions.includes("audit.read")&&<Diagnostics/>}
       {account.active_session_count>1&&<Button variant="outline" onClick={()=>setConfirm(true)}>Sign out other sessions</Button>}
       </div>
     </section>
     <LinkedAccounts refresh={refresh} passwordButton={<PasswordDialog refresh={refresh} username={account.username}/>}/>
   </>:<>
    <div className="sectiontitle"><h1>{title}</h1><Button onClick={()=>openChat()}><Plus size={18}/>New chat</Button></div>
    <Library openChat={openChat} chats={chats}/>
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

function Diagnostics(){
 const [report,setReport]=useState<{status:string;checks:Record<string,{ok:boolean;ms:number|null}>}>();
 const [pending,setPending]=useState(false);
 const [error,setError]=useState("");
 async function check(){
   setPending(true);setError("");setReport(undefined);
   try{setReport(await api<NonNullable<typeof report>>("diagnostics"))}
   catch(err){setError(errorText(err))}
   finally{setPending(false)}
 }
 return <Dialog.Root onOpenChange={open=>{if(open)void check()}}>
  <Dialog.Trigger asChild><Button variant="outline"><Monitor size={16}/>Service health</Button></Dialog.Trigger>
  <Dialog.Portal><Dialog.Overlay className="shade"/><Dialog.Content className="modal">
   <Dialog.Title>Service health</Dialog.Title>
   <Dialog.Description>Checks are cached for five seconds. Groq shows known cooldowns without sending a prompt.</Dialog.Description>
   {error&&<p role="alert">{error}</p>}
   {report&&<div className="grid gap-3">
    <strong className="capitalize" role="status">{report.status}</strong>
    {Object.entries(report.checks).map(([name,state])=>
      <div key={name} className="flex items-center justify-between gap-2">
       <span>{name}</span>
       <span>{name==="Groq cooldown"?(state.ok?"No full cooldown":"All cooling down"):
          state.ms===null?"Timed out":(state.ok?"Ready":"Unavailable")+" · "+state.ms+" ms"}</span>
      </div>)}
   </div>}
   <div className="flex justify-end gap-3 mt-5">
    <Dialog.Close asChild><Button variant="outline">Close</Button></Dialog.Close>
    <Button disabled={pending} onClick={check}>{pending?"Checking…":"Check again"}</Button>
   </div>
  </Dialog.Content></Dialog.Portal>
 </Dialog.Root>
}

function PasswordDialog({refresh,username}:{refresh:Props["refresh"];username:string}){
 const [open,setOpen]=useState(false);
 const [saving,setSaving]=useState(false);
 const [error,setError]=useState("");
 const [done,setDone]=useState(false);
 async function submit(event:React.FormEvent<HTMLFormElement>){
   event.preventDefault();
   if(saving)return;
   const fields=new FormData(event.currentTarget);
   const current=String(fields.get("current")), next=String(fields.get("next"));
   if(Array.from(next.trim()).length<15 || new Set(next).size<2)
     return setError("Use at least 15 characters and avoid repeating a single character.");
   if(current===next)return setError("Choose a different password.");
   if(next!==fields.get("confirm"))return setError("The new passwords don’t match.");
   setError("");setSaving(true);
   try{
     await api("password",{current_password:current,new_password:next});
     setDone(true);setOpen(false);await refresh();
   }catch(err){setError(errorText(err))}
   finally{setSaving(false)}
 }
 return <Dialog.Root open={open} onOpenChange={value=>{
   if(!saving){setError("");setDone(false);setOpen(value)}
 }}>
   <Dialog.Trigger asChild><Button variant="outline">Change password</Button></Dialog.Trigger>
   {done&&<p role="status" className="w-full">Password changed. Your other sessions have been signed out.</p>}
   <Dialog.Portal><Dialog.Overlay className="shade"/><Dialog.Content className="modal">
     <Dialog.Title>Change password</Dialog.Title>
     <Dialog.Description>Use at least 15 characters. This signs you out of all other sessions, including Streamlit.</Dialog.Description>
     <form onSubmit={submit} className="grid gap-4">
       <input type="hidden" name="username" autoComplete="username" value={username}/>
       {Object.entries({current:"Current password",next:"New password",confirm:"Confirm new password"}).map(([key,label])=>
         <label key={key} className="grid gap-2">{label}
           <span className="input"><input type="password" name={key} required maxLength={256}
             autoComplete={key==="current"?"current-password":"new-password"}/></span>
         </label>)}
       {error&&<p role="alert">{error}</p>}
       <div className="flex gap-3 justify-end">
         <Dialog.Close asChild><Button type="button" disabled={saving} variant="outline">Cancel</Button></Dialog.Close>
         <Button type="submit" disabled={saving}>{saving?"Saving…":"Update password"}</Button>
       </div>
     </form>
   </Dialog.Content></Dialog.Portal>
 </Dialog.Root>
}

type Row=Entry&{id?:string};
type ChatLink={openChat?:(id:string)=>void};
function Library({chats,openChat}:{chats:Row[]}&ChatLink){
 const [query,setQuery]=useState("");
 return <section className="box">
   <div className="input"><Search/><input type="search" aria-label="Filter list" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Filter this list"/></div>
   <Rows openChat={openChat} type="chats" entries={chats.filter(r=>[r.title,r.detail,r.tag].join(" ").toLowerCase().includes(query.trim().toLowerCase()))} filtered={!!query}/>
 </section>
}
function Rows({entries,type,filtered,openChat}:{entries:Row[];type:string;filtered?:boolean}&ChatLink){

 if(!entries.length)return <div className="empty"><CheckCheck size={24}/>{filtered?"No results for this search.":"Nothing here yet."}</div>
 const Icon=menu.find(([id])=>id===type)?.[2]||Files;
 return <>{entries.map((r,i)=>{
   const line=<><Icon size={18}/><div>{r.title}{r.detail&&<small>{r.detail}</small>}</div>{r.id?<ChevronRight size={16}/>:r.tag&&<span>{r.tag}</span>}</>;
   return r.id?<button key={r.id} className="row" onClick={()=>openChat?.(r.id!)}>{line}</button>:<div key={i} className="row">{line}</div>
 })}
 </>
}
