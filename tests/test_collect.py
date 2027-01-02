"""Notes of one or several chosen projects, put together for a person."""
import contextlib
import io
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import brain
import cli
import collect
import excluded
import hook
import organize
import overview
import returned
import store
from tests.test_brain import RepositoryTest


class Case(RepositoryTest):
    def report(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["report", *argv, "--json"]), code, err.getvalue())
        return json.loads(out.getvalue()) if not code else err.getvalue()

    def note(self, text, project="PLANTproject", *tags):
        return brain.remember(text, project, list(tags))["id"]

    def leave_out(self, *names):
        return patch.object(excluded, "hidden_projects", lambda snapshot, found: set(names) & set(found))


class GuideTest(Case):
    def test_an_empty_project_marks_every_section_as_missing(self):
        found = self.report("guide", "--project", "nothing")
        self.assertEqual(found["missing"], ["setup", "verification", "decisions", "open", "instructions", "notes"])
        self.assertEqual(found["guide"].count("Missing: no confirmed note."), 6)

    def test_two_setup_notes_are_both_quoted_as_they_are_and_repeat(self):
        one = self.note("Run `npm ci`\n```\nnpm run build\n```", "PLANTproject", "setup")
        self.note("Run `yarn install`", "PLANTproject", "setup")
        self.note("another project PLANTother", "other", "setup")
        first = self.report("guide", "--project", "PLANTproject", "--section", "setup")
        self.assertIn("````text\nRun `npm ci`\n```\nnpm run build\n```\n````", first["guide"])
        self.assertIn("Run `yarn install`", first["guide"])
        self.assertIn("2 notes. They can disagree", first["guide"])
        self.assertIn(f"note {one}", first["guide"])
        self.assertNotIn("PLANTother", json.dumps(first))
        self.assertEqual(first, self.report("guide", "--project", "PLANTproject", "--section", "setup"))

    def test_a_left_out_project_looks_empty(self):
        self.note("PLANTsecretive setup", "PLANTproject", "setup")
        with self.leave_out("PLANTproject"):
            found = self.report("guide", "--project", "PLANTproject")
        self.assertNotIn("PLANTsecretive", json.dumps(found))
        self.assertEqual(len(found["missing"]), 6)

    def test_the_file_is_the_preview_and_replaces_none(self):
        self.note("setup one", "PLANTproject", "setup")
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "guide.md"
            seen = self.report("guide", "--project", "PLANTproject")["seen"]
            self.assertFalse(out.exists())
            self.report("guide", "--project", "PLANTproject", "--out", str(out), "--apply", code=1)
            self.assertFalse(out.exists())
            self.assertTrue(self.report("guide", "--project", "PLANTproject", "--out", str(out), "--apply", "--seen", seen)["written"])
            self.assertIn("setup one", out.read_text())
            self.assertIn("exists", self.report("guide", "--project", "PLANTproject", "--out", str(out), "--apply", "--seen", seen, code=1))
            self.note("setup two", "PLANTproject", "setup")
            other = Path(folder) / "two.md"
            self.report("guide", "--project", "PLANTproject", "--out", str(other), "--apply", "--seen", seen, code=1)
            self.assertFalse(other.exists())


class LessonsTest(Case):
    def setUp(self):
        super().setUp()
        self.one = self.note("Always pin the CI image digest before release, see ABC-12", "alpha")
        self.two = self.note("Before release always pin the CI image digest", "beta")
        self.note("Never pin the CI image digest before release", "gamma")

    def test_equal_wording_of_two_named_projects_only_and_notes_stay(self):
        head = self.github.head if hasattr(self.github, "head") else store.load().head
        found = self.report("lessons", "--among", "alpha", "--among", "beta")
        [lesson] = found["suggestions"]
        self.assertEqual({e["id"] for e in lesson["examples"]}, {self.one, self.two})
        self.assertFalse(lesson["may_contradict"])
        self.assertNotIn("ABC-12", lesson["draft"])
        self.assertNotIn("Never pin", json.dumps(found))
        self.assertEqual(store.load().head, head)

    def test_contradiction_dismissal_and_a_left_out_project(self):
        [lesson] = self.report("lessons", "--among", "alpha", "--among", "gamma")["suggestions"]
        self.assertTrue(lesson["may_contradict"])
        with self.leave_out("gamma"):
            self.assertEqual(self.report("lessons", "--among", "alpha", "--among", "gamma")["suggestions"], [])
        self.report("lessons", "--dismiss", lesson["key"])
        self.assertEqual(self.report("lessons", "--among", "alpha", "--among", "gamma")["suggestions"], [])


class LeftOutSourceTest(Case):
    def test_a_confirmed_digest_goes_once_a_source_is_left_out(self):
        one = self.note("PLANTsecretive answer", "p", "in-project:hush")
        today = date.today()
        saved = brain.save_digest("p", "PLANTsecretive summary", "1970-01-01", (today + timedelta(days=1)).isoformat(),
                                  [brain.Source(id=one, revision=brain.get(one)["revision"])])["id"]
        brain.set_status(saved, "active")
        self.assertIn("PLANTsecretive summary", hook.compose("p", store.load())["text"])
        with self.leave_out("hush"):
            self.assertNotIn("PLANTsecretive", hook.compose("p", store.load())["text"])
            self.assertNotIn(saved, organize.permitted(store.load()))
            self.assertFalse(overview.may_show(store.load())(store.load().entries[saved]))

    def test_lessons_show_no_tag_of_another_project(self):
        self.note("Always pin the image digest", "alpha", "in-project:hush")
        self.note("Always pin the image digest now", "beta")
        found = self.report("lessons", "--among", "alpha", "--among", "beta")
        self.assertTrue(found["suggestions"])
        self.assertNotIn("hush", json.dumps(found))


