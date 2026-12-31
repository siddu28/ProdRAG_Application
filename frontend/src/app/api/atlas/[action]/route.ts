import {NextRequest, NextResponse} from "next/server";

const backend = process.env.ATLAS_BACKEND_URL || "http://127.0.0.1:8000";
const cookie = "atlas_session";
const routes: Record<string,string> = {
  account: "/conversations", documents: "/documents/versions", memories: "/memories",
  reviews: "/reviews", users: "/admin/users", audit: "/admin/audit?limit=30", health: "/"
};
type Context = { params: Promise<{action: string}> };
function json(body: unknown, status = 200) {
  return NextResponse.json(body, {status,headers:{"Cache-Control":"private, no-store"}});
}
function session(response: NextResponse, token: string) {
  response.cookies.set(cookie, token, {httpOnly:true, sameSite:"strict", path:"/api/atlas",
    secure:process.env.ATLAS_HTTPS === "true", maxAge:token ? 86400 : 0});
  return response;
}
async function handle(req:NextRequest, context:Context){
  const {action} = await context.params;
  const post = req.method === "POST";
  const auth = ["login","register"].includes(action);
  const token = req.cookies.get(cookie)?.value;
  let body: string | undefined;
  let path = "";
  if(post) {
    const origin = req.headers.get("origin");
    const scheme = process.env.ATLAS_HTTPS === "true" ? "https" : "http";
    if (!origin || origin !== scheme + "://" + req.headers.get("host") ||
        req.headers.get("content-type")?.split(";")[0] !== "application/json")
      return json({error:"Invalid request origin."},403);
    if(!auth && !["logout","logout-others"].includes(action)) return json({},404);
    path = "/auth/" + action;
    if(auth){
      const input = await req.json().catch(()=>null);
      if(typeof input?.username !== "string" || typeof input?.password !== "string")
        return json({error:"Enter your username and password."},400);
      body = JSON.stringify({username:input.username,password:input.password});
    }
  } else if(action === "thread"){
    const id = req.nextUrl.searchParams.get("id");
    if(!id || !/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(id)) return json({},400);
    path = "/conversations/" + id;
  } else if(Object.hasOwn(routes,action)) path=routes[action];
  else return json({},404);
  if(!auth && !token && action!=="health") return json({error:"Please sign in."},401);
  try{
    const upstream=await fetch(backend+path,{
      method:req.method,body,signal:AbortSignal.timeout(15000),cache:"no-store",redirect:"error",
      headers:{"Content-Type":"application/json",...(!auth && token && action!=="health" ? {Authorization:"Bearer "+token} : {})}
    });
    if(action==="logout" && (upstream.ok || upstream.status===401)) return session(json({ok:true}),"");
    if(!upstream.ok){
      const errors:Record<number,string>={
        401:auth?"Incorrect username or password.":"Your session expired. Sign in again.",
        403:"You do not have permission to open this section.",
        404:"This item is no longer available.",409:"Username already taken. Try another.",
        422:"Check the username and password requirements.",429:"Too many attempts. Try again later."
      };
      return json({error:errors[upstream.status] || "The workspace is unavailable. Try again shortly."},upstream.status);
    }
    if(action==="health") return json({online:true});
    const data=await upstream.json();
    if(auth){
      if(!data.token || typeof data.token!=="string") return json({error:"Invalid session."},502);
      return session(json({ok:true}),data.token);
    }
    if(action==="account" || action==="logout-others") return json(data);
    if(action==="thread") return json(data.map(({role,content}:{role:string;content:string})=>({role,content})));
    type Row = Record<string,string>;
    const list = (rows:Row[],format:(r:Row)=>string[]) => json(rows.map(r=>{
      const [title,detail,tag] = format(r);
      return {title,detail,tag};
    }));
    switch(action){
      case "users": return list(data.accounts,r=>[r.username,r.role_name,r.is_active?"Active":"Inactive"]);
      case "documents": return list(data,r=>[r.source,"Version "+r.version_number+" · "+r.chunks+" chunks",r.status]);
      case "reviews": return list(data,r=>[r.filename,"Version "+r.version_number+" · "+r.username,"Pending"]);
      case "audit": return list(data.events,r=>[r.action,r.username || "Anonymous",r.outcome]);
      case "memories": return list(data,r=>[r.body,r.automatic?"Automatically saved":"Manually saved",r.kind]);
    }
    return json({},404);
  }catch{
    return json({error:"Cannot reach the workspace service. Check that FastAPI is running."},503);
  }
}
export {handle as GET, handle as POST};
