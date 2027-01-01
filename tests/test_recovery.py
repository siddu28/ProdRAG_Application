"""Failure injection without shutting down any local services."""
import os
import unittest
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from openai import APITimeoutError, InternalServerError, AuthenticationError
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from app import runtime  # Load local settings outside the temporary provider override.

with patch.dict(os.environ, LOCAL_RAG="true", GROQ_API_KEY="fixture"):
    from app.services import health, recovery
    from app.gateway.groq_pool import GroqChat, GroqUnavailable


class HealthTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        def deny():
            raise HTTPException(401)
        app.include_router(health.routes(deny))
        self.client = self.enterContext(TestClient(app))
        self.checks = {"PostgreSQL": Mock(return_value=True), "Answer index": Mock(return_value=True)}
        self.enterContext(patch.object(health, "probes", return_value=self.checks))
        self.enterContext(patch.object(health, "_expires", 0))
        self.enterContext(patch.object(health, "_pending", {}))
        self.enterContext(patch.object(health, "_snapshot", None))

    def test_live_does_not_probe_or_disclose_details(self):
        self.assertEqual(self.client.get("/health/live").status_code, 200)
        self.assertEqual(self.client.get("/admin/health").status_code, 401)
        self.checks["PostgreSQL"].assert_not_called()
        for _ in range(2):
            r = self.client.get("/health/ready")
            self.assertEqual(r.json()["status"], "ready")
            self.assertNotIn("checks", r.json())
        self.checks["PostgreSQL"].assert_called_once()

    def test_outage_degradation_and_recovery(self):
        self.checks["Answer index"].return_value = False
        self.assertEqual(self.client.get("/health/ready").json()["status"], "degraded")
        self.checks["PostgreSQL"].side_effect = RuntimeError("private connection details")
        health._expires = 0
        r = self.client.get("/health/ready")
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("private", r.text)
        self.assertEqual(self.client.get("/health/live").status_code, 200)
        self.checks["PostgreSQL"].side_effect = None
        self.checks["Answer index"].return_value = True
        health._expires = 0
        self.assertEqual(self.client.get("/health/ready").json()["status"], "ready")


class RecoveryTests(unittest.TestCase):
    @patch.object(recovery, "sleep")
    def test_read_retry_is_bounded(self, pause):
        err = ResponseHandlingException(httpx.ReadTimeout("private"))
        read = Mock(side_effect=[err, ["found"]])
        self.assertEqual(recovery.read_search(read), ["found"])
        pause.assert_called_once()
        read = Mock(side_effect=err)
        with self.assertRaises(ResponseHandlingException):
            recovery.read_search(read)
        self.assertEqual(read.call_count, 2)

    def test_non_transient_search_error(self):
        read = Mock(side_effect=UnexpectedResponse(400, "bad input", b"private", httpx.Headers()))
        with self.assertRaises(UnexpectedResponse):
            recovery.read_search(read)
        read.assert_called_once()

    def test_safe_failures(self):
        for error, code in [(recovery.OperationalError("private"), "storage"),
                            (ResponseHandlingException(ValueError("private")), "retrieval"),
                            (recovery.frameworks.Unavailable("private"), "safety"),
                            (RuntimeError("private"), "internal")]:
            result = recovery.failed_turn(error)
            self.assertEqual(result["error_code"], code)
            self.assertEqual(result["status"], "error")
            self.assertNotIn("private", str(result))
            self.assertFalse(result["sources"])

    def test_optional_failure_is_nonfatal(self):
        recovery.optional("cache", Mock(side_effect=RuntimeError("private")))

    @patch("app.gateway.groq_pool.monotonic")
    def test_cooldown_recovers_and_charges_fallback(self, clock):
        clock.return_value = 100
        first, second, budget = Mock(), Mock(), Mock()
        first.invoke.side_effect = [APITimeoutError(request=httpx.Request("POST","https://example.org")), "back"]
        second.invoke.return_value = "next"
        pool = GroqChat(dict(first=first, second=second), before_call=budget)
        self.assertEqual(pool.invoke("a"), "next")
        self.assertEqual(pool.invoke("b"), "next")
        self.assertEqual(budget.call_count, 3)
        clock.return_value = 111
        self.assertEqual(pool.invoke("c"), "back")

    def test_persistent_outage_and_invalid_configuration(self):
        req = httpx.Request("POST", "https://example.org")
        first, second = Mock(), Mock()
        for m in (first, second):
            m.invoke.side_effect = InternalServerError("fixture", response=httpx.Response(503, request=req), body=None)
        pool = GroqChat(dict(first=first, second=second))
        with self.assertRaises(GroqUnavailable) as exc:
            pool.invoke("a")
        self.assertEqual(exc.exception.reason, "groq:transient")
        self.assertFalse(pool.available())
        first.invoke.side_effect = AuthenticationError("fixture", response=httpx.Response(401, request=req), body=None)
        with self.assertRaises(AuthenticationError):
            GroqChat(dict(first=first, second=second)).invoke("a")
        second.invoke.assert_called_once()
