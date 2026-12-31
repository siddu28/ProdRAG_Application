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
                                   role_name="member", permissions=["chat.ask", "documents.read", "documents.upload",
                                                                  "documents.revise", "documents.publish"],
                                   chats=[dict(id=str(i), title=f"Chat {i}") for i in range(12)]),
            "/conversations/7": [dict(role="user", content="Selected chat")],
            "/documents/versions/compare": dict(previous=2, incoming=3, reviewed=0, cached=True, uncertain=0,
                counts=dict(added=0, removed=0, modified=1, unchanged=0),
                items=[dict(kind="modified", previous="25 days", incoming="30 days", previous_number=1,
                            incoming_number=1, reason="Numbers changed")]),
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
            app.toggle(key="diff-a-p-None").set_value(True).run()
            self.assertIn("25 days", [item.value for item in app.text])
            self.assertIn("30 days", [item.value for item in app.text])
            app.selectbox(key="diff-a-p-None-filter").set_value("Added").run()
            self.assertNotIn("25 days", [item.value for item in app.text])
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


    def test_administration(self):
        app = self.app
        app.session_state.checked_cookie = True
        app.session_state.token = "fake"
        rows = [dict(id=uid, username=uid, role_name=role, session_count=0, is_active=True,
                     created_at="2026-01-01") for uid, role in [("boss", "admin"), ("sam", "member")]]
        roles = [dict(name=role, permissions=perms) for role, perms in
                 [("admin", ["users.manage"]), ("member", ["documents.upload"]), ("viewer", ["chat.ask"])]]
        responses = {
            "/conversations": dict(username="boss", role_name="admin", auto_memory=True,
                                   permissions=["users.manage"], chats=[]),
            "/admin/users": dict(self_id="boss", accounts=rows, roles=roles),
            "/admin/users/boss/sessions": [], "/admin/users/sam/sessions": [],
        }
        def respond(method, url, **kwargs):
            r = Mock(status_code=200)
            r.json.return_value = responses[url.removeprefix("http://test")]
            return r
        with patch("requests.request", side_effect=respond):
            app.run()
            self.assertEqual(len(app.sidebar.get("page_link")), 5)
            app.switch_page("views/administration.py").run()
            self.assertFalse(app.exception)
            self.assertTrue(app.toggle[0].disabled)
            app.selectbox[2].set_value("sam").run()
            self.assertFalse(app.toggle[0].disabled)
            app.selectbox[3].set_value("viewer").run()
            self.assertFalse(app.exception)
            self.assertTrue(next(b for b in app.button if b.label == "Save changes").disabled)
            app.checkbox[0].check().run()
            self.assertFalse(next(b for b in app.button if b.label == "Save changes").disabled)

    def test_manager_department_picker(self):
        app = self.app
        app.session_state.checked_cookie = True
        app.session_state.token = "fake"
        responses = {
            "/conversations": dict(username="hr_manager", role_name="manager", departments=["HR"],
                                   permissions=["documents.read", "documents.upload", "departments.share"],
                                   auto_memory=True, chats=[]),
            "/documents/departments": [dict(id="hr", name="HR")],
            "/documents/versions": [],
        }
        def respond(method, url, **kwargs):
            r = Mock(status_code=200)
            r.json.return_value = responses[url.removeprefix("http://test")]
            return r
        with patch("requests.request", side_effect=respond):
            app.run()
            app.switch_page("views/documents.py").run()
            app.segmented_control[0].set_value("My Documents").run()
            self.assertFalse(app.exception)
            self.assertEqual(app.radio[0].options, ["Private", "Departments"])
            app.radio[0].set_value("departments").run()
            self.assertFalse(app.exception)
            self.assertEqual(app.multiselect[0].options, ["HR"])
            app.multiselect[0].set_value(["hr"]).run()
            self.assertFalse(app.exception)

    def test_review_assignment_and_decision(self):
        app = self.app
        app.session_state.checked_cookie = True
        app.session_state.token = "fake"
        draft = dict(filename="Handbook", source="Handbook_v2.txt", document_id="doc",
                     shared=False, version_id="v2", current_id="v1", version_number=2,
                     chunks=1, status="pending", staged=True)
        responses = {
            "/conversations": dict(username="member", role_name="member", auto_memory=True,
                                   permissions=["documents.read", "documents.upload", "documents.revise"], chats=[]),
            "/documents/versions": [draft],
            "/reviews/reviewers": [dict(id="mgr", username="manager", role_name="manager")],
            "/reviews": [dict(id="review", filename="Handbook", version_number=2, username="member",
                              submitted_at="2026-01-01T00:00:00Z", visibility="private", source_authority=None,
                              effective_from=None, effective_until=None)],
            "/reviews/review/preview": {"chunks": ["Updated policy text"]},
        }
        def respond(method, url, **kwargs):
            r = Mock(status_code=200)
            path = url.removeprefix("http://test")
            if path == "/reviews/submit/v2":
                self.assertEqual(kwargs["json"], {"current":"v1", "reviewer_id":"mgr"})
                draft.update(review_state="pending", reviewer_id="mgr", review_id="review")
                r.json.return_value = {"id":"review"}
            elif path == "/reviews/review/decision":
                self.assertEqual(kwargs["json"]["action"], "approve")
                responses["/reviews"] = []
                r.json.return_value = {"state":"approved"}
            else:
                r.json.return_value = responses[path]
            return r
        with patch("requests.request", side_effect=respond):
            app.run()
            app.switch_page("views/documents.py").run()
            app.segmented_control[0].set_value("My Documents").run()
            self.assertFalse(app.exception)
            app.selectbox[1].set_value("mgr").run()
            app.button(key="send-v2").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(app.button(key="withdraw-review"))
            responses["/conversations"].update(username="manager", permissions=["documents.read", "documents.review"])
            app.run()
            app.segmented_control[0].set_value("Approvals").run()
            self.assertFalse(app.exception)
            self.assertEqual(app.text[0].value, "Updated policy text")
            app.checkbox[0].check().run()
            next(b for b in app.button if b.label == "Approve and publish").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(app.success)

    def test_audit_filters(self):
        app = self.app
        app.session_state.checked_cookie = True
        app.session_state.token = "fake"
        def respond(method, url, **kwargs):
            r = Mock(status_code=200)
            if url.endswith("/conversations"):
                r.json.return_value = dict(username="admin",role_name="admin",auto_memory=True,
                                           permissions=["audit.read"],chats=[])
            else:
                self.assertIn("/admin/audit?", url)
                r.json.return_value = dict(more=False,actions=["account.login"], actors=[],
                    events=[dict(id=1, created_at="2026-02-01T10:00:00Z", username=None,
                                 resource_id=None, http_status=401, outcome="denied", action="account.login")])
            return r
        with patch("requests.request",side_effect=respond) as calls:
            app.run()
            app.switch_page("views/administration.py").run()
            self.assertFalse(app.exception)
            self.assertEqual(app.dataframe[0].value.iloc[0]["Outcome"], "denied")
            app.selectbox[2].set_value("denied").run()
            self.assertFalse(app.exception)
            self.assertIn("outcome=denied",calls.call_args.args[1])

    def test_comparison_in_upload_form(self):
        app = self.app
        app.session_state.checked_cookie = True
        app.session_state.token = "fake"
        def respond(method, url, **kwargs):
            r = Mock(status_code=200)
            r.json.return_value = [] if url.endswith("/documents/versions") else dict(
                username="sam", role_name="member", permissions=["documents.read", "documents.upload"],
                auto_memory=True, chats=[])
            return r
        r = Mock(status_code=409, ok=False)
        r.json.return_value = {"detail":{"matches":[dict(
            name="Leave_v1.txt", previous_version=1, target="versionid", similarity=.888, coverage=1.,
            reason="similar content", classification="potential_conflict", changes=[
                dict(previous="25 days", incoming="30 days", signals=["number"])])]}}
        with patch("requests.request",side_effect=respond), patch("requests.post",return_value=r) as post:
            app.run()
            app.switch_page("views/documents.py").run()
            app.segmented_control[0].set_value("My Documents").run()
            app.get("file_uploader")[0].upload("Handbook.txt",b"30 days","text/plain").run()
            next(b for b in app.button if b.label=="Process Documents").click().run()
            self.assertFalse(app.exception)
            self.assertIn("30 days",[v.value for v in app.text])
            self.assertIn("25 days",[v.value for v in app.text])
            self.assertTrue(any(b.label=="Index separately" for b in app.button))
            self.assertTrue(any(b.label=="Save revision of Leave_v1.txt" for b in app.button))
            next(b for b in app.button if b.label=="Skip this upload").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(post.call_count,1)
            self.assertFalse(app.warning)
