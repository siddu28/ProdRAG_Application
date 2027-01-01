// Build a portable, offline review file. No application routes are used.
const fs=require("node:fs"),path=require("node:path");
process.chdir(__dirname);
const frontend=require("node:module").createRequire(path.resolve("../../frontend/package.json"));
const icons=frontend("lucide-react"),{createElement}=frontend("react"),{renderToStaticMarkup}=frontend("react-dom/server");
const read=x=>fs.readFileSync(x,"utf8");
const root="../../frontend/node_modules/";
const names="Compass MessagesSquare Files Layers ClipboardCheck UsersRound ShieldCheck ChartNoAxesColumn UserRound BookOpen Search Command ArrowUp Plus Settings PanelLeft ChevronRight ChevronDown ArrowRight FileText Sparkles SlidersHorizontal LockKeyhole Eye KeyRound Mail Database Clock3 CircleCheck Copy ThumbsUp ThumbsDown RefreshCw Paperclip AtSign PanelRight X Network Boxes Activity Library Rows3 Feather Check ArrowUpRight Sun Moon LayoutGrid Zap Fingerprint TextQuote BrainCircuit RotateCcw Ellipsis LogOut CornerDownLeft History Server FileSearch ExternalLink CircleHelp MessageSquare BookMarked Quote CheckCheck".split(" ");
const glyphs=Object.fromEntries(names.map(k=>[k,renderToStaticMarkup(createElement(icons[k],{strokeWidth:1.65}))]));
const fonts=["manrope","newsreader"].map(f=>"@font-face{font-family:"+f+";font-weight:200 850;src:url(data:font/woff2;base64,"+fs.readFileSync(root+"@fontsource-variable/"+f+"/files/"+f+"-latin-wght-normal.woff2").toString("base64")+")}").join("");
const licenses=["@fontsource-variable/manrope","@fontsource-variable/newsreader","lucide-react"].map(x=>read(root+x+"/LICENSE")).join("\n");
fs.writeFileSync("preview/index.html",read("prototype.html").replace("/*fonts*/",()=>fonts).replace("/*theme*/",()=>read("theme.css")).replace("/*icons*/",()=>JSON.stringify(glyphs)).replace("/*art*/",()=>read("art.js")).replace("/*app*/",()=>read("app.js"))+"\n<!-- "+licenses.replaceAll("--","—")+" -->");
