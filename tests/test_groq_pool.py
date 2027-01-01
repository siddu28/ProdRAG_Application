import os
import unittest
from unittest.mock import Mock, patch

import httpx
from openai import RateLimitError

with patch.dict(os.environ, LOCAL_RAG="true", GROQ_API_KEY="test"):
    from app.gateway.groq_pool import GroqChat, GroqUnavailable


def limited(seconds):
    response = httpx.Response(429, headers={"retry-after": str(seconds)},
                              request=httpx.Request("POST", "https://example.org"))
    return RateLimitError("limited", response=response, body=None)


class GroqPoolTests(unittest.TestCase):
    def test_fallback_requires_its_own_budget(self):
        first, second = Mock(), Mock()
        first.invoke.side_effect = limited(20)
        reserve = Mock(side_effect=[None, GroqUnavailable(7, "groq:window")])
        pool = GroqChat(dict(first=first, second=second), before_call=reserve)
        with self.assertRaises(GroqUnavailable) as err:
            pool.invoke("question")
        self.assertEqual(err.exception.seconds, 7)
        self.assertEqual(reserve.call_count, 2)
        second.invoke.assert_not_called()

    @patch("app.gateway.groq_pool.monotonic")
    def test_skip_limited_models_and_restore_primary(self, clock):
        clock.return_value = 100
        first, second, third = Mock(), Mock(), Mock()
        first.invoke.side_effect = [limited(20), "primary"]
        second.invoke.side_effect = limited(30)
        third.invoke.return_value = "fallback"
        pool = GroqChat(dict(first=first, second=second, third=third))
        self.assertEqual(pool.invoke("a"), "fallback")
        self.assertEqual(pool.invoke("b"), "fallback")
        first.invoke.assert_called_once()
        second.invoke.assert_called_once()
        clock.return_value = 121
        self.assertEqual(pool.invoke("c"), "primary")

    @patch("app.gateway.groq_pool.monotonic", return_value=10)
    def test_earliest_retry(self, clock):
        first, second = Mock(), Mock()
        first.invoke.side_effect = limited("invalid")
        second.invoke.side_effect = limited("5.3")
        with self.assertRaises(GroqUnavailable) as error:
            GroqChat(dict(first=first, second=second)).invoke("question")
        self.assertEqual(error.exception.seconds, 6)
