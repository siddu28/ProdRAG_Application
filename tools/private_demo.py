"""Single-process, email-restricted Quick Tunnel for a Synaptra demo."""
import asyncio
from collections import deque
from email.message import EmailMessage
from hashlib import sha256
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import time
from urllib.parse import parse_qs

import httpx
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from starlette.routing import Route
from starlette.background import BackgroundTask
import uvicorn

from app.services import invitation_mail

WEB = "http://127.0.0.1:3101"
GATE = "/_demo/verify"
SESSION = "__Host-synaptra-demo"
CHALLENGE = "__Host-synaptra-challenge"
TTL = 4 * 3600
PRIVATE = {"Cache-Control": "private, no-store", "Referrer-Policy": "same-origin",
           "X-Content-Type-Options": "nosniff"}


def send_pin(recipient, password, pin, origin):
    msg = EmailMessage()
    msg["From"] = f"Synaptra <{recipient}>"
    msg["To"] = recipient
    msg["Subject"] = "Your Synaptra demo verification code"
    msg.set_content(f"Enter {pin} at {origin} within five minutes. Never share this code. "
                    "If you did not request it, ignore this message.")
    with invitation_mail.SMTP_SSL("smtp.gmail.com", 465, timeout=10,
                                  context=ssl.create_default_context()) as smtp:
        smtp.login(recipient, password)
        smtp.send_message(msg)


