import asyncio
import contextlib
import io
import tempfile
import json
import os
import random
import sys
import time
import unittest
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp.exceptions import ToolError

import brain
import dashboard
import cli
import dashboard
import decisions
import digest
import guard
import portability
import proposals
import reminders
import store
from tests.test_brain import RepositoryTest

sys.path.append(str(Path(__file__).resolve().parents[1] / "benchmarks"))
import sentences  # noqa: E402

SECRET = "password: abcd1234"


class DigestCase(RepositoryTest):
    def save(self, text, project="a", days=0, **fields):
        """Save a note as if it was last changed some days ago."""
        key = brain.remember(text, project, **fields)["id"]
        self.edit(key, created_at=f"{date.today() - timedelta(days=days)}T12:00:00+00:00")
        return key

    def edit(self, key, **fields):
        path = store.entry_path(key)
        self.github.files[path] = store.dump({**json.loads(self.github.files[path]), **fields})
        self.github.commits += 1

    def propose(self, text="Summary of the roof work", project="a", tag="", only=None):
        found = brain.digest(project, tag)
        sources = [brain.Source(id=s["id"], revision=s["revision"]) for s in found["sources"]
                   if only is None or s["id"] in only]
        return brain.save_digest(project, text, found["start"], found["end"], sources, tag)["id"]


