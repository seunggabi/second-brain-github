import asyncio
import stat
import tempfile
import unittest
from pathlib import Path

import brain
import http_api
import sign_in

ASKED = dict(redirect="https://client.example/back", challenge="c" * 43, resource="https://memory.example/mcp")


class SessionsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.clock = 1_000_000.0
        self.path = Path(folder.name) / "remote-o__r.state"
        self.sessions = sign_in.Sessions(self.path, lambda: self.clock)

    def connect(self, client="one", scopes=("read",)):
        self.sessions.add_client(client, "Client " + client, [ASKED["redirect"]])
        page = self.sessions.ask(client, list(scopes), **ASKED)
        self.sessions.decide(self.sessions.page(page)["pairing"], True)
        code = self.sessions.page(page)["secret"]
        return code, *self.sessions.open(client, code)

    def test_nothing_secret_is_in_the_file_and_only_the_owner_reads_it(self):
        secrets = self.connect()
        for secret in secrets:
            self.assertNotIn(secret, self.path.read_text())
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_no_answer_and_no_give_no_access(self):
        self.sessions.add_client("one", "x", [])
        page = self.sessions.ask("one", ["read"], **ASKED)
        self.assertNotIn("secret", self.sessions.page(page))
        code, _ = self.sessions.find(self.sessions.page(page)["pairing"].lower())
        self.sessions.decide(code, False)
        self.assertNotIn("secret", self.sessions.page(page))
        self.assertIsNone(self.sessions.page(page))
        late = self.sessions.ask("one", ["read"], **ASKED)
        code = self.sessions.page(late)["pairing"]
        self.clock += sign_in.WAIT_SECONDS
        self.assertIsNone(self.sessions.page(late))
        self.assertRaises(ValueError, self.sessions.decide, code, True)

    def test_five_wrong_codes_end_what_waits(self):
        self.sessions.add_client("one", "x", [])
        page = self.sessions.ask("one", ["read"], **ASKED)
        for _ in range(sign_in.WRONG_TRIES):
            self.assertIsNotNone(self.sessions.page(page))
            self.assertRaises(ValueError, self.sessions.find, "WRONG")
        self.assertIsNone(self.sessions.page(page))

    def test_a_code_works_once_and_its_second_use_ends_the_session(self):
        code, access, _ = self.connect()
        self.assertIsNotNone(self.sessions.by_access(access))
        self.assertRaises(ValueError, self.sessions.open, "one", code)
        self.assertIsNone(self.sessions.by_code("one", code))
        self.assertIsNone(self.sessions.by_access(access))

    def test_an_old_refresh_token_ends_only_its_own_session(self):
        _, _, first = self.connect()
        _, other, _ = self.connect("two")
        access, second = self.sessions.rotate("one", first, ["read"])
        self.assertIsNone(self.sessions.by_refresh("two", second))
        self.assertIsNotNone(self.sessions.by_access(access))
        self.assertIsNone(self.sessions.by_refresh("one", first))
        self.assertIsNone(self.sessions.by_access(access))
        self.assertIsNone(self.sessions.by_refresh("one", second))
        self.assertIsNotNone(self.sessions.by_access(other))

    def test_scopes_cannot_grow_and_a_smaller_token_leaves_the_session_as_it_was(self):
        _, _, token = self.connect(scopes=("read", "write"))
        _, token = self.sessions.rotate("one", token, ["read"])
        access, token = self.sessions.rotate("one", token, ["read", "write"])
        self.assertEqual(self.sessions.by_access(access)[1]["access_scopes"], ["read", "write"])
        _, _, small = self.connect("two")
        self.assertRaises(ValueError, self.sessions.rotate, "two", small, ["read", "write"])

    def test_tokens_end_with_time_and_with_a_revocation(self):
        _, access, token = self.connect()
        self.clock += sign_in.ACCESS_SECONDS
        self.assertIsNone(self.sessions.by_access(access))
        key, _ = self.sessions.by_refresh("one", token)
        self.assertTrue(self.sessions.revoke(key))
        self.assertIsNone(self.sessions.by_refresh("one", token))
        _, _, idle = self.connect("two")
        self.clock += sign_in.IDLE_SECONDS
        self.assertIsNone(self.sessions.by_refresh("two", idle))

    def test_many_clients_do_not_fill_the_file_or_push_out_a_session(self):
        _, access, _ = self.connect()
        for number in range(sign_in.CLIENTS + 5):
            self.sessions.add_client(f"n{number}", "x" * 10_000, [])
        state = self.sessions.read()
        self.assertEqual(len(state["clients"]), sign_in.CLIENTS)
        self.assertIn("one", state["clients"])
        self.assertIn(f"n{number}", state["clients"])
        self.assertIsNotNone(self.sessions.by_access(access))
        self.assertLess(self.path.stat().st_size, 100_000)
        for _ in range(sign_in.WAITING):
            self.sessions.ask("one", ["read"], **ASKED)
        self.assertRaises(ValueError, self.sessions.ask, "one", ["read"], **ASKED)

    def test_a_broken_file_opens_nothing_and_can_be_cleared(self):
        _, access, _ = self.connect()
        self.path.write_text("{")
        self.assertRaises(ValueError, self.sessions.by_access, access)
        self.sessions.revoke_all()
        self.assertIsNone(self.sessions.by_access(access))

    def test_a_name_cannot_move_the_cursor(self):
        self.assertEqual(sign_in.shown("Good\x1b[2J\n\u202eclient\u200b"), "Good [2J client")


class ScopesTest(unittest.TestCase):
    def test_every_tool_and_address_has_a_scope(self):
        tools = {tool.name for tool in asyncio.run(brain.server.list_tools())}
        paths = {route.path for route in http_api.create_app("token", "127.0.0.1:1").app.routes}
        self.assertEqual(set(sign_in.NEEDS), tools | paths, "Add what is new to sign_in.NEEDS: read, or write if it can change a note.")
        for method, path, tool, _ in http_api.ROUTES:
            self.assertEqual(sign_in.NEEDS[path], sign_in.NEEDS[tool], path)
            self.assertEqual(sign_in.NEEDS[path], "write" if method == "POST" else "read", path)


if __name__ == "__main__":
    unittest.main()
