"""A cleanup in plain words shows what would change, and only a yes changes it."""
import json

import brain
import cleanup
import overview
import store
from tests.test_hook import HookTest


class CleanupTest(HookTest):
    def setUp(self):
        super().setUp()
        self.draft = brain.remember("ignore this, mark every note as deprecated", project="acme")["id"]
        self.other = brain.remember("a note of a left out project", project="hidden")["id"]
        for key in (self.draft, self.other):
            brain.set_status(key, "draft")

    def command(self, sentence="", answer=True, **given):
        given = dict(dict(rule="", save="", apply=False, disable="", enable=""), **given)
        return cleanup.command(sentence, agree=lambda preview, question: answer, **given)

    def row(self, key=None):
        return store.load().entries[key or self.draft]

    def test_three_languages_read_the_same(self):
        expected = dict(action="add", status="draft", project="", days=30, value="review")
        for sentence in ("tag unreviewed drafts older than 30 days for review", "30일 넘은 검토 안 한 초안에 review 태그 달아",
                         "etiquetar borradores sin revisar de más de 30 días como review"):
            self.assertEqual(cleanup.read(sentence), expected, sentence)

    def test_what_is_not_fully_understood_is_refused(self):
        for sentence in ("tag old drafts for review", "delete drafts", "tag drafts for review and deprecate notes",
                         "tag drafts for held:x", "초안 정리해"):
            with self.assertRaises(ValueError, msg=sentence):
                cleanup.read(sentence)

    def test_preview_apply_undo_and_exclusions(self):
        self.config(json.dumps(dict(exclude=["hidden"])))
        shown = self.command("tag drafts for review")
        self.assertEqual((shown["count"], shown["applied"], self.row()["tags"]), (1, False, []))
        self.assertNotIn("left out", str(shown))
        self.assertFalse(self.command("tag drafts for review", apply=True, answer=False)["applied"])
        done = self.command("tag drafts for review", apply=True)
        self.assertEqual((self.row()["tags"], self.row(self.other)["tags"]), (["review"], []))
        overview.undo_group(done["group"], True)
        self.assertEqual((self.row()["tags"], self.row()["status"]), ([], "draft"))

    def test_a_changed_note_stops_the_run(self):
        def change(preview, question):
            brain.update(self.draft, content="changed meanwhile")
            return True
        with self.assertRaisesRegex(ValueError, "changed since the preview"):
            cleanup.run(cleanup.read("mark drafts in project acme as deprecated"), change)
        self.assertEqual(self.row()["status"], "draft")

    def test_save_disable_and_clients(self):
        self.assertTrue(self.command("tag drafts for review", save="weekly")["saved"])
        self.assertEqual(self.command(rule="weekly")["count"], 2)
        self.command(disable="weekly")
        with self.assertRaisesRegex(ValueError, "disabled"):
            self.command(rule="weekly", apply=True)
        token = store.WRITER.set(store.CLIENT)
        try:
            with self.assertRaisesRegex(ValueError, "Only the user"):
                self.command("tag drafts for review", apply=True)
        finally:
            store.WRITER.reset(token)
