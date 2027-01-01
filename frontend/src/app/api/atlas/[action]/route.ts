import {NextRequest, NextResponse} from "next/server";
import {limitResponse,production,sameOrigin,secure,trustedHost} from "@/lib/server-policy";

const backend = process.env.ATLAS_BACKEND_URL || "http://127.0.0.1:8000";
const cookie = "atlas_session";
const googlePaths:Record<string,string>={
  "google-review":"review","google-accept":"accept",
  "google-challenge":"challenge","google-login":"login","google-link-challenge":"link/challenge",
  "google-link":"link","google-unlink":"unlink"
};
const uuid=/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
function visible(row:Record<string,unknown>){
  const {role,content,answer,question,status,steps,seconds,calls,tokens,cache,sources,trace_id,reference_note}=row;
  return {id:row.id,conflict:!!row.conflict,role,content,answer,question,status,steps,seconds,calls,tokens,cache,sources,trace_id,reference_note,retry_after:row.retry_after};
}
function chatStream(body:NonNullable<Response['body']>){
  let pending="";
  const lines=new TransformStream<string,string>({
    transform(chunk,controller){
      const parts=(pending+chunk).split("\n");
      pending=parts.pop()!;
      for(const line of parts){
        if(!line.trim())continue;
        const event=JSON.parse(line);
        controller.enqueue(JSON.stringify(event.result?{result:visible(event.result)}:{progress:event.progress})+"\n");
      }
    }
  });
  return new Response(body.pipeThrough(new TextDecoderStream()).pipeThrough(lines).pipeThrough(new TextEncoderStream()),{
    headers:{"Content-Type":"application/x-ndjson","Cache-Control":"private, no-store, no-transform","X-Accel-Buffering":"no"}
  });
}
const routes: Record<string,string> = {
  account: "/conversations", memories: "/memories", identities:"/auth/identities",
  users: "/admin/users", health: "/health/ready", diagnostics: "/admin/health"
};
type Context = { params: Promise<{action: string}> };
function json(body: unknown, status = 200) {
  return NextResponse.json(body, {status,headers:{"Cache-Control":"private, no-store"}});
}
function session(response: NextResponse, token: string) {
  response.cookies.set(cookie, token, {httpOnly:true, sameSite:"strict", path:"/api/atlas",
    secure, maxAge:token ? 86400 : 0});
  return response;
}
async function handle(req:NextRequest, context:Context){
  const {action} = await context.params;
  if(!trustedHost(req))return json({error:"Invalid workspace host."},403);
  const post = req.method === "POST";
  const auth = ["login","register"].includes(action);
  const google=post&&Object.hasOwn(googlePaths,action);
  const review=action==="google-review",accept=action==="google-accept";
  const anonymous=auth||action==="google-challenge"||action==="google-login"||review||accept;
  const challenge=google&&action.endsWith("-challenge");
  const confirmation="synaptra_invite_confirmation";
  const binding=accept?confirmation:action.startsWith("google-link")?"synaptra_google_link":"synaptra_google_binding";
  const bindingOptions={httpOnly:true,sameSite:"strict" as const,path:"/api/atlas",secure};
  let googleCookie:string|undefined;
  const token = req.cookies.get(cookie)?.value;
  let body: string | undefined;
  let method=action==="remove"?"DELETE":req.method;
  let path = "";
  if(post) {
    if (!sameOrigin(req) ||
        req.headers.get("content-type")?.split(";")[0] !== "application/json")
      return json({error:"Invalid request origin."},403);
    if(!google && !auth && !["password","logout","logout-others","create","ask","remove","memories","admin"].includes(action)) return json({},404);
    if(production && action==="register")return json({error:"Self-registration is disabled."},403);
    path = "/auth/" + action;
    if(google){
      path="/auth/google/"+googlePaths[action];
      if(!challenge){
        const input=await req.json().catch(()=>null);
        const payload:Record<string,string>={};
        if(action!=="google-unlink"){
          const value=req.cookies.get(binding)?.value;
          if(!value||!/^[-_A-Za-z0-9]{43}$/.test(value))return json({error:"Google verification expired. Start again."},400);
          googleCookie=binding+"="+value;
          if(!accept){
            if(typeof input?.credential!=="string"||input.credential.length>16384)return json({error:"Invalid credential."},400);
            payload.credential=input.credential;
          }
          if(accept||review){
            if(typeof input?.invitation!=="string"||!/^[-_A-Za-z0-9]{43}$/.test(input.invitation))return json({error:"Invalid invitation."},400);
            payload.invitation=input.invitation;
          }
        }
        if(!anonymous){
          if(typeof input?.current_password!=="string")return json({error:"Enter your current password."},400);
          payload.current_password=input.current_password;
        }
        body=JSON.stringify(payload);
      }
    }
    if(action==="password"){
      const input=await req.json().catch(()=>null);
      if(typeof input?.current_password!=="string"||typeof input?.new_password!=="string")
        return json({error:"Enter both passwords."},400);
      body=JSON.stringify({current_password:input.current_password,new_password:input.new_password});
    }
    if(action==="admin"){
      const input=await req.json().catch(()=>null);
      const invalid=()=>json({error:"Invalid administration request."},400);
      if(input?.operation==="invite"){
        path="/admin/invitations";
        const {email,role_name,department_id,expires_in_hours}=input;
        body=JSON.stringify({email,role_name,department_id,expires_in_hours});
      }else if(input?.operation==="reissue"||input?.operation==="revoke-invite"){
        if(typeof input.id!=="string"||!uuid.test(input.id))return invalid();
        path="/admin/invitations/"+input.id+(input.operation==="reissue"?"/reissue":"/revoke");
        if(input.operation==="reissue")body=JSON.stringify({expires_in_hours:input.expires_in_hours});
      }else if(input?.operation==="department"){
        path="/admin/departments";body=JSON.stringify({name:input.name});
      }else{
        if(typeof input?.id!=="string"||!uuid.test(input.id))return invalid();
        path="/admin/users/"+input.id;
        if(input.operation==="update"){
          method="PUT";body=JSON.stringify(input.change);
        }else if(input.operation==="revoke"){
          method="DELETE";path+="/sessions";
          if(input.session!=="all"){
            if(typeof input.session!=="string"||!uuid.test(input.session))return invalid();
            path+="?session_id="+input.session;
          }
        }else return invalid();
      }
    }
    if(action==="memories"){
      const data=await req.json().catch(()=>null);
      const invalid=()=>json({error:"Invalid memory request."},400);
      path="/memories";
      switch(data?.operation){
        case "automatic":
          if(typeof data.enabled!=="boolean")return invalid();
          method="PUT";path+="/automatic";body=JSON.stringify({enabled:data.enabled});break;
        case "episode":
          if(!Number.isSafeInteger(data.id)||data.id<1)return invalid();
          path+="/episodes/"+data.id;break;
        case "forget":case "edit":case "add":
          if(data.operation!=="add"){
            if(typeof data.id!=="string"||!uuid.test(data.id))return invalid();
            path+="/"+data.id;method=data.operation==="forget"?"DELETE":"PUT";
          }
          if(method!=="DELETE"){
            if(!["name","fact","preference"].includes(data.kind)||typeof data.body!=="string")return invalid();
            body=JSON.stringify({kind:data.kind,body:data.body});
          }
          break;
        default:return invalid();
      }
    }
    if(action==="create")path="/conversations";
    if(action==="ask"||action==="remove"){
      const input=await req.json().catch(()=>null);
      if(typeof input?.thread_id!=="string"||!uuid.test(input.thread_id))return json({error:"Invalid conversation."},400);
      path="/conversations/"+input.thread_id;
      if(action==="ask"){
        if(typeof input.q!=="string"||!input.q.trim()||input.q.length>16000)return json({error:"Enter a question up to 16,000 characters."},400);
        path="/query/stream";
        body=JSON.stringify({q:input.q,thread_id:input.thread_id});
      }
    }
    if(auth){
      const input = await req.json().catch(()=>null);
      if(typeof input?.username !== "string" || typeof input?.password !== "string")
        return json({error:"Enter your username and password."},400);
      body = JSON.stringify({username:input.username,password:input.password});
    }
  } else if(action==="invitations"){
    const params=new URLSearchParams({limit:"10"});
    for(const key of ["status","offset"]){
      const value=req.nextUrl.searchParams.get(key);
      if(value)params.set(key,value);
    }
    path="/admin/invitations?"+params.toString();
  } else if(action==="sessions"){
    const target=req.nextUrl.searchParams.get("id");
    if(!target||!uuid.test(target))return json({error:"Invalid user ID."},400);
    path="/admin/users/"+target+"/sessions";
  } else if(action==="audit"){
    const params=new URLSearchParams({limit:"30"});
    for(const key of ["actor","action","outcome","since","until","before"]){
      const value=req.nextUrl.searchParams.get(key);
      if(value)params.set(key,value);
    }
    path="/admin/audit?"+params.toString();
  } else if(action === "thread"){
    const id = req.nextUrl.searchParams.get("id");
    if(!id || !uuid.test(id)) return json({},400);
    path = "/conversations/" + id;
  } else if(Object.hasOwn(routes,action)) path=routes[action];
  else return json({},404);
  if(!anonymous && !token && action!=="health") return json({error:"Please sign in."},401);
  try{
    const upstream=await fetch(backend+path,{
      method,body,signal:AbortSignal.any([req.signal,AbortSignal.timeout(action==="ask"?300000:(action==="memories"||action==="admin")?60000:15000)]),cache:"no-store",redirect:"error",
      headers:{"Content-Type":"application/json",...(googleCookie?{Cookie:googleCookie}:{}),
        ...(!anonymous && token && action!=="health" ? {Authorization:"Bearer "+token} : {})}
    });
    if(action==="logout" && (upstream.ok || upstream.status===401)) return session(json({ok:true}),"");
    if(action==="health" && (upstream.ok || upstream.status===503)){
      const info=await upstream.json();
      if(Boolean(info.production)!==production || !["ready","unavailable","degraded"].includes(info.status))
        return json({error:"Workspace configuration mismatch."},503);
      return json({online:info.status!=="unavailable",status:info.status,google_enabled:info.google_enabled===true,registration:!production && info.registration===true});
    }
    if(!upstream.ok){
      const limited=limitResponse(upstream);
      if(limited)return limited;
      if(google){
        const info=await upstream.json().catch(()=>null);
        return json({error:typeof info?.detail==="string"?info.detail:"Google sign-in failed. Start again."},upstream.status);
      }
      if(action==="password" && upstream.status===403)return json({error:"Current password is incorrect."},403);
      if(action==="password" && upstream.status===422)return json({error:"Use a different passphrase with at least 15 characters."},422);
      if(action==="login" && upstream.status===403)return json({error:"Contact your administrator to update your password."},403);
      if(path.startsWith("/admin/")&&[403,404,409,422].includes(upstream.status)){
        const reason=await upstream.json().catch(()=>null);
        return json({error:typeof reason?.detail==="string"?reason.detail:"Check your selection and try again."},upstream.status);
      }
      if(action==="memories"&&[403,404,422].includes(upstream.status)){
        const reason=await upstream.json().catch(()=>null);
        return json({error:typeof reason?.detail==="string"?reason.detail:"Check your memory details and try again."},upstream.status);
      }
      const errors:Record<number,string>={
        401:auth?"Incorrect username or password.":"Your session expired. Sign in again.",
        403:"You do not have permission to open this section.",
        404:"This item is no longer available.",409:"Username already taken. Try another.",
        422:"Check the username and password requirements.",429:"Too many attempts. Try again later."
      };
      if(upstream.status===503)return json({error:"A required service is temporarily unavailable. Try again shortly."},503);
      return json({error:errors[upstream.status] || "The workspace is unavailable. Try again shortly."},upstream.status);
    }
    if(action==="ask"&&upstream.body)return chatStream(upstream.body);
    const data=await upstream.json();
    if(challenge||review){
      const target=review?confirmation:binding;
      const value=upstream.headers.getSetCookie().find(c=>c.startsWith(target+"="))?.split(";")[0].slice(target.length+1);
      if(!value||!/^[-_A-Za-z0-9]{43}$/.test(value))return json({error:"Missing Google sign-in challenge."},502);
      const reply=json(review?{email:data.email,department:data.department,role_name:data.role_name,expires_at:data.expires_at}:{nonce:data.nonce,client_id:data.client_id});
      if(review)reply.cookies.set(binding,"",{...bindingOptions,maxAge:0});
      reply.cookies.set(target,value,{...bindingOptions,maxAge:300});
      return reply;
    }
    if(auth || google || action==="password"){
      if(Boolean(data.production)!==production)return json({error:"Workspace configuration mismatch."},503);
      if(!data.token || typeof data.token!=="string") return json({error:"Invalid session."},502);
      const reply=session(json({ok:true}),data.token);
      if(googleCookie)reply.cookies.set(binding,"",{...bindingOptions,maxAge:0});
      return reply;
    }
    if(action==="account" || action==="logout-others") return json(data);
    if(action==="create"||action==="remove")return json(data);
    if(action==="thread") return json(data.map(visible));
    type Row = Record<string,string>;
    switch(action){
      case "identities":case "invitations":return json(data);
      case "diagnostics":case "users":case "audit":case "admin":case "sessions":return json(data);
      case "memories": return post?json(data):json(data.map((r:Row)=>({
        id:r.id,kind:r.kind,body:r.body,automatic:r.automatic,updated_at:r.updated_at,source_thread:r.source_thread
      })));
    }
    return json({},404);
  }catch{
    return json({error:"Cannot reach the workspace service. Check that FastAPI is running."},503);
  }
}
export {handle as GET, handle as POST};
