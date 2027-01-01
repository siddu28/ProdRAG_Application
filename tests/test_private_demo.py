from unittest import TestCase
from unittest.mock import AsyncMock, patch

from starlette.responses import PlainTextResponse
from starlette.testclient import TestClient

from tools import private_demo as demo


class DemoGateTests(TestCase):
    origin = "https://demo.trycloudflare.com"
    address = "tester@example.org"

    def setUp(self):
        app = demo.gate(self.origin, self.address, "fixture")
        self.c = self.enterContext(TestClient(app, base_url=self.origin, follow_redirects=False))
        self.c.headers["origin"] = self.origin
        self.mail = self.enterContext(patch.object(demo, "send_pin"))
        self.forward = self.enterContext(patch.object(demo, "forward", new_callable=AsyncMock,
            return_value=PlainTextResponse("Verified")))

    def code(self):
        self.c.post(demo.GATE, data={"email": self.address})
        self.mail.assert_called_once()
        return self.mail.call_args.args[2]

    def test_private(self):
        self.assertEqual(self.c.get("/").headers["location"], demo.GATE)
        self.assertEqual(self.c.get("/google-button", headers={"sec-fetch-dest":"iframe"}).status_code,401)
        self.assertEqual(self.c.post("/api/atlas/login",json={}).status_code,401)
        self.c.post(demo.GATE, data={"email":"other@example.org"})
        self.assertEqual(self.c.post(demo.GATE, data={"email":self.address},
            headers={"Origin":"https://other.example.org"}).status_code,403)
        self.mail.assert_not_called()
        self.forward.assert_not_called()

    def test_session(self):
        pin = self.code()
        challenge = self.c.cookies[demo.CHALLENGE]
        other = self.enterContext(TestClient(self.c.app, base_url=self.origin, follow_redirects=False))
        other.post(demo.GATE,headers={"origin":self.origin},data={"pin":pin})
        self.assertNotIn(demo.SESSION, other.cookies)
        response = self.c.post(demo.GATE, data={"pin":pin})
        self.assertEqual(response.status_code,303)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("Secure", response.headers["set-cookie"])
        self.c.post(demo.GATE,data={"pin":pin})
        other.cookies.set(demo.CHALLENGE,challenge)
        other.post(demo.GATE,headers={"origin":self.origin},data={"pin":pin})
        self.assertNotIn(demo.SESSION,other.cookies)
        with patch.object(demo.time,"monotonic",return_value=demo.time.monotonic()+20):
            self.assertEqual(self.c.get("/google-button").text,"Verified")
            self.assertEqual(self.c.post("/api/atlas/login",json={}).text,"Verified")
        with patch.object(demo.time,"monotonic",return_value=demo.time.monotonic()+demo.TTL+1):
            self.assertEqual(self.c.get("/api/atlas/health",headers={"sec-fetch-dest":"empty"}).status_code,401)

    def test_rate_limit_and_lockout(self):
        pin = self.code()
        self.c.post(demo.GATE,data={"email":self.address})
        self.mail.assert_called_once()
        for _ in range(5):
            self.c.post(demo.GATE,data={"pin":"wrong"})
        self.c.post(demo.GATE,data={"pin":pin})
        self.assertNotIn(demo.SESSION,self.c.cookies)

    def test_expired_pin(self):
        pin = self.code()
        with patch.object(demo.time, "monotonic", return_value=demo.time.monotonic()+301):
            self.c.post(demo.GATE,data={"pin":pin})
        self.assertNotIn(demo.SESSION,self.c.cookies)
