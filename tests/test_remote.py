"""The public address of http_api.py as an attacker and as an honest client see it. Nothing here opens a port."""
import base64
import hashlib
import json
import re
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from starlette.testclient import TestClient

import http_api
import sign_in
from tests.test_brain import RepositoryTest

LOCAL, HOST = "127.0.0.1:8899", "memory.example.org"
BACK = "https://client.example/back"
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")
RESOURCE = f"https://{HOST}/mcp"


class RemoteTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # The mcp package compares with the real clock.
        self.clock = time.time()
        self.sessions = sign_in.Sessions(Path(folder.name) / "remote-o__r.state", lambda: self.clock)
        gate = http_api.create_app("local-token", LOCAL, provider=sign_in.Provider(self.sessions, f"https://{HOST}"))
        self.web = TestClient(gate, base_url="http://" + LOCAL, headers=dict(host=HOST), follow_redirects=False)
        self.web.__enter__()
        self.addCleanup(self.web.__exit__, None, None, None)

    def register(self, expect=201, redirect=BACK, **more):
        given = dict(redirect_uris=[redirect], client_name="Test client", token_endpoint_auth_method="none",
                     grant_types=["authorization_code", "refresh_token"], response_types=["code"])
        answer = self.web.post("/register", json={**given, **more})
        self.assertEqual(answer.status_code, expect, answer.text)
        return answer.json().get("client_id")

    def authorize(self, client, **more):
        given = dict(client_id=client, response_type="code", redirect_uri=BACK, code_challenge=CHALLENGE,
                     code_challenge_method="S256", resource=RESOURCE, state="st", scope="read")
        return self.web.get("/authorize", params={k: v for k, v in {**given, **more}.items() if v is not None})

    def code(self, client, yes=True, **more):
        wait = self.authorize(client, **more).headers["location"].removeprefix(f"https://{HOST}")
        self.assertEqual(self.web.get(wait).status_code, 200)
        pairing = re.search("approve ([A-Z]{4}-[A-Z]{4})", self.web.get(wait).text)[1]
        self.sessions.decide(self.sessions.find(pairing)[0], yes)
        back = self.web.get(wait).headers["location"]
        self.assertTrue(back.startswith(BACK + "?"))
        self.assertEqual(parse_qs(urlsplit(back).query)["state"], ["st"])
        return parse_qs(urlsplit(back).query).get("code", [None])[0]

    def token(self, client, expect=200, **given):
        answer = self.web.post("/token", data=dict(client_id=client, **given))
        self.assertEqual(answer.status_code, expect, answer.text)
        return answer.json()

    def exchange(self, client, code, expect=200, **more):
        return self.token(client, expect, **{**dict(grant_type="authorization_code", code=code, redirect_uri=BACK,
                                                    code_verifier=VERIFIER, resource=RESOURCE), **more})

    def refresh(self, client, token, expect=200, **more):
        return self.token(client, expect, grant_type="refresh_token", refresh_token=token, **more)

    def connect(self, scope="read"):
        client = self.register()
        return client, self.exchange(client, self.code(client, scope=scope))

    def get(self, path, token, **headers):
        return self.web.get(path, headers=dict(authorization=f"Bearer {token}", **headers))

    def tool(self, token, name, **arguments):
        return self.web.post("/mcp", headers=dict(authorization=f"Bearer {token}", accept="application/json, text/event-stream"),
                             json=dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name=name, arguments=arguments)))


class SignInTest(RemoteTest):
    def test_discovery_names_what_is_supported(self):
        server = self.web.get("/.well-known/oauth-authorization-server").json()
        self.assertEqual((server["code_challenge_methods_supported"], server["token_endpoint_auth_methods_supported"]), (["S256"], ["none"]))
        refused = self.get("/list", "guess")
        self.assertEqual(refused.status_code, 401)
        where = re.search('resource_metadata="https://[^/]+([^"]+)"', refused.headers["www-authenticate"])[1]
        self.assertEqual(self.web.get(where).json()["resource"], RESOURCE)

    def test_a_reader_reads_and_asks_for_more_before_it_writes(self):
        _, tokens = self.connect()
        self.assertEqual(tokens["scope"], "read")
        self.assertEqual(self.get("/list", tokens["access_token"]).status_code, 200)
        self.assertEqual(self.tool(tokens["access_token"], "list_projects").status_code, 200)
        for answer in (self.tool(tokens["access_token"], "remember", content="x", project="p"),
                       self.web.post("/capture", json=dict(content="x"), headers=dict(authorization="Bearer " + tokens["access_token"]))):
            self.assertEqual(answer.status_code, 403)
            self.assertIn('insufficient_scope', answer.headers["www-authenticate"])

    def test_a_writer_writes_as_an_ai_client(self):
        _, tokens = self.connect("read write")
        answer = self.tool(tokens["access_token"], "remember", content="The roof is green", project="p")
        self.assertFalse(answer.json()["result"].get("isError"), answer.text)
        key = json.loads(answer.json()["result"]["content"][0]["text"])["id"]
        entry = self.get(f"/entry?id={key}", tokens["access_token"]).json()
        self.assertEqual(entry["id"], key)

    def test_the_token_file_works_only_on_the_local_address(self):
        self.assertEqual(self.get("/list", "local-token").status_code, 401)
        self.assertEqual(self.get("/list", "local-token", host=LOCAL).status_code, 200)
        _, tokens = self.connect()
        self.assertEqual(self.get("/list", tokens["access_token"], host=LOCAL).status_code, 401)
        self.assertEqual(self.get("/authorize", "local-token", host=LOCAL).status_code, 404)


