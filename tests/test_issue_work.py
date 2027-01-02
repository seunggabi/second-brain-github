import os
import subprocess
import tempfile
from unittest.mock import patch

import brain
import issue_work
import organize
import store
from tests.test_tasks import TaskCase


class IssueWorkTest(TaskCase):
    def setUp(self):
        super().setUp()
        self.tag = issue_work.issue_work("Acme/Shop", 12)["tag"]
        self.todo = brain.remember("fix the cart", "p", tags=[self.tag], task=True)["id"]
        self.step = brain.remember("The empty cart loads", "p", tags=[self.tag, "verification"])["id"]

    def work(self, repo="acme/shop", number=12):
        return issue_work.issue_work(repo, number)

    def ids(self, part):
        return [r["id"] for r in part["first"]]

    def test_the_view_names_the_last_verified_step_blockers_and_open_tasks(self):
        need = brain.remember("get the test shop", "p", task=True)["id"]
        brain.link(self.todo, need, "depends_on")
        with patch.object(store, "now", return_value="2099-01-01T00:00:00+00:00"):
            later = brain.remember("The full cart loads", "p", tags=[self.tag, "verification"])["id"]
        brain.remember("The sale works", "p", tags=[self.tag, "verification"])
        brain.set_status(self.row_of("The sale works"), "draft")
        decided = brain.decisions.record_decision("Two carts are enough", 60, "2030-01-01", "p")["id"]
        organize.bulk_edit([decided], [self.tag], apply=True)
        found = self.work()
        self.assertEqual((found["last_verified"]["id"], found["last_verified"]["text"]), (later, "The full cart loads"))
        self.assertEqual([(b["id"], b["waiting_for"][0]["id"]) for b in found["blockers"]["first"]], [(self.todo, need)])
        self.assertIn(self.todo, self.ids(found["open_tasks"]))
        self.assertEqual(self.ids(found["decisions"]), [decided])
        brain.resolve(need, "done")
        brain.resolve(self.todo, "done")
        self.assertNotIn(self.todo, self.ids(self.work()["open_tasks"]))
        self.assertEqual(self.work()["blockers"]["count"], 0)

    def row_of(self, text):
        return next(k for k, r in store.load().entries.items() if r["text"] == text)

    def test_the_same_number_in_another_repository_is_another_issue(self):
        other = brain.remember("paint the shop", "p", tags=[issue_work.tag_of("acme/shop-2", 12)], task=True)["id"]
        self.assertEqual(self.ids(self.work("acme/shop-2")["open_tasks"]), [other])
        self.assertEqual(self.ids(self.work()["open_tasks"]), [self.todo])
        self.assertEqual(self.work(number=1)["open_tasks"]["count"], 0)
        for repo, number in (("shop", 12), ("acme/shop", 0), ("acme/shop#1", 2)):
            with self.assertRaisesRegex(ValueError, "OWNER/NAME"):
                self.work(repo, number)

    def test_an_issue_that_is_closed_and_reopened_changes_only_the_copy(self):
        def copy(state, day):
            return f"Issue: Cart\n\nState: {state}\n\nSource: https://github.com/Acme/Shop/issues/12\nRevision: {day}"

        key = brain.save_approved(copy("open", 1), "p", tags=["github"], source="github-thread:7")["id"]
        first = self.work()
        self.assertEqual(self.ids(first["imported"]), [key])
        self.assertTrue(first["imported"]["first"][0]["from_others"])
        for day, state in ((2, "closed"), (3, "open")):
            brain.update_approved(key, copy(state, day), self.row(key)["revision"])
            self.assertEqual({**self.work(), "imported": 0}, {**first, "imported": 0})
        # Text by others is no verified step, whatever its tags say.
        brain.update(key, tags=["github", "verification", self.tag])
        self.assertEqual(self.work()["last_verified"]["id"], self.step)

    def test_nothing_is_asked_of_or_sent_to_the_issue(self):
        before, real = self.work(), store.api

        def api(path, *args, **more):
            self.assertNotIn("shop", path)
            return real(path, *args, **more)

        with patch.object(store, "api", api), patch.object(store, "commit", side_effect=AssertionError):
            self.assertEqual(self.work(), before)

    def test_notes_that_may_not_be_shown_any_more_are_not_counted(self):
        brain.link(self.todo, brain.remember("hidden need", "secret", task=True)["id"], "depends_on")
        with patch.object(organize, "left_out", return_value={"secret"}):
            found = self.work()
        self.assertNotIn("hidden", str(found))
        self.assertEqual([(b["waiting_for"], b["some_unavailable"]) for b in found["blockers"]["first"]], [([], True)])
        with patch.object(organize, "left_out", return_value={"p"}):
            found = self.work()
        self.assertEqual((found["last_verified"], sum(v["count"] for v in found.values() if isinstance(v, dict))), (None, 0))

    def test_a_handoff_written_from_an_attached_note_is_named_once_it_is_confirmed(self):
        key = brain.handoff.draft_handoff("p", "Mend the cart", [], [], "Try two items", [brain.Source(id=self.step, revision=1)])["id"]
        self.assertEqual(self.work()["handoffs"]["count"], 0)
        brain.set_status(key, "active")
        self.assertEqual(self.ids(self.work()["handoffs"]), [key])
        self.assertEqual(self.work("acme/other")["handoffs"]["count"], 0)

    def test_another_branch_shows_the_same_work(self):
        folder, here = tempfile.TemporaryDirectory(), os.getcwd()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, here)
        os.chdir(folder.name)
        seen = []
        for branch in ("one", "two"):
            subprocess.run(["git", "init", "-q", "-b", branch] if not seen else ["git", "checkout", "-q", "-b", branch], check=True)
            seen.append(self.work())
        self.assertEqual(seen[0], seen[1])
        self.assertEqual(self.ids(seen[1]["open_tasks"]), [self.todo])
