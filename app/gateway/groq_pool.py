"""Respect each Groq model's retry deadline across requests."""
from math import ceil, isfinite
from time import monotonic

import logfire
from openai import RateLimitError


class GroqUnavailable(Exception):
    def __init__(self, seconds):
        self.seconds = max(1, ceil(seconds))
        super().__init__(f"Groq rate limit reached. Try again in {self.seconds} seconds.")


class GroqChat:
    def __init__(self, clients):
        self.clients = clients
        self.retry_at = {name: 0 for name in clients}

    def invoke(self, prompt):
        for name, client in self.clients.items():
            if monotonic() < self.retry_at[name]:
                continue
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
