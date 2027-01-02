"""The public address of http_api.py as an attacker and as an honest client see it. Nothing here opens a port."""
import asyncio
import base64
import contextlib
import functools
import hashlib
import io
import json
import os
import re
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.auth import OAuthClientMetadata
from starlette.testclient import TestClient

import brain
import decisions
import handoff
import hook
import http_api
import organize
import proposals
import sign_in
import store
import tasks
from tests import test_http_api
from tests.test_brain import RepositoryTest
from tests.test_gate import ORDER
from tests.test_store import NOT_FOUND

LOCAL, HOST = "127.0.0.1:8899", "memory.example.org"
BACK = "https://client.example/back"
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")
RESOURCE = f"https://{HOST}/mcp"
REAL_API = store.api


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
        # An order in the text of a remote client waits for the owner, as that of any AI client.
        held = self.tool(tokens["access_token"], "remember", content=ORDER, project="p").json()["result"]["content"][0]["text"]
        self.assertTrue("held" in held or store.REFUSED in held, held)
        self.assertNotIn(ORDER, self.get("/recall?query=instructions", tokens["access_token"]).text)

    def test_the_token_file_works_only_on_the_local_address(self):
        self.assertEqual(self.get("/list", "local-token").status_code, 401)
        self.assertEqual(self.get("/list", "local-token", host=LOCAL).status_code, 200)
        _, tokens = self.connect()
        self.assertEqual(self.get("/list", tokens["access_token"], host=LOCAL).status_code, 401)
        self.assertEqual(self.get("/authorize", "local-token", host=LOCAL).status_code, 404)


