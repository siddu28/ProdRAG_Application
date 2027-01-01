"""Gmail SMTP transport for workspace invitations."""
from email.message import EmailMessage
from html import escape
import os
from pathlib import Path
import re
from smtplib import SMTP_SSL
import ssl
from urllib.parse import urlsplit

from dotenv import dotenv_values
from app import runtime


def settings():
    # Allow local setup from the admin screen without restarting the model server.
    env = os.environ
    if not runtime.PRODUCTION:
        path = Path(__file__).resolve().parents[2] / ".env"
        env = {**env, **dotenv_values(path, interpolate=False)}
    if env.get("RAG_INVITE_MAIL", "gmail") != "gmail":
        raise ValueError("Set RAG_INVITE_MAIL=gmail on the backend.")
    origin = (env.get("RAG_INVITE_ORIGIN") or "").rstrip("/")
    if runtime.PRODUCTION or origin != "http://localhost:3000":
        try:
            url = urlsplit(origin)
            valid = (url.scheme == "https" and url.hostname and url.username is None
                     and not (url.path or url.query or url.fragment)
                     and url.hostname not in ("localhost", "127.0.0.1", "::1")
                     and re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]+)?", url.netloc)
                     and url.port != 0)
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("Set RAG_INVITE_ORIGIN to your HTTPS workspace origin.")
    sender = (env.get("RAG_GMAIL_USER") or "").strip()
    password = (env.get("RAG_GMAIL_APP_PASSWORD") or "").replace(" ", "")
    if not re.fullmatch(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+[.][A-Za-z]+", sender) or not re.fullmatch(r"[A-Za-z0-9]{16}", password):
        raise ValueError("Set RAG_GMAIL_USER and a 16-character RAG_GMAIL_APP_PASSWORD in the backend configuration.")
    return origin, sender, password


def send(recipient, role, department, expiry, token, config):
    origin, sender, password = config
    # Keep the secret out of server request URLs and referrers.
    link = origin + "/invite#" + token
    deadline = expiry.strftime("%d %b %Y, %H:%M %Z")
    msg = EmailMessage()
    msg["From"] = f"Synaptra <{sender}>"
    msg["To"] = recipient
    msg["Subject"] = "You're invited to Synaptra"
    msg.set_content(f"Join Synaptra as {role} in {department}. Verify this address with Google "
                    f"and confirm before {deadline}.\n\nReview invitation: {link}\n\n"
                    "If you weren't expecting this invitation, ignore it.")
    msg.add_alternative(f"""<!doctype html><html><body style="background:#0b0d19;padding:24px;font:16px Arial;color:#f2f4ff">
    <div style="margin:auto;max-width:480px;padding:32px;background:#15182a;border-radius:18px">
    <b style="color:#b5a6ff">SYNAPTRA</b><h1>You're invited</h1>
    <p>Join the <b>{escape(department)}</b> department as <b>{escape(role)}</b>.</p>
    <p>Use this email address to verify your Google account, then confirm your invitation.</p>
    <p style="margin:32px 0"><a style="background:#6741d8;color:white;padding:14px 20px;border-radius:10px;text-decoration:none"
    href="{escape(link, quote=True)}">Review invitation →</a></p>
    <small>Expires {escape(deadline)}. If you weren't expecting this invitation, you can ignore it.</small>
    </div></body></html>""", subtype="html")
    with SMTP_SSL("smtp.gmail.com", 465, timeout=8, context=ssl.create_default_context()) as client:
        client.login(sender, password)
        client.send_message(msg)
    return "sent"