class FaqTest(Case):
    def setUp(self):
        super().setUp()
        self.ask = [self.note(t, "PLANTproject", "question") for t in (
            "How do we rotate the signing key?", "How do we rotate the signing key?", "Rotate the signing key how?")]
        self.answer = self.note("Run the rotate job, then restart")
        brain.link(self.answer, self.ask[0], "relates_to")

    def test_occurrences_answers_and_approval(self):
        found = self.report("faq", "--project", "PLANTproject")
        [group] = found["groups"]
        self.assertEqual((group["flag"], group["asked"]), ("answered", 2))
        self.assertIn(f"note {self.answer[:8]}", found["draft"])
        saved = self.report("faq", "--project", "PLANTproject", "--apply", "--seen", found["seen"])
        self.assertNotIn(saved["id"], {r["id"] for r in brain.live(store.load())})
        brain.set_status(saved["id"], "active")
        self.assertIn(saved["id"], {r["id"] for r in brain.live(store.load())})
        brain.update(self.answer, content="Run another job")
        self.assertNotIn(saved["id"], {r["id"] for r in brain.live(store.load())})

    def test_unanswered_conflicting_and_left_out(self):
        brain.link(self.note("Never run the rotate job"), self.ask[0], "relates_to")
        self.note("Where are the logs kept?", "PLANTproject", "question")
        flags = [g["flag"] for g in self.report("faq", "--project", "PLANTproject")["groups"]]
        self.assertEqual(flags, ["conflicting", "unanswered"])
        with self.leave_out("PLANTproject"):
            self.assertEqual(self.report("faq", "--project", "PLANTproject")["groups"], [])


class CompactTest(Case):
    def setUp(self):
        super().setUp()
        self.ids = [self.note(f"{word} topic. " + f"{word} detail that takes room in a session. " * 4) for word in ("alpha", "bravo", "charlie", "delta")]
        self.rule = self.note("standing rule text", "PLANTproject", "standing")

    def later(self, days):
        return patch.object(store, "today", lambda: (date.today() + timedelta(days=days)).isoformat())

    def test_unknown_without_a_record_or_before_it_covers_the_period(self):
        self.assertEqual(self.report("compact", "--project", "PLANTproject")["usage"], "unknown")
        returned.switch("on", 90)
        returned.add("mcp", "claude", [])
        self.assertIn("does not cover", self.report("compact", "--project", "PLANTproject")["why"])
        path = store.recalls_path()
        old = json.loads(path.read_text())
        del old["returned"]["since"]
        path.write_text(json.dumps(old))
        returned.add("mcp", "claude", [])
        self.assertIn("since", json.loads(path.read_text())["returned"])

    def test_substitutes_after_approval_until_a_source_changes(self):
        returned.switch("on", 90)
        with self.later(40):
            returned.add("mcp", "claude", [[self.ids[3], 1, 5]])
            found = self.report("compact", "--project", "PLANTproject")
            self.assertEqual([b["id"] for b in found["before"]], self.ids[:3])
            sizes = found["size_in_tokens_estimate"]
            self.assertLess(sizes["summary"], sizes["originals"])
            saved = self.report("compact", "--project", "PLANTproject", "--apply", "--seen", found["seen"])
        sent = lambda: hook.compose("PLANTproject", store.load())["text"]
        self.assertIn("alpha detail", sent())
        brain.set_status(saved["id"], "active")
        self.assertIn(collect.HEAD, sent())
        self.assertNotIn("alpha detail", sent())
        self.assertIn("standing rule text", sent())
        self.assertIn(self.ids[0], [r["id"] for r in brain.search_memories("alpha detail")])
        brain.append(saved["id"], "edited after the yes")
        self.assertIn("alpha detail", sent())
        brain.undo(saved["id"])
        brain.update(self.ids[0], content="alpha detail changed")
        self.assertNotIn(collect.HEAD, sent())
        self.assertIn("bravo detail", sent())
        brain.set_status(saved["id"], "deprecated")
        self.assertNotIn(collect.HEAD, sent())

    def test_an_ai_client_cannot_bring_back_a_withdrawn_summary(self):
        returned.switch("on", 90)
        with self.later(40):
            returned.add("mcp", "claude", [])
            found = self.report("compact", "--project", "PLANTproject")
            saved = self.report("compact", "--project", "PLANTproject", "--apply", "--seen", found["seen"])
        sent = lambda: hook.compose("PLANTproject", store.load())["text"]
        brain.set_status(saved["id"], "active")
        brain.set_status(saved["id"], "deprecated")
        token = store.WRITER.set(store.CLIENT)
        try:
            brain.set_status(saved["id"], "active")
        finally:
            store.WRITER.reset(token)
        self.assertIn("alpha detail", sent())
        brain.set_status(saved["id"], "draft")
        brain.set_status(saved["id"], "active")
        self.assertNotIn("alpha detail", sent())


if __name__ == "__main__":
    unittest.main()
