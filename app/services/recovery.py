"""Bounded retries for read-only searches and safe errors for failed turns."""
from random import uniform
from time import sleep

import httpx
import logfire
from openai import APIError
from psycopg import OperationalError, InterfaceError
from psycopg_pool import PoolTimeout
from qdrant_client.http.exceptions import ApiException, ResponseHandlingException, UnexpectedResponse
from redis.exceptions import RedisError

from app.guardrails import frameworks, policy

DATABASE_ERRORS = (OperationalError, InterfaceError, PoolTimeout)


def optional(operation, task, *args):
    # Only for post-commit side effects. Never wrap access checks or writes to the transcript.
    try:
        task(*args)
    except Exception as error:
        logfire.warning("Optional task failed", operation=operation, kind=type(error).__name__)


def read_search(read):
    try:
        return read()
    except (UnexpectedResponse, ResponseHandlingException) as error:
        if isinstance(error, UnexpectedResponse):
            transient = error.status_code in (502, 503, 504)
        else:
            transient = isinstance(error.source, httpx.TransportError)
        if not transient:
            raise
        logfire.warning("Retry document search", kind=type(error).__name__)
    sleep(uniform(.08, .2))
    return read()


def failed_turn(error):
    if isinstance(error, frameworks.Unavailable):
        code, text = "safety", "Safety checks are unavailable. Please retry shortly."
    elif isinstance(error, ApiException):
        code, text = "retrieval", "Document search is temporarily unavailable. Please retry shortly."
    elif isinstance(error, DATABASE_ERRORS):
        code, text = "storage", "Conversation storage is unavailable. Check the chat before resending."
    elif isinstance(error, RedisError):
        code, text = "redis", "Request controls are temporarily unavailable. Please retry shortly."
    elif isinstance(error, APIError):
        code, text = "model", "The model service could not complete this answer. Please retry later."
    else:
        code, text = "internal", "Could not complete the answer. Check the chat before resending."
    logfire.error("Chat operation failed", category=code, kind=type(error).__name__)
    return dict(status="error", question=policy.REDACTED, answer=text, error_code=code,
                steps=[], sources=[], seconds=0, calls=0, tokens=0)
