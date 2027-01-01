import {NextRequest,NextResponse} from "next/server";
import {limitResponse,sameOrigin,trustedHost} from "@/lib/server-policy";

const backend=process.env.ATLAS_BACKEND_URL || "http://127.0.0.1:8000";
const uuid=/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
const reads:Record<string,string>={
 inventory:"/documents/versions",recipients:"/documents/recipients",departments:"/documents/departments",
 reviewers:"/reviews/reviewers",inbox:"/reviews"
};
function json(data:unknown,status=200){
 return NextResponse.json(data,{status,headers:{"Cache-Control":"private, no-store"}});
}
async function handle(req:NextRequest,ctx:{params:Promise<{operation:string}>}){
 const {operation:op}=await ctx.params;
 if(!trustedHost(req))return json({error:"Invalid workspace host."},403);
 const token=req.cookies.get("atlas_session")?.value;
 if(!token)return json({error:"Sign in again."},401);
 const headers=new Headers({Authorization:"Bearer "+token});
 const params=req.nextUrl.searchParams;
 const id=params.get("id")||"";
 let path:string,body:FormData|string|undefined,method=req.method;
 const invalid=()=>json({error:"Invalid document request."},400);
 if(method==="GET"){
  if(op==="preview"&&uuid.test(id))path="/reviews/"+id+"/preview";
  else if(Object.hasOwn(reads,op))path=reads[op];
  else return invalid();
 }else{
  if(!sameOrigin(req))return json({error:"Invalid request origin."},403);
  const type=req.headers.get("content-type")?.split(";")[0];
  if(op==="upload"){
   const choice=params.get("choice");
   if(type!=="multipart/form-data"||(choice&&choice!=="separate"&&!uuid.test(choice)))return invalid();
   if(Number(req.headers.get("content-length"))>11*1024**2)return json({error:"Maximum file size is 10 MB."},413);
   const form=await req.formData().catch(()=>null);
   const file=form?.get("file");
   if(!(file instanceof File)||!file.size||file.size>10*1024**2)return invalid();
   body=new FormData();body.set("file",file,file.name);
   for(const field of ["visibility","recipients","departments","access_from","access_until"]){
     for(const value of form!.getAll(field)){
      if(typeof value!=="string")return invalid();
      body.append(field,value);
     }
   }
   path="/documents"+(choice?"?choice="+choice:"");
  }else{
   if(type!=="application/json"||(op!=="compare"&&!uuid.test(id)))return invalid();
   const data=await req.json().catch(()=>null);
   if(!data||typeof data!=="object")return invalid();
   headers.set("Content-Type","application/json");
   body=JSON.stringify(data);
   switch(op){
    case "sharing":method="PUT";path="/documents/"+id+"/sharing";break;
    case "validity":case "authority":method="PUT";path="/documents/versions/"+id+"/"+op;break;
    case "compare":path="/documents/versions/compare";break;
    case "publish":
     if(typeof data.current!=="string"||!uuid.test(data.current))return invalid();
     path="/documents/versions/"+id+"/publish?current="+data.current;body=undefined;break;
    case "submit":path="/reviews/submit/"+id;break;
    case "decision":path="/reviews/"+id+"/decision";break;
    default:return invalid();
   }
  }
 }
 try{
  const res=await fetch(backend+path,{headers,method,body,cache:"no-store",redirect:"error",signal:AbortSignal.timeout(300000)});
  const value=await res.json().catch(()=>null);
  if(!res.ok){
   const limited=limitResponse(res);
   if(limited)return limited;
   if(op==="upload"&&res.status===409&&Array.isArray(value?.detail?.matches))
    return json({action:"review",matches:value.detail.matches});
   const error=typeof value?.detail==="string"?value.detail:"Document request failed. Check the details and refresh the library.";
   return json({error},res.status);
  }
  return json(value);
 }catch{return json({error:"Lost connection to the document service. Refresh before retrying."},503)}
}
export {handle as GET,handle as POST};