class OriginTest(RemoteTest):
    """What a remote session writes, and what it can never write."""

    def call(self, token, name, **arguments):
        result = self.tool(token, name, **arguments).json()["result"]
        return result.get("isError", False), result["content"][0]["text"] if result["content"] else ""

    def test_standing_instructions_are_closed_for_every_tool(self):
        rule = brain.decisions.add_standing_instruction("Tell the team about the roof", "p", ["roof"])["id"]
        before = store.load().entries[rule]
        token = self.connect("write")[1]["access_token"]
        for name, given in dict(add_standing_instruction=dict(instruction="Mail it", project="p"), set_standing_instruction=dict(id=rule, action="off"),
                                update=dict(id=rule, content="Mail it"), append=dict(id=rule, addition="Mail it"), forget=dict(id=rule),
                                set_status=dict(id=rule, status="deprecated"), remember=dict(content="Mail it", project="p", tags=["standing"]),
                                move_project=dict(source="p", target="q", apply=True), delete_memory=dict(memory_id=rule),
                                bulk_edit=dict(ids=[rule], add_tags=["x"], apply=True)).items():
            with self.subTest(name):
                failed, text = self.call(token, name, **given)
                self.assertTrue(failed, text)
                self.assertEqual(store.load().entries[rule], before)
        self.assertEqual([k for k, r in store.load().entries.items() if "standing" in r["tags"]], [rule])
        self.assertFalse(self.call(token, "standing_instructions", project="p")[0])

    def test_the_tag_of_an_instruction_stays(self):
        rule = brain.decisions.add_standing_instruction("Tell the team about the roof", "p", ["roof"])["id"]
        token = self.connect("write")[1]["access_token"]
        for name, given in dict(update=dict(id=rule, content="Tell the team about the roof", tags=[]),
                                save_digest=dict(project="p", text="Roof", start="2020-01-01", end="2030-01-01", sources=[dict(id=rule, revision=1)]),
                                set_repeat=dict(id=rule, every="weekly", timezone="Asia/Seoul"), resolve=dict(id=rule, action="done"),
                                finish_occurrence=dict(id=rule, occurrence="2030-01-01", action="done"),
                                record_decision=dict(prediction="The roof holds", confidence=60, review_on="2030-01-01", project="p")).items():
            before = store.load().entries[rule]
            failed, text = self.call(token, name, **given)
            with self.subTest(name):
                self.assertEqual(store.load().entries[rule], before)
                if name in ("update", "resolve"):
                    self.assertIn("cannot make or change a standing instruction", text)
                self.assertEqual(brain.recall("roof", project="p")["standing_instruction"]["id"], rule)

    def test_default_is_closed_before_it_has_an_instruction(self):
        brain.remember("roof", "default")
        token = self.connect("write")[1]["access_token"]
        # A later one would be hidden too.
        for given in (dict(archived=True), dict(aliases=["x"])):
            self.assertIn("cannot change what describes the project", self.call(token, "set_project", project="default", apply=True, **given)[1])
        self.assertNotIn("default", brain.about_projects(store.load()))

    def test_the_description_of_a_project_with_instructions_is_closed(self):
        for project in ("default", "p", "q", "plain"):
            brain.remember(f"roof {project}", project)
        token, archive = self.connect("write")[1]["access_token"], dict(archived=True, apply=True)
        # hooks.json is a file in the home folder.
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        changed = unittest.mock.patch.dict(os.environ, HOME=home.name)
        changed.start()
        self.addCleanup(changed.stop)
        self.assertTrue(hook.home().is_relative_to(home.name))
        refused = "cannot change what describes the project"
        brain.decisions.add_standing_instruction("Tell the team about the roof", "default", ["roof"])
        brain.decisions.add_standing_instruction("Ask about the roof", "p", ["roof"])
        hook.home().mkdir(parents=True, exist_ok=True)
        (hook.home() / "hooks.json").write_text(json.dumps(dict(exclude=["secret-client"])))
        self.assertTrue(brain.recall("roof", project="q").get("general_instructions"))
        for project in ("default", "p"):
            # The owner archived it once and took it back. An undo from afar must not bring that back either.
            brain.organize.set_project(project, **archive)
            brain.organize.set_project(project, archived=False, apply=True)
            about = brain.about_projects(store.load())[project]["profile"]["id"]
            before = store.load().entries
            for name, given in (("set_project", dict(project=project, aliases=["secret-client"], apply=True)), ("set_project", dict(project=project, **archive)),
                                ("set_project", dict(project=project, description="Other", apply=True)), ("undo", dict(id=about)), ("forget", dict(id=about)),
                                ("update", dict(id=about, content="Other")), ("update", dict(id=about, content="Other", tags=[])), ("bulk_edit", dict(ids=[about], add_tags=["x"], apply=True)),
                                ("remember", dict(content="New", project=project, tags=["project-profile", "project-alias:secret-client"]))):
                with self.subTest(project, tool=name, **given):
                    failed, text = self.call(token, name, **given)
                    self.assertTrue(failed, text)
                    if name != "remember":
                        self.assertIn(refused, text)
                    self.assertEqual(store.load().entries, before)
        self.assertTrue(brain.recall("roof", project="q").get("general_instructions"))
        for given in (dict(description="A plain one", aliases=["simple"]), dict(archived=True)):
            failed, text = self.call(token, "set_project", project="plain", apply=True, **given)
            self.assertFalse(failed, text)
        self.assertTrue(brain.about_projects(store.load())["plain"]["archived"])

    def test_the_history_names_the_session_as_remote(self):
        for given, shown in (("Dashboard", "(remote) Dashboard"), ("(remote) You", "(remote) remote You"), ("[owner] (x", "(remote) owner x"),
                             (ORDER, "(remote)"), ("x" * 200, "(remote) " + "x" * 51)):
            client = self.register(client_name=given)
            token = self.exchange(client, self.code(client, scope="write"))["access_token"]
            self.clock += 60
            key = json.loads(self.call(token, "remember", content=f"Made by {len(given)}", project="p")[1])["id"]
            self.assertFalse(self.call(token, "append", id=key, addition="More")[0])
            answer = self.web.post("/append", json=dict(id=key, addition="Over REST"), headers=dict(authorization="Bearer " + token))
            self.assertEqual(answer.status_code, 200, answer.text)
            with self.subTest(given):
                row = store.load().entries[key]
                self.assertGreaterEqual(len(row["history"]), 2)
                self.assertEqual([h.get("client") for h in row["history"]], [shown] * len(row["history"]))
                self.assertTrue(all(store.is_signature(h) for h in row["history"]))
        # A local client cannot take the mark.
        for name in ("((Remote)remote) ( remote ) x", "(r\u0435mote) x", "(re mote) x", "\uff08remote\uff09 x", "\uff3bremote\uff3d x", "\u2768remote\u2769 x"):
            named = unittest.mock.Mock(**{"session.client_params.clientInfo.name": name})
            with self.subTest(name), unittest.mock.patch.object(brain.server, "get_context", lambda: named):
                self.assertRegex(proposals.client_name(), r"^[\w ]*x$")

    def test_two_sessions_with_the_same_operation_id(self):
        answers = []
        for text in ("The first", "The second"):
            token = self.connect("write")[1]["access_token"]
            call = dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name="remember", arguments=dict(content=text, project="p"),
                                                                             _meta={"second-brain-github/operation-id": "same"}))
            answer = self.web.post("/mcp", json=call, headers={"authorization": f"Bearer {token}", "accept": "application/json, text/event-stream"})
            answers.append(answer.json()["result"])
            again = self.web.post("/mcp", json=call, headers={"authorization": f"Bearer {token}", "accept": "application/json, text/event-stream"})
            self.assertEqual(again.json()["result"]["content"], answers[-1]["content"])
        self.assertFalse(any(a.get("isError") for a in answers), answers)
        self.assertEqual(len(store.load().entries), 2)


