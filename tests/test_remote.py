"""The public address of http_api.py as an attacker and as an honest client see it. Nothing here opens a port."""
import base64
import hashlib
import json
import re
import tempfile
import time
import unittest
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


if __name__ == "__main__":
    unittest.main()
