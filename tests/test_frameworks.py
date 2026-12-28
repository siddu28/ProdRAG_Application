import unittest
from unittest.mock import patch, Mock

import httpx
from app.guardrails import frameworks as fw, output


class FrameworkTests(unittest.TestCase):
    def test_scanner_unavailable(self):
        with patch.object(fw._scanner, "post", side_effect=httpx.ConnectError("offline")):
            with self.assertRaises(fw.Unavailable):
                fw.issue("What is HPA?")

    def test_bad_batch_response(self):
        with patch.object(fw._scanner, "post", return_value=Mock(json=lambda: [])):
            with self.assertRaises(fw.Unavailable):
                fw.redact(["one"])

    def test_output_blocks_before_verifier(self):
        with patch.object(fw, "issue", return_value="sensitive"), patch.object(
            output, "invoke", return_value="Private number (guide.pdf)"
        ) as generate:
            answer, ok = output.checked_answer(None, [], "query", ["CONTENT: guide.pdf\nText"], True, lambda x: None)
            self.assertFalse(ok)
            self.assertNotIn("Private", answer)
            generate.assert_called_once()

    def test_retrieval_excludes_detected_identifiers(self):
        rows = [dict(source="a.txt", content="first"), dict(source="b.txt", content="second")]
        with patch.object(fw, "redact", return_value=["a.txt\n<PHONE_NUMBER>", "b.txt\nsecond"]), patch.object(
                fw, "nemo_blocks", return_value=False):
            self.assertEqual(fw.passages(rows), [rows[1]])

    def test_credentials_stop_before_upload(self):
        with self.assertRaises(ValueError):
            fw.upload_text("secret_key=demonstration")
