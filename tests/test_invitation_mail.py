from datetime import datetime, timezone
import os
import unittest
from unittest.mock import patch

from app.services import invitation_mail as mail


class GmailTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(mail.runtime, "PRODUCTION", False))
        self.enterContext(patch.object(mail, "dotenv_values", return_value={}))
        self.enterContext(patch.dict(os.environ, {
            "RAG_INVITE_MAIL": "gmail", "RAG_INVITE_ORIGIN": "http://localhost:3000",
            "RAG_GMAIL_USER": "sender@example.org", "RAG_GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop"
        }))

    def test_gmail_only(self):
        with patch.object(mail, "SMTP_SSL") as smtp:
            mail.send("user@example.org", "member", "Finance", datetime.now(timezone.utc),
                      "example-token", mail.settings())
            self.assertEqual(smtp.call_args.args, ("smtp.gmail.com", 465))
            client = smtp.return_value.__enter__.return_value
            client.login.assert_called_once_with("sender@example.org", "abcdefghijklmnop")
            msg = client.send_message.call_args.args[0]
            self.assertEqual(msg["To"], "user@example.org")
            self.assertIn("http://localhost:3000/invite#example-token", msg.get_body().get_content())

    def test_reject_local_in_production(self):
        with patch.object(mail.runtime, "PRODUCTION", True):
            with self.assertRaises(ValueError):
                mail.settings()
            os.environ["RAG_INVITE_ORIGIN"] = "https://app.example.org"
            self.assertEqual(mail.settings()[0], "https://app.example.org")

    def test_no_test_inbox_fallback(self):
        for key, value in (("RAG_INVITE_MAIL", "local"), ("RAG_GMAIL_APP_PASSWORD", ""),
                           ("RAG_INVITE_ORIGIN", "https://app.example.org@elsewhere.com")):
            with patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                mail.settings()
