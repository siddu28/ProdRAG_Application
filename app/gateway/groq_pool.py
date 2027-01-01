"""Respect each Groq model's retry deadline across requests."""
from math import ceil, isfinite
from time import monotonic

import logfire
import redis
from openai import APIConnectionError, InternalServerError, RateLimitError
from threading import Lock


class GroqUnavailable(Exception):
    def __init__(self, seconds, reason="groq:provider"):
        self.reason = reason
        self.seconds = max(1, ceil(seconds))
        message = {"unavailable": "Model request controls unavailable",
                   "groq:transient": "Model service temporarily unavailable"}.get(reason, "Groq rate limit reached")
        super().__init__(f"{message}. Try again in {self.seconds} seconds.")


def provider_budget():
    from app.services import limits
    try:
        limits.reserve("groq")
    except limits.Limited as exc:
        raise GroqUnavailable(exc.seconds, exc.reason) from None
    except redis.RedisError:
        raise GroqUnavailable(5, "unavailable") from None


class GroqChat:
    def __init__(self, clients, before_call=None):
        self.clients = clients
        self.before_call = before_call
        self.retry_at = {name: 0 for name in clients}
        self._lock = Lock()
        self._reason = {name: "groq:provider" for name in clients}

    def available(self):
        with self._lock:
            return any(deadline <= monotonic() for deadline in self.retry_at.values())

    def defer(self, name, delay, reason):
        with self._lock:
            deadline = monotonic() + delay
            if deadline > self.retry_at[name]:
                self.retry_at[name] = deadline
                self._reason[name] = reason
        logfire.warning("Groq model cooldown", model=name, reason=reason, retry_seconds=delay)

    def invoke(self, prompt):
        transient = 0
        for name, client in self.clients.items():
            with self._lock:
                if monotonic() < self.retry_at[name]:
                    continue
            if self.before_call:
                self.before_call()
            try:
                return client.invoke(prompt)
            except RateLimitError as error:
                try:
                    delay = float(error.response.headers.get("retry-after", "60"))
                except ValueError:
                    delay = 60
                delay = max(1, delay) if isfinite(delay) else 60
                self.defer(name, delay, "groq:provider")
            except (APIConnectionError, InternalServerError):
                self.defer(name, 10, "groq:transient")
                transient += 1
                if transient >= 2:
                    raise GroqUnavailable(10, "groq:transient") from None
        with self._lock:
            first = min(self.retry_at, key=self.retry_at.get)
            raise GroqUnavailable(self.retry_at[first] - monotonic(), self._reason[first])