class DigestTest(DigestCase):
    def test_a_digest_with_a_source_that_changed_or_is_gone_is_not_confirmed(self):
        wrong = lambda key: brain.set_status(key, "deprecated")
        changed = lambda key: brain.append(key, "the roof is broken")
        for number, spoil in enumerate((wrong, changed, brain.forget)):
            project = f"p{number}"
            first = self.save("roof is fixed", project)
            self.save("roof has a new gutter", project)
            made = self.propose(project=project)
            spoil(first)
            confirms = (lambda: brain.set_status(made, "active"), lambda: brain.set_status(made, "canonical"),
                        lambda: dashboard.accept(dict(id=made, expected=dict(
                            revision=1, text="Summary of the roof work", project=project))))
            def client(confirm=confirms[0]):
                token = store.WRITER.set(store.CLIENT)
                try:
                    confirm()
                finally:
                    store.WRITER.reset(token)

            # An AI client is not sent to a command that would refuse too.
            for confirm in (*confirms, client):
                with self.assertRaisesRegex(ValueError, "cannot be confirmed"):
                    confirm()
            brain.set_status(made, "deprecated")

    def test_a_confirmed_digest_that_was_held_is_released_after_its_source_changed(self):
        first = self.save("roof is fixed")
        self.save("roof has a new gutter")
        made = self.propose()
        brain.set_status(made, "active")
        self.edit(made, status="draft", tags=[digest.HELD + "instructions"])
        brain.set_status(first, "deprecated")
        row = brain.review_held()["items"][0]
        brain.settle_held([brain.Source(id=made, revision=row["revision"])], "release")
        self.assertEqual(brain.get(made)["status"], "active")

    def test_a_confirmed_digest_can_still_go_back_after_its_source_changed(self):
        first = self.save("roof is fixed")
        self.save("roof has a new gutter")
        made = self.propose()
        brain.set_status(made, "active")
        brain.set_status(first, "deprecated")
        brain.set_status(made, "deprecated")
        brain.undo(made)
        self.assertEqual(brain.get(made)["status"], "active")
        # Set back to draft, it is a proposal, and undo still only brings back what the user confirmed.
        brain.set_status(made, "draft")
        brain.undo(made)
        self.assertEqual(brain.get(made)["status"], "active")

    def test_a_proposal_that_was_held_and_released_is_a_proposal_still(self):
        first = self.save("roof is fixed")
        found = brain.digest("a")
        sources = [brain.Source(id=first, revision=1)]
        token = store.WRITER.set(store.CLIENT)
        self.addCleanup(store.WRITER.set, store.USER)
        with patch.object(digest, "BURST_NOTES", 0):
            made = brain.save_digest("a", "roof done", found["start"], found["end"], sources)["id"]
        store.WRITER.reset(token)
        self.assertTrue(digest.is_held(store.load().entries[made]))
        brain.set_status(first, "deprecated")
        row = brain.review_held()["items"][0]
        brain.settle_held([brain.Source(id=made, revision=row["revision"])], "release")
        self.assertEqual(brain.get(made)["status"], "draft")
        self.assertFalse(brain.digest("a")["saved"][0]["confirmed"])

    def test_sources_stay_in_project_period_and_tag(self):
        kept = self.save("roof is fixed", tags=["home"])
        other = self.save("other project roof", "b", tags=["home"])
        self.save("old roof", days=30)
        self.save("garden")
        brain.forget(self.save("trashed"))
        brain.set_status(self.save("retired"), "deprecated")
        found = brain.digest("a")
        self.assertEqual({s["text"] for s in found["sources"]}, {"roof is fixed", "garden"})
        self.assertEqual(set(found["sources"][0]), {"id", "revision", "date", "status", "text"})
        self.assertEqual([s["id"] for s in brain.digest("a", "home")["sources"]], [kept])
        self.assertEqual(brain.digest("a", start="2020", end="2021")["sources"], [])
        for project in ("", " "):
            with self.assertRaises(ValueError):
                brain.digest(project)
        with self.assertRaisesRegex(ValueError, "after start"):
            brain.digest("a", start="2026-02", end="2026-02")
        commits = self.github.commits
        for key, revision in ((other, 1), (kept, 7), ("0" * 32, 1)):
            with self.assertRaisesRegex(ValueError, "outside this project"):
                brain.save_digest("a", "leak", found["start"], found["end"], [brain.Source(id=key, revision=revision)])
        self.assertEqual(self.github.commits, commits)

    def test_an_unknown_key_of_a_source_is_named(self):
        self.save("roof is fixed")
        found, commits = brain.digest("a"), self.github.commits
        sources = [dict(id=s["id"], revision=s["revision"]) for s in found["sources"]]
        given = dict(project="a", text="Summary", start=found["start"], end=found["end"])
        with self.assertRaises(ToolError) as refused:
            asyncio.run(brain.server.call_tool("save_digest", dict(given, sources=[dict(sources[0], qoute="private words")])))
        self.assertIn("sources.0: Value error, Unknown: qoute.", str(refused.exception))
        self.assertNotIn("private words", str(refused.exception))
        self.assertEqual(self.github.commits, commits)
        asyncio.run(brain.server.call_tool("save_digest", dict(given, sources=sources)))
        self.assertEqual(self.github.commits, commits + 1)

    def test_what_digest_returned_can_come_back_whole(self):
        self.save("roof " * 600)
        brain.save_approved("roof of theirs", "a", source="chat:1")
        found = brain.digest("a")
        given = {k: found[k] for k in ("project", "start", "end", "sources")}
        asyncio.run(brain.server.call_tool("save_digest", dict(given, text="Summary")))
        self.assertEqual(len(brain.digest("a")["saved"]), 1)
        # Every key that a source can have is here, so a new one must be added to the known ones.
        self.assertEqual({k for s in found["sources"] for k in s}, set(digest.SOURCE_KEYS))

    def test_period_uses_local_days(self):
        # Midnight UTC is still the previous day west of Greenwich.
        row = dict(created_at="2026-03-02T00:30:00+00:00")
        with patch.dict(os.environ, TZ="America/New_York"):
            time.tzset()
            self.assertEqual(digest.changed_on(row), "2026-03-01")
        time.tzset()

    @patch.object(digest, "BURST_NOTES", 1000)
    def test_limits_and_redaction(self):
        with patch.object(store.guard, "check"):
            self.save(f"{'x' * (digest.SOURCE_CHARS - 5)} {SECRET}")
        for i in range(digest.MAX_SOURCES + 5):
            self.save(f"note {i} " + "y" * 900)
        found = brain.digest("a")
        self.assertLessEqual(sum(len(s["text"]) for s in found["sources"]), digest.TOTAL_CHARS)
        self.assertEqual(len(found["sources"]) + found["omitted"], digest.MAX_SOURCES + 6)
        self.assertGreater(found["omitted"], 5)
        rows = list(store.load().entries.values())
        short = [dict(r, text="z") for r in rows]
        self.assertEqual(len(digest.gather(short)[0]), digest.MAX_SOURCES)
        secret = [r for r in rows if SECRET in r["text"]]
        item = digest.gather(secret)[0][0]
        self.assertTrue(item["truncated"])
        self.assertNotIn("abcd", item["text"])
        self.assertNotIn("pass", item["text"])
        with self.assertRaisesRegex(ValueError, "Not saved"):
            self.propose(SECRET)
        with self.assertRaisesRegex(ValueError, "up to"):
            self.propose("x" * (digest.DIGEST_CHARS + 1))

    def test_proposal_stays_out_until_confirmed(self):
        source = self.save("the roof is fixed")
        key = self.propose()
        commits = self.github.commits

        def seen():
            return [any(r["id"] == key for r in rows) for rows in (
                brain.recall("roof")["results"], brain.recall("fixed", hops=2)["results"],
                brain.search_memories("roof"), brain.list_recent(), brain.connections(source),
                [r for r in brain.live(store.load()) if brain.is_current(r, brain.today())])]
        self.assertEqual(seen(), [False] * 6)
        self.assertEqual([s["id"] for s in brain.digest("a")["sources"]], [source])
        self.assertEqual(brain.suggest_links("a")["suggestions"], [])
        self.assertFalse(brain.digest("a")["saved"][0]["confirmed"])
        self.assertEqual(brain.digest("a")["saved"][0]["text"], "Summary of the roof work")
        self.assertEqual(self.propose(), key)
        self.assertEqual(self.github.commits, commits)
        brain.set_status(key, "active")
        self.assertEqual(seen(), [True] * 6)
        self.assertTrue(brain.digest("a")["saved"][0]["confirmed"])
        self.assertEqual([s["id"] for s in brain.digest("a")["sources"]], [source])
        brain.undo(key)
        self.assertEqual(seen(), [False] * 6)
        brain.forget(key)
        self.assertEqual(brain.digest("a")["saved"], [])

    def test_saving_the_text_of_a_digest_makes_a_separate_note(self):
        self.save("fact")
        for status in ("draft", "active"):
            key = self.propose(f"Roof is done {status}")
            brain.set_status(key, status)
            before = brain.get(key)
            saved = brain.remember(before["text"], "a", source="chat", when="2030-01-01", task=True)
            self.assertTrue(saved["created"])
            self.assertEqual(brain.get(key), before)
            self.assertIn(saved["id"], [r["id"] for r in brain.recall(before["text"])["results"]])
            self.assertEqual(brain.get(saved["id"])["due"], "2030-01-01")

    def test_a_digest_does_not_block_edits(self):
        note, other = self.save("fact"), self.save("other")
        self.propose("same text")
        self.assertTrue(brain.update_memory(note, "same text", "a", "fact", "a"))
        row = brain.get(other)
        with self.assertRaisesRegex(ValueError, "already exists"):
            brain.update_memory(other, "same text", "a", "other", "a")
        brain.update(note, "fact")
        dashboard.edit(dict(id=other, text="same text", project="a", tags=[], due="", status="active", task=None,
                            expected=row))
        self.assertEqual(brain.get(other)["text"], "same text")

    def test_rejected_digest_stays_hidden(self):
        source = self.save("fact")
        key = self.propose()
        brain.set_status(key, "deprecated")
        self.assertEqual([r["id"] for r in brain.list_recent()], [source])
        self.assertEqual(brain.connections(source), [])
        found = brain.digest("a")
        again = brain.save_digest("a", "Summary of the roof work", found["start"], found["end"],
                                  [brain.Source(id=source, revision=1)])
        self.assertEqual(again, dict(id=key, created=False, status="deprecated", confirmed=False))
        # One that was in use and then retired is an ordinary outdated note.
        brain.set_status(key, "active")
        brain.set_status(key, "deprecated")
        self.assertIn(key, [r["id"] for r in brain.list_recent()])

    def test_unconfirmed_digest_cannot_replace_a_note(self):
        note = self.save("fact")
        key = self.propose()
        with self.assertRaisesRegex(ValueError, "Confirm it first"):
            brain.link(key, note, "supersedes")
        self.assertEqual(brain.get(note)["status"], "active")
        brain.set_status(key, "active")
        self.assertTrue(brain.link(key, note, "supersedes")["created"])

    def test_trashed_source_hides_a_confirmed_digest_until_undo(self):
        keys = [self.save("roof one"), self.save("roof two")]
        key = self.propose()
        brain.set_status(key, "canonical")
        brain.update(key, tags=["capsule:core", "capsule-slot:identity"], when=brain.today())

        def places():
            return [any(r["id"] == key for r in rows) for rows in (
                brain.recall("roof")["results"], brain.recall("one", hops=2)["results"],
                brain.search_memories("roof"), brain.brief()["upcoming"], brain.connections(keys[0]),
                dashboard.load(dict(query="", mode="keyword", tag="", project=""))["agenda"]["upcoming"])] + [
                "roof work" in brain.get_prompt_capsule("core")["text"]]
        self.assertEqual(places(), [True] * 7)
        brain.forget(keys[1])
        self.assertEqual(places(), [False] * 7)
        for row in (brain.get(key), next(r for r in brain.list_recent() if r["id"] == key)):
            self.assertIn("trash", row["hidden_from_recall"])
        self.assertNotIn("text", brain.digest("a")["saved"][0])
        brain.undo(keys[1])
        self.assertEqual(places(), [True] * 7)
        self.assertNotIn("hidden_from_recall", brain.get(key))
        # An import that leaves a source out also drops its link.
        self.edit(key, links=[e for e in store.load().entries[key]["links"] if e["target"] != keys[1]])
        self.assertEqual(places(), [False] * 7)

    def test_text_of_a_deleted_source_is_hidden_until_undo(self):
        source = self.save("roof code is blue")
        for status in ("draft", "active", "deprecated"):
            text = f"The code is blue, {status}"
            key = self.propose(text)
            brain.set_status(key, "active")
            brain.set_status(key, status)

            def answers():
                return json.dumps([
                    brain.get(key), brain.get(key, 1), brain.history(key), brain.list_recent(), brain.recall("code"),
                    brain.search_memories(), brain.digest("a")["saved"], brain.review_stale(), brain.connections(source)])
            before = answers()
            self.assertIn(text, before)
            brain.delete_memory(source)
            commits = self.github.commits
            with patch.object(brain, "connections"):
                brain.connections.return_value = []
                self.assertNotIn(text, answers())
            self.assertEqual(self.github.commits, commits)
            self.assertEqual(store.load().entries[key]["text"], text)
            self.assertIn("outdated", brain.get(key)["hidden_from_recall"])
            # The answer to a change must not hand the text back either.
            replies = [brain.append(key, "more"), brain.undo(key), brain.update(key, tags=["x"]), brain.undo(key),
                       brain.move_task(key, "todo"), brain.undo(key), brain.set_status(key, status), brain.forget(key),
                       brain.list_recent(in_trash=True), brain.history(key), brain.undo(key)]
            self.assertNotIn(text, json.dumps(replies))
            brain.undo(source)
            self.assertEqual(brain.get(key)["text"], text)
            brain.forget(key)

    def refused_without_text(self, tag, change):
        source = self.save("zebra source")
        key = self.propose("zebra summary")
        brain.set_status(key, "active")
        brain.update(key, tags=[tag])
        brain.forget(source)
        commits = self.github.commits
        with self.assertRaisesRegex(ValueError, "Text hidden") as caught:
            change(key)
        self.assertNotIn("zebra", str(caught.exception))
        self.assertEqual(self.github.commits, commits)
        brain.undo(source)
        self.assertIn("zebra summary", change(key)["text"])

    def test_resolving_a_decision_does_not_return_hidden_text(self):
        self.refused_without_text("decision", lambda key: decisions.resolve_decision(key, "right"))

    def test_stopping_an_instruction_does_not_return_hidden_text(self):
        self.refused_without_text("standing", lambda key: decisions.set_standing_instruction(key, "stop"))

    def test_edited_source_takes_a_digest_out_until_it_is_made_again(self):
        source = self.save("roof is red")
        key = self.propose("The roof is red")
        brain.set_status(key, "active")
        found = lambda: {r["id"] for r in brain.recall("roof")["results"]}
        self.assertEqual(found(), {source, key})
        brain.update(source, "roof is green")
        self.assertEqual(found(), {source})
        listed = next(r for r in brain.list_recent() if r["id"] == key)
        for row in (brain.get(key), listed, brain.review_stale()["items"][0]):
            self.assertEqual((row["text"], row["hidden_from_recall"]),
                             ("The roof is red", "outdated digest, a source changed"))
        again = self.propose("The roof is green")
        brain.set_status(again, "active")
        brain.link(again, key, "supersedes")
        self.assertEqual(found(), {source, again})
        self.assertTrue(brain.delete_memory(key))
        # The user can also decide that the summary still holds.
        brain.update(source, "roof is dark green")
        self.assertEqual(found(), {source})
        brain.keep(again, brain.get(again)["revision"])
        self.assertEqual(found(), {source, again})

    def test_drafts_are_no_sources(self):
        kept = self.save("The API uses PostgreSQL for storage")
        draft = self.save("PostgreSQL storage for the API", tags=["auto-capture"])
        brain.set_status(draft, "draft")
        found = brain.digest("a")
        self.assertEqual([s["id"] for s in found["sources"]], [kept])
        with self.assertRaisesRegex(ValueError, "is a draft"):
            brain.save_digest("a", "sum", found["start"], found["end"], [brain.Source(id=draft, revision=2)])
        self.assertEqual(brain.suggest_links("a")["suggestions"], [])
        brain.set_status(draft, "active")
        self.assertEqual(len(brain.digest("a")["sources"]), 2)
        self.assertEqual(len(brain.suggest_links("a")["suggestions"]), 1)

    def test_sources_of_a_digest_cannot_be_exchanged(self):
        one, two = self.save("one"), self.save("two")
        key = self.propose(only=[one])
        for status in ("draft", "active"):
            brain.set_status(key, status)
            brain.link(key, one, "relates_to")
            for change in (lambda: brain.link(key, two, "drawn_from"), lambda: brain.unlink(key, one),
                           lambda: brain.unlink(one, key, "drawn_from")):
                with self.assertRaisesRegex(ValueError, "cannot be changed"):
                    change()
            self.assertEqual(brain.unlink(key, one, "relates_to"), dict(removed=1))
        brain.link(two, one, "drawn_from")
        self.assertEqual(brain.unlink(two, one), dict(removed=1))

    def test_rollback_leaves_hidden_digests_out(self):
        note, gone = self.save("fact"), self.save("private plan")
        plain = self.propose("confirmed", only=[note])
        brain.set_status(plain, "active")
        brain.set_status(self.propose("about the private plan"), "active")
        self.propose("proposal")
        brain.set_status(self.propose("rejected"), "deprecated")
        brain.forget(gone)
        brain.append(note, "edited")
        self.assertIn("a source changed", brain.get(plain)["hidden_from_recall"])
        self.assertEqual(store.rollback()["digests_left_out"], 3)
        result = store.rollback(apply=True)
        self.assertEqual((result["memories"], result["deprecated_active_again"]), (2, 0))
        self.assertEqual({r["text"].split("\n")[0] for r in brain.search_memories()}, {"fact", "confirmed"})
        for text in ("proposal", "about the private plan"):
            self.assertIn(text, self.github.files[store.ROLLBACK_BACKUP])

    def test_ordinary_drafts_stay_in_recall(self):
        brain.set_status(self.save("roof idea"), "draft")
        self.assertEqual(len(brain.recall("roof")["results"]), 1)

    def test_source_changes_are_reported(self):
        keys = [self.save(f"fact {i}") for i in range(5)]
        key = self.propose()
        changes = lambda: {c["id"]: c["change"] for c in brain.digest("a")["saved"][0]["source_changes"]}
        # A proposal reports them too.
        brain.append(keys[0], "more")
        self.assertEqual(changes(), {keys[0]: "changed"})
        brain.undo(keys[0])
        brain.set_status(key, "active")
        brain.link(keys[0], keys[1])
        brain.move_task(keys[0], "done")
        self.assertEqual(changes(), {})
        brain.append(keys[1], "more")
        brain.forget(keys[2])
        brain.update(keys[3], project="b")
        brain.set_status(keys[4], "deprecated")
        expected = {keys[1]: "changed", keys[2]: "trashed", keys[3]: "moved", keys[4]: "changed"}
        self.assertEqual(changes(), expected)
        brain.undo(keys[1])
        brain.undo(keys[2])
        self.assertEqual(changes(), {keys[3]: "moved", keys[4]: "changed"})
        self.assertIn("sources_changed", brain.review_stale("a")["items"][0]["reasons"])

    def test_source_changed_while_saving(self):
        source = self.save("fact")
        self.github.before_commit = lambda: brain.append(source, "newer")
        with self.assertRaisesRegex(ValueError, "Call digest again"):
            self.propose()

    def test_versions(self):
        self.save("fact", tags=["x"])
        first = self.propose("first")
        self.propose("tagged", tag="x")
        brain.set_status(first, "active")
        second = self.propose("second")
        self.assertEqual([s["id"] for s in brain.digest("a")["saved"]], [second, first])
        self.assertEqual([s["text"] for s in brain.digest("a", "x")["saved"]], ["tagged"])
        brain.set_status(second, "active")
        brain.link(second, first, "supersedes")
        self.assertEqual([s["id"] for s in brain.digest("a")["saved"]], [second])

    @patch.object(digest, "BURST_NOTES", 1000)
    def test_largest_digest_fits_the_storage_rules(self):
        rows = [self.save(f"note {i}", tags=["t" * 128]) for i in range(digest.MAX_SOURCES)]
        key = self.propose(tag="t" * 128)
        row = store.load().entries[key]
        self.assertEqual(len(row["links"]), len(rows))
        self.assertIsNone(portability.note_problem(row))

    def test_original_format(self):
        self.legacy("one")
        found = brain.digest("a", start="2026-01-01", end="2026-01-03")
        self.assertEqual(len(found["sources"]), 1)
        with self.assertRaisesRegex(ValueError, "migrate"):
            brain.save_digest("a", "sum", found["start"], found["end"], [brain.Source(id=f"{0:032x}", revision=1)])
        with self.assertRaisesRegex(ValueError, "migrate"):
            brain.keep(f"{0:032x}", 1)


