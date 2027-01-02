import unittest
from unittest.mock import patch

import brain
import organize
import reports
import store
from tests.test_brain import RepositoryTest

A, B = "a" * 40, "b" * 40


class CompareTest(RepositoryTest):
    def api(self, path, payload=None):
        if "/compare/" in path:
            ref = path.split("/compare/")[1].split("...")[0]
            if ref not in self.github.trees:
                raise store.NotFound("gh: Not Found (HTTP 404)")
            return dict(status="ahead", base_commit=dict(sha=ref))
        return self.github.api(path, payload)

    def setUp(self):
        super().setUp()
        fake = patch.object(store, "api", self.api)
        fake.start()
        self.addCleanup(fake.stop)

    def save(self, text, project="p"):
        return brain.save_memory(text, project)["id"]

    def at(self, commit):
        self.github.trees[commit] = dict(self.github.files)

    def ids(self, found, kind):
        return {x["id"] for x in found[kind]}

    def test_added_edited_moved_removed_and_nothing_that_is_hidden_now(self):
        edited, moved, removed, gone, trashed, same = (self.save(t) for t in (
            "one", "two", "three", "PURGED words", "TRASHED words", "six"))
        self.at(A)
        added = self.save("four")
        row = store.load().entries[edited]
        # A backdated edit: the note keeps its old dates.
        store.mutate(lambda s: (None, {edited: dict(row, text="one corrected")}))
        store.mutate(lambda s: (None, {moved: dict(s.entries[moved], project="other")}))
        kept = store.load().entries[removed]
        store.mutate(lambda s: (None, {removed: dict(kept, deleted_at=store.now())}))
        self.at(B)
        # Back in use now, so it may be named.
        store.mutate(lambda s: (None, {removed: kept}))
        brain.forget(trashed)
        del self.github.files[store.entry_path(gone)]
        self.github.commits += 1
        before = dict(self.github.files)
        found = reports.compare("p", A, B)
        self.assertTrue(found["complete"], found)
        self.assertEqual([self.ids(found, k) for k in ("added", "edited", "moved", "removed")],
                         [{added}, {edited}, {moved}, {removed}])
        self.assertEqual(found["edited"][0]["before"]["text"], "one")
        self.assertNotRegex(str(found), f"PURGED|TRASHED|{gone}|{trashed}|{same}")
        self.assertEqual(self.github.files, before)

    def test_a_renamed_project_moves_nothing(self):
        key = self.save("one", "old")
        self.at(A)
        organize.set_project("old", "About it", apply=True)
        self.at(A)
        brain.move_project("old", "new", True)
        self.at(B)
        found = reports.compare("new", A, B)
        self.assertEqual((found["moved"], found["removed"], found["added"]), ([], [], []), key)

    def test_unavailable_history_is_said_and_a_cut_too(self):
        self.save("one")
        self.at(A)
        found = reports.compare("p", A, "c" * 40)
        self.assertEqual((found["complete"], found["added"]), (False, []))
        self.assertIn("nothing was compared", found["why"])
        self.save("two")
        self.at(B)
        with patch.object(reports, "OLD_FILES", 0):
            self.assertIn("only a part", reports.compare("p", A, B)["why"])
        with self.assertRaisesRegex(ValueError, "commit ID"):
            reports.compare("p", "yesterday", B)


if __name__ == "__main__":
    unittest.main()
