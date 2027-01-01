import {NextResponse,type NextRequest} from "next/server";

export function limitResponse(upstream:Response) {
  const delay = upstream.headers.get("retry-after");
  if(![429,503].includes(upstream.status) || !delay || !/^[1-9]\d{0,8}$/.test(delay))return null;
  const reason = upstream.status===429?"Request limit reached.":"Request controls are temporarily unavailable.";
  return NextResponse.json({error:reason+" Try again in "+delay+" seconds.",retry_after:Number(delay)},{
    status:upstream.status,headers:{"Retry-After":delay,"Cache-Control":"private, no-store"}
  });
}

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
