"""Distributed rolling windows and expiring in-flight slots for the local stack."""
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256
import os
from uuid import uuid4

import logfire
import redis
from fastapi import HTTPException
from redis.backoff import NoBackoff
from redis.retry import Retry

from app import runtime


def setting(name, default):
    value = int(os.getenv("RAG_LIMIT_" + name, default))
    if value < 1:
        raise ValueError(f"RAG_LIMIT_{name} must be positive")
    return value


# (requests, rolling seconds, per-account slots, service-wide slots)
POLICIES = {
    "login": (setting("LOGIN", 5), 60, 0, 0),
    "google_challenge": (setting("GOOGLE_CHALLENGE", 60), 60, 0, 0),
    "google_login": (setting("GOOGLE_LOGIN", 60), 60, 0, 0),
    "register": (setting("REGISTER", 10), 600, 0, 0),
    "password": (setting("PASSWORD", 5), 300, 0, 0),
    "chat": (setting("CHAT", 12), 60, setting("CHAT_ACTIVE", 2), setting("CHAT_TOTAL", 6)),
    "upload": (setting("UPLOAD", 10), 600, 1, setting("UPLOAD_TOTAL", 2)),
    "groq": (setting("GROQ", 30), 60, 0, 0),
}
AUTH_TOTAL = setting("AUTH_TOTAL", 60)
AUTH_ACTIVE = setting("AUTH_ACTIVE", 4)
LEASE = 600
PREFIX = "rag:limits:v1:" + ("production:" if runtime.PRODUCTION else "local:")

# Each sorted set stores expiry times. Inspect all constraints before charging any.
# The same random member is removed only from the active sets on completion.
ACQUIRE = """
local t = redis.call('TIME')
local now = tonumber(t[1])*1000 + math.floor(tonumber(t[2])/1000)
local wait, blocked = 0, 0
for i,k in ipairs(KEYS) do
    redis.call('ZREMRANGEBYSCORE', k, '-inf', now)
    local over = redis.call('ZCARD', k) - tonumber(ARGV[2*i])
    if over >= 0 then
        local expiry = redis.call('ZRANGE', k, over, over, 'WITHSCORES')
        local delay = tonumber(expiry[2]) - now
        if delay > wait then wait, blocked = delay, i end
    end
end
if blocked > 0 then return {blocked, math.ceil(wait/1000)} end
for i,k in ipairs(KEYS) do
    local ttl = tonumber(ARGV[2*i+1])
    redis.call('ZADD', k, now+ttl*1000, ARGV[1])
    redis.call('EXPIRE', k, ttl+1)
end
return {0,0}
"""


@lru_cache
def client():
    return redis.Redis(host=os.getenv("RAG_REDIS_HOST", "127.0.0.1"), port=6379, password=os.environ["RAG_REDIS_PASSWORD"],
                       socket_connect_timeout=1, socket_timeout=1, retry=Retry(NoBackoff(), 0))


class Limited(Exception):
    def __init__(self, reason, seconds):
        self.reason, self.seconds = reason, seconds
        super().__init__(reason)


def reserve(kind, subject=None):
    cap, seconds, personal, total = POLICIES[kind]
    owner = sha256(str(subject).lower().encode()).hexdigest() if subject is not None else "all"
    rules = [(kind + ":window", owner, cap, seconds)]
    auth = kind in {"login", "register", "password", "google_login"}
    if auth:
        rules.append(("auth:window", "all", AUTH_TOTAL, 60))
    windows = len(rules)
    if auth:
        rules.append(("auth:active", "all", AUTH_ACTIVE, LEASE))
    if personal:
        rules.extend([(kind + ":active", owner, personal, LEASE),
                      (kind + ":total", "all", total, LEASE)])
    keys = [PREFIX + label + ":" + scope for label, scope, _, _ in rules]
    token = uuid4().hex
    args = [n for _, _, limit, duration in rules for n in (limit, duration)]
    blocked, delay = client().eval(ACQUIRE, len(keys), *keys, token, *args)
    if blocked:
        reason = rules[blocked - 1][0]
        # Active work can finish well before the crash-recovery lease expires.
        raise Limited(reason, delay if reason.endswith(":window") else min(3, delay))
    return token, keys[windows:]


@contextmanager
def admission(kind, subject=None):
    from app.services import audit
    try:
        token, slots = reserve(kind, subject)
    except Limited as exc:
        audit.annotate(limit=exc.reason, retry_after=exc.seconds)
        raise HTTPException(429, f"Request limit reached. Try again in {exc.seconds} seconds.",
                            headers={"Retry-After": str(exc.seconds), "Cache-Control": "no-store"}) from None
    except redis.RedisError:
        audit.annotate(limit="unavailable")
        raise HTTPException(503, "Request controls unavailable. Please retry shortly.",
                            headers={"Retry-After": "5", "Cache-Control": "no-store"}) from None
    try:
        yield
    finally:
        if slots:
            try:
                with client().pipeline() as pipe:
                    for key in slots:
                        pipe.zrem(key, token)
                    pipe.execute()
            except redis.RedisError:
                logfire.warning("Active request lease awaiting expiry", operation=kind)
