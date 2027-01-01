"use client";

import {useEffect,useRef,useState} from "react";
import {MailCheck,ShieldCheck} from "lucide-react";
import {Brand} from "@/components/brand";
import {Button} from "@/components/ui/button";
import {GoogleButton} from "@/components/google";
import {api,errorText} from "@/lib/atlas";

type Review={email:string;department:string;role_name:string;expires_at:string};

export default function Invite(){
 const secret=useRef("");
 const [valid,setValid]=useState<boolean>();
 const [review,setReview]=useState<Review>();
 const [error,setError]=useState("");
 const [busy,setBusy]=useState(false);
 useEffect(()=>{
  if(!secret.current)secret.current=location.hash.slice(1);
  history.replaceState(null,"","/invite");
  setValid(/^[-_A-Za-z0-9]{43}$/.test(secret.current));
 },[]);
 async function proceed(credential?:string){
  if(busy)return;
  setBusy(true);setError("");
  try{
   if(credential){
    setReview(await api<Review>("google-review",{credential,invitation:secret.current}));
   }else if(review){
    await api("google-accept",{invitation:secret.current});
    secret.current="";
    location.replace("/");
    return;
   }
  }catch(e){setReview(undefined);setError(errorText(e))}
  setBusy(false);
 }
 return <main className="invite-page">
  <section className="box invite-card">
   <div className="invite-art"><Brand/></div>
   <div className="invite-copy">
    <div className="eyebrow">{review?<ShieldCheck size={17}/>:<MailCheck size={17}/>}Workspace invitation</div>
    <h1>{review?"Review your access":"Join Synaptra"}</h1>
    {valid===false?<p role="alert">Open the full invitation link from your latest email to continue.</p>:valid&&<>
     {review?<>
      <dl>{[["Google account",review.email],["Department",review.department],["Role",review.role_name],["Expires",new Date(review.expires_at).toLocaleString()]].map(([label,value])=>
       <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      <p>Accepting creates your account and switches this browser to the invited user. Confirm within five minutes.</p>
      <Button size="lg" disabled={busy} onClick={()=>void proceed()}>{busy?"Joining…":"Accept invitation"}</Button>
     </>:<>
      <p>Verify the Google address that received this invitation. You’ll review the department and role before joining.</p>
      {error&&<div className="notice mb-4" role="alert">{error}</div>}
      {busy?<p role="status">Verifying your invitation…</p>:<GoogleButton onToken={proceed}/>}
     </>}
    </>}
    <a href="/">Return to Synaptra</a>
   </div>
  </section>
 </main>
}
