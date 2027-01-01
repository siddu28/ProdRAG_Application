"use client";
import {useState,useEffect,useCallback,useRef} from "react";
import {ArrowRight, Check, Eye, EyeOff, LoaderCircle, LockKeyhole, ShieldCheck, UserRound} from "lucide-react";
import {Account,api,ApiError,errorText} from "@/lib/atlas";
import {Button} from "@/components/ui/button";
import {Brand,ThemeButton} from "@/components/brand";
import {GoogleLogin} from "@/components/google";
import Workspace from "@/components/workspace";

function Login({refresh,notice}:{refresh:()=>Promise<void>;notice:string}){
 const [google,setGoogle]=useState(false);
 const [register,setRegister]=useState(false);
 const [open,setOpen]=useState(false);
 const [show,setShow]=useState(false);
 const [error,setError]=useState("");
 const [busy,setBusy]=useState(false);
 const [online,setOnline]=useState<boolean|null>(null);
 const [limited,setLimited]=useState(false);
 useEffect(()=>{
  let active=true;
  function ping(){api<{google_enabled:boolean;registration:boolean;status:string;online:boolean}>("health").then(data=>{
    if(active){setGoogle(data.google_enabled);setOnline(data.online);setLimited(data.status!=="ready");setOpen(data.registration);if(!data.registration)setRegister(false)}
  }).catch(()=>{if(active){setOnline(false);setLimited(false)}})}
  ping();const id=setInterval(ping,60000);return ()=>{active=false;clearInterval(id)};
 },[]);
 async function submit(e:React.FormEvent<HTMLFormElement>){
   e.preventDefault();if(busy)return;
   const fields=new FormData(e.currentTarget);
   const username=String(fields.get("username")).trim();
   const password=String(fields.get("password"));
   if(!/^[a-zA-Z0-9_.-]{3,48}$/.test(username))return setError("Use 3–48 letters, numbers, dots, hyphens or underscores for your username.");
   if(register && Array.from(password.trim()).length<15)return setError("Choose a password with at least 15 characters.");
   if(register && fields.get("confirm")!==password)return setError("The passwords don’t match.");
   setBusy(true);setError("");
   try{
     await api(register?"register":"login",{username,password});
     window.history.replaceState(null,"","/");
     await refresh();
   }catch(err){setError(errorText(err))}finally{setBusy(false)}
 }
 return <main className="gate">
   <section className="poster" aria-label="Synaptra Enterprise RAG">
     <div className="identity"><Brand/></div>
     <div className="poster-copy"><p>Ask your<br/>documents.</p>
       <div>Search your documents. Trace every answer to its source.</div>
     </div>
   </section>
   <section className="entry">
     <div className="utilities">
       <div className="connection"><i data-up={online&&!limited}/>{online===null?"Connecting":limited?"Limited service":online?"System online":"Service offline"}</div>
       <ThemeButton/>
     </div>
     <form key={String(register)} className="auth" onSubmit={submit}>
       <div className="eyebrow"><span/>Enterprise knowledge</div>
       <h1>{register?"Create account":"Welcome back"}</h1>
       <p>{register?"Join your enterprise knowledge workspace.":"Sign in to your workspace."}</p>
       {!register&&google&&<GoogleLogin busy={busy} setBusy={setBusy} refresh={refresh}/>}
       <fieldset disabled={busy}>
       <label htmlFor="user">Username</label>
       <div className="input"><UserRound/><input id="user" name="username" required maxLength={48} placeholder={register?"Choose a username":"Enter your username"} autoComplete="username" autoCapitalize="none" spellCheck={false}/></div>
       <label htmlFor="password">Password</label>
       <div className="input"><LockKeyhole/><input id="password" name="password" type={show?"text":"password"} required maxLength={256} autoComplete={register?"new-password":"current-password"} placeholder={register?"At least 15 characters":"Enter your password"}/>
        <button type="button" aria-label={show?"Hide password":"Show password"} onClick={()=>setShow(!show)}>{show?<EyeOff/>:<Eye/>}</button>
       </div>
       {register && <><label htmlFor="confirm">Confirm password</label><div className="input"><Check/><input id="confirm" name="confirm" type={show?"text":"password"} required maxLength={256} placeholder="Repeat your password" autoComplete="new-password"/></div></>}
       {(error||notice) && <div role="alert" className="notice">{error||notice}</div>}
       <Button size="lg" type="submit" className="mt-7">{busy?<LoaderCircle className="animate-spin" size={19}/>:<>{register?"Create account":"Sign in"} <ArrowRight size={19}/></>}</Button>
       </fieldset>
       {open&&<div className="swap">{register?"Already have an account?":"New to Synaptra?"} <button type="button" disabled={busy} onClick={()=>{setError("");setShow(false);setRegister(!register)}}>{register?"Sign in":"Create account"}</button></div>}
     </form>
     <div className="privacy"><ShieldCheck size={16}/> Sessions expire after 24 hours</div>
   </section>
 </main>
}

export default function Home(){
 const [account,setAccount]=useState<Account|null>();
 const [notice,setNotice]=useState("");
 const pending=useRef<AbortController|null>(null);
 const signedIn=useRef(false);
 const refresh=useCallback(async()=>{
   pending.current?.abort();
   const request=pending.current=new AbortController();
   try {
     const data=await api<Account>("account",undefined,request.signal);
     if(request.signal.aborted)return;
     signedIn.current=true;setAccount(data);setNotice("")
   }
   catch(err){
    if(request.signal.aborted)return;
    if(err instanceof ApiError && err.status===401){
     if(signedIn.current)setNotice("Your session expired. Sign in again.");
     signedIn.current=false;setAccount(null)
    }else{
      setNotice(errorText(err));
      if(!signedIn.current || (err instanceof ApiError && err.status===403))setAccount(null);
    }
   }
 },[]);
 useEffect(()=>{
   void refresh();
   const focus=()=>{if(document.visibilityState==="visible")void refresh()};
   window.addEventListener("pageshow",focus);
   document.addEventListener("visibilitychange",focus);
   return ()=>{window.removeEventListener("pageshow",focus);document.removeEventListener("visibilitychange",focus)}
 },[refresh]);
 useEffect(()=>{
   if(!account)return;
   const timer=setInterval(refresh,60000);return ()=>clearInterval(timer)
 },[account,refresh]);
 if(account===undefined)return <main className="loading"><Brand/><LoaderCircle className="animate-spin"/></main>
 if(!account)return <Login refresh={refresh} notice={notice}/>
 return <Workspace key={account.username} account={account} refresh={refresh} connectionNotice={notice} signOut={()=>{
   pending.current?.abort();signedIn.current=false;
   window.history.replaceState(null,"","/");setNotice("");setAccount(null);
 }}/>;
}
