import json
import os
from unittest.mock import patch

import brain
import care
import reminders
import store
import watch
from tests.test_tasks import TaskCase


class WatchTest(TaskCase):
    def setUp(self):
        super().setUp()
        self.base, self.left, self.right, self.top = (self.task(t, due="", project=p) for t, p in (
            ("pour the base", "base"), ("left wall", "p"), ("right wall", "p"), ("put on the roof", "p")))
        for source, target in ((self.left, self.base), (self.right, self.base), (self.top, self.left), (self.top, self.right)):
            brain.link(source, target, "depends_on")
        brain.resolve(self.base, "done")
        watch.watch("add", self.base)

    def item(self):
        return (watch.watch()["items"] or [None])[0]

    def review(self):
        watch.watch("review", self.item()["review"].split()[-1])

    def test_a_reopened_task_names_each_task_of_a_diamond_once(self):
        self.assertIsNone(self.item())
        before = {k: self.row(k) for k in (self.left, self.right, self.top)}
        brain.resolve(self.base, "reopen")
        item = self.item()
        self.assertEqual((item["id"], item["reasons"], item["new"]), (self.base, ["reopened"], True))
        self.assertEqual(sorted(t["id"] for t in item["tasks"]), sorted(before))
        self.assertEqual({k: self.row(k) for k in before}, before)

    def test_repeated_looks_tell_it_once_and_a_review_ends_it(self):
        brain.resolve(self.base, "reopen")
        self.assertEqual([self.item()["new"] for _ in range(3)], [True, False, False])
        self.review()
        self.assertIsNone(self.item())
        brain.resolve(self.base, "done")
        self.assertIsNone(self.item())
        brain.resolve(self.base, "reopen")
        self.assertTrue(self.item()["new"])

    def test_done_and_reopened_between_two_looks_is_seen(self):
        brain.resolve(self.base, "reopen")
        self.review()
        brain.resolve(self.base, "done")
        brain.resolve(self.base, "reopen")
        self.assertEqual(self.item()["reasons"], ["reopened"])

    def test_an_unrelated_edit_says_nothing_and_a_date_does(self):
        brain.resolve(self.base, "reopen")
        self.review()
        brain.append(self.base, "use the grey sand")
        brain.update(self.base, tags=["garden"])
        brain.move_task(self.base, "in_progress")
        self.assertIsNone(self.item())
        brain.update(self.base, when="2030-02-01")
        self.assertEqual(self.item()["reasons"], ["due date changed from no date to 2030-02-01"])

    def test_a_review_of_something_older_is_refused(self):
        brain.resolve(self.base, "reopen")
        seen = self.item()["review"].split()[-1]
        brain.update(self.base, when="2030-02-01")
        with self.assertRaisesRegex(ValueError, "changed since"):
            watch.watch("review", seen)
        self.assertEqual(len(self.item()["reasons"]), 2)

    def test_a_task_that_may_not_be_shown_any_more_gives_no_details(self):
        brain.resolve(self.base, "reopen")
        with patch("organize.left_out", return_value={"base"}):
            found = watch.watch()
            self.assertEqual(found, dict(items=[], watched=[], some_unavailable=True))
            for call in (("review", f"{self.base}:1"), ("add", self.base)):
                with self.assertRaises(ValueError) as error:
                    watch.watch(*call)
                self.assertNotIn("base", str(error.exception))
        self.assertTrue(self.item()["new"], "nobody was told in the meantime")
        # The tasks that wait can be hidden too.
        with patch("organize.left_out", return_value={"p"}):
            self.assertEqual(watch.watch()["items"], [])
        brain.forget(self.base)
        self.assertEqual(watch.watch(), dict(items=[], watched=[], some_unavailable=True))

    def test_reminders_tell_it_once_and_again_after_a_failure(self):
        brain.resolve(self.base, "reopen")
        with patch.object(reminders, "notify", side_effect=OSError), self.assertRaises(OSError):
            watch.announce()
        with patch.object(reminders, "notify") as notify:
            self.assertEqual([watch.announce(), watch.announce()], [1, 0])
        notify.assert_called_once_with(watch.CHANGED)
        watch.path().unlink()
        with patch.object(store, "load", side_effect=AssertionError):
            self.assertEqual(watch.announce(), 0)

    def test_the_file_is_private_and_holds_no_text(self):
        self.assertNotIn("pour", watch.path().read_text())
        if os.name == "posix":
            self.assertEqual(watch.path().stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(care.disk_use()["note_copies"]), [store.repository()])
        care.disk_use(clear=True, apply=True)
        self.assertTrue(watch.path().exists())
        for broken in ("{", "[1]", json.dumps({self.base: {}})):
            watch.path().write_text(broken)
            with self.assertRaisesRegex(ValueError, "damaged"):
                watch.watch()

    def test_what_cannot_be_watched(self):
        brain.update(self.left, when="2030-01-31")
        brain.tasks.set_repeat(self.left, "daily", "UTC")
        note = brain.remember("a plain note", "p")["id"]
        for call, words in ((("add", self.left), "repeating"), (("add", note), "No task"), (("add", "x"), "No task"),
                            (("remove", self.top), "not watched"), (("review", self.base), "ID:REVISION"), (("list", "x"), "no ID")):
            with self.assertRaisesRegex(ValueError, words):
                watch.watch(*call)
        watch.watch("remove", self.base)
        self.assertEqual(watch.watch()["watched"], [])
