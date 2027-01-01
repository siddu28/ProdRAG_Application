"""Use a disposable Redis namespace. Never clear the shared Redis database."""
from concurrent.futures import ThreadPoolExecutor
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import redis
from fastapi import HTTPException

from app.services import limits


class FailureTests(unittest.TestCase):
    def test_outage_blocks_work(self):
        with patch.object(limits, "client", side_effect=redis.ConnectionError()), self.assertRaises(HTTPException) as err:
            with limits.admission("chat", uuid4()):
                self.fail("Expensive work was admitted")
        self.assertEqual(err.exception.status_code, 503)
        self.assertEqual(err.exception.headers["Retry-After"], "5")


@unittest.skipUnless(os.getenv("TEST_LIMIT_REDIS") == "1", "Requires local Redis")
class LimitTests(unittest.TestCase):
    def setUp(self):
        self.prefix = "rag:test:" + uuid4().hex + ":"
        self.enterContext(patch.object(limits, "PREFIX", self.prefix))
        self.enterContext(patch.dict(limits.POLICIES, {
            "login": (2, 60, 0, 0), "chat": (2, 60, 1, 2),
            "groq": (5, 60, 0, 0), "upload": (1, 600, 1, 1),
        }))
        self.db = limits.client()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        keys = list(self.db.scan_iter(match=self.prefix + "*"))
        if keys:
            self.db.unlink(*keys)

    def test_rolling_and_isolation(self):
        for name in ["Reader", "reader", "other"]:
            with limits.admission("login", name):
                pass
        with self.assertRaises(HTTPException) as err:
            with limits.admission("login", "READER"):
                self.fail()
        self.assertEqual(err.exception.status_code, 429)
        self.assertTrue(1 <= int(err.exception.headers["Retry-After"]) <= 60)
        self.assertEqual(self.db.zcard(self.prefix + "auth:window:all"), 3)
        for key in self.db.scan_iter(match=self.prefix + "*"):
            self.assertNotIn(b"reader", key)
            self.assertGreater(self.db.ttl(key), 0)

    def test_release_on_failure_and_no_cross_charge(self):
        with limits.admission("chat", "a"):
            with self.assertRaises(limits.Limited) as denied:
                limits.reserve("chat", "a")
            self.assertEqual(denied.exception.reason, "chat:active")
            with limits.admission("chat", "b"):
                with self.assertRaises(limits.Limited) as full:
                    limits.reserve("chat", "c")
                self.assertEqual(full.exception.reason, "chat:total")
        with self.assertRaises(ValueError):
            with limits.admission("chat", "a"):
                raise ValueError("fixture")
        for _ in range(2):
            with limits.admission("chat", "c"):
                pass
        with self.assertRaises(limits.Limited) as quota:
            limits.reserve("chat", "a")
        self.assertEqual(quota.exception.reason, "chat:window")
        self.assertFalse(list(self.db.scan_iter(match=self.prefix + "chat:active:*")))

    def test_upload_and_recovery(self):
        with limits.admission("upload", "a"):
            with self.assertRaises(limits.Limited):
                limits.reserve("upload", "b")
        with limits.admission("upload", "b"):
            pass
        with self.assertRaises(limits.Limited):
            limits.reserve("upload", "a")
        # Move stored deadlines into the past to simulate expiry without sleeping.
        for key in self.db.scan_iter(match=self.prefix + "upload:window:*"):
            self.db.zadd(key, {member: 1 for member in self.db.zrange(key, 0, -1)})
        with limits.admission("upload", "a"):
            pass

    def test_parallel_budget(self):
        def attempt(_):
            try:
                limits.reserve("groq")
                return True
            except limits.Limited:
                return False
        with ThreadPoolExecutor(max_workers=12) as workers:
            self.assertEqual(sum(workers.map(attempt, range(30))), 5)

    def test_shared_auth_capacity(self):
        with patch.object(limits, "AUTH_ACTIVE", 1):
            with limits.admission("password", "a"):
                with self.assertRaises(limits.Limited):
                    limits.reserve("login", "b")
            with limits.admission("register"):
                pass
