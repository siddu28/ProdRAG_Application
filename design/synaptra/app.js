const names=["Neural Current","Field Notes","Orrery"],codes=["A","B","C"];
const icon=k=>glyphs[k], brand=n=>'<div class="brand">'+mark(n)+'Synaptra</div>';
const control=(body,action,cl="")=>'<button class="'+cl+'" data-action="'+action+'">'+body+'</button>';
const nav=[["Compass","Overview"],["MessagesSquare","Conversations"],["Files","Documents"],["Layers","Memory"],["ChartNoAxesColumn","Evaluation"]];
const questions=[
 {q:"What happens when a Kubernetes pod fails?",lead:"Kubernetes tries to bring the workload back to its desired state. The recovery path depends on what failed.",
   steps:[["A container crashes","The kubelet can restart the container if the pod’s restart policy allows it."],["A node goes offline","For a Deployment, the controller creates a replacement pod after eviction. The scheduler selects a healthy node."]],
   files:["Pod lifecycle","Node failure recovery"],src:["The kubelet restarts failed containers according to the pod’s restart policy. The pod stays on its assigned node.","Once an unreachable pod is evicted, a ReplicaSet can create a replacement. The scheduler assigns the new pod to an available node."], next:"Compare HPA and VPA"},
 {q:"How do HPA and VPA differ in Kubernetes?",lead:"HPA changes the number of replicas. VPA changes the resources requested by each pod.",
   steps:[["Horizontal scaling","HPA adjusts the replica count using metrics such as average CPU utilization."],["Vertical scaling","VPA recommends or updates CPU and memory requests. Applying changes may require a pod restart."]],
   files:["Horizontal autoscaling","Vertical autoscaling"],src:["The horizontal controller adjusts the number of replicas to keep observed metrics near a configured target.","The vertical autoscaler recommends appropriate CPU and memory requests for individual containers."],next:"Explain pod recovery"}
];
function login(n){
 const headline=['Ask your<br>documents.','A clearer view<br>of what you know.','Find the thread.<br>Follow the evidence.'][n];
 return '<div class="login">'+
 '<div class="scene">'+brand(n)+'<img class="art" alt="" src="'+art[n]+'"><div class="headline"><h1>'+headline+'</h1><p>Search your documents. Trace every answer to its source.</p></div></div>'+
 '<section class="entry"><div class="status"><i></i> System online</div><div class="form">'+(n===2?brand(n):'<div class="label">'+["Enterprise knowledge","Knowledge workspace"][n]+'</div>')+
 '<h2>Welcome back'+(n===1?".":"")+'</h2><p>Sign in to your workspace.</p>'+
 '<label>Username</label><div class="field">'+icon("UserRound")+'<span>siddu</span></div><label>Password</label><div class="field">'+icon("LockKeyhole")+'<span>••••••••••••</span>'+icon("Eye")+'</div>'+
 control("Sign in "+icon("ArrowRight"),"work","mainbtn")+'<p class="sub">New to Synaptra? <b>Create account</b></p></div><small>'+icon("ShieldCheck")+' Access managed by your organization</small></section></div>'
}
function workspace(n,idx=0,src=0){
 const q=questions[idx],links=nav.map(([k,v],i)=>control(icon(k)+'<span>'+v+'</span>',"nav"+i,i===1?"selected":"")).join("");
 let sidebar='<aside>'+brand(n)+control(icon("Plus")+" New chat","new","mainbtn")+'<nav>'+links+'</nav><div class="recent"><div class="label">Recent chats</div>'+[0,1].map(i=>control((n===2?icon("MessageSquare"):"")+(i===0?"Pod failure recovery":"HPA and VPA compared"),"q"+i,i===idx?"selected":"")).join("")+'</div><div class="profile">'+control('<b class="avatar">S</b><span>Siddu<small>Administrator</small></span>'+icon("Settings"),"profile")+'</div></aside>';
 let top='<header class="top">'+(n===1?brand(n)+'<nav>'+links+'</nav>':icon("MessagesSquare")+' Conversations '+icon("ChevronRight")+' <b>'+(idx?"HPA and VPA compared":"Pod failure recovery")+'</b>')+'<div class="push"></div>'+control(icon("Search")+(n===1?"":" Search"),"search","search")+(n===1?control("S","profile","avatar"):control(icon("BookOpen")+" Sources","source","outline"))+'</header>';
 let answer='<article class="chat"><div class="bubble">'+q.q+'</div><div class="by">'+mark(n)+'Synaptra <span>'+icon("CircleCheck")+' 2 sources</span></div><div class="answer"><p>'+q.lead+'</p>'+q.steps.map(([h,t],i)=>'<div class="step"><b>'+h+'</b><p>'+t+' '+control(i+1,"src"+i,"cite")+'</p></div>').join("")+
 '<div class="tools">'+control(icon("Activity")+' How I found this '+icon("ChevronDown"),"trace","outline")+control(icon("Copy")+" Copy","copy")+ '<span>2.4 s</span></div></div>'+
 '<div class="compose">'+control(icon("CornerDownLeft")+q.next,"q"+(1-idx),"follow")+
 '<div class="box"><div>Ask a follow-up question…</div><footer>'+control(icon("Paperclip")+" Documents","nav2")+ '<span class="push"></span>'+control(icon("ArrowUp"),"q"+(1-idx),"send")+'</footer></div><center>Review the cited passages before acting on an answer.</center></div></article>';
 let evidence='<section class="evidence"><div class="cover"><img alt="" src="'+art[n]+'"><div>'+icon("BookOpen")+'<h3>Sources</h3><span>2 documents · 10 passages</span></div></div>'+
 '<div class="label">Cited documents</div>'+q.files.map((h,i)=>'<div class="paper '+(src===i?"chosen":"")+'">'+control('<em>'+(i+1)+'</em><span>'+h+'<small>'+(i?"Operations guide · p. 18":"Kubernetes guide · p. 7")+'</small></span>'+icon(src===i?"ChevronDown":"ChevronRight"),"src"+i)+
 (src===i?'<blockquote>'+q.src[i]+'</blockquote>':"")+'</div>').join("")+control('View all passages '+icon("ArrowUpRight"),"passages","all")+'</section>';
 return '<div class="desk">'+(n===1?"":sidebar)+'<div class="body">'+top+'<div class="columns">'+(n===1?evidence+answer:answer+evidence)+'</div></div></div>'
}
const bar=document.querySelector("#toolbar"),stage=document.querySelector("#stage");
let n=0,view="login",idx=0,source=0;
function show(){
 bar.innerHTML='<b>Synaptra <span>/</span> Design review</b><div>'+names.map((x,i)=>control(codes[i]+" · "+x,"theme"+i,n===i&&view!=="compare"?"on":"")).join("")+'</div><div>'+[["login","Sign in"],["work","Workspace"],["compare","Compare"]].map(([k,x])=>control(x,k,view===k?"on":"")).join("")+'</div>';
 document.body.className=view==="compare"?"compare":"";
 if(view==="compare"){
  stage.innerHTML=names.map((name,i)=>'<div class="pair"><h2>'+codes[i]+' &nbsp; '+name+'</h2>'+["login","work"].map(v=>'<div class="thumb" tabindex="0" role="button" aria-label="Open '+name+' '+v+'" data-action="open'+i+v+'"><div class="frame theme'+i+'">'+(v==="login"?login(i):workspace(i))+'</div></div>').join("")+'</div>').join("");
 }else stage.innerHTML='<div class="frame theme'+n+'">'+(view==="login"?login(n):workspace(n,idx,source))+'</div>';
 fit();
}
function fit(){
 const small=view==="compare",el=small?document.querySelector(".thumb"):stage;
 const scale=small?el.clientWidth/1440:Math.min(stage.clientWidth/1440,stage.clientHeight/900);
 stage.querySelectorAll(".frame").forEach(f=>f.style.transform="scale("+scale+")");
}
function modal(title,content){
 const box=document.createElement("div");box.className="veil";box.innerHTML='<div class="dialog" role="dialog" aria-label="'+title+'"><div>'+control(icon("X"),"close")+'<h3>'+title+'</h3></div>'+content+'</div>';
 document.querySelector(".frame").append(box);box.querySelector("button").focus();
}
const choices=()=>questions.map(({q},i)=>control(q+icon("ArrowRight"),"q"+i)).join("");
function action(a){
 if(!a)return;
 if(a==="close"){document.querySelector(".veil")?.remove();return}
 if(a.startsWith("open")){n=Number(a[4]);view=a.slice(5)}
 else if(a.startsWith("theme")){n=Number(a.at(-1));if(view==="compare")view="login"}
 else if(a.startsWith("src")){source=Number(a.at(-1));if(source===Number(document.querySelector(".chosen em")?.textContent)-1)return modal(questions[idx].files[source],"<p>"+questions[idx].src[source]+"</p>")}
 else if(a==="q0"||a==="q1"){idx=Number(a.at(-1));source=0}
 else if(a==="new"||a==="nav1"||a==="search")return modal(a==="new"?"Choose a demo question":"Conversations",choices());
 else if(a==="trace")return modal("How I found this",["Checked access and safety","Searched dense vectors and BM25 keywords","Combined results with reciprocal rank fusion","Selected 10 passages from 30 candidates","Checked claims against the cited sources"].map((s,i)=>"<p>"+(i+1)+" &nbsp; "+s+"</p>").join(""));
 else if(a==="source"||a==="passages"||a==="nav2")return modal("Source preview",questions[idx].src.map((s,i)=>"<p><b>"+questions[idx].files[i]+"</b><br>"+s+"</p>").join("")+"<small>Two sample excerpts shown in this mockup.</small>");
 else if(a==="profile")return modal("Siddu · Administrator","<p>Design preview with sample content. No account is connected.</p>"+control("Return to sign in","login"));
 else if(a==="nav0")return modal("Overview","<p>Welcome back, Siddu. Continue a sample conversation.</p>"+choices());
 else if(a==="nav3"||a==="nav4")return modal(a==="nav3"?"Memory":"Evaluation","<p>This design study previews sign-in, conversations and evidence. Other pages remain in Atlas.</p>");
 else if(a==="copy"){let t=document.querySelector(".answer").innerText.split("How I found")[0];navigator.clipboard?.writeText(t).then(()=>modal("Answer copied","<p>The sample answer is on your clipboard.</p>")).catch(()=>modal("Copy answer","<p>"+t+"</p>"));return}
 else view=a;
 show();
}
document.addEventListener("click",e=>action((e.target.closest(".thumb")||e.target.closest("[data-action]"))?.dataset.action));
document.addEventListener("keydown",e=>{if(e.key==="Escape")action("close");if(e.key==="Enter"&&e.target.matches(".thumb"))action(e.target.dataset.action);if(e.key==="ArrowRight"||e.key==="ArrowLeft")action("theme"+(n+(e.key==="ArrowRight"?1:2))%3)});
window.addEventListener("resize",fit);
show();
