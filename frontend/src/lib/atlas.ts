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
export async function api<T>(action: string, data?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch("/api/atlas/" + action, {
    method: data ? "POST" : "GET", cache: "no-store", signal,
    ...(data && {body:JSON.stringify(data),headers:{"Content-Type":"application/json"}})
  });
  const value = await response.json();
  if (!response.ok) throw new ApiError(value.error || "Please try again.", response.status);
  return value;
}
export function errorText(error: unknown) {
  return error instanceof ApiError ? error.message : "Could not connect. Check your connection and retry.";
}
