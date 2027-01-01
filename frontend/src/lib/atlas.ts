export type Account = {
  username: string; display_name?: string; role_name: string; departments: string[]; permissions: string[];
  active_session_count: number; auto_memory: boolean;
  chats: {id: string; title: string}[];
  files: {filename: string; chunks: number}[];
};
export type Entry = { title: string; detail: string; tag: string };
export type Message = {role: string; content: string};
export class ApiError extends Error {
  constructor(message: string, public status: number){super(message)}
}
function accessError(status:number) {
  const tunnel=location.hostname.endsWith(".trycloudflare.com");
  const message=tunnel && [0,401,403].includes(status)
    ? "Cloudflare access needs verification. Reopen the tunnel link in this browser and verify your email before signing in."
    : `The workspace returned an unexpected response (HTTP ${status}). Reload the page and try again.`;
  // A proxy login page is not an expired Synaptra session.
  return new ApiError(message,502);
}
export async function api<T>(action: string, data?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch("/api/atlas/" + action, {
    method: data ? "POST" : "GET", cache: "no-store", signal,
    credentials:"same-origin", redirect:"manual", referrerPolicy:"same-origin",
    ...(data && {body:JSON.stringify(data),headers:{"Content-Type":"application/json"}})
  });
  if(response.type==="opaqueredirect" || !response.headers.get("content-type")?.includes("application/json"))
    throw accessError(response.status);
  const value = await response.json().catch(()=>{throw accessError(response.status)});
  if(response.status===401 && value?.demo_access===false && location.hostname.endsWith(".trycloudflare.com")){
    // Navigate the top-level tab. Never replay form data or credentials after re-verification.
    if(window.self===window.top) location.replace("/_demo/verify");
    throw new ApiError("Verify demo access again in the main tab.",401);
  }
  if (!response.ok) throw new ApiError(value.error || "Please try again.", response.status);
  return value;
}
export function errorText(error: unknown) {
  return error instanceof ApiError ? error.message : "Could not connect. Check your connection and retry.";
}
