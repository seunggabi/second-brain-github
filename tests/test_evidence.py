import contextlib
import io
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import brain
import cli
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


class LegacyTest(RepositoryTest):
    def test_a_note_of_the_original_format_is_read_and_not_marked(self):
        self.legacy("The harbor opens at six.", "The handbook.")
        note, source = [r["id"] for r in brain.list_recent()]
        self.assertNotIn("evidence", brain.get(note))
        with self.assertRaisesRegex(ValueError, "original format"):
            evidence.mark(note, "checked", source, 1, 1)


if __name__ == "__main__":
    unittest.main()
