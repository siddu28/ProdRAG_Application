"use client";
import {useEffect,useRef} from "react";
import {api,errorText} from "@/lib/atlas";

type GoogleID={
 initialize:(options:{client_id:string;nonce:string;callback:(r:{credential:string})=>void})=>void;
 renderButton:(node:HTMLElement,options:Record<string,string|number>)=>void;
};

// Each new challenge gets a fresh GIS context. The SDK is initialized once per frame.
export default function GoogleButtonPage(){
 const box=useRef<HTMLDivElement>(null);
 useEffect(()=>{
  if(window.parent===window || !box.current)return;
  const node=box.current;
  const link=location.search==="?link";
  const ctrl=new AbortController();
  const send=(data:object)=>{if(!ctrl.signal.aborted)parent.postMessage({source:"synaptra-gis",...data},location.origin)};
  const script=document.createElement("script");
  script.src="https://accounts.google.com/gsi/client";
  script.referrerPolicy=location.protocol==="http:"?"no-referrer-when-downgrade":"strict-origin-when-cross-origin";
  script.onerror=()=>send({error:"Google could not load. Check your connection or browser settings."});
  script.onload=async()=>{
   if(ctrl.signal.aborted)return;
   try{
    const config=await api<{client_id:string;nonce:string}>(link?"google-link-challenge":"google-challenge",{},ctrl.signal);
    if(ctrl.signal.aborted)return;
    const gis=(window as Window & {google?:{accounts:{id:GoogleID}}}).google?.accounts.id;
    if(!gis)throw new Error();
    gis.initialize({...config,callback:({credential})=>send({credential})});
    gis.renderButton(node,{theme:"outline",size:"large",shape:"rectangular",text:"continue_with",width:Math.min(400,node.clientWidth)});
    send({ready:true});
   }catch(error){send({error:errorText(error)})}
  };
  document.head.append(script);
  return ()=>{ctrl.abort();script.remove()};
 },[]);
 return <div ref={box} style={{display:"grid",justifyItems:"center",width:"100%"}}/>;
}
