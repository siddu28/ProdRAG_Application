const path=require("node:path"),{chromium}=require("node:module").createRequire(path.resolve(__dirname,"../../frontend/package.json"))("@playwright/test");
const {pathToFileURL}=require("node:url");
process.chdir(__dirname);
(async()=>{
 const b=await chromium.launch({channel:"chrome",headless:true});
 try{
 const p=await b.newPage({viewport:{width:1440,height:970}});
 p.on("pageerror",err=>console.log(err.message));
 await p.goto(pathToFileURL(path.resolve("preview/index.html")).href);
 await p.evaluate(()=>document.fonts.ready);
 await p.evaluate(()=>document.querySelector(".art").decode());
 await p.screenshot({path:"preview/sign-in.png"});
 await p.locator(".entry .mainbtn").click();
 await p.screenshot({path:"preview/workspace.png"});
 await p.click('[data-action="compare"]');
 await p.mouse.move(5,5);
 await p.waitForTimeout(550);
 await p.screenshot({path:"preview/compare.png"});
 await p.locator('.thumb').first().click();
 await p.click('[data-action="work"]');
 await p.click('[data-action="src1"]');
 await p.click('[data-action="trace"]');
 await p.click('[data-action="close"]');
 await p.click('[data-action="q1"]');
 await p.click('[data-action="q0"]');
 await p.evaluate(async()=>{
  const sets=[];
  for(let n=0;n<3;n++)for(let v of ["login","work"]){
    action("theme"+n);action(v);
    sets.push(document.querySelector(".frame").cloneNode(true));
  }
  document.body.className="";
  document.body.innerHTML="";
  document.body.append(...sets);
  const css=document.createElement("style");
  css.textContent="@page{size:1440px 900px;margin:0}body{display:block;height:auto} .frame{transform:none!important;break-after:page;print-color-adjust:exact}";
  document.head.append(css);
  await Promise.all([...document.images].map(img=>img.decode()));await document.fonts.ready;
 });
 console.log(await p.evaluate(()=>[...document.querySelectorAll(".chat")].map(c=>[c.scrollHeight,c.clientHeight,c.querySelector(".compose").offsetTop-c.querySelector(".answer").offsetTop-c.querySelector(".answer").offsetHeight])));
 await p.pdf({path:"preview/Synaptra.pdf",printBackground:true,preferCSSPageSize:true});
 const pages=require("fs").readFileSync("preview/Synaptra.pdf").toString("latin1").match(/\/Type\s*\/Page\b/g)?.length;
 if(pages!==6)throw Error("Unexpected PDF page count");
 console.log("Verified six pages");
 }finally{await b.close()}
})()
