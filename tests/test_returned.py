"""The record of which note revisions went to which AI client."""
import asyncio
import contextlib
import io
import json
import os
import unittest
from unittest.mock import patch

import activity
import brain
import cli
import hook
import proposals
import returned
import store
from tests.test_brain import RepositoryTest
from tests.test_http_api import ServerTest
from tests.test_recall import RecallCase


class Reads:
    def run_command(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["recalled", *argv, "--json"]), code, err.getvalue())
        return json.loads(out.getvalue()) if not code else err.getvalue()

    def ask(self, name, client="claude-code", **arguments):
        with patch.object(proposals, "client_name", lambda: client):
            return asyncio.run(brain.server.call_tool(name, arguments))

    def shown(self, *argv):
        return [(r["client"], r.get("title"), r.get("revision")) for r in self.run_command("--show", "history", *argv)["returned"]]


class ReturnedTest(Reads, RepositoryTest):
    def setUp(self):
        super().setUp()
        self.tea = brain.remember("green tea PLANTnote", "PLANTproject")["id"]

    def test_nothing_is_recorded_until_it_is_turned_on(self):
        self.ask("get", id=self.tea)
        self.ask("recall", query="tea")
        self.assertNotIn("returned", store.recalls_path().read_text())
        self.assertFalse(self.run_command("--show", "history")["recording"])
        self.assertIn("is off", self.run_command("--record", "clear", code=1))
        self.assertIn("is off", self.run_command("--keep_days", "3", code=1))

    def test_the_revision_that_was_returned_and_no_text_or_query(self):
        self.run_command("--record", "on")
        self.ask("recall", query="green")
        brain.append(self.tea, "more")
        self.ask("get", "codex", id=self.tea)
        self.ask("get", "codex", id=self.tea, revision=1)
        self.ask("history", "codex", id=self.tea)
        title = "green tea PLANTnote"
        self.assertEqual(self.shown(), [("codex", title, 1), ("codex", title, 1), ("codex", title, 2), ("claude-code", title, 1)])
        self.assertEqual(self.shown("--client", "CODEX", "--limit", "1"), [("codex", title, 1)])
        saved = store.recalls_path().read_text()
        self.assertNotRegex(saved, "PLANT|green")
        self.assertEqual(store.recalls_path().stat().st_mode & 0o777, 0o600)
        self.assertEqual({k for r in json.loads(saved)["returned"]["rows"] for k in r}, {"day", "client", "way", "session", "notes"})
        # The command line is the user, and no AI client.
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["get", self.tea])
        self.assertEqual(len(self.shown()), 4)

    def test_counts_and_record_share_a_file_and_one_command_deletes_both(self):
        self.run_command("--record", "on")
        self.ask("recall", query="tea")
        self.ask("recall", query="tea")
        self.assertEqual((len(self.shown()), brain.most_recalled()["recalls"]), (2, 2))
        self.run_command("--on")
        self.assertEqual(len(self.shown()), 2)
        self.run_command("--off")
        self.assertEqual(json.loads(store.recalls_path().read_text()), dict(off=True))
        # The record also works while the counts are off.
        self.run_command("--record", "on")
        self.ask("recall", query="tea")
        self.assertEqual((len(self.shown()), brain.most_recalled()["counting"]), (1, False))
        self.run_command("--record", "off")
        self.assertEqual(json.loads(store.recalls_path().read_text()), dict(off=True))

    def test_filter_clear_expiry_and_size(self):
        other = brain.remember("black tea", "b")["id"]
        self.run_command("--record", "on", "--keep_days", "2")
        for day in ("2026-06-10", "2026-06-11"):
            with patch.object(store, "today", lambda: day):
                self.ask("recall", query="tea")
        with patch.object(store, "today", lambda: "2026-06-11"):
            self.assertEqual(self.shown("--note", other), [("claude-code", "black tea", 1)] * 2)
            self.assertEqual(len(self.shown("--project", "b")), 2)
        with patch.object(store, "today", lambda: "2026-06-12"):
            self.assertEqual(len(self.shown("--note", other)), 1)
            self.ask("get", id=other)
        # What is too old is gone from the file too.
        self.assertNotIn("2026-06-10", store.recalls_path().read_text())
        with patch.object(store, "today", lambda: "2026-06-12"), patch.object(returned, "SIZE", 400):
            for _ in range(9):
                self.ask("get", id=other)
            self.assertLess(len(json.dumps(json.loads(store.recalls_path().read_text())["returned"]["rows"])), 401)
            self.assertTrue(self.shown())
            self.assertEqual(self.run_command("--record", "clear"), dict(recording=True, keep_days=2, answers=0))
            self.assertEqual(self.shown(), [])
        self.assertIn("1 to 90", self.run_command("--keep_days", "91", code=1))

    def test_a_note_that_the_user_cannot_see_leaves_no_trace(self):
        secret = brain.remember("secret tea", "secret")["id"]
        gone = brain.remember("old tea", "b")["id"]
        self.run_command("--record", "on")
        for key in (secret, gone, self.tea):
            self.ask("get", id=key)
        brain.forget(gone)
        with patch("excluded.project_exclusion", side_effect=lambda name: {name == "secret"}):
            self.assertEqual([t for _, t, _ in self.shown()], ["green tea PLANTnote"])
            for key in (secret, gone, "0" * 32):
                self.assertEqual(self.run_command("--show", "history", "--note", key), dict(
                    recording=True, keep_days=14, returned=[], more=0, note=returned.NOTE))
            # Nor is it written while its project is left out.
            before = store.recalls_path().read_text()
            self.ask("get", id=secret)
            self.assertEqual(store.recalls_path().read_text(), before)

    def test_an_unknown_client_and_an_answer_over_http(self):
        self.run_command("--record", "on")
        self.ask("get", "", id=self.tea)
        found = self.run_command("--show", "history", "--client", "unknown")["returned"]
        self.assertEqual([(r["client"], r["way"]) for r in found], [("unknown", "HTTP answer")])

    def test_an_answer_never_fails_because_of_the_record(self):
        self.run_command("--record", "on")
        for broken in ('{"returned": 3}', '{"returned": {"days": 5, "rows": [3, {"way": "mcp"}]}}', "["):
            store.recalls_path().write_text(broken)
            self.assertTrue(self.ask("get", id=self.tea))
        self.run_command("--record", "on")
        with patch.object(activity, "replace", side_effect=PermissionError("full")):
            self.assertTrue(self.ask("get", id=self.tea))
        with patch.object(returned, "entries", side_effect=RuntimeError("shape")):
            self.assertTrue(self.ask("get", id=self.tea))

    @unittest.skipIf(os.name == "nt", "Windows has no fcntl")
    def test_an_answer_does_not_wait_for_another_program(self):
        self.run_command("--record", "on")
        with store.locked(store.recalls_path()):
            self.assertTrue(self.ask("get", id=self.tea))


