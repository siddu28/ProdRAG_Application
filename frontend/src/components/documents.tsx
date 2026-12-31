"use client";
import {useEffect,useState} from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {ChevronDown,FileText,FolderOpen,LoaderCircle,RefreshCw,Search,Upload,X} from "lucide-react";
import {Account,ApiError,errorText} from "@/lib/atlas";
import {library,Review,Version} from "@/lib/library";
import {Button} from "./ui/button";
import {DocumentAction,Task} from "./document-actions";
import "./documents.css";

type Props={account:Account;reviews:boolean;refresh:()=>Promise<void>};
export default function Documents({account,reviews,refresh}:Props){
 const [files,setFiles]=useState<Version[]>([]);
 const [inbox,setInbox]=useState<Review[]>([]);
 const [serial,reload]=useState(0);
 const [loading,setLoading]=useState(true);
 const [error,setError]=useState("");
 const [notice,setNotice]=useState("");
 const [filter,setFilter]=useState("All");
 const [query,setQuery]=useState("");
 const [task,setTask]=useState<Task>();
 const [busy,setBusy]=useState(false);
 const can=(name:string)=>account.permissions.includes(name);
 useEffect(()=>{
  const controller=new AbortController();
  setError("");setLoading(true);
  library<Version[]|Review[]>(reviews?"inbox":"inventory",undefined,undefined,controller.signal).then(rows=>{
   if(reviews)setInbox(rows as Review[]);else setFiles(rows as Version[]);
  }).catch(err=>{
   if(controller.signal.aborted)return;
   setFiles([]);setInbox([]);setError(errorText(err));
   if(err instanceof ApiError&&err.status===401)void refresh()
  }).finally(()=>{if(!controller.signal.aborted)setLoading(false)});
  return ()=>controller.abort()
 },[serial,reviews,refresh]);
 function done(message:string){
  setNotice(message);setTask(undefined);reload(n=>n+1);void refresh()
 }
 const groups=new Map<string,Version[]>();
 for(const file of files){
  if(!groups.has(file.document_id))groups.set(file.document_id,[]);
  groups.get(file.document_id)!.push(file)
 }
 const all=[...groups.values()];
 const matches=(s:string)=>s.toLowerCase().includes(query.trim().toLowerCase());
 const tabs=["All","My documents","Shared with me","Pending"];
 function fits(v:Version[],f:string){
  return f==="All"|| (f==="Pending"?v.some(r=>r.status==="pending"):v[0].shared===(f==="Shared with me"))
 }
 const shown=all.filter(g=>fits(g,filter)&&g.some(v=>matches(v.filename+" "+v.source)));
 const queue=inbox.filter(r=>matches(r.filename+" "+r.username));
 return <div className="library">
  <div className="sectiontitle"><div><h1>{reviews?"Approvals":"Documents"}</h1>
   <p>{reviews?"Inspect staged revisions before publication.":"Manage your sources, access and version history."}</p></div>
   <div className="actions"><Button aria-label="Refresh list" size="icon" variant="outline" disabled={loading} onClick={()=>{setNotice("");reload(n=>n+1)}}><RefreshCw size={17}/></Button>
   {!reviews&&can("documents.upload")&&<Button onClick={()=>setTask({title:"Upload document"})}><Upload size={17}/>Upload document</Button>}</div>
  </div>
  {notice&&<div role="status" className="receipt">{notice}<button aria-label="Dismiss" onClick={()=>setNotice("")}><X size={16}/></button></div>}
  <section className="box">
   <div className="tools">
    {!reviews&&<div className="actions">{tabs.map(t=><button key={t} aria-pressed={filter===t} onClick={()=>setFilter(t)}>{t} <b>{all.filter(v=>fits(v,t)).length}</b></button>)}</div>}
    <div className="input"><Search/><input type="search" aria-label="Search documents" placeholder="Search documents" value={query} onChange={e=>setQuery(e.target.value)}/></div>
   </div>
   {loading?<LoaderCircle className="animate-spin m-6"/>:error?<p role="alert" className="notice">{error}</p>:
    !(reviews?queue:shown).length?<div className="empty"><FolderOpen/>{query?"No matching documents.":reviews?"No pending reviews.":"No documents in this view."}</div>:
    reviews?queue.map(r=><div className="revision" key={r.id}><strong>{r.filename} · v{r.version_number}</strong>
     <p>Submitted by {r.username} · {r.chunks} {r.chunks===1?"chunk":"chunks"}</p>
     <div className="actions">{r.base_version&&<Button variant="outline" onClick={()=>setTask({title:"Compare versions",review:r})}>Compare versions</Button>}
     <Button onClick={()=>setTask({title:"Review revision",review:r})}>Review revision</Button></div>
    </div>):shown.map(versions=>{
     const f=versions[0],current=versions.find(v=>v.status==="active");
     const owned=!f.shared;
     return <details className="doc" key={f.document_id}>
      <summary><span className="fileicon"><FileText size={21}/></span>
       <div><strong>{f.filename}</strong><p>{owned?f.visibility==="private"?"Private":"Shared · "+(f.department_names?.join(", ")||f.visibility)+" · "+f.access_status:"Shared with me"} · {versions.length} {versions.length===1?"version":"versions"}</p></div>
       <div className="badges">{versions.some(v=>v.status==="pending")&&<span>Pending</span>}<span data-live={!!current}>{current?"Active · v"+current.version_number:"No active version"}</span></div><ChevronDown size={17}/></summary>
      {owned&&<div className="actions docmenu">
       {versions.length>1&&<Button variant="outline" onClick={()=>setTask({title:"Compare versions",versions})}>Compare versions</Button>}
       {(can("documents.share")||can("departments.share")||(can("documents.upload")&&f.visibility!=="private"))&&<Button variant="outline" onClick={()=>setTask({title:"Manage access",version:f})}>Manage access</Button>}
      </div>}
      {versions.map(v=>{
       const locked=v.review_state==="pending",edit=owned&&!locked&&!["failed","rejected"].includes(v.status);
       const action=(title:string)=><Button variant="outline" onClick={()=>setTask({title,version:v})}>{title}</Button>;
       return <div key={v.version_id} className="revision">
        <strong>v{v.version_number} · {v.source}</strong>
        <p>{v.status} · {v.source_authority} · {v.chunks} {v.chunks===1?"chunk":"chunks"} {v.review_state&&" · Review "+v.review_state}</p>
        {(v.effective_from||v.effective_until)&&<p>Effective {v.effective_from||"from the start"} {v.effective_until&&"until "+v.effective_until+" (exclusive)"}</p>}
        {v.review_note&&<p>Reviewer note · {v.review_note}</p>}
        <div className="actions">
         {owned&&locked&&action("Withdraw review")}
         {edit&&v.staged&&v.status==="pending"&&can("documents.revise")&&action("Request approval")}
         {edit&&can("documents.publish")&&<>
          {v.version_id!==v.current_id&&v.status!=="expired"&&action(v.staged?"Publish revision":"Restore version")}
          {action("Effective dates")}{action("Source priority")}
         </>}
        </div>
       </div>
      })}
     </details>
    })}
  </section>
  <Dialog.Root open={!!task} onOpenChange={o=>{if(!o&&!busy)setTask(undefined)}}>
   <Dialog.Portal><Dialog.Overlay className="shade"/><Dialog.Content className="reader docpanel" aria-describedby={undefined}>
    <div className="boxhead"><Dialog.Title>{task?.title}</Dialog.Title><Dialog.Close asChild><Button disabled={busy} size="icon" variant="ghost" aria-label="Close dialog"><X size={20}/></Button></Dialog.Close></div>
    {task&&<DocumentAction task={task} done={done} busy={busy} setBusy={setBusy} can={can} refresh={refresh}/>}
   </Dialog.Content></Dialog.Portal>
  </Dialog.Root>
 </div>
}
