import type { Metadata } from "next";
import "@fontsource-variable/manrope";
import "@fontsource-variable/newsreader/wght.css";
import "@fontsource-variable/newsreader/wght-italic.css";
import "./globals.css";

export const metadata: Metadata = {title:"Atlas · Enterprise RAG",description:"Your enterprise knowledge workspace"};
export default function Layout({children}:{children:React.ReactNode}) {
  return <html lang="en" suppressHydrationWarning><head>
    <script dangerouslySetInnerHTML={{__html:"try{if(localStorage.getItem('atlas-theme')==='dark')document.documentElement.dataset.theme='dark'}catch{}"}}/>
    </head><body>{children}</body></html>
}
