import {Moon,Sun} from "lucide-react";
import {Button} from "./ui/button";

export function Mark(){
 return <svg viewBox="0 0 40 40" width="36" height="36" className="syn-mark" aria-hidden="true"><path d="M31 10L19 4 6 12l13 8 13 8-13 8-12-6M6 12v10l13 8 13-8V12L19 20" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinejoin="round"/><circle cx="31" cy="10" r="4" fill="#73edff"/><circle cx="7" cy="30" r="4" fill="#b29aff"/><circle cx="19" cy="20" r="3.3" fill="#f4f1ff"/></svg>
}
export function Brand(){
 return <div className="brand"><Mark/>Synaptra</div>
}
export function ThemeButton(){
 function toggle(){
   const root=document.documentElement;
   root.dataset.theme=root.dataset.theme==="dark"?"light":"dark";
   try {localStorage.setItem("atlas-theme",root.dataset.theme)} catch {}
 }
 return <Button variant="outline" size="icon" aria-label="Toggle color theme" title="Toggle color theme" onClick={toggle}>
   <Sun size={18} className="sun"/><Moon size={18} className="moon"/>
 </Button>
}
