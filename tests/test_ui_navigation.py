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

    def test_primary_answers_and_legacy_replies(self):
        app = self.app
        app.session_state.checked_cookie = True
        app.session_state.token = "fake"
        app.query_params["chat"] = "7"
        messages = [
            dict(role="assistant", status="Primary source", conflict="preferred",
                 content="30 days from Handbook.txt", reference_note="Policy.txt says 25 days"),
            dict(role="assistant", status="Source conflict", conflict="preferred",
                 content="Priority applied\n\nHandbook.txt 30 days\n\nPolicy.txt 25 days"),
            dict(role="assistant", status="Source conflict", conflict="unresolved", content="Please confirm")
        ]
        def respond(method, url, **kwargs):
            response = Mock(status_code=200)
            response.json.return_value = messages if url.endswith("/7") else dict(
                username="test", auto_memory=True, active_session_count=1, chats=[dict(id="7", title="Leave")])
            return response
        with patch("requests.request", side_effect=respond):
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.warning), 1)
            self.assertEqual(len([e for e in app.expander if e.label == "Why the primary source was used"]), 2)

    def test_pages_keep_selected_chat(self):
        responses = {
            "/conversations": dict(username="test", auto_memory=True, active_session_count=2,
                                   chats=[dict(id=str(i), title=f"Chat {i}") for i in range(12)]),
            "/conversations/7": [dict(role="user", content="Selected chat")],
            "/documents/versions": [
                dict(filename="Policy", document_id="s", shared=True, version_id="s", current_id="s",
                     version_number=1, source="shared.txt", chunks=10, status="active"),
                dict(filename="Policy", document_id="d", shared=False, version_id="p", current_id="a", version_number=3,
                     source="policy2.txt", chunks=3, status="pending"),
                dict(filename="Policy", document_id="d", shared=False, version_id="h", current_id="a",
                     version_number=1, source="older.txt", chunks=20, status="superseded"),
                dict(filename="Policy", document_id="d", shared=False, version_id="a", current_id="a", version_number=2,
                     source="policy1.txt", chunks=2, status="active", effective_from="2025-01-01")],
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
            self.assertEqual(len(app.sidebar.get("page_link")), 4)
            self.assertTrue(app.chat_input)
            self.assertFalse(app.sidebar.get("file_uploader"))
            app.switch_page("views/documents.py").run()
            self.assertFalse(app.exception)
            self.assertEqual([m.value for m in app.metric], ["2", "12", "1", "1"])
            self.assertFalse(app.get("file_uploader"))
            app.segmented_control[0].set_value("Shared Knowledge Base").run()
            self.assertEqual(app.dataframe[0].value["Document"].tolist(), ["shared.txt"])
            self.assertFalse(app.date_input)
            self.assertEqual([m.value for m in app.metric], ["1", "10", "0", "0"])
            self.assertFalse(app.get("file_uploader"))
            self.assertFalse(any(b.key and b.key.startswith("publish-") for b in app.button))
            app.segmented_control[0].set_value("My Documents").run()
            self.assertEqual([m.value for m in app.metric], ["1", "2", "1", "1"])
            self.assertTrue(app.get("file_uploader"))
            self.assertTrue(app.button(key="publish-p"))
            self.assertTrue(app.button(key="publish-h"))
            self.assertEqual(len(app.date_input), 6)
            self.assertFalse(app.exception)
            self.assertFalse(app.chat_input)
            app.switch_page("views/memories.py").run()
            self.assertFalse(app.exception)
            self.assertTrue(app.button(key="forget-m"))
            self.assertFalse(app.get("file_uploader"))
            app.switch_page("views/evaluation.py").run()
            self.assertFalse(app.exception)
            self.assertFalse(app.error)
            self.assertEqual([m.value for m in app.metric[:4]], ["256 tokens", "32 tokens", "25 / 27", "3 / 3"])
            self.assertEqual(len(app.dataframe[0].value), 5)
            self.assertIn("0.8037", [m.value for m in app.metric])
            app.segmented_control[0].set_value("Overlap").run()
            self.assertEqual(len(app.dataframe[0].value), 9)
            app.selectbox[1].set_value("Dense").run()
            app.selectbox[2].set_value(15).run()
            self.assertIn("Recall@15", app.dataframe[0].value.columns)
            app.segmented_control[0].set_value("Fine overlap").run()
            self.assertEqual(len(app.dataframe[0].value), 6)
            app.selectbox[0].set_value("Boundary probes").run()
            app.selectbox[4].set_value("Unsupported").run()
            self.assertFalse(app.exception)
            self.assertFalse(app.error)
            self.assertEqual(app.info[0].value, "Correct abstention")
            self.assertEqual(len(app.selectbox[5].options), 3)
            app.switch_page("views/chat.py").run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state.thread, "7")
            self.assertEqual(app.query_params["chat"], "7")
            self.assertTrue(app.chat_input)

