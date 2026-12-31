import tempfile
import unittest
from pathlib import Path

import brain
import portability
import store
import sync
from test_brain import RepositoryTest

SECRET = "ghp_" + "a1B2" * 9


def item(key, text="", scope="work", **extra):
    return dict(id=key, scope=scope, text=text, **extra)


class Mock:
    """Serve fixed pages. The cursor is the number of the next page."""

    def __init__(self, *pages):
        self.pages_, self.asked, self.failure = pages, [], None

    def pages(self, cursor, scopes):
        number = cursor or 0
        self.asked.append(number)
        if self.failure and number == self.failure[0]:
            raise self.failure[1]
        return dict(items=self.pages_[number] if number < len(self.pages_) else [],
                    cursor=min(number + 1, len(self.pages_)), more=number + 1 < len(self.pages_))


class SyncTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        sync.connect("mock", "default", ["work"])

    def notes(self):
        return {row["text"]: row for row in brain.live(store.load())}

    def test_preview_writes_nothing_and_pages_are_followed(self):
        provider = Mock([item("1", "first")], [item("2", "second")])
        self.assertEqual(sync.sync("mock", provider)["added"], 2)
        self.assertEqual((self.notes(), sync.status("mock")["cursor"]), ({}, None))
        self.assertEqual(sync.sync("mock", provider, apply=True)["added"], 2)
        self.assertEqual(set(self.notes()), {"first", "second"})
        self.assertTrue(store.from_others(self.notes()["first"]))
        with tempfile.TemporaryDirectory() as folder:
            portability.export_notes(Path(folder, "notes.json"))
            portability.import_notes(Path(folder, "notes.json"))
        sync.change_scopes("mock", ["work"])
        self.assertEqual(sync.sync("mock", provider, apply=True)["unchanged"], 2)
        self.assertEqual(len(self.notes()), 2)

    def test_updates_and_deletions_are_previewed_and_local_edits_stay(self):
        sync.sync("mock", Mock([item("1", "first"), item("2", "second")]), apply=True)
        brain.append(self.notes()["second"]["id"], "edited here")
        sync.change_scopes("mock", ["work"])
        later = Mock([item("1", deleted=True), item("2", "second, changed there")])
        preview = sync.sync("mock", later)
        self.assertEqual((preview["trashed"], preview["conflicts"]), (1, 1))
        self.assertIn("first", self.notes())
        sync.sync("mock", later, apply=True)
        self.assertEqual([text.split()[0] for text in self.notes()], ["second"])
        sync.change_scopes("mock", ["work"])
        sync.sync("mock", Mock([item("1", "first")]), apply=True)
        self.assertNotIn("first", self.notes(), "a note in the trash does not come back")

    def test_a_change_there_updates_the_note_and_the_state_is_private(self):
        sync.sync("mock", Mock([item("1", "first")]), apply=True)
        sync.change_scopes("mock", ["work"])
        self.assertEqual(sync.sync("mock", Mock([item("1", "first, revised")]), apply=True)["updated"], 1)
        self.assertEqual(set(self.notes()), {"first, revised"})
        self.assertEqual(sync.state_path("mock").stat().st_mode & 0o777, 0o600)
        sync.state_path("mock").write_text("{")
        with self.assertRaisesRegex(ValueError, "damaged"):
            sync.status("mock")

    def test_echoes_secrets_and_other_scopes_are_left_out(self):
        brain.remember("written here")
        result = sync.sync("mock", Mock([item("1", "written here"), item("2", f"token {SECRET}"),
                                         item("3", "private", scope="home")]), apply=True)
        self.assertEqual((result["echoes"], result["refused"], result["out_of_scope"], result["added"]), (1, 1, 1, 0))
        self.assertNotIn(SECRET, str(result) + sync.state_path("mock").read_text())

    def test_an_interrupted_or_limited_transfer_goes_on_from_the_last_page(self):
        provider = Mock([item("1", "first")], [item("2", "second")])
        provider.failure = 1, ConnectionError()
        with self.assertRaises(ConnectionError):
            sync.sync("mock", provider, apply=True)
        provider.failure = 1, sync.RateLimited(30)
        self.assertEqual(sync.sync("mock", provider, apply=True)["retry_after"], 30)
        provider.failure, provider.asked = None, []
        sync.sync("mock", provider, apply=True)
        self.assertEqual((provider.asked, set(self.notes())), ([1], {"first", "second"}))

    def test_revoked_access_pauses_until_it_is_resumed_and_disconnect_keeps_notes(self):
        sync.sync("mock", Mock([item("1", "first")]), apply=True)
        provider = Mock([item("2", "second")])
        provider.failure = 1, sync.Revoked()
        with self.assertRaises(sync.Revoked):
            sync.sync("mock", provider, apply=True)
        with self.assertRaisesRegex(ValueError, "revoked"):
            sync.sync("mock", provider)
        self.assertFalse(sync.pause("mock", False)["revoked"])
        sync.disconnect("mock")
        self.assertEqual((sync.status("mock"), set(self.notes())), (None, {"first"}))


if __name__ == "__main__":
    unittest.main()
