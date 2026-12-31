import {api,ApiError} from "./atlas";
export type Version={
 document_id:string;version_id:string;version_number:number;current_id:string;filename:string;source:string;
 status:string;source_authority:string;chunks:number;shared:boolean;visibility:string;staged:boolean;
 effective_from:string|null;effective_until:string|null;review_id:string;review_state:string;review_note:string;
 recipients:string[];departments:string[];department_names?:string[];access_status:string;access_from:string|null;access_until:string|null;
};
export type Review={id:string;filename:string;version_id:string;version_number:number;base_version?:string;username:string;chunks:number};
export type Match={name:string;target:string;previous_version:number;classification:string;similarity:number;coverage:number;reason:string;
 changes:{previous:string;incoming:string;signals:string[]}[]};
export type Report={previous:number;incoming:number;cached:boolean;reviewed:number;uncertain:number;counts:Record<string,number>;
 items:{kind:string;reason:string;previous:string|null;incoming:string|null}[]};
export type Upload={name:string;action:string;version:number;chunks:number;matches:Match[];comparison?:Match;match?:string};
export type Person={id:string;username?:string;name?:string};
export function library<T>(op:string,data?:object,id?:string,signal?:AbortSignal){
 return api<T>("library/"+op+(id?"?id="+encodeURIComponent(id):""),data,signal)
}
export async function upload(file:File,body:FormData,choice?:string){
 body.set("file",file);
 const res=await fetch("/api/atlas/library/upload"+(choice?"?choice="+encodeURIComponent(choice):""),{method:"POST",body});
 const result=await res.json();
 if(!res.ok)throw new ApiError(result.error,res.status);
 return result as Upload;
}
