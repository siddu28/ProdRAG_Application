"use client";
import {useState,useEffect} from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {Check,ChevronDown,ChevronRight,LoaderCircle,Monitor,Plus,RefreshCw,Search,ShieldCheck,UsersRound,X} from "lucide-react";
import {api,ApiError,errorText} from "@/lib/atlas";
import {Button} from "./ui/button";
import "./documents.css";
import "./administration.css";

type Props={refresh:()=>Promise<void>};
type Person={id:string;username:string};
type User=Person&{role_name:string;is_active:boolean;departments:string[];session_count:number;created_at:string};
type Directory={self_id:string;accounts:User[];departments:{id:string;name:string}[];roles:{name:string;permissions:string[]}[]};
type Session={session_id:string;expires_at:string};
type Log={id:number;created_at:string;username:string|null;action:string;outcome:string;resource_id:string|null;trace_id:string|null;http_status:number;details:Record<string,unknown>};
type Audit={events:Log[];actors:Person[];actions:string[];more:boolean};
const date=(time:string)=>new Date(time).toLocaleString();
function useAdmin<T>(path:string,refresh:Props["refresh"]){
 const [load,setLoad]=useState(0);
 const [data,setData]=useState<T>();
 const [error,setError]=useState("");
 useEffect(()=>{
  const ctrl=new AbortController();
  setData(undefined);setError("");
  api<T>(path,undefined,ctrl.signal).then(setData).catch(err=>{
   if(ctrl.signal.aborted)return;
   setError(errorText(err));
   if(err instanceof ApiError&&[401,403].includes(err.status))void refresh();
  });
  return ()=>ctrl.abort()
 },[path,load,refresh]);
 const reload=()=>setLoad(x=>x+1);
 const status=error?<div role="alert" className="notice">{error} <button onClick={reload}>Retry</button></div>:!data?<LoaderCircle aria-label="Loading" className="animate-spin m-6"/>:null;
 return {data,status,reload}
}
function Reload({reload}:{reload:()=>void}){
 return <Button variant="outline" size="icon" aria-label="Refresh list" onClick={reload}><RefreshCw size={17}/></Button>
}
function Sessions({user,onSelect,refresh,self}:{user:User;onSelect:(id:string)=>void;self:boolean}&Props){
 const {data,status}=useAdmin<Session[]>("sessions?id="+user.id,refresh);
 return <>{status}{data&&<>
  {!data.length&&<p>No active sessions.</p>}
  {data.map((s,i)=><div className="session-line" key={s.session_id}>
   <Monitor size={17}/><div>Session {i+1}<p>Expires {date(s.expires_at)}</p></div>
   {!self&&<Button type="button" variant="outline" onClick={()=>onSelect(s.session_id)}>Revoke</Button>}
  </div>)}
  {self?<p>Use My account to sign out your other sessions.</p>:data.length>1&&<Button type="button" variant="outline" onClick={()=>onSelect("all")}>Revoke all sessions</Button>}
 </>}</>
}
type Panel={mode:"department"}|{mode:"access"|"sessions";user:User};
function Editor({panel,directory,complete,refresh,busy,setBusy}:{panel:Panel;directory:Directory;complete:(message:string)=>void;busy:boolean;setBusy:(b:boolean)=>void}&Props){
 const user="user" in panel?panel.user:undefined;
 const [error,setError]=useState("");
 const [revoke,setRevoke]=useState("");
 const [role,setRole]=useState(user?.role_name||"");
 const [active,setActive]=useState(!!user?.is_active);
 const [ids,setIds]=useState(user?.departments||[]);
 const [review,setReview]=useState(false);
 const names=(list:string[])=>directory.departments.filter(d=>list.includes(d.id)).map(d=>d.name).join(", ")||"None";
 const changed=user&&(role!==user.role_name||active!==user.is_active||ids.length!==user.departments.length||ids.some(id=>!user.departments.includes(id)));
 async function submit(e:React.FormEvent<HTMLFormElement>){
  e.preventDefault();if(busy)return;
  if(panel.mode==="access"&&!review){setReview(true);return}
  const name=String(new FormData(e.currentTarget).get("name")||"").trim();
  setBusy(true);setError("");
  try{
   if(panel.mode==="department"){
    const created=await api<{name:string}>("admin",{operation:"department",name});
    complete("Created "+created.name+". Assign members from the Users tab.");
   }else if(user&&panel.mode==="access"&&changed){
    const result=await api<{revoked:number}>("admin",{operation:"update",id:user.id,change:{
     role_name:role,previous_role:user.role_name,is_active:active,previous_active:user.is_active,
     departments:ids,previous_departments:user.departments
    }});
    complete("Updated "+user.username+" · Sessions revoked "+result.revoked);
   }else if(user&&revoke){
    const result=await api<{revoked:number}>("admin",{operation:"revoke",id:user.id,session:revoke});
    complete(user.username+" · Sessions revoked "+result.revoked);
   }
  }catch(err){
   setError(errorText(err));
   if(err instanceof ApiError&&[401,403].includes(err.status))void refresh();
  }finally{setBusy(false)}
 }
 return <form onSubmit={submit}>
  <div className="boxhead"><Dialog.Title>{panel.mode==="department"?"New department":(panel.mode==="access"?"Access · ":"Sessions · ")+user?.username}</Dialog.Title>
   <Dialog.Close asChild><Button type="button" size="icon" variant="ghost" disabled={busy} aria-label="Close"><X size={18}/></Button></Dialog.Close></div>
  <fieldset disabled={busy}>
   {panel.mode==="department"&&<><label>Department name<input name="name" required pattern=".*\S.*" maxLength={64}/></label><Button>Create department</Button></>}
   {panel.mode==="sessions"&&user&&(revoke?<><p>{revoke==="all"?"Sign out all sessions":"Sign out this session"} for {user.username}? This takes effect across both frontends.</p>
    <div className="actions"><Button type="button" variant="outline" onClick={()=>setRevoke("")}>Back</Button><Button>Confirm revocation</Button></div>
   </>:<Sessions user={user} self={directory.self_id===user.id} refresh={refresh} onSelect={setRevoke}/>)}
   {panel.mode==="access"&&user&&(review?<><div className="change-list">
    <p>Role · {user.role_name} → {role}</p><p>Account · {active?"Active":"Disabled"}</p>
    <p>Departments · {names(user.departments)} → {names(ids)}</p></div>
    <strong>Saving signs this user out of all sessions, including Streamlit.</strong>
    <div className="actions"><Button type="button" variant="outline" onClick={()=>setReview(false)}>Back</Button><Button>Confirm changes</Button></div>
   </>:<>
    <label>Role<select value={role} onChange={e=>setRole(e.target.value)}>{directory.roles.map(r=><option key={r.name}>{r.name}</option>)}</select></label>
    <label className="actions"><input type="checkbox" checked={active} onChange={e=>setActive(e.target.checked)}/>Account active</label>
    <div className="members"><strong>Departments</strong>{directory.departments.map(d=><label key={d.id}><input type="checkbox" checked={ids.includes(d.id)} onChange={e=>setIds(e.target.checked?[...ids,d.id]:ids.filter(id=>id!==d.id))}/>{d.name}</label>)}
    {!directory.departments.length&&<p>Create a department to assign membership.</p>}</div>
    <Button disabled={!changed}>Review changes</Button>
   </>)}
   {error&&<p role="alert" className="notice">{error}</p>}
  </fieldset>
 </form>
}
export function Administration({refresh}:Props){
 const {data:d,status,reload}=useAdmin<Directory>("users",refresh);
 const [tab,setTab]=useState("Users");
 const [query,setQuery]=useState("");
 const [role,setRole]=useState("");
 const [team,setTeam]=useState("");
 const [panel,setPanel]=useState<Panel>();
 const [busy,setBusy]=useState(false);
 const [message,setMessage]=useState("");
 const users=d?.accounts.filter(u=>u.username.toLowerCase().includes(query.trim().toLowerCase())&&(!role||role===u.role_name)&&(!team||u.departments.includes(team)));
 function complete(text:string){setPanel(undefined);setMessage(text);reload()}
 return <div className="library admin">
  <div className="sectiontitle"><div><h1>Administration</h1><p>Manage workspace access and active sessions.</p></div>
   <div className="actions"><Reload reload={reload}/><Button disabled={!d} onClick={()=>setPanel({mode:"department"})}><Plus size={17}/>New department</Button></div>
  </div>
  {message&&<div className="receipt" role="status">{message}<button aria-label="Dismiss" onClick={()=>setMessage("")}><X size={16}/></button></div>}
  {status}
  {d&&<>
   <div className="admin-banner">{[[UsersRound,"Active users",d.accounts.filter(u=>u.is_active).length],[ShieldCheck,"Departments",d.departments.length],[Monitor,"Active sessions",d.accounts.reduce((n,u)=>n+Number(u.session_count),0)]].map(v=>{
    const [Icon,title,count]=v as [typeof Monitor,string,number];return <div key={title}><Icon size={18}/><span>{title}</span><b>{count}</b></div>
   })}</div>
   <section className="box">
    <div className="tools"><div className="actions">{["Users","Departments","Permissions"].map(t=><button key={t} aria-pressed={t===tab} onClick={()=>setTab(t)}>{t}</button>)}</div></div>
    {tab==="Users"?<>
     <div className="admin-filters"><div className="input"><Search/><input type="search" aria-label="Search users" placeholder="Search users" value={query} onChange={e=>setQuery(e.target.value)}/></div>
      <select aria-label="Filter role" value={role} onChange={e=>setRole(e.target.value)}><option value="">All roles</option>{d.roles.map(r=><option key={r.name}>{r.name}</option>)}</select>
      <select aria-label="Filter department" value={team} onChange={e=>setTeam(e.target.value)}><option value="">All departments</option>{d.departments.map(t=><option value={t.id} key={t.id}>{t.name}</option>)}</select>
     </div>
     {!users?.length&&<div className="empty">No matching accounts.</div>}
     {users?.map(u=><div className="directory-row" key={u.id}>
      <div><strong>{u.username}{u.id===d.self_id&&" (you)"}</strong><p>{d.departments.filter(g=>u.departments.includes(g.id)).map(g=>g.name).join(", ")||"No department"}</p></div>
      <div>{u.role_name}<p className={u.is_active?"good":"bad"}>{u.is_active?"Active":"Disabled"}</p></div>
      <button className="session-link" onClick={()=>setPanel({mode:"sessions",user:u})}><Monitor size={15}/>{u.session_count} {u.session_count===1?"session":"sessions"}</button>
      {u.id!==d.self_id?<Button variant="outline" onClick={()=>setPanel({mode:"access",user:u})}>Edit access</Button>:<span/>}
     </div>)}
    </>:tab==="Departments"?<>
     {!d.departments.length&&<div className="empty">No departments yet.</div>}
     {d.departments.map(g=>{
      const members=d.accounts.filter(u=>u.departments.includes(g.id));
      return <button key={g.id} className="team-line" onClick={()=>{setTeam(g.id);setRole("");setQuery("");setTab("Users")}}>
       <strong>{g.name}</strong><span>{members.length} members</span><ChevronRight size={17}/></button>
     })}
    </>:<div className="matrix"><table><thead><tr><th>Permission</th>{d.roles.map(r=><th key={r.name}>{r.name}</th>)}</tr></thead><tbody>
     {[...new Set(d.roles.flatMap(r=>r.permissions))].sort().map(p=><tr key={p}><th>{p}</th>{d.roles.map(r=><td key={r.name}>{r.permissions.includes(p)?<Check className="good" aria-label="Granted" size={18}/>:"—"}</td>)}</tr>)}
    </tbody></table><p>Role grants are shown here. Document ownership, department membership and sharing windows also determine access.</p></div>}
   </section>
  </>}
  <Dialog.Root open={!!panel} onOpenChange={o=>{if(!o&&!busy)setPanel(undefined)}}>
   <Dialog.Portal><Dialog.Overlay className="shade"/><Dialog.Content className="reader docpanel admin-editor" aria-describedby={undefined}>
    {panel&&d&&<Editor panel={panel} directory={d} busy={busy} setBusy={setBusy} complete={complete} refresh={refresh}/>}
   </Dialog.Content></Dialog.Portal>
  </Dialog.Root>
 </div>
}