def page(verify=False, message=""):
    title = "Check your inbox" if verify else "Private workspace"
    prompt = ("Enter the 8-digit code sent to the approved address. It expires in five minutes."
              if verify else "Enter the approved email address to request a sign-in code.")
    field = ('type="text" name="pin" autocomplete="one-time-code" inputmode="numeric" pattern="[0-9]{8}" maxlength="8" placeholder="8-digit code"'
             if verify else 'type="email" name="email" autocomplete="email" maxlength="254" placeholder="Email address"')
    again = f'<a href="{GATE}">Request another code</a>' if verify else ""
    return HTMLResponse(f"""<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>Verify access · Synaptra</title>
    <style>*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(ellipse at top left,#22204a,#090d19 63%);
    color:#f1f2ff;font:16px/1.55 system-ui;min-height:100svh;display:grid;place-items:center;padding:18px}}
    main{{max-width:430px;background:#101425;padding:clamp(24px,5vw,40px);border-radius:24px;border:1px solid #313756}}
    b,a{{color:#bdaaff}}b{{letter-spacing:.13em;font-size:13px}}h1{{font-size:30px;letter-spacing:-1px;margin-bottom:8px}}
    p{{color:#bdc6de}}input,button{{display:block;width:100%;font:inherit;border-radius:12px;padding:13px 16px}}
    input{{background:#090e1b;color:white;border:1px solid #474c71}}button{{margin:16px 0;border:none;
    background:#714be3;color:white;font-weight:650;cursor:pointer}}[role=alert]{{color:#ffbb98}}</style>
    <main><b>SYNAPTRA</b><h1>{title}</h1><p>{prompt}</p><form method="post" action="{GATE}">
    <input {field} required aria-label="{'Verification code' if verify else 'Email address'}">
    <p role="alert">{message}</p><button>{'Verify and continue' if verify else 'Send code'}</button>
    </form>{again}</main></html>""", headers={**PRIVATE, "X-Frame-Options": "DENY",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"})


async def forward(request, origin):
    # Use an independent cookie jar per request. Never forward the access tokens for this gate.
    headers = {k: v for k, v in request.headers.items() if k in {
        "accept", "accept-language", "content-type", "origin", "referer", "user-agent",
        "rsc", "next-router-state-tree", "next-router-prefetch", "next-url"}}
    headers.update({"host": origin[8:], "x-forwarded-proto": "https", "accept-encoding": "identity"})
    cookies = {k:v for k,v in request.cookies.items() if k not in (SESSION, CHALLENGE)}
    url = WEB + request.scope["raw_path"].decode("ascii")
    if request.url.query:
        url += "?" + request.url.query
    client = httpx.AsyncClient(timeout=310, trust_env=False, cookies=cookies)
    try:
        content = request.stream() if request.method == "POST" else None
        if content and "content-length" in request.headers:
            headers["content-length"] = request.headers["content-length"]
        outbound = client.build_request(request.method, url, headers=headers, content=content)
        upstream = await client.send(outbound, stream=True)
    except httpx.HTTPError:
        await client.aclose()
        return JSONResponse({"error": "The local workspace is unavailable."}, 503, headers=PRIVATE)

    async def close():
        await upstream.aclose()
        await client.aclose()

    response = StreamingResponse(upstream.aiter_raw(), status_code=upstream.status_code,
                                 background=BackgroundTask(close))
    for key, value in upstream.headers.multi_items():
        if key not in {"connection", "keep-alive", "transfer-encoding", "cache-control", "content-length"}:
            response.headers.append(key, value)
    response.headers["cache-control"] = PRIVATE["Cache-Control"]
    return response


def gate(origin, recipient, password):
    pending, sessions = {}, {}
    sent = deque()

    async def handle(request):
        if request.headers.get("host") != origin[8:]:
            return JSONResponse({"error": "Invalid host."}, 403, headers=PRIVATE)
        if request.method == "POST" and request.headers.get("origin") != origin:
            return JSONResponse({"error": "Invalid origin."}, 403, headers=PRIVATE)
        now = time.monotonic()
        for key, (until, *_) in list(pending.items()):
            if until <= now:
                del pending[key]
        for key, expiry in list(sessions.items()):
            if expiry <= now:
                del sessions[key]
        if request.cookies.get(SESSION) in sessions:
            if request.url.path == GATE:
                return RedirectResponse("/", 303, headers=PRIVATE)
            return await forward(request, origin)
        if request.url.path != GATE:
            if request.method == "GET" and request.headers.get("sec-fetch-dest", "document") == "document":
                return RedirectResponse(GATE, 303, headers=PRIVATE)
            return JSONResponse({"error": "Demo access expired. Verify your email again.",
                                 "demo_access": False}, 401, headers=PRIVATE)
        if request.method != "POST":
            return page()
        if request.headers.get("content-type","").split(";")[0] != "application/x-www-form-urlencoded":
            return page(message="Use the verification form.")
        data = bytearray()
        async for block in request.stream():
            if len(data) + len(block) > 1024:
                return page(message="Invalid request.")
            data.extend(block)
        fields = parse_qs(data.decode("utf8", "replace"))
        if "email" in fields:
            while sent and now - sent[0] >= 3600:
                sent.popleft()
            challenge = secrets.token_urlsafe(32)
            if fields["email"][0].strip().lower() == recipient.lower():
                if len(sent) >= 6 or (sent and now - sent[-1] < 60):
                    return page(True, "Sending is limited. Use the last code in its original tab or try again later.")
                sent.append(now)
                pin = f"{secrets.randbelow(100000000):08d}"
                try:
                    await asyncio.to_thread(send_pin, recipient, password, pin, origin)
                except (OSError, ValueError):
                    return page(message="Email delivery failed. Check the sender settings and retry later.")
                pending[challenge] = [time.monotonic()+300, sha256(pin.encode()).digest(), 5]
            response = page(True)
            response.set_cookie(CHALLENGE, challenge, max_age=300, secure=True, httponly=True, samesite="lax")
            return response
        key = request.cookies.get(CHALLENGE)
        target = pending.get(key)
        if target:
            target[2] -= 1
            if secrets.compare_digest(target[1], sha256(fields.get("pin", [""])[0].encode()).digest()):
                del pending[key]
                token = secrets.token_urlsafe(32)
                sessions[token] = time.monotonic()+TTL
                response = RedirectResponse("/", 303, headers=PRIVATE)
                response.delete_cookie(CHALLENGE, secure=True, httponly=True)
                response.set_cookie(SESSION, token, max_age=TTL, secure=True, httponly=True, samesite="lax")
                return response
            if target[2] <= 0:
                del pending[key]
        return page(True, "Invalid or expired code. Request a new code if needed.")

    return Starlette(routes=[Route("/{path:path}", handle, methods=["GET","POST","HEAD"])])


async def run():
    _, recipient, password = invitation_mail.settings()
    client = Path(__file__).resolve().parents[1] / "storage/cloudflared-2026.12.2.exe"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        # The tunnel targets only the gate. No listener serves requests until the exact host is known.
        child_env = {k:v for k,v in os.environ.items() if k.upper() in {
            "SYSTEMROOT","WINDIR","TEMP","TMP","USERPROFILE","PATH","LOCALAPPDATA","APPDATA"}}
        proc = await asyncio.create_subprocess_exec(str(client), "tunnel", "--no-autoupdate", "--url",
            f"http://127.0.0.1:{port}", stderr=asyncio.subprocess.PIPE, env=child_env)
        try:
            origin = None
            async with asyncio.timeout(90):
                async for line in proc.stderr:
                    match = re.search(rb"https://[a-z0-9-]+\.trycloudflare\.com\b", line)
                    if match:
                        origin = match[0].decode()
                    if origin and b"Registered tunnel connection" in line:
                        break
                else:
                    raise RuntimeError("Cloudflare could not connect")
            server = uvicorn.Server(uvicorn.Config(gate(origin, recipient, password),
                access_log=False, proxy_headers=False, log_level="warning"))
            print(origin, flush=True)
            async def monitor():
                async for _ in proc.stderr:
                    pass
                server.should_exit = True
            watcher = asyncio.create_task(monitor())
            await server.serve(sockets=[sock])
            watcher.cancel()
        finally:
            if proc.returncode is None:
                proc.terminate()
                await proc.wait()


if __name__ == "__main__":
    asyncio.run(run())
