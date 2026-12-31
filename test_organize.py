import unittest
import unicodedata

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


if __name__ == "__main__":
    unittest.main()