class HiddenEverywhereTest(DigestCase):
    """Runs every command against a hidden digest. A new tool fails here until someone decides what it may show."""

    WRITES = {"claim_task", "draft_handoff", "settle_held", "purge", "retention", "set_project", "set_repeat", "finish_occurrence", "bulk_edit", "undo_bulk", "save_memory", "update_memory", "delete_memory", "remember", "append", "update", "set_status", "forget",
              "undo", "link", "unlink", "resolve", "move_task", "save_digest", "keep",
              "record_decision", "resolve_decision", "add_standing_instruction", "set_standing_instruction"}
    # A backup holds everything on purpose. The others read local files, another service or only record a vote.
    FILES = {"identity", "completions", "help_json", "export", "import", "rollback", "obsidian", "notion", "notion_pages", "vault", "calendar",
             "check_cache", "check_backup", "disk", "drill", "remote", "profile", "profile_add", "model_export", "model_check", "model_import", "compare_models", "model_rerank",
             "sources", "chats", "mail", "mailbox", "github_capture", "save_page", "vote", "walkthrough", "feed", "phone_form", "phone_import", "phone_shortcut",
             # test_handoff looks at when it gives its text.
             "get_handoff",
             # test_team looks at what its preview of a removal names.
             "team",
             # It asks in a terminal before it writes. Its lists are for the user and mark a digest that is hidden from recall, see test_evidence.
             "evidence",
             "share", "unshare", "phone_copy"}
    MARKED = {"get", "history", "list_recent", "list_page"}

    def output(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as problems:
            code = cli.main([*argv, "--json"])
        self.assertTrue(code == 0 or argv[0] == "explore_memory" and "--id" in argv, problems.getvalue())
        return out.getvalue() + problems.getvalue()

    def test_every_command(self):
        source = self.save("zebra source")
        parser = cli.build_parser(asyncio.run(brain.server.list_tools()))
        commands = set(parser._subparsers._group_actions[0].choices)
        text = "zebra summary"
        key = self.propose(text)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        events = Path(folder.name, "events.ics")
        events.write_text("BEGIN:VCALENDAR\nEND:VCALENDAR\n")
        brain.update(key, tags=["capsule:core", "capsule-slot:identity", "decision", "standing"],
                     when=brain.today())
        reads = dict(
            get=[[key], [key, "--revision", "1"]], history=[[key]], list_recent=[[]], list_page=[[]],
            recall=[["zebra"], ["source", "--hops", "2"]], search_memories=[["--query", "zebra"], []],
            explore_memory=[["--query", "zebra"], [], ["--id", key]], connections=[[source]], list_projects=[[]],
            blocked_tasks=[[]], issue_work=[["a/b", "5"]], check_notes=[[]], check_links=[[]], list_tags=[[]], rename_tag=[["capsules", "b"]],
            find_memories=[["zebra"], ["status:draft"]],
            move_project=[["a", "b"]],
            brief=[[]], get_prompt_capsule=[["core"]], digest=[["a"]], review_stale=[[]], suggest_links=[["a"]], proposed_links=[["a"]],
            list_decisions=[[], ["--state", "all"]], calibration=[[]], standing_instructions=[["a"]],
            activity=[[]], branch=[[]], cleanup=[["tag notes for review"]], subscribe=[["a"]], versions=[[str(events.parent)]], recalled=[[]], privacy_scan=[[]], votes=[[]], report=[["compare", "--project", "a", "--from", "2026-01-01", "--to", "2027-01-01"], ["quality"], ["topics"], ["closeout", "--project", "a"], ["guide", "--project", "a"], ["lessons", "--among", "a", "--among", "b"], ["faq", "--project", "a"], ["compact", "--project", "a"], ["changes", "--project", "a"], ["documents", "--project", "a"], ["fixes", "--project", "a", "--query", "zebra crossing"], ["preflight", "--project", "a", "--query", "zebra"], ["reviews", "--project", "a", "--repo", "acme/tools", "--pull", "1", "--pull", "2"]], vote_preview=[["zebra"]],
            suggest_merges=[["a"]], review_held=[[]], proposals=[[]], settings=[[]], outbox=[[]], watch=[[]], calendar_import=[[str(events)]])
        self.assertEqual(commands - self.WRITES - self.FILES, set(reads))

        def shown():
            found = {name for name, calls in reads.items() for argv in calls if text in self.output(name, *argv)}
            on = brain.today()
            rows = [*reminders.due_notes(), *dashboard.load(
                dict(query="", mode="keyword", tag="", project=""))["agenda"]["upcoming"]]
            return found | ({"reminders or agenda"} if any(r["due"] == on and r["id"] == key for r in rows) else set())

        # digest is where a proposal is read, with confirmed false. list_recent and list_page leave it out.
        self.assertEqual(shown(), {"get", "history", "digest"})
        self.assertIn('"confirmed": false', self.output("digest", "a"))
        brain.set_status(key, "canonical")
        usual = shown()
        self.assertLessEqual({"recall", "search_memories", "explore_memory", "brief", "get_prompt_capsule",
                              "connections", "reminders or agenda"}, usual)
        for name in self.MARKED:
            self.assertNotIn("hidden_from_recall", self.output(name, *reads[name][0]))
        brain.forget(source)
        reads["connections"] = [[key]]
        self.assertEqual(shown(), set())
        for name in self.MARKED:
            for argv in reads[name]:
                self.assertIn("hidden_from_recall", self.output(name, *argv))
        self.assertIn("sources_changed", self.output("review_stale"))


class StaleTest(DigestCase):
    def reasons(self, project="a"):
        return {i.get("text"): i["reasons"] for i in brain.review_stale(project, 50)["items"]}

    def test_reasons(self):
        past = (date.today() - timedelta(days=1)).isoformat()
        self.save("fresh, for now")
        self.save("plain", days=100)
        self.save("lease", valid_until=past)
        self.save("The office is closed for now", days=40)
        self.save("현재 담당자는 민지다", days=40)
        self.save("old", days=400)
        self.edit(self.save("idea", days=40), status="draft")
        self.edit(self.save("finished", days=400, task=True), task="done")
        self.save("elsewhere", "b", days=400)
        self.assertEqual(self.reasons(), {
            "lease": ["expired"], "The office is closed for now": ["temporary_wording"],
            "현재 담당자는 민지다": ["temporary_wording"], "old": ["unchanged_for_a_year"],
            "idea": ["unconfirmed_draft"]})
        self.assertEqual(brain.review_stale("a", 2)["omitted"], 3)
        self.assertEqual(set(self.reasons("b")), {"elsewhere"})

    def test_the_given_volatility_sets_when_a_note_is_stale(self):
        for text, given, days in (("birthday", "durable", 2000), ("currently lives here", "durable", 40),
                                  ("phone plan", "state", 179), ("old plan", "state", 180),
                                  ("fresh price", "volatile", 29), ("price", "volatile", 30), ("odd", "other", 400)):
            self.edit(self.save(text, days=days), tags=["volatility:" + given])
        self.assertEqual(self.reasons(), {"old plan": ["may_have_changed"], "price": ["may_have_changed"],
                                          "odd": ["unchanged_for_a_year"]})

    CLEAR = ("The price of the oak door is $90", "The lift pass costs 45 euros", "한라봉 가격은 3만원", "환율은 1,350원", "The current version is 3.2",
             "We use version 3 of the parser", "지금 버전은 3.12", "파서는 3 버전을 쓰고 있다", "My phone plan has 20 GB", "통신 요금제는 20기가",
             "She works at Acme", "I live in Busan", "민지는 부산에 살고 있다",
             "Rent for the studio is 1,200 euros a month", "The pool is $9 per person", "Diesel is 1.61 euros", "The server runs Ubuntu 22.04", "We are on Node 20 in production", "My sister works at the airport",
             "주차료는 월 8만원", "지하철 요금은 1,550원", "서버는 우분투 22.04를 쓴다", "누나는 대전에 산다", "동생은 카페에서 일한다",
             "I am employed at Vandelay", "My role at Hooli is tester",
             "We plan to sell the car", "My brother is planning to study law", "지금 모비스에서 일하고 있어")
    ORDINARY = (
        "Lunch with Kim cost $40", "I paid $90 for the door", "The price was $90 in May", "Never pay more than $40, the price is $30 at most", "Buy it when the price is $40",
        "Prices are shown as $1,234.50 in the format of the shop", "The maximum price is $500", "Set the test price is $1", "Our budget for the trip is $900",
        "점심값 3만원 냈다", "가격은 5만원 이하로", "가격이 5만원이면 산다", "목표 가격은 3만원", "문 가격은 3만원이었다", "예산은 30만원",
        "Since version 3 the flag is the default", "The bug is fixed in version 5.2", "The plugin requires version 3 or later", "버전 3부터 기본값이다", "3 버전에서 해결했다",
        "This works for PDF files", "The trick works at night", "The config lives in Git", "The worker is subscribed to the topic", "Insurance plan covers glass",
        "Kim prefers morning meetings", "Meeting rooms need a badge", "회의는 30분 안에 끝낸다", "회의실은 3층", "약속은 지킨다", "We decided to use Postgres in the meeting",
        "My favourite price range is $20 to $30", "A wrong deploy costs $1,000 per minute", "A typo here costs $200 to reprint", "We use v2.1 tags for releases",
        "가격이 100원 단위라서 반올림한다", "값이 0원인 행은 무시한다", "기본값은 100원이다", "요금제는 무제한이 편하다", "학교에 다니고 있을 적 이야기",
        "The fine for speeding costs $150", "The hero of the novel is a baker.\nHe lives in Paris", "In the comic she lives in Gotham", "A missed appointment costs 30 euros", "Losing the key costs $80", "We use version 2 of the GPL", "A divorce costs $9,000",
        "Exam question: a pen costs $2, how much are five?", "My dream: I live in Lisbon", "In this photo from 1962 he works at Ford", "The game of a day costs $0", "The invoice is $320", "We are on Bus 14 now", "Rent was 900 euros a month",
        "과속 벌금은 6만원", "소설 주인공은 파리에 살고 있다", "연체료는 100원", "영화 속 형사는 부산에 살고 있다", "라이선스는 GPL 3 버전을 쓴다", "쿠폰 값은 0원이다", "작년 요금은 9천원", "북극곰은 북극에 살고 있다",
        "Nginx lives in Docker", "I plan to retire in 2040", "I plan to retire next year", "I plan to move in five years", "We have a deadline. The linter runs in CI", "We plan to launch on March 3", "We have a deadline, so the linter runs in CI", "We have a meeting on how we hire", "이 노선은 2030년에 개통할 예정이다", "레시피를 두 배로 할 계획이다", "지금 서버에서 일하고 있는 프로세스", "Grafana works at Layer 7", "Monday works for Lee", "This works for Linux", "The trick employed here is a cache", "Self-employed people pay quarterly",
        "The backup job at midnight copies files", "Give the admin role at Project level", "Lesson plans to print", "Her role at lunch is cashier", "I have a meeting template in the wiki", "We have a meeting on Mondays",
        "Deadline rules of the tax office", "The deadline is Friday for each report", "직장 예절 안내", "재직 증명은 포털에서 뗀다", "근무 중에는 휴대폰을 끈다", "주말 계획", "가을 계획이다", "서울 계획", "면접이 잡혀 있지 않다", "약속이 잡혀 있는 날은 일찍 나간다", "We have a meeting at 9:30", "일에는 마감이 있다", "금요일마다 회의가 있다", "회의가 있으면 알려 준다",
        "Robin's birthday is 3 May", "민지 생일은 5월 3일", "Use tabs, not spaces", "커피는 설탕 없이", "The door code is behind the clock")

    def test_words_that_say_something_of_now_come_to_the_list(self):
        for text in self.CLEAR:
            self.save(text, days=181)
        self.save("The night ferry costs $40", days=29)
        self.save("We use version 4 of the parser", days=179)
        for text in self.ORDINARY:
            self.save(text, days=300)
        # What the user said, an end date and other kinds of notes are judged in their own way.
        self.edit(self.save("The lifetime ticket costs $900", days=300), tags=["volatility:durable"])
        self.edit(self.save("The day ticket costs $9", days=300), valid_until="2999-01-01")
        self.save("Look up what the ladder costs $40", days=300, task=True)
        before = dict(store.load().entries)
        self.assertEqual(self.reasons(), {t: ["likely_to_change"] for t in self.CLEAR})
        self.assertEqual(store.load().entries, before)

    def test_the_sentences_written_before_the_words(self):
        for kind, half, least in (("stale", "work", 19), ("stale", "measured", 13), ("more", "work", 8), ("more", "measured", 9), ("later", "work", 7), ("later", "measured", 5)):
            right, _, wrong, _ = sentences.result(kind, half)
            self.assertGreaterEqual(right, least)
            self.assertEqual(wrong, 0)

    def test_a_long_note_takes_no_time(self):
        for text in ("the rent ", "The a ", "$1 ", "누나는 ", "서버는 1", "my sister ", "ticket ", "a", "가", " ", "in the ",
                     "Jun ", "Jun works at A ", "my friend Jun ", "I have a ", "The deadline with ", "내일 ", "I have a meeting\n"):
            with self.subTest(text):
                start = time.process_time()
                digest.said_of_now((text * digest.SCANNED)[:digest.SCANNED], "2026-06-01")
                self.assertLess(time.process_time() - start, 0.2)

    def test_a_meeting_is_over_after_its_day(self):
        day = lambda ago: (date.today() - timedelta(days=ago)).isoformat()
        past = (f"Meeting with Kim on {day(20)} at 3pm", f"치과 약속은 {day(20)}", f"회의: {day(20)} 오후 3시, 2층", f"The deadline for the form is {day(20)}", f"{day(20)} 오후 3시 민지 면담", f"Interview at Globex on {day(20)}", f"Call with the architect on {day(20)}", f"면접은 {day(20)} 오후 2시")
        other = (f"In the interview on {day(20)} we learned a lot", f"Meeting with Kim on {day(-5)}", f"In the meeting on {day(20)} we agreed on red", f"Meeting notes of {day(20)}", f"{day(20)} 회의에서 빨강으로 정했다",
                 f"Meeting with Kim on {day(20)} or {day(15)}", f"Meeting with Kim on {day(60)}", f"The roof was new on {day(20)}", f"The meeting point is the gate on {day(20)}", f"회의 자료는 {day(20)} 폴더에 있다", "Meeting every Monday", "The meeting is soon")
        for text in (*past, *other):
            self.save(text, days=50)
        # Somebody looked at this one after the day.
        self.edit(self.save(f"Meeting with Lee on {day(45)}", days=80), updated_at=(datetime.now(timezone.utc) - timedelta(days=35)).isoformat())
        self.edit(self.save(f"Meeting with Lim on {day(20)}", days=50), due=day(20), tags=["when:event"])
        self.assertEqual(self.reasons(), {t: ["likely_to_change"] for t in past})

    def test_a_meeting_ahead_without_a_day_is_over_after_a_month(self):
        day = lambda ago: (date.today() - timedelta(days=ago)).isoformat()
        texts = ("I have a dentist appointment", "We have a meeting with the bank coming up", "내일 교수님과 상담이 있어")
        for text in texts:
            self.save(text, days=31)
            self.save(text + " (new)", days=29)
        # A meeting that comes again is never over.
        for text in ("월요일 회의가 있다", "월요일 아침에 주간 회의가 있다", "금요일에 격주 회의가 있어요", "화요일에는 팀 회의가 있다", "We have a recurring meeting", "We have a biweekly meeting with ops",
                     "We have a meeting twice a month", "We have a meeting for the last Friday of the month"):
            self.save(text, days=75)
        # A day that has not come yet keeps the note, and so does a note changed after the day.
        self.save(f"I have an interview with Ada on {day(-40)}", days=50)
        self.edit(self.save("I have a meeting with Bo", days=90), updated_at=(datetime.now(timezone.utc) - timedelta(days=40)).isoformat())
        listed = [i["text"] for i in brain.review_stale("a", 50)["items"] if "likely_to_change" in i["reasons"]]
        self.assertEqual(sorted(listed), sorted(texts))

    def test_a_broken_date_does_not_stop_the_list(self):
        import dashboard
        import weekly

        good, old = self.save("The lift pass costs $45", days=60), "2026-01-05T12:00:00+00:00"
        far = "9999-12-31T23:59:59+00:00"
        broken = [("Meeting with Kim on 2026-06-05", dict(created_at=made, updated_at=old)) for made in ("garbage", "", far, "9999-06-01T00:00:00+00:00", "0001-01-01T00:00:00+00:00")]
        broken += [("Meeting with Kim tomorrow", dict(created_at="0001-01-01T00:00:00+00:00")), ("Call Lee tomorrow", dict(created_at="garbage", updated_at=old))]
        broken += [("Meeting with Kim on 2026-06-05", dict(created_at=old, updated_at=changed)) for changed in ("garbage", "", far, "0001-01-01T00:00:00+00:00", "9999-06-01T00:00:00+00:00")]
        with patch.object(brain, "today", lambda: "2027-01-01"):
            self.edit(good, created_at=old)
            for i, (text, fields) in enumerate(broken):
                key = self.save(f"{text}\nNumber {i}")
                self.edit(key, **fields)
                with self.subTest(fields=fields):
                    page = dashboard.load(dict(query="", project="", tag="", mode="keyword"))
                    for rows in (brain.review_stale("a")["items"], page["review"]):
                        found = {r["id"]: r["reasons"] for r in rows}
                        self.assertEqual(found.pop(good), ["likely_to_change"])
                        # An empty updated_at is that of a note nobody changed, so its readable first day counts.
                        self.assertEqual("likely_to_change" in found.get(key, []), fields.get("updated_at") == "")
                    brain.recall("Kim", project="a")
                    dashboard.receipt(key)
                    weekly.week(store.load(), "a")
                brain.forget(key)
            # The day of the text counts from the readable day of the note. The other reasons need no such day.
            self.edit(self.save("Lease\nMeeting with Kim on 2026-06-05"), created_at="garbage", updated_at="2025-06-05T12:00:00+00:00", valid_until="2026-01-01")
            self.assertIn(["expired", "unchanged_for_a_year"], [i["reasons"] for i in brain.review_stale("a")["items"]])
            # Without a created_at, or with one that is no text, the file is no note at all.
            for made in (None, 5):
                self.edit(self.save(f"Meeting with Kim on 2026-06-05, {made}"), created_at=made)
            path = store.entry_path(self.save("Meeting with Kim on 2026-06-05, without a day"))
            row = json.loads(self.github.files[path])
            del row["created_at"]
            self.github.files[path] = store.dump(row)
            self.github.commits += 1
            self.assertEqual(len(brain.review_stale("a")["items"]), 2)

    def test_recall_marks_whatever_the_list_names(self):
        day = lambda ago: (date.today() - timedelta(days=ago)).isoformat()
        keys = [self.save(text, days=181) for text in (*self.CLEAR, f"Meeting with Kim on {day(20)}", f"{day(20)} 오후 3시 민지 면담")]
        listed = {i["id"]: i["reasons"] for i in brain.review_stale("a", 50)["items"]}
        self.assertEqual(set(listed), set(keys))
        for key in keys:
            [found] = [r for r in brain.recall(key, project="a")["results"] if r["id"] == key]
            self.assertEqual(found["may_be_outdated"], listed[key])

    def test_a_kept_guess_does_not_come_back(self):
        key = self.save("The lift pass costs $45", days=60)
        age = lambda days: self.edit(key, updated_at=(datetime.now(timezone.utc) - timedelta(days=days)).isoformat())
        self.assertEqual(len(self.reasons()), 1)
        brain.keep(key, brain.review_stale("a")["items"][0]["revision"])
        self.assertEqual(self.reasons(), {})
        age(200)
        self.assertEqual(self.reasons(), {})
        # A year is long enough to ask again, as for every note.
        age(400)
        self.assertEqual(self.reasons(), {"The lift pass costs $45": ["unchanged_for_a_year"]})
        age(200)
        brain.update(key, content="The lift pass costs $50")
        age(60)
        self.assertEqual(self.reasons(), {"The lift pass costs $50": ["likely_to_change"]})

    def test_a_kept_guess_outlives_undo_the_trash_and_the_history(self):
        def kept():
            key = self.save("The lift pass costs $45", days=60)
            brain.keep(key, brain.review_stale("a")["items"][0]["revision"])
            return key

        def still(key):
            self.edit(key, updated_at=(datetime.now(timezone.utc) - timedelta(days=60)).isoformat())
            found = key not in {i["id"] for i in brain.review_stale("a")["items"]}
            brain.forget(key)
            return found

        key = kept()
        brain.update(key, tags=["travel"])
        brain.undo(key)
        self.assertTrue(still(key), "a tag change that was taken back")
        key = kept()
        brain.forget(key)
        brain.undo(key)
        self.assertTrue(still(key), "the trash and back")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        environment = patch.dict(os.environ, HOME=home.name)
        environment.start()
        self.addCleanup(environment.stop)
        store.versions_file().parent.mkdir()
        store.versions_file().write_text('{"kept": 10}')
        key = kept()
        for n in range(12):
            brain.update(key, tags=[f"t{n}"])
        self.assertTrue(still(key), "more changes than versions")
        # Kept by an older version, which left only its history.
        key = kept()
        stored = json.loads(self.github.files[store.entry_path(key)])
        del stored["kept_as"]
        self.github.files[store.entry_path(key)] = store.dump(stored)
        self.github.commits += 1
        brain.update(key, tags=["travel"])
        brain.undo(key)
        self.assertTrue(still(key), "kept before this version")
        key = kept()
        self.assertNotIn("kept_as", brain.get(key))
        brain.undo(key)
        self.assertFalse(still(key), "the keep itself was taken back")

    def test_an_export_keeps_the_mark_of_a_kept_note_and_a_file_brings_none_of_its_own(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        kept, changed, forged = (self.save(f"The lift pass costs ${n}", days=60) for n in (45, 50, 55))
        for key in (kept, changed):
            brain.keep(key, brain.get(key)["revision"])
        brain.update(changed, content="The lift pass costs $51")
        # A mark that no keep in the history stands behind.
        self.edit(forged, kept_as=digest.text_mark("The lift pass costs $55"))
        file = Path(folder.name) / "export.json"
        portability.export_notes(file)
        self.github.files = {}
        self.github.commits += 1
        brain.remember("a new repository", "b")
        report = portability.import_notes(file, True)
        self.assertNotIn("unknown field", str(report))
        rows = {r["text"]: r for r in store.load().entries.values()}
        self.assertEqual([rows[f"The lift pass costs ${n}"].get("kept_as") for n in (45, 51, 55)],
                         [digest.text_mark("The lift pass costs $45"), None, None])

    def test_a_proposed_keep_counts_only_for_the_words_that_it_saw(self):
        key = self.save("The lift pass costs $45", days=60)
        before = store.load().entries[key]
        proposed = store.revise(before, "keep", **digest.keep_fields(None, before, "2027-01-01"))
        now = store.revise(before, "update", text="The lift pass costs $50")
        self.assertEqual(proposals.replay(before, proposed, now), (None, "its text changed too"))
        self.assertEqual(proposals.differences(before, proposed), "This note is marked to stay as it is.")
        self.assertNotIn("kept_as", store.revise(proposed, "update", text="other"))

    def test_the_mark_of_a_kept_note_never_reads_as_a_card_number(self):
        texts = ["The lift pass costs $368", *(f"The lift pass costs ${n}" for n in range(5000))]
        self.assertEqual([t for t in texts if guard.find(digest.text_mark(t))], [])
        key = self.save(texts[0], days=60)
        brain.keep(key, brain.get(key)["revision"])
        brain.update(key, tags=["travel"])

    def test_keep_update_and_retire(self):
        past = (date.today() - timedelta(days=1)).isoformat()
        keys = [self.save(t, days=400) for t in ("one", "two", "three")]
        lease = self.save("lease", valid_until=past)
        with self.assertRaisesRegex(ValueError, "changed elsewhere"):
            brain.keep(keys[0], 9)
        brain.keep(keys[0], 1)
        brain.update(keys[1], "two, checked")
        brain.set_status(keys[2], "deprecated")
        self.assertNotIn("valid_until", brain.keep(lease, 1))
        self.assertEqual(self.reasons(), {})
        self.assertEqual(brain.history(keys[0])[0]["action"], "keep")
        brain.undo(keys[0])
        with self.assertRaisesRegex(ValueError, "Only a memory in use"):
            brain.keep(keys[2], 2)

    def test_no_report_of_an_import_shows_a_withheld_digest(self):
        source = self.save("roof is fixed")
        key = self.propose("Summary of the private plan")
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "notes.json")
            portability.export_notes(file)
            self.github.files = {k: v for k, v in self.github.files.items() if key not in k and source not in k}
            self.github.commits += 1
            self.assertIn("private plan", str(portability.import_notes(file)))
            portability.import_notes(file, apply=True)
            self.assertIn("private plan", str(portability.rollback_import(file)))
            brain.forget(source)
            for report in (portability.import_notes(file), portability.rollback_import(file)):
                self.assertNotIn("private plan", str(report))
                self.assertIn("Text hidden", str(report))

    def test_only_the_user_confirms_a_digest(self):
        self.save("roof is fixed")
        key = self.propose()
        call = lambda name, **given: asyncio.run(brain.server.call_tool(name, given))
        call("update", id=key, tags=["standing"])
        for name, given in (("set_status", dict(status="active")), ("set_status", dict(status="canonical")),
                            ("set_standing_instruction", dict(action="resume"))):
            with self.assertRaisesRegex(Exception, "Only the user can confirm this digest"):
                call(name, id=key, **given)
        # It stays a proposal, also after a client retired it.
        call("set_status", id=key, status="deprecated")
        with self.assertRaisesRegex(Exception, "Only the user can confirm"):
            call("set_status", id=key, status="active")
        # Also when no kept version shows that it was a draft, and through the HTTP API.
        for n in range(store.VERSIONS_KEPT + 1):
            call("update", id=key, tags=["standing", f"n{n}"])
        self.assertNotIn("draft", [h["before"]["status"] for h in store.load().entries[key]["history"]])
        with self.assertRaisesRegex(Exception, "Only the user can confirm"):
            call("set_status", id=key, status="canonical")
        from starlette.testclient import TestClient
        import http_api
        with TestClient(http_api.create_app("s" * 32, "127.0.0.1:1"), base_url="http://127.0.0.1:1") as http:
            answer = http.post("/status", json=dict(id=key, status="active"), headers={"Authorization": "Bearer " + "s" * 32})
        self.assertIn("Only the user can confirm", answer.text)
        self.assertEqual(answer.status_code, 400)
        self.assertNotIn(key, [r["id"] for r in brain.recall("roof")["results"]])
        brain.set_status(key, "active")
        brain.set_status(key, "draft")
        with self.assertRaisesRegex(Exception, "Only the user can confirm"):
            call("undo", id=key)
        # One that the user confirmed, here on the command line, can be retired and come back.
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["set_status", key, "active"]), 0)
        call("set_status", id=key, status="deprecated")
        call("set_status", id=key, status="active")

    def test_keep_settles_a_digest(self):
        keys = [self.save(f"fact {i}") for i in range(3)]
        key = self.propose()
        with self.assertRaisesRegex(ValueError, "confirmed by the user"):
            brain.keep(key, 1)
        brain.set_status(key, "active")
        brain.append(keys[0], "more")
        brain.update(keys[2], project="b")
        brain.forget(keys[1])
        item = brain.review_stale("a")["items"][0]
        self.assertEqual({c["change"] for c in item["source_changes"]}, {"changed", "trashed", "moved"})
        with self.assertRaisesRegex(ValueError, "in the trash"):
            brain.keep(key, item["revision"])
        self.assertEqual(brain.review_stale("a")["items"][0]["reasons"], ["sources_changed"])
        brain.undo(keys[1])
        row = brain.keep(key, item["revision"])
        self.assertEqual({e["target"] for e in row["links"]}, set(keys))
        self.assertEqual(self.reasons(), {})
        brain.append(keys[0], "again")
        self.assertEqual(brain.review_stale("a")["items"][0]["source_changes"], [dict(id=keys[0], change="changed")])


