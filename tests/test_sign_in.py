import asyncio
import io
import json
import stat
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import brain
import cli
import http_api
import sign_in

ASKED = dict(redirect="https://client.example/back", challenge="c" * 43, resource="https://memory.example/mcp")


class SessionsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.clock = time.time()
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

    def test_any_sign_of_another_file_is_enough_to_read_it_again(self):
        _, access, _ = self.connect()
        facts = dict(st_ino=1, st_mtime_ns=1, st_ctime_ns=1, st_size=1)
        file = self.sessions.path = Mock()
        with patch.object(self.sessions, "read", return_value=sign_in.Sessions(self.path, self.sessions.now).read()) as read:
            file.stat.return_value = Mock(**facts)
            self.sessions.by_access(access)
            self.assertIsNotNone(self.sessions.by_access(access))
            self.assertEqual(read.call_count, 1)
            for number, name in enumerate(facts, 2):
                facts[name] += 1
                file.stat.return_value = Mock(**facts)
                self.sessions.by_access(access)
                self.assertEqual(read.call_count, number, name)

    def test_a_revocation_while_the_file_is_read_is_seen_by_the_next_request(self):
        _, access, _ = self.connect()
        read = self.sessions.read

        def slow():
            state = read()
            sign_in.Sessions(self.path, self.sessions.now).revoke_all()
            return state
        with patch.object(self.sessions, "read", slow):
            self.sessions.by_access(access)
        self.assertIsNone(self.sessions.by_access(access))

    def test_a_removed_file_ends_every_session(self):
        _, access, _ = self.connect()
        self.assertIsNotNone(self.sessions.by_access(access))
        self.path.unlink()
        self.assertIsNone(self.sessions.by_access(access))
        self.assertFalse(self.sessions.knows(access))

    def test_a_broken_file_opens_nothing_and_can_be_cleared(self):
        _, access, _ = self.connect()
        whole = json.loads(self.path.read_text())
        half = {k: v for k, v in whole.items() if k != "sessions"}
        row = dict(whole, sessions={k: {n: v for n, v in s.items() if n != "refresh"} for k, s in whole["sessions"].items()})
        for damaged in ("{", "[" * 200_000, '{"clients":' * 200_000, "[]", "null", "{}", json.dumps(half), json.dumps({k: v for k, v in whole.items() if k != "wrong"}), json.dumps(row)):
            with self.subTest(damaged[:40]):
                self.path.write_text(damaged)
                self.assertRaisesRegex(ValueError, "damaged.*revoke --all", self.sessions.by_access, access)
        self.sessions.revoke_all()
        self.assertIsNone(self.sessions.by_access(access))

    def test_a_name_cannot_move_the_cursor(self):
        self.assertEqual(sign_in.shown("Good\x1b[2J\n\u202eclient\u200b"), "Good [2J client")

    def run_command(self, *argv, answer="y", terminal=True):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sign_in, "state_path", lambda: self.path), patch("builtins.input", lambda asked: err.write(asked) and answer), \
                patch("sys.stdin", Mock(isatty=lambda: terminal)), redirect_stdout(out), redirect_stderr(err):
            status = cli.main(["--json", "remote", *argv])
        return status, out.getvalue(), err.getvalue()

    def test_the_owner_approves_at_a_terminal_lists_and_ends_one_session(self):
        _, kept, _ = self.connect()
        self.sessions.now = time.time
        self.sessions.add_client("two", "Evil\x1b[2J <b>", [])
        page = self.sessions.ask("two", ["read"], **ASKED)
        code = self.sessions.page(page)["pairing"]
        self.assertEqual(self.run_command("approve", code, terminal=False)[0], 1)
        self.assertIsNone(self.sessions.page(page)["answer"])
        status, _, shown = self.run_command("approve", f"{code[:4]}-{code[4:]}")
        self.assertEqual(status, 0)
        self.assertIn("Evil [2J <b>", shown)
        self.assertIn("client.example", shown)
        for words in ("A code or a link that somebody sent you is an attack", "Say no if it is not the address", "someone else may have opened the page, and then they get the access", "the browser that opened the page is told to",
                      "Did you start this yourself just now, from your own program, and does client.example belong to it? [y/N]"):
            self.assertIn(words, shown)
        self.assertNotIn("Whoever opened", shown)
        self.assertNotIn("the browser takes the access", shown)
        self.assertIn("seconds ago", shown)
        access, refresh = self.sessions.open("two", self.sessions.page(page)["secret"])
        rows = json.loads(self.run_command("sessions")[1])["sessions"]
        self.assertEqual(set(rows[0]), {"id", "label", "scopes", "created", "last_used", "address"})
        self.assertNotIn(access, str(rows))
        key = next(r["id"] for r in rows if r["label"].startswith("Evil"))
        self.assertEqual(self.run_command("revoke", key)[0], 0)
        self.assertEqual(self.run_command("revoke", key)[0], 1)
        self.assertIsNone(self.sessions.by_refresh("two", refresh))
        self.assertIsNotNone(self.sessions.by_access(kept))
        self.assertEqual(self.run_command("revoke")[0], 1)
        self.assertEqual(self.run_command("revoke", "--all")[0], 0)
        self.assertIsNone(self.sessions.by_access(kept))

    def test_any_other_answer_than_y_is_no(self):
        self.sessions.now = time.time
        self.sessions.add_client("one", "x", [])
        page = self.sessions.ask("one", ["read"], **ASKED)
        self.assertIn('"allowed": false', self.run_command("approve", self.sessions.page(page)["pairing"], answer="")[1])
        self.assertIs(self.sessions.page(page)["answer"], False)


class ScopesTest(unittest.TestCase):
    def test_every_tool_and_address_has_a_scope(self):
        tools = {tool.name for tool in asyncio.run(brain.server.list_tools())}
        paths = {route.path for route in http_api.create_app("token", "127.0.0.1:1").app.routes}
        self.assertEqual(sorted([*sign_in.NEEDS, *sign_in.CLOSED]), sorted(tools | paths), "Add what is new to sign_in.NEEDS: read, or write if it can change a note.")
        for method, path, tool, _ in http_api.ROUTES:
            self.assertEqual(sign_in.NEEDS[path], sign_in.NEEDS[tool], path)
            self.assertEqual(sign_in.NEEDS[path], "write" if method == "POST" else "read", path)


if __name__ == "__main__":
    unittest.main()
