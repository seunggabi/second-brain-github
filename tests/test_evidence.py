import contextlib
import io
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import brain
import cli
import derived
import evidence
import store
from tests.test_brain import RepositoryTest


def noted(text, **more):
    return brain.remember(text, project="p", **more)["id"]


def revision(key):
    return brain.get(key)["revision"]


class EvidenceTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        self.source, self.note = noted("The handbook says that the harbor opens at six."), noted("The harbor opens at six.")

    def check(self, state="checked", **more):
        return evidence.mark(self.note, state, self.source, 1, revision(self.note), **more)

    def said(self):
        return brain.get(self.note)["evidence"][0]

    def test_a_state_names_the_revision_and_the_day_and_recall_shows_it(self):
        self.check(on="2026-12-30")
        wanted = dict(state="checked", reviewed_on="2026-12-30", source=self.source, source_revision=1)
        self.assertEqual(self.said(), wanted)
        found = {r["id"]: r.get("evidence") for r in brain.recall("harbor opens", project="p")["results"]}
        self.assertEqual(found, {self.note: [wanted], self.source: None})
        self.check("disputed")
        self.assertEqual([e["state"] for e in brain.get(self.note)["evidence"]], ["disputed"])

    def test_an_edit_of_either_side_asks_for_a_new_check(self):
        self.check()
        brain.link(self.source, self.note)
        self.assertNotIn("recheck", self.said())
        brain.update(self.source, content="The handbook says that the harbor opens at seven.")
        self.assertEqual(self.said()["recheck"], ["source"])
        brain.update(self.note, content="The harbor opens at seven.")
        self.assertEqual(self.said()["recheck"], ["note", "source"])
        evidence.mark(self.note, "checked", self.source, revision(self.source), revision(self.note))
        self.assertNotIn("recheck", self.said())

    def test_an_older_revision_can_be_cited_and_an_unknown_one_not(self):
        brain.update(self.source, content="The handbook is empty.")
        self.check()
        self.assertEqual(self.said()["recheck"], ["source"])
        with self.assertRaisesRegex(ValueError, "not available"):
            evidence.mark(self.note, "checked", self.source, 9, revision(self.note))

    def test_a_source_that_is_gone_is_not_named(self):
        self.check()
        for away in (lambda: brain.forget(self.source), lambda: (brain.undo(self.source), brain.update(self.source, project="q"))):
            away()
            self.assertEqual(self.said()["recheck"], ["source_not_available"])
            self.assertFalse({"source", "source_revision"} & {*self.said()})
        with self.assertRaisesRegex(ValueError, "same project"):
            self.check()

    def test_refusals_write_nothing(self):
        before = brain.get(self.note)
        for call in (lambda: evidence.mark(self.note, "checked", self.source, 1, 7), lambda: evidence.mark(self.note, "checked", self.note, 1, 1),
                     lambda: self.check(on=str(date.today() + timedelta(2))), lambda: self.check("proven")):
            self.assertRaises(ValueError, call)
        self.assertEqual(brain.get(self.note), before)

    def test_undo_takes_the_mark_back_and_no_client_or_page_sets_one(self):
        self.check()
        tag = next(t for t in brain.get(self.note)["tags"] if t.startswith("evidence:"))
        brain.undo(self.note)
        self.assertNotIn("evidence", brain.get(self.note))
        writer = store.WRITER.set(store.CLIENT)
        self.addCleanup(store.WRITER.reset, writer)
        with self.assertRaisesRegex(ValueError, "reserved"):
            brain.update(self.source, tags=[tag])
        row = dict(store.new_entry("From a page", "p"), from_others=True, tags=[tag, "kept"])
        self.assertEqual(store.keep_reserved(row, None, store.USER, False, ())["tags"], ["kept"])

    def test_the_command_asks_and_a_no_changes_nothing(self):
        call = ["evidence", "checked", self.note, "--source", self.source, "--revision", "1"]
        with patch.object(cli, "at_terminal"), contextlib.redirect_stdout(io.StringIO()):
            for answer, marked in (("n", False), ("y", True)):
                with patch("builtins.input", return_value=answer):
                    cli.main(call)
                self.assertEqual("evidence" in brain.get(self.note), marked)