class UsageTest(Reads, RepositoryTest):
    def usage(self, *argv):
        return self.run_command("--show", "usage", *argv)

    def test_repeated_recalls_by_client_note_and_day(self):
        long, short = brain.remember("tea " + "차를 마신다 word " * 40, "p")["id"], brain.remember("tea", "p")["id"]
        self.assertFalse(self.usage()["recording"])
        self.run_command("--record", "on")
        for day, client, key in (("2026-06-10", "codex", long), ("2026-06-10", "codex", long), ("2026-06-11", "codex", short), ("2026-06-11", "", long)):
            with patch.object(store, "today", lambda: day):
                self.ask("get", client, id=key)
        with patch.object(store, "today", lambda: "2026-06-11"):
            found = self.usage("--price", "3")
            only = self.usage("--client", "codex", "--note", short)
            first = self.usage("--limit", "1")
            self.assertIn("price must be", self.run_command("--show", "usage", "--price", "nan", code=1))
            self.assertIn("--show usage", self.run_command("--show", "history", "--price", "3", code=1))
            one = self.usage("--client", "unknown")["total"]["tokens"]
            small = only["total"]["tokens"]
            self.assertEqual([(n["id"], n["client"], n["times"], n["largest"], n["tokens"]) for n in found["notes"]],
                             [(long, "codex", 2, one, 2 * one), (long, "unknown", 1, one, one), (short, "codex", 1, small, small)])
            self.assertEqual([(c["client"], c["answers"], c["tokens"]) for c in found["clients"]], [("codex", 3, 2 * one + small), ("unknown", 1, one)])
            self.assertEqual([(d["day"], d["client"], d["tokens"]) for d in found["days"]],
                             [("2026-06-10", "codex", 2 * one), ("2026-06-11", "codex", small), ("2026-06-11", "unknown", one)])
            self.assertEqual(found["total"], dict(tokens=3 * one + small, estimated_cost=round((3 * one + small) * 3 / 1e6, 6)))
            self.assertNotIn("estimated_cost", only["total"])
            self.assertEqual((len(first["notes"]), first["more"]), (1, 2))
            self.run_command("--record", "clear")
            self.assertEqual((self.usage()["total"], self.usage()["notes"]), (dict(tokens=0), []))

    def test_only_what_was_returned_is_measured(self):
        """recall returns a snippet and the text. A note that did not fit topK has no size, and a hidden one leaves no number."""
        brain.remember("tea one", "a")
        secret = brain.remember("tea two", "secret")["id"]
        self.run_command("--record", "on")
        self.ask("recall", query="tea", topK=1)
        self.assertEqual(len(self.usage()["notes"]), 1)
        before = self.usage()
        self.ask("get", id=secret)
        brain.forget(secret)
        after = self.usage()
        kept = [n for n in before["notes"] if n["id"] != secret]
        self.assertEqual((after["notes"], after["total"]["tokens"]), (kept, sum(n["tokens"] for n in kept)))
        masked = returned.entries(dict(id="a" * 32, text="x", links=[dict(id="b" * 32, text="y" * 60)]))
        self.assertLess(masked[0][1], masked[1][1])


class ListTest(Reads, ServerTest):
    def test_the_lists_over_http_count_too(self):
        key = brain.remember("green tea")["id"]
        self.run_command("--record", "on")
        self.get("/list")
        rows = self.run_command("--show", "history")["returned"]
        self.assertEqual([(r["id"], r["way"], r["revision"]) for r in rows], [(key, "HTTP answer", 1)])


class HookOutputTest(Reads, RecallCase):
    def test_only_the_entries_in_the_text_count(self):
        self.oversized()
        self.run_command("--record", "on")
        text = self.context()
        rows = self.run_command("--show", "history", "--limit", "100")["returned"]
        self.assertEqual({(r["client"], r["way"]) for r in rows}, {("Claude Code", "session hook output")})
        self.assertEqual(len(rows), text.count("\n- ["))
        self.assertLess(len(rows), 15)
        # The preview of the page sends nothing.
        hook.preview("claude", str(self.project))
        self.assertEqual(len(self.run_command("--show", "history", "--limit", "100")["returned"]), len(rows))


if __name__ == "__main__":
    unittest.main()