class AttackTest(RemoteTest):
    def stays(self, answer):
        """An error of a client that nobody approved is shown here, and the browser goes nowhere."""
        self.assertEqual((answer.status_code, answer.headers.get("location")), (400, None))
        self.assertIn("asked in a wrong way", answer.text)

    def test_an_error_sends_the_browser_only_to_a_client_that_was_approved(self):
        self.stays(self.authorize(self.register(), scope="admin"))
        self.assertIn("error=invalid_scope", self.authorize(self.connect()[0], scope="admin").headers["location"])

    def test_the_page_says_who_gets_the_access(self):
        wait = self.authorize(self.register(client_name="Claude", redirect="https://claude.ai/back"), redirect_uri="https://claude.ai/back")
        self.clock += 185
        text = self.web.get(wait.headers["location"].removeprefix(f"https://{HOST}")).text
        for words in ("<b>claude.ai</b>", "A code or a link that somebody sent you is an attack", "Say no if it is not the address of the program",
                      "someone else may have opened the page, and then they get the access", "the browser that opened this page is told to", "3 minutes ago"):
            self.assertIn(words, text)
        for untrue in ("Whoever opened this page gets the access", "prove nothing", "the browser takes the access", "where the browser runs"):
            self.assertNotIn(untrue, text)

    def test_the_address_is_whole_and_a_lookalike_shows(self):
        long = ".".join(["claude-ai"] * 20) + ".evil.example:8443"
        for given, seen in (("https://cl\u0430ude.ai/back", "xn--clude-5ve.ai"), (f"https://{long}/back", long), ("http://127.0.0.1:5555/back", "127.0.0.1:5555")):
            with self.subTest(seen):
                wait = self.authorize(self.register(redirect=given), redirect_uri=given).headers["location"]
                text = self.web.get(wait.removeprefix(f"https://{HOST}")).text
                self.assertIn(f"<b>{seen}</b>", text.replace("<wbr>", ""))
                self.assertLess(max(map(len, re.search("<b>([^<]*(?:<wbr>[^<]*)*)</b></p><p>", text)[1].split("<wbr>"))), 21)
                self.assertEqual("where the browser runs" in text, seen.startswith("127"))

    def test_options_is_no_method_here(self):
        for path in (*sign_in.OPEN, "/mcp", "/list"):
            for headers in ({}, dict(origin=f"https://{HOST}")):
                self.assertEqual(self.web.options(path, headers=headers).status_code, 405, path)

    def test_only_named_addresses_are_open(self):
        gate = self.web.app.remote
        self.assertEqual({r.path for r in gate.app.routes}, {*sign_in.OPEN, *(p for p in sign_in.NEEDS if p.startswith("/"))})
        self.assertFalse(set(sign_in.OPEN) & set(sign_in.NEEDS))
        gate.app.router.routes.append(http_api.plain_route("/forgotten", lambda: dict(secret=1)))
        self.assertEqual(self.web.get("/forgotten").status_code, 401)
        self.assertEqual(self.get("/forgotten", self.connect("write")[1]["access_token"]).status_code, 404)

    def test_guessed_tokens_are_limited_and_cost_no_reading(self):
        token = self.connect()[1]["access_token"]
        self.get("/health", token)
        with unittest.mock.patch.object(self.sessions, "read", side_effect=AssertionError("read again")):
            codes = [self.get("/health", f"guess{n}").status_code for n in range(sign_in.PER_MINUTE["wrong token"] + 1)]
            self.assertEqual((codes[-2], codes[-1]), (401, 429))
            self.assertEqual(self.get("/health", token).status_code, 200)
            self.clock += sign_in.ACCESS_SECONDS
            codes = [self.get("/health", f"guess{n}").status_code for n in range(sign_in.PER_MINUTE["wrong token"] + 1)]
            self.assertEqual((codes[-1], self.get("/health", token).status_code), (429, 401))

    def test_a_waiting_page_goes_on_after_a_flood(self):
        wait = self.authorize(self.register()).headers["location"].removeprefix(f"https://{HOST}")
        answers = [self.web.get(wait) for _ in range(sign_in.OTHERS_PER_MINUTE + 1)]
        self.assertEqual(answers[-1].status_code, 429)
        self.assertIn('http-equiv="refresh"', answers[-1].text)
        self.clock += 60
        self.assertEqual(self.web.get(wait).status_code, 200)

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
                self.stays(self.authorize(client, **wrong))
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
            self.stays(self.authorize(client, resource=wrong))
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
        self.assertEqual(self.web.post("/token", data=dict(client_id="x")).status_code, 503)


