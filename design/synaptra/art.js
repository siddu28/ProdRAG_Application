// Original vector studies. Rendering is deterministic, including the star fields.
function illustration(n){
 const {sin,cos,PI}=Math;let seed=77;
 const random=()=>((seed=Math.imul(1664525,seed)+1013904223>>>0)/4294967296)
 const f=x=>x.toFixed(1), pt=(x,y)=>f(x)+","+f(y);
 let a='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 900"><defs>';
 a+='<linearGradient id="aurora" x1="0" x2="1" y1="0" y2=".15"><stop stop-color="#522da4"/><stop offset=".28" stop-color="#9660ff"/><stop offset=".51" stop-color="#b4a6ff"/><stop offset=".71" stop-color="#38e4ff"/><stop offset="1" stop-color="#3459de"/></linearGradient>';
 a+='<linearGradient id="brass" x1="0" x2="1" y1="0" y2="1"><stop stop-color="#fff6c7"/><stop offset=".35" stop-color="#ecc787"/><stop offset=".57" stop-color="#624826"/><stop offset=".8" stop-color="#f1bd6e"/><stop offset="1" stop-color="#60452a"/></linearGradient>';
 a+='<radialGradient id="pearl" cx=".3" cy=".22" r=".8"><stop stop-color="#fff8dc"/><stop offset=".27" stop-color="#e6bf7c"/><stop offset=".8" stop-color="#825d30"/><stop offset="1" stop-color="#342313"/></radialGradient>';
 a+='<filter id="glow" x="-150%" y="-150%" width="400%" height="400%"><feGaussianBlur stdDeviation="8"/></filter></defs>';
 function dot(x,y,r,c,o=1){a+='<circle cx="'+f(x)+'" cy="'+f(y)+'" r="'+r+'" fill="'+c+'" opacity="'+o+'"/>'}
 function line(d,color,w,opacity=1,fill="none"){a+='<path d="'+d+'" stroke="'+color+'" fill="'+fill+'" stroke-width="'+w+'" opacity="'+opacity+'"/>'}
 function circle(x,y,r,c,o=1,w=1){a+='<circle cx="'+x+'" cy="'+y+'" r="'+r+'" fill="none" stroke="'+c+'" opacity="'+o+'" stroke-width="'+w+'"/>'}
 if(n===0){
   for(let i=0;i<950;i++)dot(random()*800,random()*900,f(.15+random()**4*1.3),"#bab9ff",f(random()*.78));
   // A twisted bundle of curves, with a second field of sampled points.
   function strand(t,v){
     const u=t*PI*2;
     return [t*1090-126+62*v*cos(u*1.45+.4),370-175*sin(u-2.95)-66*t+144*v*cos(u*1.23-.75)+32*v*v*sin(u*2)]
   }
   for(let i=0;i<=97;i++){
     let d="";for(let j=0;j<=130;j++){let [x,y]=strand(j/130,i/48-1);d+=(j?"L":"M")+pt(x,y)}
     line(d,"url(#aurora)",i%13===0?1.45:.76,f(.22+.46*(1+cos(i*.17))/2))
   }
   for(let i=0;i<1800;i++){let [x,y]=strand(random(),random()*2.65-1.3);dot(x,y,f(.35+random()**3*1.4),x>480?"#75f7ff":"#c99cff",f(random()*.82))}
   let nodes=[[32,335],[138,195],[239,288],[326,167],[505,189],[622,94],[718,201],[456,398],[574,487],[723,397],[222,515],[68,541],[372,567],[619,641],[737,559]];
   for(let i=0;i<nodes.length;i++)for(let j=i+1;j<nodes.length;j++){
     let [x,y]=nodes[i],[u,v]=nodes[j];if(Math.hypot(x-u,y-v)<245)line("M"+pt(x,y)+"L"+pt(u,v),"#a0caff",.8,.35)
   }
   nodes.forEach(([x,y],i)=>{let c=x>480?"#4ae5ff":"#af87ff";a+='<g filter="url(#glow)">';dot(x,y,13,c,.88);a+='</g>';circle(x,y,i%3?8:14,c,.65);dot(x,y,i%3?3.5:5,"#edffff")})
 }else if(n===1){
   // Cut paper leaves, ink contours and offset registration marks.
   for(let i=0;i<1750;i++)dot(random()*800,random()*900,.75,"#756540",.18)
   dot(542,296,136,"#e87548");
   for(let i=0;i<27;i++)line("M398 "+(280+i*6)+"h290","#f8f3df",1,.75)
   for(let i=0;i<4;i++){
     let x=54+i*38,y=365-i*55,c=["#082f29","#146051","#5d9e83","#e5ebce"][i];
     a+='<g transform="translate('+x+' '+y+')">';
     const leaf="M0 182 Q125 -4 300 15 Q435 31 581 179 Q384 161 226 297 Q91 232 0 182Z";
     line(leaf,"#173e31",1,.99,c)
     for(let j=0;j<36;j++)line("M"+pt(j*5,181+j*2.5)+"Q"+pt(186+j*3,-9+j*5)+" "+pt(581-j*4,179+j*.5),i===3?"#24564a":"#e4e6b6",.75,i===3?.78:.45);
     a+='</g>'
   }
   for(const [x,y] of [[99,178],[697,180],[696,648],[99,650]])line("M"+(x-10)+" "+y+"h20M"+x+" "+(y-10)+"v20","#295c4e",1);
   line("M115 312Q452 189 582 488T740 620","#153f32",1.8);
   dot(115,312,5,"#183c33");dot(740,620,5,"#183c33")
 }else{
   const c="url(#brass)";
   for(let i=0;i<1140;i++)dot(random()*800,random()*900,f(.18+random()**6*1.3),"#efc078",f(random()*.65))
   for(let r of [266,283,291,339])circle(400,395,r,"#c1a16f",.37,.75)
   for(let i=0;i<144;i++){
     let t=i*PI/72,r=i%6?276:270;
     line("M"+pt(400+r*cos(t),395+r*sin(t))+"L"+pt(400+283*cos(t),395+283*sin(t)),"#f5cf8f",.8,.75)
   }
   line("M400 34V753M42 395H758","#d9b17b",.8,.4);
   for(let i=0;i<78;i++){
    let t=i*PI/78;
    a+='<ellipse cx="400" cy="395" rx="232" ry="'+f(94+44*cos(t*4))+'" transform="rotate('+f(i*180/78)+' 400 395)" stroke="'+c+'" stroke-width="'+(i%13===0?1.7:.95)+'" opacity=".91" fill="none"/>'
   }
   circle(400,395,67,"#dab579",.7);dot(400,395,42,"url(#pearl)");
   for(const [t,r] of [[-.57,16],[2.5,9],[4.24,6],[1.25,5]])dot(400+266*cos(t),395+266*sin(t),r,"url(#pearl)");
   for(let i=0;i<4;i++){let t=i*PI/2;dot(400+339*cos(t),395+339*sin(t),3,"#f2d497")}
 }
 return "data:image/svg+xml;charset=utf-8,"+encodeURIComponent(a+"</svg>");
}
const art=[0,1,2].map(illustration);
function mark(n){
 const paths=[
 '<path d="M31 10L19 4 6 12l13 8 13 8-13 8-12-6M6 12v10l13 8 13-8V12L19 20" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linejoin="round"/><circle cx="31" cy="10" r="4" fill="#73edff"/><circle cx="7" cy="30" r="4" fill="#b29aff"/><circle cx="19" cy="20" r="3.3" fill="#f4f1ff"/>',
 '<path d="M3 14Q14 0 35 5L21 18H3ZM37 26Q26 40 5 35L19 22H37Z" fill="currentColor"/><circle cx="32" cy="14" r="4.6" fill="#e47845"/><circle cx="8" cy="26" r="4.6" fill="#e47845"/>',
 '<g stroke="currentColor" fill="none" stroke-width="1.5">'+Array.from({length:6},(_,j)=>'<ellipse cx="20" cy="20" rx="18" ry="8" transform="rotate('+30*j+' 20 20)"/>').join("")+'</g><circle cx="20" cy="20" r="3" fill="currentColor"/>'
 ];
 return '<svg viewBox="0 0 40 40" class="mark" aria-hidden="true">'+paths[n]+'</svg>'
}