class DerivedTest(RepositoryTest):
    """a is wrong. b was written from a, c from b, and a again from c."""

    def setUp(self):
        super().setUp()
        self.a, self.b, self.c, self.other = (noted(t) for t in (
            "The harbor opens at nine. Boats need a permit.", "Ferries wait, because the harbor opens at nine.",
            "Take the late bus. The harbor opens at nine.", "The harbor has a blue gate."))
        for one, two in ((self.b, self.a), (self.c, self.b), (self.a, self.c)):
            brain.link(one, two, "drawn_from")
        brain.link(self.other, self.a)
        derived.wrong(self.a, revision(self.a), revision(self.a))
        brain.update(self.a, content="The harbor opens at six. Boats need a permit.")
        self.wrong = derived.trace(self.a)["wrong_revision"]

    def open(self):
        return [r["id"] for r in derived.trace(self.a)["open"]]

    def settle(self, key, how, text=""):
        return derived.settle(key, how, self.a, self.wrong, revision(key), text)

    def test_a_chain_with_a_circle_is_listed_once_and_a_scan_writes_nothing(self):
        commits = self.github.commits
        found = derived.trace(self.a)
        self.assertEqual(found, derived.trace(self.a))
        self.assertEqual([[s["id"] for s in r["chain"]] for r in found["open"]], [[self.a, self.b], [self.a, self.b, self.c]])
        self.assertEqual([r["copied"] for r in found["open"]], [False, True])
        self.assertEqual((found["related"], found["settled"]), ([dict(id=self.other, type="relates_to")], []))
        self.assertEqual(self.github.commits, commits)

    def test_a_corrected_step_clears_what_was_checked_against_the_new_text(self):
        self.settle(self.b, "correct", "Ferries leave, because the harbor opens at six.")
        self.assertEqual(brain.get(self.b)["text"], "Ferries leave, because the harbor opens at six.")
        self.assertEqual(self.open(), [self.c])
        evidence.mark(self.c, "checked", self.b, revision(self.b), revision(self.c))
        found = derived.trace(self.a)
        self.assertEqual(([r["id"] for r in found["open"]], [r["state"] for r in found["settled"]]), ([], ["corrected"]))

    def test_an_edit_alone_does_not_settle_a_step(self):
        brain.update(self.b, content="Ferries wait for the harbor.")
        self.assertEqual(self.open(), [self.b, self.c])

    def test_confirm_and_dismiss_count_until_the_note_changes(self):
        before = brain.get(self.b)
        self.settle(self.b, "confirm")
        self.assertEqual(self.open(), [self.c])
        self.assertEqual([brain.get(self.b)[k] for k in ("text", "status")], [before["text"], before["status"]])
        self.settle(self.b, "dismiss")
        self.assertEqual(self.open(), [])
        brain.update(self.b, content="Ferries wait until nine.")
        self.assertEqual(self.open(), [self.b, self.c])

    def test_a_hidden_step_ends_the_trail_without_a_trace_of_it(self):
        brain.forget(self.b)
        found = derived.trace(self.a)
        self.assertEqual((found["open"], found["settled"]), ([], []))
        self.assertNotIn(self.b, str(found))

    def test_a_note_that_cites_another_revision_is_left_out(self):
        later = noted("Opens at six, says the harbor.")
        evidence.mark(later, "checked", self.a, revision(self.a), 1)
        self.assertNotIn(later, self.open())
        evidence.mark(later, "checked", self.a, self.wrong, revision(later))
        self.assertIn(later, self.open())

    def test_what_is_not_on_the_list_or_changed_is_refused(self):
        commits = self.github.commits
        for call in (lambda: self.settle(self.other, "confirm"), lambda: self.settle(self.b, "confirm", "text"), lambda: self.settle(self.b, "correct"),
                     lambda: derived.settle(self.b, "dismiss", self.a, self.wrong, 99), lambda: derived.trace(self.b)):
            self.assertRaises(ValueError, call)
        self.assertEqual(self.github.commits, commits)


class LegacyTest(RepositoryTest):
    def test_a_note_of_the_original_format_is_read_and_not_marked(self):
        self.legacy("The harbor opens at six.", "The handbook.")
        note, source = [r["id"] for r in brain.list_recent()]
        self.assertNotIn("evidence", brain.get(note))
        with self.assertRaisesRegex(ValueError, "original format"):
            evidence.mark(note, "checked", source, 1, 1)


if __name__ == "__main__":
    unittest.main()
