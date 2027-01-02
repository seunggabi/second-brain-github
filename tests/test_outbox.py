import asyncio
import json
import os
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from mcp.server.fastmcp.exceptions import ToolError

import brain
import cli
import dashboard
import excluded
import limits
import outbox
import preferences
import store
from tests.test_brain import RepositoryTest

SECRET = "ghp_" + "PLANT" * 8
AWAY = store.Offline("GitHub did not respond in time. Check your connection and retry.")


def elsewhere(act, key):
    """Another window or terminal does this meanwhile. A thread has a context of its own, as another program has."""
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(act, key).result()


class OutboxTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        for item in (patch.dict(os.environ, BRAIN_GH_USER="ada"), patch.object(excluded.Path, "home", return_value=self.home_folder())):
            item.start()
            self.addCleanup(item.stop)
        preferences.change("keep_unsent", True)

    def home_folder(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return Path(folder.name)

    def ai(self, tool="remember", by_user=False, **fields):
        return asyncio.run(brain.server.call_tool(tool, fields, by_user=by_user))

    def unsent(self, error=AWAY, **fields):
        """Save while GitHub fails with this error, and return what the client reads."""
        with patch.object(store, "api", side_effect=error), self.assertRaises(ToolError) as caught:
            self.ai(**{"content": "Buy oat milk", "project": "home", **fields})
        return str(caught.exception)

    def kept(self, **fields):
        answer = self.unsent(**fields)
        return outbox.PENDING.search(answer)[0]

    def notes(self):
        return [r for r in store.load().entries.values() if not r.get("deleted_at")]

    def test_kept_listed_and_sent_with_its_fields(self):
        answer = self.unsent(tags=["food"], when="2027-02-03")
        self.assertIn("The note is not saved. It is kept only on this computer, as pending-", answer)
        key = outbox.PENDING.search(answer)[0]
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(outbox.path().stat().st_mode), 0o600)
        for tool in ("get", "forget", "history"):
            with self.assertRaises(ToolError):
                self.ai(tool, id=key)
        row = outbox.waiting()[0]
        self.assertEqual((row["id"], row["state"], row["text"], row["by"]), (key, "waiting", "Buy oat milk", "AI client"))
        made = outbox.send(key)
        note = self.notes()[0]
        self.assertEqual((note["id"], note["text"], note["tags"], note["due"], note["created_at"]),
                         (made["id"], "Buy oat milk", ["food"], "2027-02-03", row["at"]))
        self.assertEqual(outbox.waiting(), [])
        with self.assertRaisesRegex(ValueError, "no longer"):
            outbox.send(key)

    def test_off_by_default_and_only_for_a_sure_failure(self):
        self.unsent(store.Unconfirmed("No clear answer"))
        denied = RuntimeError("GitHub request failed.")
        denied.denied = True
        self.unsent(denied)
        self.unsent(store.NotFound("Repository not found."))
        preferences.change("keep_unsent", False)
        self.unsent()
        self.assertFalse(outbox.path().exists())
        self.assertIs(preferences.TABLE["keep_unsent"].default, False)

    def test_both_tools_and_the_command_line_keep_and_others_do_not(self):
        self.assertIn("pending-", self.unsent(limits.RateLimited(2_000_000_000)))
        with patch.object(store, "api", side_effect=AWAY):
            with self.assertRaisesRegex(ToolError, "pending-"):
                self.ai("save_memory", text="Old tool")
            with self.assertRaisesRegex(ValueError, "pending-"):
                cli.call("remember", dict(content="Typed"))
            with self.assertRaises(store.Offline):
                dashboard.save(dict(text="From the page", project="home", tags=[], due="", task=False))
            token = store.REMOTE.set(("id", "phone"))
            self.addCleanup(store.REMOTE.reset, token)
            with self.assertRaises(ToolError) as caught:
                self.ai(content="From another computer")
        self.assertNotIn("pending-", str(caught.exception))
        self.assertEqual([(r["text"], r["by"]) for r in outbox.waiting()],
                         [("Buy oat milk", "AI client"), ("Old tool", "AI client"), ("Typed", "you")])

    def test_secret_orders_and_excluded_are_never_stored(self):
        self.assertIn("Not saved", self.unsent(content=f"Key {SECRET}"))
        self.assertIn("Not saved", self.unsent(tags=[SECRET]))
        self.assertIn("Not saved", self.unsent(source=SECRET))
        self.assertIn("100 KB", self.unsent(content="word " * 21_000))
        excluded.configure(exclude="client")
        answer = self.unsent(project="Client")
        self.assertNotIn("pending-", answer)
        self.assertNotIn("exclu", answer)
        (excluded.settings_file()).write_text("{")
        self.assertNotIn("pending-", self.unsent())
        self.assertFalse(outbox.path().exists())

    def test_the_same_note_is_kept_once_and_the_number_is_limited(self):
        self.assertEqual(self.kept(), self.kept())
        with patch.object(outbox, "MOST", 1):
            self.assertIn("too many notes wait", self.unsent(content="Another"))
        with patch.object(outbox, "MOST_BYTES", 600):
            self.assertIn("too many notes wait", self.unsent(content="x y " * 200))
        self.assertEqual(len(outbox.waiting()), 1)
        outbox.path().write_text("{")
        self.assertNotIn("pending-", self.unsent())
        self.assertEqual(outbox.path().read_text(), "{")

    def test_a_damaged_file_does_not_hide_that_nothing_was_saved(self):
        outbox.path().parent.mkdir(parents=True, exist_ok=True)
        outbox.path().write_text("{")
        answer = self.unsent()
        self.assertIn(str(AWAY), answer)
        self.assertIn("The note is not saved", answer)
        self.assertNotIn(str(outbox.path().parent), answer)
        self.assertNotIn("outbox.json", answer)
        self.assertEqual(outbox.path().read_text(), "{")

    def test_another_account_or_repository(self):
        key = self.kept()
        for other in (dict(BRAIN_GH_USER="bob"), dict(BRAIN_REPO="ada/other")):
            with self.subTest(other), patch.dict(os.environ, other):
                self.assertEqual(outbox.waiting(), [dict(id=key, at=outbox.read()[0]["at"], state="elsewhere")])
                for act in (outbox.send, outbox.discard):
                    with self.assertRaisesRegex(ValueError, "another account or repository"):
                        act(key)
        self.assertEqual((self.github.commits, len(outbox.waiting())), (0, 1))
        with patch.dict(os.environ, GH_TOKEN="x"):
            del os.environ["BRAIN_GH_USER"]
            self.assertEqual(outbox.waiting()[0]["state"], "elsewhere")
            self.assertNotIn("pending-", self.unsent(content="Nobody knows the account"))

    def test_lost_answer_is_settled_after_a_restart(self):
        key, real = self.kept(), self.github.api

        def lost(path, payload=None):
            answer = real(path, payload)
            if (payload or {}).get("query", "").startswith("mutation"):
                # The commit arrived, and from here on GitHub is away.
                item.stop()
                away.start()
                raise store.Unconfirmed("No answer")
            return answer
        item, away = patch.object(store, "api", lost), patch.object(store, "api", side_effect=AWAY)
        item.start()
        with self.assertRaises(store.Unconfirmed):
            outbox.send(key)
        self.assertEqual(outbox.waiting()[0]["state"], "unclear")
        away.stop()
        # Its text changed since, so only the ID tells that it arrived.
        brain.update(self.notes()[0]["id"], content="Buy two oat milks")
        commits = self.github.commits
        made = outbox.send(key)
        self.assertEqual((made["created"], self.github.commits, len(self.notes()), outbox.waiting()), (False, commits, 1, []))

    def test_one_that_arrived_and_was_purged_does_not_come_back(self):
        key = self.kept()
        outbox.change(key, sent=True)
        self.github.written.add(store.entry_path(outbox.read()[0]["key"]))
        with self.assertRaisesRegex(ValueError, "deleted for good"):
            outbox.send(key)
        self.assertEqual((self.notes(), len(outbox.waiting())), ([], 1))

    def test_the_client_saved_it_again_meanwhile(self):
        key = self.kept()
        self.ai(content="Buy oat milk", project="home")
        self.assertFalse(outbox.send(key)["created"])
        self.assertEqual((len(self.notes()), outbox.waiting()), (1, []))

    def test_nothing_is_sent_when_the_mark_cannot_be_written(self):
        key = self.kept()
        with patch.object(outbox, "write", side_effect=OSError("disk full")), self.assertRaises(OSError):
            outbox.send(key)
        self.assertEqual((self.github.commits, len(outbox.waiting())), (0, 1))

    def test_a_program_over_http_keeps_nothing(self):
        with patch.object(outbox.activity, "program", return_value="http_api"):
            self.assertNotIn("pending-", self.unsent())
        self.assertFalse(outbox.path().exists())

    def test_an_empty_list_starts_no_program(self):
        with patch.dict(os.environ), patch.object(outbox.subprocess, "run", side_effect=AssertionError):
            del os.environ["BRAIN_GH_USER"]
            self.assertEqual(outbox.waiting(), [])

    def test_a_refused_write_leaves_the_note_as_it_was(self):
        key, real = self.kept(), self.github.api

        def refused(path, payload=None):
            if (payload or {}).get("query", "").startswith("mutation"):
                raise RuntimeError("GitHub request failed. Check gh authentication, permissions and your connection.")
            return real(path, payload)
        for sent, state in ((False, "waiting"), (True, "unclear")):
            outbox.change(key, sent=sent)
            with patch.object(store, "api", refused), self.assertRaises(RuntimeError):
                outbox.send(key)
            self.assertEqual(outbox.waiting()[0]["state"], state)

    def test_two_senders_save_one_note(self):
        key = self.kept()
        # The second one begins and ends while the first is about to commit.
        self.github.before_commit = lambda: elsewhere(outbox.send, key)
        with patch.object(store.time, "sleep"):
            outbox.send(key)
        self.assertEqual((len(self.notes()), outbox.waiting()), (1, []))

    def test_discarded_in_another_window_while_sending(self):
        key, real = self.kept(), store.load
        calls = []

        def load():
            if not calls:
                calls.append(elsewhere(outbox.discard, key))
            return real()
        with patch.object(store, "load", load), self.assertRaisesRegex(ValueError, "no longer"):
            outbox.send(key)
        self.assertEqual((self.notes(), self.github.commits), ([], 0))

    def test_checks_run_again_and_a_failed_try_stays(self):
        key = self.kept()
        with patch.object(store, "api", side_effect=AWAY), self.assertRaises(store.Offline):
            outbox.send(key)
        self.assertEqual(outbox.waiting()[0]["state"], "waiting")
        with patch.object(store.guard, "check", side_effect=ValueError("Not saved: new kind")), self.assertRaisesRegex(ValueError, "Not saved"):
            outbox.send(key)
        self.github.visibility = "PUBLIC"
        with self.assertRaisesRegex(ValueError, "private"):
            outbox.send(key)
        self.github.visibility = "PRIVATE"
        excluded.configure(exclude="home")
        self.assertEqual([set(r) for r in outbox.waiting()], [{"id", "at", "state"}])
        with self.assertRaisesRegex(ValueError, "left out"):
            outbox.send(key)
        self.assertEqual(self.github.commits, 0)
        self.assertTrue(outbox.discard(key)["discarded"])
        self.assertEqual(json.loads(outbox.path().read_text()), [])

    def test_only_the_user_settles_one(self):
        key = self.kept()
        token = store.WRITER.set(store.CLIENT)
        self.addCleanup(store.WRITER.reset, token)
        for act in (outbox.send, outbox.discard):
            with self.assertRaisesRegex(ValueError, "Only the user"):
                act(key)
        with self.assertRaisesRegex(ValueError, "in a terminal"):
            cli.outbox_command("send", key)
        self.assertNotIn("outbox", {t.name for t in asyncio.run(brain.server.list_tools())})

    def test_the_terminal_asks_and_the_page_settles(self):
        first, second = self.kept(), self.kept(content="Second")
        with patch.object(cli, "at_terminal"), patch("builtins.print"), patch("builtins.input", side_effect=["n", "y"]):
            self.assertEqual(cli.outbox_command("send", first), dict(status="Nothing was changed."))
            self.assertTrue(cli.outbox_command("send", first)["created"])
        self.assertEqual([r["id"] for r in dashboard.settle_kept({})["waiting"]], [second])
        self.assertEqual(dashboard.settle_kept(dict(how="discard", id=second))["waiting"], [])


if __name__ == "__main__":
    unittest.main()