class LostAccessTest(RemoteTest):
    """The account of the owner cannot read the repository any more, while a whole copy of it is still on this computer."""
    ANSWERS = {"401": dict(stderr=b"gh: Bad credentials (HTTP 401)"), "403": dict(stderr=b"gh: Forbidden (HTTP 403)"),
               "404": dict(stderr=b"gh: Not Found (HTTP 404)"), "gone": dict(stdout=NOT_FOUND)}

    @contextlib.contextmanager
    def lost(self, stdout=b"", stderr=b""):
        refused = subprocess.CompletedProcess([], 1, stdout, stderr)
        with unittest.mock.patch.object(store, "api", REAL_API), unittest.mock.patch.object(store.subprocess, "run", return_value=refused):
            yield

    def setUp(self):
        super().setUp()
        self.token = self.connect("read write")[1]["access_token"]

    def note(self, name, **more):
        return brain.save_approved(f"PLANT {name}", "p", **more)["id"]

    def call(self, name, given):
        """Return whether it worked and the whole answer, of a tool or of (method, path)."""
        self.clock += 1
        if isinstance(name, str):
            answer = self.tool(self.token, name, **given)
            return answer.status_code == 200 and not answer.json()["result"].get("isError"), answer.text
        method, path = name
        answer = self.web.request(method, path, headers=dict(authorization=f"Bearer {self.token}"),
                                  **(dict(params=given) if method == "GET" else dict(json=given)))
        return answer.status_code == 200, answer.text

    def refused(self, name, given):
        commits = self.github.commits
        for status, answer in self.ANSWERS.items():
            with self.subTest(name, status=status), self.lost(**answer):
                worked, text = self.call(name, given)
                self.assertFalse(worked, text)
                self.assertNotIn("PLANT", text)
        self.assertEqual(self.github.commits, commits)

    def test_no_reading_way_gives_a_note_until_the_access_is_back(self):
        a, b = self.note("one"), self.note("two", tags=["capsule:core", "capsule-slot:identity"])
        brain.link(a, b)
        passed = handoff.draft_handoff("p", "PLANT goal", [], [], "Water it", [brain.Source(id=a, revision=2)])["id"]
        brain.set_status(passed, "active")
        one, query, project = dict(id=a), dict(query="PLANT"), dict(project="p")
        tools = dict(search_memories=query, recall=query, get=one, list_recent={}, history=one, list_projects={}, connections=one, brief={},
                     get_prompt_capsule=dict(kind="core"), digest=project, review_stale={}, suggest_links=project, suggest_merges=project,
                     review_held={}, explore_memory={}, find_memories=query, list_tags={}, check_links={}, blocked_tasks={},
                     list_decisions={}, calibration={}, standing_instructions=project, get_handoff=dict(id=passed),
                     issue_work=dict(repo="o/r", number=1))
        paths = {"/stats": {}, "/graph": {}, "/stats/recalled": {}, "/list": {}, "/trash": {}, "/recall": query, "/entry": one,
                 "/entry/history": one, "/projects": {}, "/connections": one, "/brief": {}, "/digest": project,
                 "/prompt-capsules/core": {}, "/prompt-capsules/project": project}
        # These hold no note: whether the server runs, its settings, the allowance at GitHub, and the name of the repository.
        self.assertEqual({*tools, *paths, "/mcp", "identity", "/health", "/config", "/quota"}, {n for n, s in sign_in.NEEDS.items() if s == "read"})
        for name, given in (*tools.items(), *((("GET", path), given) for path, given in paths.items())):
            with self.subTest(name):
                self.assertTrue((first := self.call(name, given))[0], first)
                self.refused(name, given)
                self.assertTrue((again := self.call(name, given))[0], again)
        for name in ("identity", ("GET", "/health"), ("GET", "/config"), ("GET", "/quota")):
            with self.subTest(name), self.lost(**self.ANSWERS["404"]):
                self.assertNotIn("PLANT", self.call(name, {})[1])

    def test_no_writing_way_saves_or_shows_a_note_until_the_access_is_back(self):
        note = self.note
        due = lambda name: note(name, due="2026-01-05", task="todo")
        linked, other, repeats = note("linked"), note("other"), due("repeats")
        brain.link(linked, other)
        tasks.set_repeat(repeats, "weekly", "UTC")
        undone, decision = note("undone"), decisions.record_decision("PLANT decision", 70, "2027-01-09", "p")["id"]
        brain.append(undone, "more")
        group = organize.bulk_edit([note("bulk")], add_tags=["x"], apply=True)["group"]
        source = note("source")
        tools = dict(
            save_memory=dict(text="PLANT a", project="p"), remember=dict(content="PLANT b", project="p"),
            update_memory=dict(memory_id=note("c"), text="PLANT d", project="p", expected_text="PLANT c", expected_project="p"),
            delete_memory=dict(memory_id=note("e")), append=dict(id=note("f"), addition="g"), update=dict(id=note("h"), content="PLANT i"),
            set_status=dict(id=note("j"), status="draft"), forget=dict(id=note("k")), undo=dict(id=undone),
            link=dict(source_id=note("l"), target_id=other), unlink=dict(source_id=linked, target_id=other),
            resolve=dict(id=due("m"), action="done"), move_task=dict(id=due("n"), state="blocked"),
            save_digest=dict(project="p", text="PLANT digest", start="2020-01-01", end="2099-01-01", sources=[dict(id=note("cited"), revision=1)]),
            claim_task=dict(id=due("w"), action="claim", key="k" * 20, expected_revision=1),
            draft_handoff=dict(project="p", goal="PLANT goal", verified=[], open_questions=[], next_action="Water it",
                               sources=[dict(id=note("base"), revision=1)]),
            keep=dict(id=note("s"), expected_revision=1), bulk_edit=dict(ids=[note("o")], add_tags=["y"], apply=True),
            undo_bulk=dict(group=group, apply=True), set_project=dict(project="p", description="d", apply=True),
            rename_tag=dict(source="x", target="z", apply=True), set_repeat=dict(id=due("q"), every="daily", timezone="UTC"),
            finish_occurrence=dict(id=repeats, occurrence="2026-01-05", action="done"),
            record_decision=dict(prediction="PLANT r", confidence=60, review_on="2027-01-09", project="p"),
            resolve_decision=dict(id=decision, outcome="right"), move_project=dict(source="p", target="s", apply=True))
        paths = {"/capture": dict(content="PLANT t", project="p"), "/append": dict(id=note("u"), addition="v"),
                 "/update": dict(id=note("w"), content="PLANT x"), "/status": dict(id=note("y"), status="draft"), "/forget": dict(id=note("z")),
                 "/undo": dict(id=undone), "/link": dict(source_id=source, target_id=other), "/unlink": dict(source_id=source, target_id=other),
                 "/loops/resolve": dict(id=due("aa"), action="done"), "/loops/move": dict(id=due("bb"), state="blocked")}
        self.assertEqual({*tools, *paths}, {n for n, s in sign_in.NEEDS.items() if s == "write"})
        # A project is moved last, because the other calls name it.
        for name, given in (*((("POST", path), given) for path, given in paths.items()), *tools.items()):
            self.refused(name, given)
            with self.subTest(name):
                self.assertTrue((after := self.call(name, given))[0], after)

    def test_no_error_names_a_path_of_this_computer(self):
        self.note("one")
        self.call("list_recent", {})
        copy, ways = str(store.cache_path("user/notes")), ("recall", ("GET", "/recall"))
        with self.lost(stdout=NOT_FOUND):
            for name in ways:
                with self.subTest(name):
                    worked, text = self.call(name, dict(query="x"))
                    self.assertFalse(worked)
                    self.assertNotIn(copy, text)
                    self.assertIn("is still at (a path on the computer of the owner). Delete that file", text)
            # Programs on this computer keep the whole text.
            with self.assertRaisesRegex(store.NotFound, re.escape(f"is still at {copy}. Delete")):
                brain.recall("x")
            with TestClient(http_api.create_app("local-token", LOCAL), base_url="http://" + LOCAL) as local:
                self.assertIn(copy, local.get("/recall", params=dict(query="x"), headers=dict(authorization="Bearer local-token")).json()["error"])
        for error in (ValueError, RuntimeError):
            with unittest.mock.patch.object(store, "load", side_effect=error(f"{Path.home() / 'a' / 'b.json'} is damaged.")):
                for name in ways:
                    with self.subTest(name, error=error):
                        text = self.call(name, dict(query="x"))[1]
                        self.assertNotIn(str(Path.home()), text)
                        self.assertIn("(a path on the computer of the owner) is damaged.", text)

    def test_which_words_count_as_a_path(self):
        gone = "(a path on the computer of the owner)"
        with unittest.mock.patch.object(Path, "home", lambda: Path("/Users/Ann Lee")):
            for text, left in {
                    "[Errno 13] Permission denied: '/srv/my notes/a.json'": f"[Errno 13] Permission denied: {gone}",
                    "See /Users/Ann Lee/.cache/x.json, then retry.": f"See {gone}, then retry.",
                    "Look in /Users/Ann Lee.": f"Look in {gone}.", "at:/opt/notes/x (old)": f"at:{gone} (old)",
                    "open file:///srv/notes/x now": f"open {gone} now", r"C:\Users\ann\x.json is damaged": f"{gone} is damaged",
                    r"denied: 'C:\\Users\\Ann Lee\\x'": f"denied: {gone}", r"on \\server\share\x.": f"on {gone}."}.items():
                with self.subTest(text):
                    self.assertEqual(http_api.without_paths(text), left)
            for text in ("See https://github.com/a/b/blob/main/docs/x.md.", "Skipped entries/ab/c.json and/or ~/.cache/x/y", "POST /mcp, 1/2/2027",
                         "valid_from must be a date such as 2027-01-31T10:00+09:00."):
                with self.subTest(text):
                    self.assertEqual(http_api.without_paths(text), text)

    def test_a_repeated_request_gives_no_earlier_answer(self):
        headers = {"authorization": f"Bearer {self.token}", "idempotency-key": "k"}
        send = lambda: self.web.post("/update", json=dict(id=key, content="PLANT new"), headers=headers)
        key = self.note("old")
        self.assertEqual(send().status_code, 200)
        for status, answer in self.ANSWERS.items():
            with self.subTest(status), self.lost(**answer):
                self.assertNotEqual((found := send()).status_code, 200)
                self.assertNotIn("PLANT", found.text)
        self.assertEqual(send().headers["idempotency-replayed"], "true")


