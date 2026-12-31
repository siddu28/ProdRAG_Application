"use client";
import {useEffect,useRef,useState} from "react";
import {CloudUpload,LoaderCircle} from "lucide-react";
import {ApiError,errorText} from "@/lib/atlas";
import {library,upload,Match,Person,Report,Review,Version} from "@/lib/library";
import {Button} from "./ui/button";

export type Task={title:string;version?:Version;versions?:Version[];review?:Review};
type Props={task:Task;done:(message:string)=>void;busy:boolean;setBusy:(v:boolean)=>void;can:(name:string)=>boolean;refresh:()=>Promise<void>};
const labels:Record<string,string>={potential_conflict:"Possible conflicting facts",semantic_duplicate:"Possible paraphrase",complementary:"Related or additional information",new:"Different content"};
function Evidence({m}:{m:Match}){
 return <div className="evidence"><strong>{labels[m.classification]||m.classification}</strong>
 <p>{m.name} · v{m.previous_version} · {m.reason}</p>
 <p>Mean chunk cosine {m.similarity.toFixed(3)} · Passage coverage {Math.round(m.coverage*100)}%</p>
 {m.changes.map((c,i)=><div key={i}><p>Changed detail · {c.signals.join(", ")}</p><Pair before={c.previous} after={c.incoming}/></div>)}</div>
}
function Pair({before,after}:{before:string|null;after:string|null}){
 return <div className="pair"><div><b>Earlier</b>{before||"—"}</div><div><b>Incoming</b>{after||"—"}</div></div>
}
function Changes({report:r}:{report:Report}){
 const [filter,setFilter]=useState("Changes");
 const rows=r.items.filter(i=>filter==="Changes"?i.kind!=="unchanged":i.kind===filter);
 return <div className="evidence"><strong>v{r.previous} → v{r.incoming}</strong>
 <p>{r.cached?"Saved report":"New report"} · {r.reviewed} model checks · {r.uncertain} to verify manually</p>
 <div className="actions">{["Changes",...Object.keys(r.counts)].map(k=><button type="button" key={k} aria-pressed={filter===k} onClick={()=>setFilter(k)}>{k} {r.counts[k]}</button>)}</div>
 {!rows.length&&<p>No passages in this category.</p>}
 {rows.map((i,n)=><div key={n}><p>{i.kind} · {i.reason}</p><Pair before={i.previous} after={i.incoming}/></div>)}</div>
}
function local(iso:string|null|undefined){
 if(!iso)return "";
 const d=new Date(iso);
 return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16)
}
export function DocumentAction({task,done,busy,setBusy,can,refresh}:Props){
 const {title,version:v,versions=[],review:r}=task;
 const [file,setFile]=useState<File>();
 const [matches,setMatches]=useState<Match[]>([]);
 const [error,setError]=useState("");
 const [audience,setAudience]=useState(v?.visibility||"private");
 const [options,setOptions]=useState<Person[]>([]);
 const [chunks,setChunks]=useState<string[]>([]);
 const [report,setReport]=useState<Report>();
 const [decision,setDecision]=useState("");
 const [loading,setLoading]=useState(false);
 const [failed,setFailed]=useState(false);
 const form=useRef<HTMLFormElement>(null);
 const isUpload=title==="Upload document";
 const source=title==="Review revision"?"preview":title==="Request approval"?"reviewers":(isUpload||title==="Manage access")?(audience==="selected"?"recipients":audience==="departments"?"departments":""):"";
 useEffect(()=>{
  if(!source){setLoading(false);setFailed(false);return}
  const ctrl=new AbortController();
  setLoading(true);setError("");setOptions([]);setFailed(false);
  library<Person[]|{chunks:string[]}>(source,undefined,r?.id,ctrl.signal).then(data=>{
   if(Array.isArray(data))setOptions(data);else setChunks(data.chunks)
  }).catch(err=>{if(!ctrl.signal.aborted){setError(errorText(err));setFailed(true);if(err.status===401)void refresh()}})
   .finally(()=>{if(!ctrl.signal.aborted)setLoading(false)});
  return ()=>ctrl.abort()
 },[source,r?.id,refresh]);
 function selectFile(f?:File){
  setFile(undefined);setMatches([]);setError("");
  if(!f)return;
  if(!/\.(pdf|docx|pptx|html?|txt|md|csv)$/i.test(f.name)||!f.size||f.size>10*1024**2)return setError("Choose a supported, nonempty file up to 10 MB.");
  setFile(f)
 }
 async function run(job:()=>Promise<void>){
  if(busy)return;
  setBusy(true);setError("");
  try{await job()}catch(err){setError(errorText(err));if(err instanceof ApiError&&err.status===401)void refresh()}
  finally{setBusy(false)}
 }
 function processFile(choice?:string){
  if(!file)return;
  void run(async()=>{
   const sharing=new FormData();
   let label="Only me";
   {
    const fields=new FormData(form.current!);
    sharing.set("visibility",audience);
    if(source){
     const ids=fields.getAll("member").map(String);
     if(!ids.length)throw new ApiError(audience==="departments"?"Select at least one department.":"Select at least one user.",400);
     for(const id of ids)sharing.append(source,id);
     label=options.filter(o=>ids.includes(o.id)).map(o=>o.name||o.username).join(", ");
    }else if(audience==="everyone")label="Everyone";
    for(const [key,field] of [["access_from","start"],["access_until","end"]]){
     const value=fields.get(field);
     if(value)sharing.append(key,new Date(String(value)).toISOString());
    }
   }
   const result=await upload(file,sharing,choice);
   if(result.action==="review"){setMatches(result.matches);return}
   const summary=result.name+" · v"+(result.version||1)+" · "+result.chunks+(result.chunks===1?" chunk":" chunks");
   if(result.action==="duplicate")return done("Duplicate skipped, access unchanged ("+result.match+" match) · "+summary);
   if(result.action==="revision")return done("Revision staged for publication, original access retained · "+summary+(result.comparison?.classification?" · "+(labels[result.comparison.classification]||result.comparison.classification):""));
   done("Indexed · Access for "+label+" · "+summary)
  })
 }
 async function submit(data:FormData){
  const value=(name:string)=>String(data.get(name)||"");
  const instant=(name:string)=>value(name)?new Date(value(name)).toISOString():null;
  if(title==="Compare versions"){
   const previous=r?.base_version||value("previous"),incoming=r?.version_id||value("incoming");
   if(!r&&versions.findIndex(a=>a.version_id===previous)<=versions.findIndex(a=>a.version_id===incoming))
    throw new ApiError("Choose an earlier version on the left.",400);
   setReport(await library<Report>("compare",{previous,incoming,review:r?.id}));return
  }
  if(r){
   await library("decision",{action:decision,note:value("note")},r.id);
   done(decision==="approve"?"Revision approved and published.":"Revision rejected.");return
  }
  if(!v)return;
  switch(title){
   case "Effective dates":await library("validity",{effective_from:value("start")||null,effective_until:value("end")||null},v.version_id);break;
   case "Source priority":await library("authority",{priority:value("priority")},v.version_id);break;
   case "Request approval":await library("submit",{reviewer_id:value("reviewer"),current:v.current_id},v.version_id);break;
   case "Withdraw review":await library("decision",{action:"withdraw"},v.review_id);break;
   case "Manage access":
    await library("sharing",{visibility:audience,recipients:audience==="selected"?data.getAll("member"):[],
     departments:audience==="departments"?data.getAll("member"):[],access_from:instant("start"),access_until:instant("end")},v.document_id);break;
   case "Publish revision":case "Restore version":await library("publish",{current:v.current_id},v.version_id);break;
   default:return
  }
  const messages:Record<string,string>={"Request approval":"Sent for approval","Withdraw review":"Review withdrawn","Publish revision":"Revision published","Restore version":"Version restored"};
  done(v.filename+" · "+(messages[title]||title+" updated"))
 }
 const access=<>
     <label>Who can access this document?<select value={audience} onChange={e=>{setAudience(e.target.value);setError("")}}>
      <option value="private">Only me</option>
      {can("documents.share")&&<><option value="everyone">Everyone</option><option value="selected">Selected users</option></>}
      {can("departments.share")&&<option value="departments">Departments</option>}
      {v&&v.visibility!=="private"&&!can(v.visibility==="departments"?"departments.share":"documents.share")&&<option disabled value={v.visibility}>Current · {v.visibility}</option>}
     </select></label>
     {source&&<div className="members">{options.map(o=><label key={o.id}><input type="checkbox" name="member" value={o.id} defaultChecked={!!v&&[...v.departments,...v.recipients].includes(o.id)}/>{o.username||o.name}</label>)}</div>}
     {audience!=="private"&&<><p>Optional sharing window in your local time. This applies to the whole document.</p><div className="datepair"><label>From<input type="datetime-local" name="start" defaultValue={local(v?.access_from)}/></label><label>Until<input type="datetime-local" name="end" defaultValue={local(v?.access_until)}/></label></div></>}
    </>;
 return <>
  {isUpload?<form ref={form} onChange={()=>setMatches([])} onSubmit={e=>e.preventDefault()}><fieldset disabled={busy}>
   <label className="drop" onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();if(busy)return;if(e.dataTransfer.files.length!==1){selectFile();setError("Drop one file at a time.");return}selectFile(e.dataTransfer.files[0])}}>
    <CloudUpload size={32}/><strong>{file?file.name:"Drop a file or browse"}</strong>
    <span>PDF, DOCX, PPTX, HTML, TXT, Markdown or CSV · 10 MB maximum</span>
    <input type="file" aria-label="Choose file" accept=".pdf,.docx,.pptx,.html,.htm,.txt,.md,.csv" onChange={e=>{selectFile(e.target.files?.[0]);e.target.value=""}}/>
   </label>
   {(can("documents.share")||can("departments.share"))&&access}
   {source&&!loading&&!failed&&!options.length&&<p>No eligible recipients available.</p>}
   <p>Choose the same audience as the original for revisions. Files for different departments stay separate. Revisions keep the original access dates.</p>
   {!matches.length?<Button disabled={!file||loading||failed} onClick={()=>processFile()}>Process document</Button>:<>
    <strong>Review before indexing · No changes made yet</strong>
    {matches.map(m=><div key={m.target}><Evidence m={m}/>{can("documents.revise")&&<Button variant="outline" onClick={()=>processFile(m.target)}>Save revision of {m.name}</Button>}</div>)}
    <Button disabled={loading||failed} onClick={()=>processFile("separate")}>Index separately</Button>
   </>}
  </fieldset></form>:<form onSubmit={e=>{e.preventDefault();const data=new FormData(e.currentTarget);void run(()=>submit(data))}}>
   <fieldset disabled={busy}>
    <strong>{v?.filename||r?.filename||versions[0]?.filename} {v&&title!=="Manage access"&&"· v"+v.version_number}</strong>
    {title==="Compare versions"&&!r&&<div className="datepair">{["previous","incoming"].map((name,i)=><label key={name}>{i?"Incoming":"Earlier"}<select name={name} defaultValue={versions[1-i].version_id} onChange={()=>setReport(undefined)}>{versions.map(a=><option key={a.version_id} value={a.version_id}>v{a.version_number} · {a.source}</option>)}</select></label>)}</div>}
    {v&&title==="Effective dates"&&<><p>Dates apply at midnight UTC. Leave a field empty for no limit.</p><div className="datepair"><label>Effective from<input type="date" name="start" defaultValue={v.effective_from||""}/></label><label>Until (exclusive)<input type="date" name="end" defaultValue={v.effective_until||""}/></label></div></>}
    {v&&title==="Source priority"&&<label>Priority for conflicting claims<select name="priority" defaultValue={v.source_authority}><option value="reference">Reference</option><option value="primary">Primary</option></select></label>}
    {title==="Request approval"&&<label>Reviewer<select name="reviewer" required defaultValue=""><option disabled value="">Choose a reviewer</option>{options.map(o=><option key={o.id} value={o.id}>{o.username}</option>)}</select></label>}
    {title==="Manage access"&&access}
    {source&&!loading&&!failed&&!options.length&&source!=="preview"&&<p>No eligible recipients available.</p>}
    {title==="Review revision"&&<>
     <div className="preview">{chunks.map((s,i)=><p key={i}>{s}</p>)}</div>
     <label>Decision<select required value={decision} onChange={e=>setDecision(e.target.value)}><option value="">Choose decision</option><option value="approve">Approve and publish</option><option value="reject">Reject</option></select></label>
     <label>Note to author<textarea name="note" maxLength={500} required={decision==="reject"}/></label>
    </>}
    {(title==="Publish revision"||title==="Restore version")&&<p>This changes the published version for everyone with access. Effective dates still apply.</p>}
    {title==="Withdraw review"&&<p>The revision will remain staged and can be submitted again.</p>}
    <Button disabled={loading||failed||(source==="preview"&&!chunks.length)} type="submit">{title==="Compare versions"?"Run comparison":title==="Review revision"?"Confirm decision":title==="Request approval"?"Send request":title==="Withdraw review"||title.includes("Publish")||title.includes("Restore")?title:"Save changes"}</Button>
    {report&&<Changes report={report}/>}
   </fieldset>
  </form>}
  {(busy||loading)&&<div role="status" className="actions"><LoaderCircle className="animate-spin" size={17}/>{loading?"Loading…":isUpload?"Checking and processing your document…":"Working…"}</div>}
  {error&&<div className="notice" role="alert">{error}</div>}
 </>
}
