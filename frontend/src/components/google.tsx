"use client";
import {useEffect,useRef,useState} from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {ExternalLink,Link2,ShieldCheck,Unlink,X} from "lucide-react";
import {api,errorText} from "@/lib/atlas";
import {Button} from "./ui/button";

type Refresh=()=>Promise<void>;
type Identity={google_enabled:boolean;google_email:string|null;linked_at:string|null;has_password:boolean};

type GoogleButtonProps={onToken:(token:string)=>void;link?:boolean};

export function GoogleButton(props:GoogleButtonProps){
 // The local OAuth client authorizes localhost. Never move session or challenge
 // cookies between hosts, or start a challenge on the IP address.
 if(typeof window!=="undefined"&&window.location.origin==="http://127.0.0.1:3000"){
  return <div className="google-origin">
   <Button asChild variant="outline" className="w-full">
    <a href="http://localhost:3000/" target="_blank" rel="noopener noreferrer">
     Open Synaptra on localhost <ExternalLink size={15}/>
    </a>
   </Button>
   <p>{props.link
    ?"Sign in with your Synaptra password in the new tab, then go to My account → Link Google account."
    :"Google sign-in requires localhost. You can still use your password here."}</p>
  </div>
 }
 return <GoogleFrame {...props}/>;
}

function GoogleFrame({onToken,link=false}:GoogleButtonProps){
 const frame=useRef<HTMLIFrameElement>(null);
 const [attempt,retry]=useState(0);
 const [error,setError]=useState("");
 const [ready,setReady]=useState(false);
 const callback=useRef(onToken);
 useEffect(()=>{callback.current=onToken},[onToken]);
 useEffect(()=>{
  let consumed=false;
  let timer=setTimeout(()=>{
   if(location.hostname.endsWith(".trycloudflare.com"))void api("health").catch(()=>{});
   setError("Google is taking too long to respond. Retry or sign in with your password.");
  },20000);
  function receive(event:MessageEvent){
   if(consumed||event.origin!==location.origin||event.source!==frame.current?.contentWindow||event.data?.source!=="synaptra-gis")return;
   const {credential,error,ready}=event.data;
   clearTimeout(timer);
   if(typeof credential==="string"&&credential){
    consumed=true;callback.current(credential);
   }else if(error)setError(error);
   else if(ready){
    setReady(true);
    timer=setTimeout(()=>setError("The Google sign-in window expired."),295000);
   }
  }
  window.addEventListener("message",receive);
  return ()=>{clearTimeout(timer);window.removeEventListener("message",receive)};
 },[attempt]);
 if(error)return <div className="notice" role="alert">{error} <button type="button" className="underline" onClick={()=>{setError("");setReady(false);retry(n=>n+1)}}>Retry</button></div>;
 return <div className="gis-slot">
  {!ready&&<small>Connecting to Google…</small>}
  <iframe ref={frame} key={attempt} title="Continue with Google" src={link?"/google-button?link":"/google-button"} allow="identity-credentials-get" style={{visibility:ready?"visible":"hidden"}}/>
 </div>
}

export function GoogleLogin({busy,setBusy,refresh}:{busy:boolean;setBusy:(value:boolean)=>void;refresh:Refresh}){
 const [error,setError]=useState("");
 async function login(credential:string){
  if(busy)return;
  setBusy(true);setError("");
  try{
   await api("google-login",{credential});
   history.replaceState(null,"","/");
   await refresh();
  }catch(err){setError(errorText(err))}finally{setBusy(false)}
 }
 return <>
  {!busy&&<GoogleButton onToken={login}/>}
  {error&&<div role="alert" className="notice">{error}</div>}
  <div className="login-divider">or use your password</div>
 </>
}

export function LinkedAccounts({refresh,passwordButton}:{refresh:Refresh;passwordButton:React.ReactNode}){
 const [info,setInfo]=useState<Identity>();
 const [load,reload]=useState(0);
 const [open,setOpen]=useState(false);
 const [token,setToken]=useState("");
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState("");
 const [notice,setNotice]=useState("");
 const [failure,setFailure]=useState("");
 useEffect(()=>{
  const ctrl=new AbortController();
  setFailure("");
  api<Identity>("identities",undefined,ctrl.signal).then(setInfo).catch(e=>{if(!ctrl.signal.aborted)setFailure(errorText(e))});
  return ()=>ctrl.abort();
 },[load]);
 const linked=!!info?.google_email;
 const title=linked?"Unlink Google account":"Link Google account";
 function toggle(next:boolean){if(!busy){setOpen(next);setToken("");setError("");setNotice("")}}
 async function confirm(e:React.FormEvent<HTMLFormElement>){
  e.preventDefault();if(busy||(!linked&&!token))return;
  const current_password=String(new FormData(e.currentTarget).get("password"));
  setBusy(true);setError("");
  try{
   await api(linked?"google-unlink":"google-link",linked?{current_password}:{current_password,credential:token});
   setOpen(false);setInfo(undefined);reload(n=>n+1);
   setNotice(linked?"Google account unlinked.":"Google account linked.");
   await refresh();
  }catch(err){setError(errorText(err));await refresh()}finally{setToken("");setBusy(false)}
 }
 return <section className="box profile sign-in-methods">
  <h2><ShieldCheck size={19}/>Sign-in methods</h2>
  {failure?<div role="alert" className="notice">{failure} <button onClick={()=>reload(n=>n+1)}>Retry</button></div>:!info?<p>Loading sign-in methods…</p>:<>
   {info.has_password&&<div className="method-row"><strong>Synaptra password</strong>{passwordButton}</div>}
   <div className="method-row"><div><strong>Google</strong>
    <p>{info.google_email||(info.google_enabled?"Not linked":"Google sign-in is disabled")}</p>
    {info.linked_at&&<p>Linked {new Date(info.linked_at).toLocaleDateString()}</p>}
    {!info.has_password&&<p>Your only sign-in method. It cannot be removed.</p>}</div>
    {info.has_password&&(linked||info.google_enabled)&&<Button variant="outline" onClick={()=>toggle(true)}>
     {linked?<Unlink size={16}/>:<Link2 size={16}/>}{title}</Button>}
   </div>
  </>}
  {notice&&<p role="status" className="good">{notice} Other sessions were signed out.</p>}
  <Dialog.Root open={open} onOpenChange={toggle}><Dialog.Portal><Dialog.Overlay className="shade"/>
   <Dialog.Content className="modal">
    <div className="boxhead"><Dialog.Title>{title}</Dialog.Title><Dialog.Close disabled={busy} aria-label="Close"><X size={18}/></Dialog.Close></div>
    <Dialog.Description>{linked?"Remove Google sign-in for "+info?.google_email+"? You can still use your password.":"Choose a Google account you own. Your existing chats, documents and access will stay the same."} Other sessions will be signed out.</Dialog.Description>
    {error&&<div role="alert" className="notice">{error}</div>}
    {!linked&&!token?<GoogleButton link onToken={setToken}/>:<form onSubmit={confirm}>
     <label className="block font-bold mb-2" htmlFor="confirm-link">Current Synaptra password</label>
     <div className="input"><input id="confirm-link" type="password" name="password" autoComplete="current-password" required maxLength={256}/></div>
     <Button className="mt-5 w-full" disabled={busy}>{busy?"Updating…":title}</Button>
    </form>}
   </Dialog.Content>
  </Dialog.Portal></Dialog.Root>
 </section>
}