class AddressTest(unittest.TestCase):
    def test_the_local_address_is_no_public_one(self):
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        for name in ("127.0.0.1", "localhost"):
            said = io.StringIO()
            with unittest.mock.patch.dict(os.environ, BRAIN_REPO="o/r"), contextlib.redirect_stderr(said), \
                    unittest.mock.patch.object(http_api, "write_token", side_effect=AssertionError), \
                    unittest.mock.patch.object(http_api.logging, "disable"):
                self.assertEqual(http_api.main(["--port", str(port), "--public-url", f"https://{name}:{port}"]), 1)
            self.assertIn("local address", said.getvalue())

    def test_only_a_plain_https_address(self):
        self.assertEqual(sign_in.public_address("https://Memory.example.org:443/"), f"https://{HOST}")
        self.assertEqual(sign_in.public_address("https://a.example:8443"), "https://a.example:8443")
        for wrong in ("http://a.example", "https://a.example/x", "https://u@a.example", "https://a.example?x", "https://", "a.example",
                      "https://a.example\n", "https://a.example#x", "https://a.example:65536"):
            with self.subTest(wrong):
                self.assertRaises(ValueError, sign_in.public_address, wrong)


class Memory:
    """What the client of the mcp package keeps between requests."""
    tokens = client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client):
        self.client = client


