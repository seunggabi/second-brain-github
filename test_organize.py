import json
import os
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import organize
import store
from test_brain import RepositoryTest


class FilterTest(RepositoryTest):
    def found(self, query):
        return sorted(r["text"] for r in organize.find_memories(query)["results"])

    def test_filters_combine(self):
        brain.remember("red car", project="my app", tags=["Ops"], source="mail")
        brain.remember("red bike", project="my app", tags=["ops", "old"])
        brain.remember("release of notes", project="b")
        brain.remember("the release notes", project="b")
        brain.set_status(brain.remember("red past", project="b")["id"], "deprecated")
        brain.remember("5 tag:x", project=unicodedata.normalize("NFD", "집"))
        for query, expected in {
                'red project:"my app"': ["red bike", "red car"], "red -bike": ["red car"], "TAG:OPS -tag:old": ["red car"],
                "tag:ops tag:old": ["red bike"], "source:MAIL": ["red car"], '"release notes"': ["the release notes"],
                'release -"release notes"': ["release of notes"], "status:deprecated": ["red past"],
                "project:집": ["5 tag:x"], '"tag:x"': ["5 tag:x"], "\\tag:x": ["5 tag:x"],
                "red after:2999": [], "red before:2999 -source:mail": ["red bike"],
                "-project:b -red": ["5 tag:x"], "project:b project:집 -release": ["5 tag:x"]}.items():
            with self.subTest(query):
                self.assertEqual(self.found(query), expected)

    def test_parsed_filters_can_be_edited_and_joined(self):
        for query in ('a "b \\" c" -d', 'project:"my app" -tag:"x y"', "\\-x \\tag:y", 'status:Draft after:2026-01',
                      '-"tag:x" a\\b "back\\\\slash"', "http://x.y/z - note:1"):
            with self.subTest(query):
                parts = organize.parse(query)
                again = organize.parse(" ".join(p["text"] for p in parts))
                self.assertEqual([(p["field"], p["value"], p["exclude"]) for p in again],
                                 [(p["field"], p["value"], p["exclude"]) for p in parts])

    def test_malformed_queries_are_refused(self):
        for query in ('"open', '"a"b', '""', "tag:", 'tag:""', "status:wrong", "after:soon", "-after:2026"):
            with self.subTest(query), self.assertRaises(ValueError):
                organize.parse(query)

    def test_a_hidden_digest_stays_hidden(self):
        row = dict(store.new_entry("zebra", "a"), status="draft", source="digest:2026-01-01/2026-01-08:abcd")
        self.github.files[store.entry_path(row["id"])] = store.dump(row)
        self.github.commits += 1
        for query in ("zebra", "status:draft", "source:digest", ""):
            self.assertEqual(organize.find_memories(query)["total"], 0)


class BulkCase(RepositoryTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, HOME=folder.name, USERPROFILE=folder.name)
        env.start()
        self.addCleanup(env.stop)
        self.settings = Path(folder.name, ".second-brain-github", "hooks.json")
        self.settings.parent.mkdir()

    def exclude(self, *names):
        self.settings.write_text(json.dumps(dict(exclude=names)), "utf-8")

    def state(self):
        return {k: (r["text"], r["project"], sorted(r["tags"])) for k, r in store.load().entries.items()}


class BulkEditTest(BulkCase):
    def test_edit_is_one_commit_and_can_be_undone(self):
        a, b, c = (brain.remember(t, project="p", tags=["x"])["id"] for t in ("one", "two", "three"))
        before, commits = self.state(), self.github.commits
        shown = organize.bulk_edit([a, b, a], ["new"], ["x"], "q")
        self.assertEqual((shown["count"], shown["applied"], self.github.commits), (2, False, commits))
        self.assertEqual(shown["notes"][0], dict(id=a, title="one", project="p", new_project="q", added=["new"],
                                                 removed=["x"]))
        done = organize.bulk_edit([a, b], ["new"], ["x"], "q", apply=True)
        self.assertEqual(self.github.commits, commits + 1)
        self.assertEqual(self.state(), {a: ("one", "q", ["new"]), b: ("two", "q", ["new"]), c: before[c]})
        self.assertEqual(organize.bulk_edit([a, b], ["new"], ["x"], "q", apply=True)["count"], 0)
        self.assertEqual(self.github.commits, commits + 1)
        brain.append(b, "later")
        self.assertEqual(organize.undo_bulk(done["group"])["kept"], [b])
        organize.undo_bulk(done["group"], apply=True)
        self.assertEqual(self.state()[a], before[a])
        self.assertEqual(self.state()[b][1:], ("q", ["new"]))
        self.assertEqual(self.state()[c], before[c])
        with self.assertRaisesRegex(ValueError, "no such"):
            organize.undo_bulk("2026-01-01")

    def test_nothing_changes_when_one_note_cannot(self):
        a, b = brain.remember("same", project="p")["id"], brain.remember("same", project="r")["id"]
        c = brain.remember("fine", project="p")["id"]
        commits = self.github.commits
        # Neither is in the new project yet: they collide with each other.
        self.assertEqual(organize.bulk_edit([a, b, c], project="q")["conflicts"], [dict(id=b, same_text_as=a)])
        for arguments, problem in (((([a, b, c]), None, None, "q"), "same text"), (([a, "0" * 32], ["t"]), "not found"),
                                   (([], ["t"]), "at least one"), (([a],), "Nothing"), (([a], ["t"], ["t"]), "at once"),
                                   (([a], ["capsule:core"]), "special"), (([a], None, ["Standing"]), "special")):
            with self.subTest(problem), self.assertRaisesRegex(ValueError, problem):
                organize.bulk_edit(*arguments, apply=True)
        self.assertEqual(self.github.commits, commits)

    def test_excluded_projects_are_never_mentioned(self):
        a, hidden = brain.remember("one", project="open")["id"], brain.remember("private text", project="closed")["id"]
        self.exclude("closed")
        errors = []
        for key in (hidden, "0" * 32):
            with self.assertRaises(ValueError) as caught:
                organize.bulk_edit([a, key], ["t"], apply=True)
            errors.append(str(caught.exception).replace(key, "ID"))
        self.assertEqual(*errors)
        with self.assertRaisesRegex(ValueError, "cannot be moved"):
            organize.bulk_edit([a], project="closed")
        self.settings.write_text("{", "utf-8")
        with self.assertRaisesRegex(ValueError, "cannot be read"):
            organize.bulk_edit([a], ["t"])

    def test_a_hidden_digest_cannot_be_selected(self):
        row = dict(store.new_entry("zebra", "a"), status="draft", source="digest:2026-01-01/2026-01-08:abcd")
        self.github.files[store.entry_path(row["id"])] = store.dump(row)
        self.github.commits += 1
        with self.assertRaisesRegex(ValueError, "not found"):
            organize.bulk_edit([row["id"]], ["t"])

    def test_a_concurrent_edit_is_kept(self):
        a = brain.remember("one", project="p")["id"]
        self.github.before_commit = lambda: brain.append(a, "meanwhile")
        organize.bulk_edit([a], ["t"], apply=True)
        self.assertIn("meanwhile", self.state()[a][0])
        self.assertEqual(self.state()[a][2], ["t"])


if __name__ == "__main__":
    unittest.main()