export function AuditLog({refresh}:Props){
 const [filter,setFilter]=useState("");
 const [pages,setPages]=useState<number[]>([]);
 const query="audit?"+filter+(pages.length?"&before="+pages.at(-1):"");
 const {data,status,reload}=useAdmin<Audit>(query,refresh);
 const [choices,setChoices]=useState<Pick<Audit,"actions"|"actors">>({actions:[],actors:[]});
 useEffect(()=>{if(data)setChoices({actors:data.actors,actions:data.actions})},[data]);
 return <div className="library admin">
  <div className="sectiontitle"><div><h1>Audit log</h1><p>Security events and access decisions · Local time</p></div>
   <Reload reload={()=>{setPages([]);reload()}}/>
  </div>
  <section className="box">
   <form className="admin-filters" onSubmit={e=>{
    e.preventDefault();const params=new URLSearchParams();
    new FormData(e.currentTarget).forEach((value,key)=>{
     if(value)params.set(key,["since","until"].includes(key)?new Date(String(value)).toISOString():String(value))
    });
    setPages([]);setFilter(params.toString());reload()
   }}>
    <label>User<select name="actor"><option value="">All users</option>{choices.actors.map(a=><option value={a.id} key={a.id}>{a.username}</option>)}</select></label>
    <label>Action<select name="action"><option value="">All actions</option>{choices.actions.map(a=><option key={a}>{a}</option>)}</select></label>
    <label>Outcome<select name="outcome"><option value="">All outcomes</option>{["allowed","denied","error"].map(v=><option key={v}>{v}</option>)}</select></label>
    <label>From<input name="since" type="datetime-local"/></label><label>Until (exclusive)<input name="until" type="datetime-local"/></label>
    <Button type="submit">Apply filters</Button><Button type="reset" variant="ghost" onClick={()=>{setFilter("");setPages([])}}>Clear</Button>
   </form>
   {status}
   {data&&<>
    {!data.events.length&&<div className="empty">No events for these filters.</div>}
    {data.events.map(e=><details key={e.id} className="audit-event">
     <summary><div><strong>{e.action}</strong><p>{date(e.created_at)}</p></div><span>{e.username||"Anonymous"}</span>
      <strong className={e.outcome==="allowed"?"good":"bad"}>{e.outcome} · {e.http_status}</strong><ChevronDown size={17}/></summary>
     <div className="audit-info">Event #{e.id}{e.resource_id&&<p>Resource · {e.resource_id}</p>}{e.trace_id&&<p>Logfire trace · {e.trace_id}</p>}
      {Object.entries(e.details||{}).map(([key,value])=><p key={key}>{key.replaceAll("_"," ")} · {typeof value==="object"?JSON.stringify(value):String(value)}</p>)}
     </div>
    </details>)}
    <div className="tools"><Button variant="outline" disabled={!pages.length} onClick={()=>setPages(pages.slice(0,-1))}>Newer</Button>Page {pages.length+1}
     <Button variant="outline" disabled={!data.more} onClick={()=>setPages([...pages,data.events.at(-1)!.id])}>Older</Button></div>
   </>}
  </section>
 </div>
}