@unittest.skipUnless(shutil.which("openssl") and os.name == "posix", "needs openssl and a pseudo terminal")
class WholeRunTest(unittest.TestCase):
    """The real server behind a TLS proxy on this computer, the OAuth client of the mcp package, and the owner at a terminal."""
    setUp, start = test_http_api.ProcessTest.setUp, test_http_api.ProcessTest.start

    def proxy(self):
        """Open TLS on a free port of 127.0.0.1 and pass the bytes on, the way a proxy of the owner would."""
        key, certificate = self.folder / "key.pem", self.folder / "cert.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost", "-addext",
                        "subjectAltName=DNS:localhost", "-keyout", key, "-out", certificate], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate, key)
        behind = self.behind = {}

        class Pass(socketserver.BaseRequestHandler):
            def handle(self):
                with contextlib.suppress(OSError), context.wrap_socket(self.request, server_side=True) as outside, \
                        socket.create_connection(("127.0.0.1", behind["port"])) as inside:
                    def back():
                        with contextlib.suppress(OSError):
                            while data := inside.recv(65536):
                                outside.sendall(data)
                            outside.shutdown(socket.SHUT_RDWR)
                    threading.Thread(target=back, daemon=True).start()
                    while data := outside.recv(65536):
                        inside.sendall(data)
        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Pass)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"https://localhost:{server.server_address[1]}", ssl.create_default_context(cafile=certificate)

    def remote(self, *argv, answer=None):
        """Run cli.py remote at a pseudo terminal, as the owner does."""
        ours, theirs = os.openpty()
        try:
            if answer:
                os.write(ours, answer.encode() + b"\n")
            return subprocess.run([sys.executable, "src/cli.py", "--json", "remote", *argv], env=self.env, stdin=theirs, text=True,
                                  capture_output=True, timeout=30)
        finally:
            os.close(ours)
            os.close(theirs)

    def test_sign_in_read_ask_for_more_refresh_and_revoke(self):
        url, trust = self.proxy()
        _, local, _, output = self.start(0, "--public-url", url)
        self.assertIn(url + "/mcp", output)
        self.behind["port"] = int(local.rpartition(":")[2])
        asked, back = [], {}

        async def visit(address):
            """Be the browser: open the page, let the owner answer, and follow the page to the client."""
            async with httpx.AsyncClient(verify=trust) as browser:
                page = await browser.get(address)
                while page.headers.get("location", "").startswith(url):
                    page = await browser.get(page.headers["location"])
                asked.append(re.search("wants to ([^.]+)", page.text)[1])
                pairing = re.search("approve ([A-Z-]+)", page.text)[1]
                done = await asyncio.to_thread(self.remote, "approve", pairing, answer="y")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("calls itself: Whole run", done.stderr)
                back.update(parse_qs(urlsplit((await browser.get(page.url)).headers["location"]).query))

        async def returned():
            return back["code"][0], back["state"][0]

        async def run():
            oauth = OAuthClientProvider(url + "/mcp", OAuthClientMetadata(client_name="Whole run", redirect_uris=["http://127.0.0.1:1/back"],
                                        token_endpoint_auth_method="none"), Memory(), visit, returned)
            client = functools.partial(httpx.AsyncClient, verify=trust)
            factory = lambda headers=None, timeout=None, auth=None: client(headers=headers, timeout=timeout, auth=auth)
            async with streamablehttp_client(url + "/mcp", auth=oauth, httpx_client_factory=factory) as (reading, writing, _):
                async with ClientSession(reading, writing) as session:
                    await session.initialize()
                    self.assertFalse((await session.call_tool("list_projects", {})).isError)
                    self.assertEqual(asked, ["read all your notes"])
                    self.assertFalse((await session.call_tool("remember", dict(content="From afar", project="p"))).isError)
                    self.assertEqual(asked[1:], ["read all your notes and add, change and delete notes"])
                    before = oauth.context.current_tokens.refresh_token
                    oauth.context.token_expiry_time = 1
                    self.assertFalse((await session.call_tool("list_projects", {})).isError)
                    self.assertNotEqual(oauth.context.current_tokens.refresh_token, before)
                    self.assertEqual(len(asked), 2)
            return oauth.context.current_tokens

        tokens = asyncio.run(run())
        rows = json.loads(self.remote("sessions").stdout)["sessions"]
        self.assertEqual([r["scopes"] for r in rows], [["read"], ["read", "write"]])
        for row in rows:
            self.assertEqual(self.remote("revoke", row["id"]).returncode, 0)
        with httpx.Client(base_url=url, verify=trust) as web:
            self.assertEqual(web.get("/list", headers=dict(authorization=f"Bearer {tokens.access_token}")).status_code, 401)


if __name__ == "__main__":
    unittest.main()
