// Serve only the exported review files over loopback.
const fs=require("node:fs"),path=require("node:path");
const files=new Map([["/","index.html"],["/index.html","index.html"],["/compare.png","compare.png"],
 ["/sign-in.png","sign-in.png"],["/workspace.png","workspace.png"],["/Synaptra.pdf","Synaptra.pdf"]]);
require("node:http").createServer((req,res)=>{
 const file=files.get(req.url);
 if(!file || !["GET","HEAD"].includes(req.method)){res.writeHead(404);res.end();return}
 const type=file.endsWith(".html")?"text/html; charset=utf-8":file.endsWith(".pdf")?"application/pdf":"image/png";
 res.writeHead(200,{"Content-Type":type,"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"});
 fs.createReadStream(path.join(__dirname,"preview",file)).pipe(res);
}).listen(3010,"127.0.0.1");
