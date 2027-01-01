import unittest

from app.runtime import google_client_id


class GoogleConfigurationTests(unittest.TestCase):
    def test_disabled_by_default_even_if_id_staged(self):
        self.assertIsNone(google_client_id({}))
        self.assertIsNone(google_client_id({"RAG_GOOGLE_CLIENT_ID": "pending"}))

    def test_requires_authenticated_mode_and_one_audience(self):
        audience = "12345-test.apps.googleusercontent.com"
        env = dict(RAG_GOOGLE_SIGN_IN="true", RAG_GOOGLE_CLIENT_ID=audience)
        with self.assertRaises(RuntimeError):
            google_client_id(env)
        env["LOCAL_RAG"] = "true"
        self.assertEqual(google_client_id(env), audience)
        for invalid in ("", "secret", audience + ".invalid", audience + "," + audience):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                google_client_id(dict(env, RAG_GOOGLE_CLIENT_ID=invalid))

    def test_invalid_flag_is_rejected(self):
        with self.assertRaises(RuntimeError):
            google_client_id({"RAG_GOOGLE_SIGN_IN": "maybe"})
