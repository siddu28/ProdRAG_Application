import {Moon,Sun} from "lucide-react";
import {Button} from "./ui/button";

export function Brand(){
 return <div className="brand"><svg width="39" height="35" viewBox="0 0 39 35" fill="currentColor" aria-hidden="true"><path d="M0 32 18 1h5L5 32zm9 0L25 5l14 27h-6L24.8 15l-10 17zm10 0 5.5-9.6 5 9.6z"/></svg>Atlas</div>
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
