"""Load server configuration once, before clients or tracing are created."""
import os
import re
from pathlib import Path

from dotenv import load_dotenv


def configure(env):
    mode = env.get("RAG_ENV", "local").strip().lower()
    if mode not in {"local", "production"}:
        raise RuntimeError("RAG_ENV must be local or production")
    if mode == "production" and env.get("LOCAL_RAG", "").lower() != "true":
        raise RuntimeError("Production requires LOCAL_RAG=true for authenticated routes")
    required = ("GROQ_API_KEY", "RAG_PG_PASSWORD", "RAG_REDIS_PASSWORD")
    for key in (*required, "LOGFIRE_TOKEN", "RAG_GMAIL_APP_PASSWORD"):
        path = env.get(key + "_FILE")
        if path:
            if env.get(key):
                raise RuntimeError(f"Provide only one source for {key}")
            try:
                value = Path(path).read_text(encoding="utf-8").rstrip("\r\n")
            except (OSError, ValueError):
                raise RuntimeError(f"Cannot read mounted secret for {key}") from None
            if not value.strip() or "\n" in value or "\r" in value or "\x00" in value:
                raise RuntimeError(f"Invalid mounted secret for {key}")
            env[key] = value
        if mode == "production" and key in required and not env.get(key, "").strip():
            raise RuntimeError(f"Missing required production setting {key}")
    return mode == "production"


def google_client_id(env):
    """Return the single trusted audience, or None while Google login is disabled."""
    enabled = env.get("RAG_GOOGLE_SIGN_IN", "false").strip().lower()
    if enabled not in {"true", "false"}:
        raise RuntimeError("RAG_GOOGLE_SIGN_IN must be true or false")
    if enabled == "false":
        return None
    if env.get("LOCAL_RAG", "").strip().lower() != "true":
        raise RuntimeError("Google sign-in requires LOCAL_RAG=true")
    audience = env.get("RAG_GOOGLE_CLIENT_ID", "").strip()
    if not re.fullmatch(r"[0-9]+(?:-[a-zA-Z0-9_-]+)?\.apps\.googleusercontent\.com", audience):
        raise RuntimeError("Provide a Google Web client ID in RAG_GOOGLE_CLIENT_ID")
    return audience


# Select deployment mode from the process environment, never from a demo file.
PRODUCTION = configure(os.environ)
if not PRODUCTION:
    load_dotenv()
    if os.getenv("RAG_ENV", "local").strip().lower() != "local":
        raise RuntimeError("Set RAG_ENV in the process environment before startup")
    load_dotenv("storage/services.env")

PRESIDIO_URL = os.getenv("RAG_PRESIDIO_URL", "http://127.0.0.1:5305").rstrip("/")
REGISTRATION_OPEN = not PRODUCTION and os.getenv("RAG_ALLOW_REGISTRATION", "false").lower() == "true"
GOOGLE_CLIENT_ID = google_client_id(os.environ)
