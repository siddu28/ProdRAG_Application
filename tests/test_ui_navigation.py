import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, LOCAL_RAG="true", BACKEND_URL="http://test")
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = AppTest.from_file(str(Path("ui/app.py").resolve()), default_timeout=10)

    def test_signed_out(self):
        with patch("streamlit.context", cookies={}), patch("requests.request") as backend:
            self.app.run()
            self.assertFalse(self.app.exception)
            self.assertTrue(self.app.text_input)
            self.assertFalse(self.app.get("page_link"))
            self.assertFalse(self.app.chat_input)
            backend.assert_not_called()

    def test_pages_keep_selected_chat(self):
        responses = {
            "/conversations": dict(username="test", auto_memory=True, active_session_count=2,
                                   chats=[dict(id=str(i), title=f"Chat {i}") for i in range(12)]),
            "/conversations/7": [dict(role="user", content="Selected chat")],
            "/documents/versions": [
                dict(filename="Policy", version_id="p", current_id="a", version_number=2,
                     source="policy2.txt", chunks=3, status="pending"),
                dict(filename="Policy", version_id="a", current_id="a", version_number=1,
                     source="policy1.txt", chunks=2, status="active")],
            "/memories": [dict(id="m", body="Keep answers short", kind="preference", automatic=True)]
        }

        def respond(method, url, **kwargs):
            self.assertEqual(kwargs["headers"], {"Authorization": "Bearer fake"})
            response = Mock(status_code=200)
            response.json.return_value = responses[url.removeprefix("http://test")]
            return response

        app = self.app
        app.session_state.checked_cookie = True
        app.session_state.token = "fake"
        app.query_params["chat"] = "7"
        with patch("requests.request", side_effect=respond):
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.sidebar.get("page_link")), 3)
            self.assertTrue(app.chat_input)
            self.assertFalse(app.sidebar.get("file_uploader"))
            app.switch_page("views/documents.py").run()
            self.assertFalse(app.exception)
            self.assertTrue(app.get("file_uploader"))
            self.assertTrue(app.button(key="publish-p"))
            self.assertFalse(app.chat_input)
            app.switch_page("views/memories.py").run()
            self.assertFalse(app.exception)
            self.assertTrue(app.button(key="forget-m"))
            self.assertFalse(app.get("file_uploader"))
            app.switch_page("views/chat.py").run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state.thread, "7")
            self.assertEqual(app.query_params["chat"], "7")
            self.assertTrue(app.chat_input)