class CitationTest(DigestCase):
    def note(self, key, source, kind="Unsupported", note="", claim="The roof is done."):
        return dashboard.annotate(dict(id=key, claim=claim, source=source, kind=kind, note=note))

    def test_notes_on_citations(self):
        source, other = self.save("The roof is half done"), self.save("Paint is blue")
        key = self.propose("The roof is done.\nPaint is blue.")
        brain.set_status(key, "active")
        brain.update(source, "The roof is finished now")
        found = {s["id"]: s for s in dashboard.detail(key)["digest"]["sources"]}
        self.assertEqual((found[source]["text"], found[source]["exact"], found[source]["change"]),
                         ("The roof is half done", True, "changed"))
        self.assertEqual(found[other]["change"], None)
        self.assertTrue(self.note(key, source)["changed"])
        with patch.object(brain, "today", lambda: "2999-01-01"):
            self.assertFalse(self.note(key, source)["changed"])
        self.assertIn("unsupported_evidence", self.reasons()["The roof is done."])
        for wrong in (dict(source="0" * 32), dict(claim="Never said"), dict(kind="Correction"), dict(kind="Other"),
                      dict(kind="Correction", note=SECRET)):
            with self.subTest(wrong), self.assertRaises(ValueError):
                self.note(key, **{"source": source, **wrong})
        # The user looked again, so it leaves the review.
        brain.keep(key, store.load().entries[key]["revision"])
        self.assertEqual(self.reasons(), {})
        self.note(key, other, "Correction", "Paint is green", "Paint is blue.")
        # The client that writes the next summary reads the correction.
        self.assertIn("Paint is green", str(brain.digest("a")["saved"]))
        # A new summary keeps its own text, and the notes on the old one stay in sight.
        new = self.propose("A new summary")
        shown = dashboard.detail(new)["digest"]
        self.assertEqual((shown["notes"], [a["kind"] for a in shown["earlier"]]), ([], ["Unsupported", "Checked", "Correction"]))
        brain.forget(source)
        gone = {s["id"]: s for s in dashboard.detail(key)["digest"]["sources"]}[source]
        self.assertEqual(gone, dict(id=source, change="trashed"))
        with self.assertRaisesRegex(ValueError, "Text hidden"):
            self.note(key, source)
        self.assertEqual(dashboard.detail(new)["digest"]["earlier"], [])

    def reasons(self):
        return {r["text"].split("\n")[0]: r["reasons"] for r in brain.review_stale("a")["items"]}


