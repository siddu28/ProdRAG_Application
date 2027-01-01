"""Send only to the loopback test inbox unless Gmail is explicitly configured."""
from email.message import EmailMessage
from html import escape
import os
import smtplib
import ssl
from urllib.parse import urlsplit

from app import runtime


def send(recipient, role, department, expiry, token):
    mode = os.getenv("RAG_INVITE_MAIL", "local" if not runtime.PRODUCTION else "").lower()
    if mode not in ("local", "gmail") or (runtime.PRODUCTION and mode == "local"):
        raise ValueError("Configure invitation delivery")
    origin = os.getenv("RAG_INVITE_ORIGIN", "http://localhost:3000").rstrip("/")
    if mode == "gmail":
        url = urlsplit(origin)
        if url.scheme != "https" or not url.hostname or url.username or url.path or url.query or url.fragment:
            raise ValueError("Gmail delivery requires an HTTPS workspace origin")
        sender = os.environ["RAG_GMAIL_USER"]
    else:
        sender = "invitations@synaptra.test"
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
    if mode == "local":
        with smtplib.SMTP("127.0.0.1", 1025, timeout=6) as client:
            client.send_message(msg)
        return "local"
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=8, context=ssl.create_default_context()) as client:
        client.login(sender, os.environ["RAG_GMAIL_APP_PASSWORD"])
        client.send_message(msg)
    return "sent"
