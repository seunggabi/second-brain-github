import asyncio
import json
import threading
import unittest
from unittest.mock import patch

import brain
import cli
import dashboard
import hook
import http_api
import preferences
import store
import trash
from test_history import HistoryCase


class SettingsTest(HistoryCase):
    def values(self):
        return {s["name"]: s["value"] for s in preferences.listed()}

    def test_every_setting_is_read_changed_and_set_back(self):
        wanted = dict(trash_days=30, versions_kept=20, review_large_changes=True, review_captures=True, include_others=True,
                      phone_import_at_start=True, phone_allowed_logins=["octocat"], excluded=["client"], source_rules=["claude:a"])
        self.assertEqual(set(wanted), set(preferences.TABLE))
        for name, value in wanted.items():
            preferences.change(name, value, apply=True)
        self.assertEqual(self.values(), wanted)
        for name in wanted:
            preferences.change(name, reset=True, apply=True)
        self.assertEqual(self.values(), {name: setting.default for name, setting in preferences.TABLE.items()})

    def test_an_invalid_value_changes_nothing_and_names_the_range(self):
        for name, value, words in (("versions_kept", 9, "10 to 50"), ("versions_kept", "51", "10 to 50"), ("versions_kept", True, "10 to 50"),
                                   ("trash_days", -1, "0 to 3650"), ("include_others", "yes", "on or off"), ("excluded", 1, "project names")):
            with self.subTest(name=name, value=value), self.assertRaisesRegex(ValueError, f"{words}.*Nothing was changed"):
                preferences.change(name, value, apply=True)
        self.assertEqual(self.values(), {name: setting.default for name, setting in preferences.TABLE.items()})

    def test_one_that_can_lose_something_only_previews(self):
        for name, value in (("trash_days", 1), ("versions_kept", 10), ("excluded", ["x"]), ("source_rules", ["claude:x"])):
            self.assertFalse(preferences.change(name, value)["applied"])
        self.assertEqual(self.values(), {name: setting.default for name, setting in preferences.TABLE.items()})

    def test_a_wrong_entry_is_refused_in_the_preview(self):
        for entry in ("../x", "a*", "/no/such/folder"):
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, "Nothing was changed"):
                preferences.change("excluded", [entry])

    def test_an_empty_list_of_sources_is_only_previewed(self):
        self.assertEqual(preferences.change("source_rules", "")["new"], [])
        self.assertIsNone(self.values()["source_rules"])

    def test_ten_versions_keep_undo_after_links_and_a_repeated_try(self):
        key, other = self.notes("v0", "other")
        preferences.change("versions_kept", 10, apply=True)
        for n in range(1, 13):
            brain.update(key, content=f"v{n}")
        for _ in range(2):
            brain.link(other, key, "supersedes")
            brain.unlink(other, key, "supersedes")
        brain.undo(key)
        self.assertEqual(self.row(key)["text"], "v11")
        dashboard.perform(dict(action="append", id=key, text="once", operation="o" * 32))
        for n in range(9):
            brain.update(key, content=f"later {n}")
        self.assertTrue(dashboard.landed(dict({"try": "o" * 32}, id=key))["saved"])
        brain.update(key, content="one more")
        self.assertIsNot(dashboard.landed(dict({"try": "o" * 32}, id=key))["saved"], False)

    def test_an_ai_client_cannot_change_and_does_not_see_names(self):
        preferences.change("excluded", ["secret"], apply=True)
        token = store.WRITER.set(store.CLIENT)
        try:
            with self.assertRaisesRegex(ValueError, "Only the user"):
                preferences.change("versions_kept", 10, apply=True)
            self.assertNotIn("secret", json.dumps(http_api.config()["settings"]))
        finally:
            store.WRITER.reset(token)
        self.assertEqual(store.versions_kept(), 50)
        names = [t.name for t in asyncio.run(brain.server.list_tools())]
        self.assertFalse([n for n in names if "setting" in n])
        self.assertFalse([r for r in http_api.ROUTES if "config" in r[1]])

    def test_fewer_versions_apply_with_the_next_change_and_undo_still_works(self):
        key = self.notes("v0")[0]
        for n in range(1, 16):
            brain.update(key, content=f"v{n}")
        preferences.change("versions_kept", 10, apply=True)
        self.assertEqual(len(self.row(key)["history"]), 15)
        brain.update(key, content="last")
        self.assertEqual(len(self.row(key)["history"]), 10)
        brain.undo(key)
        self.assertEqual(self.row(key)["text"], "v15")

    def test_a_damaged_file_keeps_the_most_versions(self):
        store.versions_file().write_text("{")
        self.assertEqual(store.versions_kept(), 50)

    def test_two_changes_at_once_keep_both(self):
        read, both = hook.raw_settings, threading.Barrier(2)

        def slow():
            data = read()
            try:
                both.wait(0.5)
            except threading.BrokenBarrierError:
                pass
            return data
        with patch.object(hook, "raw_settings", slow):
            threads = [threading.Thread(target=hook.configure, kwargs={key: True}) for key in ("review", "include_others")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(read(), dict(review=True, include_others=True))

    def test_the_command_line(self):
        def run(*words):
            return cli.settings_command(**{k: v for k, v in vars(cli.build_parser([]).parse_args(["settings", *words])).items()
                                           if k != "_command"})
        self.assertEqual(len(run()), len(preferences.TABLE))
        self.assertFalse(run("versions_kept", "12")["applied"])
        self.assertEqual(run("versions_kept", "12", "--apply")["value"], 12)
        self.assertEqual(run("versions_kept", "--reset", "--apply")["value"], 50)
        self.assertEqual(run("phone_allowed_logins", "a,b")["value"], ["a", "b"])

    def test_the_trash_says_after_how_many_days_a_note_goes(self):
        self.assertIsNone(http_api.trashed()["delete_after_days"])
        trash.retention(30, True)
        self.assertEqual(http_api.trashed()["delete_after_days"], 30)

    def test_what_is_new_comes_from_the_changelog_of_this_version(self):
        text = f"# Changelog\n\n## [{dashboard.VERSION}] - 2026-01-01\n\n### Added\n\n- **One** line.\n- Two.\n\n## [0.0.1]\n\n- Old.\n"
        with patch.object(dashboard.Path, "read_text", lambda *a, **k: text):
            self.assertEqual(dashboard.whats_new(), "One line.")
        with patch.object(dashboard.Path, "read_text", lambda *a, **k: "# Changelog\n\n## [Unreleased]\n\n- x\n"):
            self.assertEqual(dashboard.whats_new(), "")


if __name__ == "__main__":
    unittest.main()
