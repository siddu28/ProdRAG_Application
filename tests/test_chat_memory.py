"""Local profile regression tests. No requests to a live LLM or database."""
import os
import unittest
from unittest.mock import Mock, patch

with patch.dict(os.environ, LOCAL_RAG="true", GROQ_API_KEY="test", RAG_REDIS_PASSWORD="test"):
    from app.services import chat_memory as memory


class ChatMemoryTests(unittest.TestCase):
    def test_approval(self):
        self.assertIsNone(memory.explicit("I prefer Python."))
        self.assertEqual(memory.suggest("I prefer Python.")["kind"], "preference")
        self.assertEqual(memory.explicit("Remember that I prefer Python."), ("preference", "I prefer Python."))
        self.assertEqual(memory.explicit("My name is siddu , please remember me"), ("name", "Siddu"))
        self.assertIsNone(memory.explicit("Remember my password is private."))

    def test_account_name_is_separate_from_chat(self):
        profile = [{"kind": "name", "body": "Sam"}]
        self.assertEqual(memory.handle_request(None, None, None, profile, "What is my name?"),
                         ("Your name is Sam.", "Sam"))
        self.assertIsNone(memory.handle_request(None, None, None, [], "What is my name?"))

    @patch.object(memory, "compact", return_value="Earlier topic")
    @patch.object(memory, "WINDOW", 12)
    def test_summary_cursor_ends_on_complete_turn(self, compact):
        db = Mock()
        previous, transcript, update = Mock(), Mock(), Mock()
        previous.fetchone.return_value = None
        transcript.fetchall.return_value = [
            dict(id=1, role="user", content="very long question " * 20),
            dict(id=2, role="assistant", content="OK"),
            dict(id=3, role="user", content="Hello"),
            dict(id=4, role="assistant", content="Hi"),
        ]
        db.execute.side_effect = [previous, transcript, update]
        context = memory.rolling_history(db, "thread")
        self.assertIn("Earlier topic", context)
        self.assertIn("Hello", context)
        self.assertNotIn("very long", context)
        self.assertEqual(db.execute.call_args.args[1], ("thread", 2, "Earlier topic", None))
