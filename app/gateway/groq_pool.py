"""Respect each Groq model's retry deadline across requests."""
from math import ceil, isfinite
from time import monotonic

import logfire
import redis
from openai import RateLimitError


class GroqUnavailable(Exception):
    def __init__(self, seconds, reason="groq:provider"):
        self.reason = reason
        self.seconds = max(1, ceil(seconds))
        message = "Model request controls unavailable" if reason == "unavailable" else "Groq rate limit reached"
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

    def invoke(self, prompt):
        for name, client in self.clients.items():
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
                self.retry_at[name] = monotonic() + delay
                logfire.warning("Groq model rate limited", model=name, retry_seconds=delay)
        raise GroqUnavailable(min(self.retry_at.values()) - monotonic())
