import type { Metadata } from "next";
import "@fontsource-variable/manrope";
import "./globals.css";

export const metadata: Metadata = {title:"Synaptra · Enterprise RAG",description:"Your enterprise knowledge workspace"};
export default function Layout({children}:{children:React.ReactNode}) {
  return <html lang="en" data-theme="dark" suppressHydrationWarning><head>
    <script dangerouslySetInnerHTML={{__html:"try{if(localStorage.getItem('atlas-theme')==='light')document.documentElement.dataset.theme='light'}catch{}"}}/>
    </head><body>{children}</body></html>
}
