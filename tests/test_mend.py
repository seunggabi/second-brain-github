import contextlib
import io
import json
import unittest
from unittest.mock import patch

import activity
import brain
import cli
import decisions
import digest
import mend
import store
from tests.test_brain import FakeGitHub, RepositoryTest


class HistoryGitHub(FakeGitHub):
    """Also answers what a path held in each commit."""

    def __init__(self):
        super().__init__()
        self.past = [dict(self.files)]

    def record(self):
        self.past += [dict(self.files)] * (self.commits + 1 - len(self.past))

    def put(self, path, text):
        """Commit one file, or delete it, as somebody with a clone does."""
        self.files = {k: v for k, v in {**self.files, path: text}.items() if v is not None}
        self.commits += 1
        self.record()

    def api(self, path, payload=None):
        query = (payload or {}).get("query", "")
        if "history(first:50" in query:
            name = query.split('path:"')[1].split('"')[0]
            nodes = [dict(oid=f"head{i}", committedDate="2027-01-02T00:00:00Z") for i in range(len(self.past) - 1, 0, -1)
                     if self.past[i].get(name) != self.past[i - 1].get(name)]
            return dict(data=dict(repository=dict(object=dict(history=dict(nodes=nodes)))))
        if "object(expression:" in query:
            asked = [part.split('"')[0].split(":") for part in query.split('expression:"')[1:]]
            files = [self.past[int(c.removeprefix("head"))].get(name) for c, name in asked]
            return dict(data=dict(repository={f"c{i}": t if t is None else dict(oid=self.sha(t)) for i, t in enumerate(files)}))
        if "/git/trees/" not in path and "...on Blob{text" in query:
            self.trees = {n: files for n, files in enumerate(self.past)}
        answer = super().api(path, payload)
        self.record()
        return answer


class NotesTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        self.github = HistoryGitHub()
        item = patch.object(store, "api", self.github.api)
        item.start()
        self.addCleanup(item.stop)

    def note(self, text="walk to the harbor", **more):
        key = brain.remember(text, **more)["id"]
        return key, store.entry_path(key)

    def damage(self, path, change=lambda text: text[:len(text) // 2]):
        self.github.put(path, change(self.github.files[path]))

    def scan(self):
        before = dict(self.github.files), self.github.commits
        found = mend.check_notes()
        self.assertEqual((self.github.files, self.github.commits), before)
        return found["problems"]

    def restore(self, key, answer=True):
        seen = []
        return mend.check_notes(key, lambda preview, question: seen.append(preview) or (answer() if callable(answer) else answer)), *seen

    def refused(self, key, words):
        """It is reported, and a yes changes nothing."""
        before = dict(self.github.files)
        self.assertNotIn("last_valid", next(p for p in self.scan() if p.get("id") == key))
        with self.assertRaisesRegex(ValueError, words):
            self.restore(key)
        self.assertEqual(self.github.files, before)

    def test_good_notes_have_no_problem(self):
        self.note()
        self.assertEqual(self.scan(), [])

    def test_a_truncated_note_comes_back_after_a_yes(self):
        key, path = self.note()
        other, _ = self.note("another note")
        brain.update(key, "walk to the lighthouse")
        whole = self.github.files[path]
        self.damage(path)
        self.damage(path, lambda text: text + "\nscribble")
        item, = self.scan()
        self.assertEqual((item["file"], item["id"], item["problem"], item["last_valid"]["revision"]), (path, key, "broken structure", 2))
        self.assertNotIn("lighthouse", json.dumps(item))
        broken, commits = self.github.files[path], self.github.commits
        done, preview = self.restore(key, False)
        self.assertEqual((done["status"], self.github.files[path], self.github.commits), ("Nothing was changed.", broken, commits))
        self.assertIn("scribble", preview["lost_lines"])
        self.assertEqual(preview["comes_back"], "walk to the lighthouse")
        self.restore(key)
        self.assertEqual((self.github.files[path], self.github.commits), (whole, commits + 1))
        self.assertEqual((self.scan(), set(store.load().entries)), ([], {key, other}))
        self.assertEqual(activity.read(store.activity_path())[-1]["operation"], "Restore broken note")

    def test_what_is_saved_in_the_meantime_stops_it(self):
        key, path = self.note()
        whole = self.github.files[path]
        self.damage(path)

        def someone():
            self.github.put(path, whole.replace("harbor", "station"))
            return True
        with self.assertRaises(store.Conflict):
            self.restore(key, someone)
        self.assertIn("station", self.github.files[path])

    def test_words_that_were_saved_again_do_not_come_back_twice(self):
        key, path = self.note()
        self.damage(path)
        again, _ = self.note()
        self.assertNotEqual(again, key)
        before = dict(self.github.files)
        with self.assertRaisesRegex(ValueError, f"already exists as {again}"):
            self.restore(key)
        self.assertEqual(self.github.files, before)
        brain.forget(again)
        self.assertEqual(self.restore(key)[0]["id"], key)

    def test_a_deleted_note_stays_deleted(self):
        key, path = self.note()
        brain.forget(key)
        trashed = self.github.files[path]
        with self.subTest("the trash"):
            self.damage(path)
            self.assertTrue(self.scan()[0]["in_trash"])
            self.restore(key)
            self.assertEqual(self.github.files[path], trashed)
        with self.subTest("gone"):
            self.github.put(path, None)
            self.assertEqual(self.scan(), [])
            with self.assertRaisesRegex(ValueError, "not broken"):
                self.restore(key)
        with self.subTest("gone, and then a broken file"):
            self.github.put(path, trashed[:80])
            self.refused(key, "deleted for good")

    def test_a_deletion_in_the_broken_state_counts(self):
        for name, cut in (("whole fields", lambda t: t.replace('"project"', "project", 1)),
                          ("the last change is readable", lambda t: t[:t.index('"deleted_at"')]),
                          ("nobody can tell", lambda t: t[:t.index('"history"')]),
                          ("cut before the revision", lambda t: t[:t.index('"revision"')]), ("empty", lambda t: "")):
            with self.subTest(name):
                key, path = self.note(f"note {name}")
                kept = self.github.files[path]
                brain.forget(key)
                trashed = self.github.files[path]
                # The commit that deleted it is the one that broke the file.
                self.github.put(path, kept)
                self.github.put(path, cut(trashed))
                self.refused(key, "delet|no longer says its revision")

    def test_a_later_change_that_is_readable_is_named_as_lost(self):
        key, path = self.note()
        old = self.github.files[path]
        brain.update(key, "walk to the station")
        new = self.github.files[path]
        self.github.put(path, old)
        self.github.put(path, new.replace('"project"', "project", 1))
        self.assertEqual(self.scan()[0]["last_valid"]["revision"], 1)
        self.assertTrue(any("station" in line for line in self.restore(key, False)[1]["lost_lines"]))

    def test_unclear_files_are_only_reported(self):
        for words, change in (("two|Two versions", lambda t: f"<<<<<<< HEAD\n{t}=======\n{t}>>>>>>> other\n"),
                              ("does not know", lambda t: t[:-3] + ',\n  "mood": "calm"\n'),
                              ("newer version may", lambda t: store.dump({**json.loads(t), "revision": 2, "due": dict(day="2027-01-02")})),
                              ("no longer says", lambda t: t[:10]), ("no longer says|nobody can tell", lambda t: ""),
                              ("no text", lambda t: store.UNREADABLE)):
            with self.subTest(words):
                key, path = self.note(f"note {words}")
                self.damage(path, change)
                self.refused(key, words)

    def test_a_newer_format_is_no_damage(self):
        key, path = self.note()
        self.damage(path, lambda t: store.dump({**json.loads(t), "text": dict(parts=["a"]), "mood": 1}))
        item, = self.scan()
        self.assertEqual(item["problem"], mend.FORMAT)
        with self.assertRaisesRegex(ValueError, "Update second-brain-github"):
            self.restore(key)
        self.github.put(store.INDEX, store.dump(dict(format=3)))
        with self.assertRaisesRegex(ValueError, "newer version"):
            mend.check_notes()

    def test_double_ids_and_wrong_paths_are_only_reported(self):
        key, path = self.note()
        other, place = self.note("another note")
        before = self.github.files[place]
        self.damage(place, lambda _: self.github.files[path])
        self.assertEqual([(p["file"], p["id"], p["problem"]) for p in self.scan()], [(place, key, mend.TWICE)])
        with self.assertRaisesRegex(ValueError, "Two files"):
            self.restore(other)
        self.github.put(place, before)
        self.github.put("entries/copy.json", before)
        self.assertEqual([(p["file"], p["problem"]) for p in self.scan()], [("entries/copy.json", mend.TWICE)])
        self.github.put(place, None)
        self.assertEqual([(p["file"], p["problem"]) for p in self.scan()], [("entries/copy.json", mend.PLACE)])
        self.github.put("entries/copy.json", None)
        self.github.put(place, before.replace(other, "f" * 32))
        self.assertEqual([p["problem"] for p in self.scan()], [mend.OTHER_ID])

    def test_an_instruction_comes_back_switched_off(self):
        decisions.add_standing_instruction("Say please", "home", ["letter"])
        (key, row), = store.load().entries.items()
        self.assertTrue(store.in_force(row))
        self.damage(store.entry_path(key))
        self.restore(key)
        row = store.load().entries[key]
        self.assertEqual((row["text"], store.in_force(row)), ("Say please", False))

    def test_the_text_of_a_held_note_is_not_shown(self):
        key, path = self.note()
        row = digest.hold(json.loads(self.github.files[path]), "instructions")
        self.github.put(path, store.dump(row))
        self.damage(path, lambda t: t.replace('"project"', "project", 1))
        self.assertNotIn("harbor", json.dumps(self.restore(key, False)))

    def test_original_format(self):
        rows = self.legacy("one")
        self.github.put(store.INDEX, store.dump(rows * 2))
        self.assertEqual([(p["id"], p["problem"]) for p in self.scan()], [(rows[0]["id"], mend.TWICE)])

    def test_command(self):
        key, path = self.note()
        self.damage(path)
        broken = self.github.files[path]

        def run(*argv):
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as problems:
                return cli.main(["check_notes", *argv, "--json"]), out.getvalue() + problems.getvalue()

        self.assertEqual(run()[0], 3)
        code, said = run("--restore", key)
        self.assertEqual((code, self.github.files[path]), (1, broken))
        self.assertIn("in a terminal", said)
        token = store.WRITER.set(store.CLIENT)
        self.addCleanup(store.WRITER.reset, token)
        with self.assertRaisesRegex(ValueError, "Only the user"):
            self.restore(key)


if __name__ == "__main__":
    unittest.main()