class SuggestionTest(DigestCase):
    def test_a_text_is_looked_through_once_for_the_list_of_old_notes(self):
        self.addCleanup(digest.said_of_now.cache_clear)
        rows = [dict(self.row(i), text=text) for i, text in enumerate(("Nothing of now in this one", "What happened here\nOur rent is $900"))]
        snapshot = store.Snapshot("user/notes", "main", "0", 2, {}, {r["id"]: r for r in rows})
        with patch.object(digest, "may_fit", side_effect=digest.may_fit) as looked:
            first = digest.stale(snapshot, "", "2026-03-01")
            self.assertEqual([r["id"] for r, _ in first], [rows[1]["id"]])
            self.assertGreater(looked.call_count, 0)
            looked.reset_mock()
            self.assertEqual(digest.stale(snapshot, "", "2026-03-01"), first)
            self.assertEqual(looked.call_count, 0)

    def test_pairs_by_words_are_those_of_a_plain_count(self):
        pick = random.Random(3)
        rows = [dict(self.row(i), text=" ".join(f"word{pick.randrange(12)}" for _ in range(pick.randrange(9)))) for i in range(30)]
        rows[5]["links"] = [dict(target=rows[4]["id"], type="relates_to")]
        snapshot = store.Snapshot("user/notes", "main", "0", 2, {}, {r["id"]: r for r in rows})
        own, expected = [digest.words(r["text"]) for r in rows], []
        for i, a in enumerate(own):
            for j, b in enumerate(own[:i]):
                if len(a & b) > 1 and len(a & b) / len(a | b) >= 0.25 and (i, j) != (5, 4):
                    expected.append((len(a & b) / len(a | b), i, j))
        expected = [(rows[j]["id"], rows[i]["id"], round(score, 2)) for score, i, j in sorted(expected, reverse=True)]
        for limit in (None, 7):
            # Few words at once, as in a project of long notes.
            with patch.object(digest, "WORDS_AT_ONCE", 5), patch.object(digest, "marked", side_effect=digest.marked) as marked:
                found, _ = digest.suggest(snapshot, "a", limit)
            self.assertEqual([(p["source"]["id"], p["target"]["id"], p["score"]) for p in found], expected[:limit])
            self.assertEqual(marked.call_count, 2 * len(found))

    def row(self, number):
        return dict(id=f"{number:032x}", project="a", status="active", tags=[], links=[], history=[], source="", created_at="2026-01-01T00:00:00+00:00")

    def test_keyword_suggestions(self):
        one = self.save("The API uses PostgreSQL for storage")
        two = self.save("PostgreSQL storage for the API needs backups")
        self.save("The API uses PostgreSQL for storage", "b")
        self.save("Team lunch on Friday")
        commits = self.github.commits
        found = brain.suggest_links("a")
        self.assertEqual((found["mode"], found["compared"], self.github.commits), ("keyword", 3, commits))
        pair, = found["suggestions"]
        self.assertEqual({pair["source"]["id"], pair["target"]["id"]}, {one, two})
        self.assertEqual(pair["shared_words"], ["api", "postgresql", "storage"])
        self.assertTrue(brain.link(pair["source"]["id"], pair["target"]["id"], pair["type"])["created"])
        self.assertEqual(brain.suggest_links("a")["suggestions"], [])
        with self.assertRaises(ValueError):
            brain.suggest_links("")

    def test_semantic_suggestions_are_bounded_and_redacted(self):
        import numpy as np

        with patch.object(store.guard, "check"):
            for i in range(4):
                self.save(f"note {i} {SECRET}")
        with patch.object(brain, "model_state", return_value="ready"), \
                patch.object(brain, "embed", side_effect=lambda texts: np.array([[1.0, 0.0]] * len(texts))):
            found = brain.suggest_links("a", 2)
            brain.remember("alone", "empty")
            self.assertEqual(brain.suggest_links("empty")["suggestions"], [])
        self.assertEqual((found["mode"], len(found["suggestions"])), ("semantic", 2))
        self.assertNotIn("abcd1234", json.dumps(found))


class TransportTest(unittest.IsolatedAsyncioTestCase):
    async def test_tools_are_served(self):
        params = StdioServerParameters(command=sys.executable, args=["src/brain.py"],
                                       env=dict(PATH=os.environ["PATH"], BRAIN_REPO=""))
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as client:
                await client.initialize()
                tools = {t.name for t in (await client.list_tools()).tools}
                self.assertLessEqual({"digest", "save_digest", "review_stale", "keep", "suggest_links"}, tools)
                result = await client.call_tool("digest", dict(project="a"))
                self.assertIn("BRAIN_REPO", str(result.content))


if __name__ == "__main__":
    unittest.main()