class AttackTest(RemoteTest):
    def test_other_hosts_and_origins_are_refused(self):
        _, tokens = self.connect()
        token = tokens["access_token"]
        for path in ("/list", "/authorize", "/.well-known/oauth-authorization-server"):
            for headers in (dict(host="evil.example"), dict(host=HOST + ":443"), dict(host=HOST + ".evil.example"),
                            dict(origin="https://evil.example"), dict(origin="null"), dict(origin=f"http://{HOST}")):
                with self.subTest(path, **headers):
                    self.assertEqual(self.get(path, token, **headers).status_code, 403)
        self.assertEqual(self.get("/list", token, origin=f"https://{HOST}").status_code, 200)
        # What a proxy or an attacker adds changes nothing.
        forwarded = {"x-forwarded-host": HOST, "x-forwarded-for": "127.0.0.1", "forwarded": f"host={HOST}"}
        self.assertEqual(self.get("/list", token, **dict(forwarded, host="evil.example")).status_code, 403)
        self.assertEqual(self.get("/list", "", **forwarded).status_code, 401)

    def test_redirects_are_safe_and_compared_exactly(self):
        for wrong in ("http://client.example/back", "javascript:alert(1)", "https://u:p@client.example/", "https://client.example/#x",
                      "http://127.0.0.1.evil.example/", "app://back", "https://client.example/" + "x" * 600):
            with self.subTest(wrong):
                self.register(400, wrong)
        self.register(redirect="http://127.0.0.1:5555/back")
        client = self.register()
        for wrong in (BACK + "/", BACK + "?a=1", BACK + "/../x", "https://client.example.evil.example/back", "http://client.example/back"):
            with self.subTest(wrong):
                answer = self.authorize(client, redirect_uri=wrong)
                self.assertEqual(answer.status_code, 400)
                self.assertNotIn("location", answer.headers)
                self.clock += 60
        self.exchange(client, self.code(client), 400, redirect_uri="https://client.example/other")

    def test_pkce_is_needed_and_only_s256(self):
        client = self.register()
        for wrong in (dict(code_challenge=None), dict(code_challenge_method="plain"), dict(code_challenge_method=None, code_challenge=VERIFIER),
                      dict(code_challenge="short")):
            with self.subTest(wrong):
                self.assertIn("error=invalid_request", self.authorize(client, **wrong).headers["location"])
        code = self.code(client)
        self.exchange(client, code, 400, code_verifier="w" * 64)
        self.token(client, 400, grant_type="authorization_code", code=code, redirect_uri=BACK)
        self.exchange(client, code)

    def test_a_code_of_another_client_used_twice_or_too_late(self):
        client, other = self.register(), self.register()
        code = self.code(client)
        self.exchange(other, code, 400)
        token = self.exchange(client, code)["access_token"]
        self.assertEqual(self.get("/list", token).status_code, 200)
        self.exchange(client, code, 400)
        self.assertEqual(self.get("/list", token).status_code, 401)
        late = self.code(client)
        self.clock += sign_in.CODE_SECONDS
        self.exchange(client, late, 400)

    def test_replayed_and_expired_and_revoked_tokens(self):
        client, first = self.connect()
        second = self.refresh(client, first["refresh_token"])
        self.assertEqual(self.get("/list", first["access_token"]).status_code, 401)
        self.assertEqual(self.get("/list", second["access_token"]).status_code, 200)
        self.refresh(client, first["refresh_token"], 400)
        self.assertEqual(self.get("/list", second["access_token"]).status_code, 401)
        self.refresh(client, second["refresh_token"], 400)
        self.clock += 60
        kept, one = self.connect()
        gone, two = self.connect()
        self.clock += sign_in.ACCESS_SECONDS
        self.assertEqual(self.get("/list", two["access_token"]).status_code, 401)
        one, two = self.refresh(kept, one["refresh_token"]), self.refresh(gone, two["refresh_token"])
        self.assertEqual(self.web.post("/revoke", data=dict(client_id=gone, token=two["access_token"])).status_code, 200)
        self.assertEqual(self.get("/list", two["access_token"]).status_code, 401)
        self.refresh(gone, two["refresh_token"], 400)
        self.assertEqual(self.get("/list", one["access_token"]).status_code, 200)

    def test_another_audience(self):
        client = self.register()
        for wrong in ("https://other.example/mcp", None, f"https://{HOST}.evil.example/mcp"):
            self.assertIn("error=invalid_request", self.authorize(client, resource=wrong).headers["location"])
        code = self.code(client)
        self.exchange(client, code, 400, resource="https://other.example/mcp")
        self.assertEqual(self.web.post("/token", files=dict(resource=(None, "https://other.example/mcp"))).status_code, 415)
        token = self.exchange(client, code)["access_token"]
        # The same file under another address: nothing that was allowed before is good there.
        self.assertIsNone(sign_in.Provider(self.sessions, "https://new.example").session(token))

    def test_scopes_do_not_grow_at_refresh(self):
        client, tokens = self.connect()
        self.refresh(client, tokens["refresh_token"], 400, scope="read write")
        self.assertEqual(self.refresh(client, tokens["refresh_token"])["scope"], "read")
        self.assertIn("error=invalid_scope", self.authorize(client, scope="read admin").headers["location"])

    def test_the_tool_itself_refuses_when_the_gate_reads_the_call_differently(self):
        _, tokens = self.connect()
        with unittest.mock.patch.object(http_api.RemoteGate, "body_refusal", lambda *_: None):
            answer = self.tool(tokens["access_token"], "remember", content="x", project="p").json()
        self.assertTrue(answer["result"]["isError"])
        self.assertEqual(self.get("/list", tokens["access_token"]).json()["entries"], [])

    def test_a_name_is_escaped_and_the_page_runs_nothing(self):
        client = self.register(client_name='<script>alert(1)</script>"\x1b[2J')
        answer = self.web.get(self.authorize(client).headers["location"].removeprefix(f"https://{HOST}"))
        self.assertIn("&lt;script&gt;", answer.text)
        self.assertNotIn("<script", answer.text)
        self.assertNotIn("\x1b", answer.text)
        self.assertIn("default-src 'none'", answer.headers["content-security-policy"])
        self.assertEqual(answer.headers["cache-control"], "no-store")

    def test_a_no_of_the_owner_gives_no_code(self):
        self.assertIsNone(self.code(self.register(), yes=False))

    def test_floods_stop_early_and_leave_a_session_open(self):
        client, tokens = self.connect()
        codes = [self.web.post("/register", content=b"[" * 50_000).status_code for _ in range(30)]
        self.assertEqual((codes[0], codes[-1]), (400, 429))
        self.assertEqual(self.web.post("/token", content=b"x" * (sign_in.OPEN_BODY_LIMIT + 1)).status_code, 413)
        self.assertEqual(self.get("/list", tokens["access_token"]).status_code, 200)
        self.refresh(client, tokens["refresh_token"])
        self.clock += 60
        self.register()

    def test_one_session_has_a_limit_of_its_own(self):
        _, one = self.connect()
        _, two = self.connect()
        codes = [self.get("/health", one["access_token"]).status_code for _ in range(sign_in.SESSION_PER_MINUTE + 1)]
        self.assertEqual((codes[-2], codes[-1]), (200, 429))
        self.assertEqual(self.get("/health", two["access_token"]).status_code, 200)

    def test_two_sessions_with_the_same_key_do_not_share_an_answer(self):
        answers = []
        for _ in range(2):
            _, tokens = self.connect("write")
            answers.append(self.web.post("/capture", json=dict(content="The same note", project="p"), headers={
                "authorization": "Bearer " + tokens["access_token"], "idempotency-key": "k"}))
        self.assertNotIn("idempotency-replayed", answers[1].headers)

    def test_a_broken_file_opens_nothing(self):
        _, tokens = self.connect()
        self.sessions.path.write_text("{")
        self.assertEqual(self.get("/list", tokens["access_token"]).status_code, 503)


class AddressTest(unittest.TestCase):
    def test_only_a_plain_https_address(self):
        self.assertEqual(sign_in.public_address("https://Memory.example.org:443/"), f"https://{HOST}")
        self.assertEqual(sign_in.public_address("https://a.example:8443"), "https://a.example:8443")
        for wrong in ("http://a.example", "https://a.example/x", "https://u@a.example", "https://a.example?x", "https://", "a.example",
                      "https://a.example\n", "https://a.example#x"):
            with self.subTest(wrong):
                self.assertRaises(ValueError, sign_in.public_address, wrong)


if __name__ == "__main__":
    unittest.main()
