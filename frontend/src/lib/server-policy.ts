import type {NextRequest} from "next/server";

export const production = process.env.RAG_ENV?.trim().toLowerCase() === "production";
export const secure = production || process.env.ATLAS_HTTPS === "true";

export function trustedHost(req:NextRequest) {
  const host = req.headers.get("host");
  if (!host) return false;
  if (!production) return !process.env.RAG_ENV || process.env.RAG_ENV === "local";
  const origin = process.env.ATLAS_ORIGIN;
  return !!origin && origin === "https://" + host;
}

export function sameOrigin(req:NextRequest) {
  return req.headers.get("origin") === (secure ? "https://" : "http://") + req.headers.get("host");
}
