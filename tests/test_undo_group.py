import json
import unittest
from unittest.mock import patch

import brain
import organize
import overview
import proposals
import store
from tests import test_history
from tests.test_proposals import SECRET


class UndoGroupTest(test_history.HistoryCase):
    """The undo tool with a group, called as an AI client does."""

    def bulk(self, keys, tag="new", **more):
        with self.named("Cursor"):
            return self.tag(keys, tag, **more)["group"]

    def back(self, group="latest", **more):
        return self.ai("undo", group=group, apply=True, **more)

    def tags(self, *keys):
        return [self.row(k)["tags"] for k in keys]

    def in_brain(self, name, **given):
        return self.by("brain", self.ai, name, **given)

    def test_a_date_from_the_text_goes_back_with_its_new_note(self):
        brain.dates.set_due(True)
        with patch.object(brain, "today", lambda: "2027-01-01"), self.named("Cursor"):
            key = self.in_brain("remember", content="Call Kim on June 5", project="work")["id"]
        self.assertEqual((self.row(key)["due"], self.last(key)["by"], self.last(key)["client"]), ("2027-06-05", "brain", "Cursor"))
        self.assertEqual(self.back()["count"], 1)
        self.assertTrue(self.row(key)["deleted_at"])

    def test_a_bulk_edit_goes_back_in_one_commit_after_a_preview(self):
        keys = self.notes("one", "two", tags=["old"])
        group, commits = self.bulk(keys), self.github.commits
        plan = self.ai("undo", group=group)
        self.assertEqual((plan["applied"], plan["count"], plan["kept"], self.github.commits), (False, 2, [], commits))
        self.assertEqual({n["by"] for n in plan["notes"]}, {'AI client "Cursor"'})
        done = self.back(group, reason="It was the wrong tag")
        self.assertEqual((done["applied"], done["count"], self.github.commits, self.tags(*keys)), (True, 2, commits + 1, [["old"]] * 2))
        self.assertEqual({brain.history(k)[0]["reason"] for k in keys}, {"It was the wrong tag"})
        # The undo is a group too.
        self.back(done["group"])
        self.assertEqual(self.tags(*keys), [["old", "new"]] * 2)

    def test_a_note_that_changed_since_is_refused_and_named(self):
        keys = self.notes("one", "two")
        group = self.bulk(keys)
        brain.append(keys[0], "mine")
        done = self.back(group)
        self.assertEqual([(n["id"], n["why"]) for n in done["kept"]], [(keys[0], "It changed again since then.")])
        self.assertEqual(self.tags(*keys), [["new"], []])
        self.assertIn("mine", self.row(keys[0])["text"])
        before = dict(self.github.files)
        with self.assertRaisesRegex(Exception, "Nothing can be taken back.*changed again since then"):
            self.back(group)
        self.assertEqual(self.github.files, before)

    def test_a_change_that_lands_during_the_undo_stays(self):
        keys = self.notes("one", "two")
        group = self.bulk(keys)
        self.github.before_commit = lambda: self.user(brain.append, keys[0], "mine")
        done = self.back(group)
        self.assertEqual(([n["id"] for n in done["notes"]], [n["id"] for n in done["kept"]]), ([keys[1]], [keys[0]]))
        self.assertIn("mine", self.row(keys[0])["text"])
        self.assertEqual(self.tags(*keys), [["new"], []])

    def test_when_every_note_changes_during_the_undo_nothing_is_written(self):
        keys = self.notes("one", "two")
        group = self.bulk(keys)

        def meanwhile():
            for key in keys:
                self.user(brain.append, key, "mine")
        self.github.before_commit = meanwhile
        done = self.back(group)
        self.assertEqual((done["count"], done["applied"], len(done["kept"])), (0, False, 2))
        self.assertTrue(all("mine" in self.row(k)["text"] for k in keys))

    def test_undo_bulk_leaves_what_the_user_did_to_the_user(self):
        keys = self.notes("one", "two", tags=["old"])
        group = self.by("dashboard", organize.bulk_edit, keys, add_tags=["mine"], apply=True)["group"]
        self.assertEqual(sorted(self.ai("undo_bulk", group=group)["kept"]), sorted(keys))
        self.ai("undo_bulk", group=group, apply=True)
        self.assertEqual(self.tags(*keys), [["old", "mine"]] * 2)
        organize.undo_bulk(group, apply=True)
        self.assertEqual(self.tags(*keys), [["old"]] * 2)

    def test_what_the_user_deleted_stays_deleted(self):
        keys = self.notes("one", "two", "three")
        group = self.bulk(keys)
        brain.forget(keys[0])
        path = store.entry_path(keys[1])
        del self.github.files[path]
        self.github.commits += 1
        done = self.back(group)
        self.assertEqual([(n["id"], n["why"]) for n in done["kept"]], [(keys[0], "It was moved to the trash since then.")])
        self.assertTrue(self.row(keys[0])["deleted_at"])
        self.assertNotIn(path, self.github.files)
        # Also when the user deletes one while the undo is on its way.
        group = self.bulk([keys[2]], "again")
        self.github.before_commit = lambda: self.user(brain.forget, keys[2])
        self.assertEqual(self.back(group)["count"], 0)
        self.assertTrue(self.row(keys[2])["deleted_at"])

    def test_a_secret_and_orders_do_not_come_back(self):
        keys = self.notes("one", "two", "three")
        with self.named("Cursor"):
            for key in keys:
                self.in_brain("update", id=key, content=f"clean {key}")
        for key, text in zip(keys, (SECRET, test_history.ORDERS)):
            # An older version of this program stored text like this.
            row = self.row(key)
            row["history"][0]["before"]["text"] = text
            self.github.files[store.entry_path(key)] = store.dump(row)
        self.github.commits += 1
        for found in (self.in_brain("undo", group="latest"), self.in_brain("undo", group="latest", apply=True)):
            why = {n["id"]: n["why"] for n in found["kept"]}
            self.assertEqual(list(why), keys[:2])
            self.assertIn("reads like orders", why[keys[1]])
            self.assertIn("looks like it contains", why[keys[0]])
            self.assertNotIn("abcd1234", json.dumps(found))
        self.assertEqual([self.row(k)["text"] for k in keys[:2]], [f"clean {k}" for k in keys[:2]])
        self.assertEqual(self.row(keys[2])["text"], "three")

    def test_the_latest_changes_of_ai_clients_go_back_together(self):
        kept, gone = self.notes("kept", "gone")
        self.by("dashboard", brain.append, kept, "typed")
        with self.named("Cursor"):
            new = self.in_brain("remember", content="new", project="a")["id"]
            self.in_brain("append", id=kept, addition="first")
            self.in_brain("append", id=kept, addition="second")
            self.in_brain("forget", id=gone)
        done = self.in_brain("undo", group="latest", apply=True)
        self.assertEqual({n["id"]: n["result"] for n in done["notes"]}, {new: "trash", kept: "earlier", gone: "restored"})
        self.assertIn("typed", self.row(kept)["text"])
        self.assertNotIn("first", self.row(kept)["text"])
        with self.assertRaisesRegex(Exception, "already as it was before"):
            self.in_brain("undo", group="latest", apply=True)
        self.in_brain("undo", group=done["group"], apply=True)
        self.assertIn("second", self.row(kept)["text"])

    def test_a_client_takes_back_only_what_ai_clients_changed(self):
        keys = self.notes("one", "two")
        group = self.by("dashboard", organize.bulk_edit, keys, ["mine"], apply=True)["group"]
        with self.assertRaisesRegex(Exception, "The user made this change"):
            self.back(group)
        self.assertEqual(self.tags(*keys), [["mine"]] * 2)
        self.assertEqual(self.cli("undo", "--group", group, "--apply")[1]["count"], 2)
        self.assertEqual(self.tags(*keys), [[], []])

    def test_notes_that_must_stay_out_are_not_named(self):
        shown, private = self.notes("shown") + self.notes("private words", project="secret")
        group = self.bulk([shown, private])
        self.home.mkdir(exist_ok=True)
        (self.home / "hooks.json").write_text(json.dumps(dict(exclude=["secret"])))
        done = self.back(group)
        self.assertEqual(([n["id"] for n in done["notes"]], done["kept"], done["not_shown"]), ([shown], [], 1))
        self.assertNotIn("private", json.dumps(done))
        self.assertEqual(self.tags(private), [["new"]])

    def test_a_group_becomes_a_proposal_when_large_changes_need_a_review(self):
        keys = self.notes("one", "two")
        group = self.bulk(keys)
        proposals.switch(True)
        done = self.back(group, reason="Wrong tag")
        self.assertEqual((done["applied"], done["proposal"]["number"], self.tags(*keys)), (False, 1, [["new"]] * 2))
        self.assertIn("Wrong tag", self.github.pulls[0]["body"])
        self.cli("proposals", "merge", "1", *self.at(1))
        self.assertEqual(self.tags(*keys), [[], []])

    def test_a_lost_answer_does_not_undo_twice(self):
        keys = self.notes("one", "two")
        group = self.bulk(keys)
        commit = store.graphql

        def lost(query, **variables):
            found = commit(query, **variables)
            if query == store.COMMIT:
                raise store.Unconfirmed("lost")
            return found
        with patch.object(store, "graphql", lost):
            self.assertEqual(self.back(group)["count"], 2)
        with self.assertRaisesRegex(Exception, "Nothing can be taken back"):
            self.back(group)
        self.assertEqual(self.tags(*keys), [[], []])

    def test_wrong_requests(self):
        [key] = self.notes("one")
        for given, words in ((dict(), "Pass the id of a memory or a group"), (dict(id=key, group="latest"), "not both"),
                             (dict(group="x"), "no such group"), (dict(group="latest"), "No AI client changed"),
                             (dict(group="x", to_revision=1), "only for one memory")):
            with self.subTest(given), self.assertRaisesRegex(Exception, words):
                self.ai("undo", **given)
        self.assertEqual(self.cli("undo", key)[1]["error"]["message"], "There is no earlier version to restore.")


if __name__ == "__main__":
    unittest.main()
