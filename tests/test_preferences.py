import asyncio
import contextvars
import json
import os
import threading
import unittest
from unittest.mock import patch

import brain
import cli
import dashboard
import hook
import http_api
import preferences
import proposals
import search_text
import sources
import store
import trash
from starlette.testclient import TestClient
from tests.test_history import HistoryCase


class SettingsTest(HistoryCase):
    def values(self):
        return {s["name"]: s["value"] for s in preferences.listed()}

    def test_every_setting_is_read_changed_and_set_back(self):
        wanted = dict(auto_link_confidence=80, trash_days=30, versions_kept=20, review_large_changes=True, review_captures=True, include_others=True,
                      phone_import_at_start=True, phone_allowed_logins=["octocat"], excluded=["client"], source_rules=["claude:a"],
                      search_least_meaning=40, search_least_letters=60, set_clear_dates=True)
        self.assertEqual(set(wanted), set(preferences.TABLE))
        for name, value in wanted.items():
            preferences.change(name, value, apply=True)
        self.assertEqual(self.values(), wanted)
        for name in wanted:
            preferences.change(name, reset=True, apply=True)
        self.assertEqual(self.values(), {name: setting.default for name, setting in preferences.TABLE.items()})

    def test_an_invalid_value_changes_nothing_and_names_the_range(self):
        for name, value, words in (("versions_kept", 9, "10 to 50"), ("versions_kept", "51", "10 to 50"), ("versions_kept", True, "10 to 50"),
                                   ("trash_days", -1, "0 to 3650"), ("auto_link_confidence", 59, "60 to 100"), ("auto_link_confidence", 101, "60 to 100"), ("search_least_meaning", 9, "10 to 60"), ("search_least_meaning", 61, "10 to 60"), ("search_least_letters", 19, "20 to 100"), ("include_others", "yes", "on or off"), ("excluded", 1, "project names")):
            with self.subTest(name=name, value=value), self.assertRaisesRegex(ValueError, f"{words}.*Nothing was changed"):
                preferences.change(name, value, apply=True)
        self.assertEqual(self.values(), {name: setting.default for name, setting in preferences.TABLE.items()})

    def test_one_that_can_lose_something_only_previews(self):
        for name, value in (("trash_days", 1), ("auto_link_confidence", 60), ("versions_kept", 10), ("excluded", ["x"]), ("source_rules", ["claude:x"])):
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
        # perform leaves the operation in its context, which in the server ends with the request.
        contextvars.copy_context().run(dashboard.perform, dict(action="append", id=key, text="once", operation="o" * 32))
        for n in range(9):
            brain.update(key, content=f"later {n}")
        self.assertTrue(dashboard.landed(dict({"try": "o" * 32}, id=key))["saved"])
        brain.update(key, content="one more")
        self.assertIsNot(dashboard.landed(dict({"try": "o" * 32}, id=key))["saved"], False)

    def test_a_list_that_changed_elsewhere_is_not_replaced(self):
        for name, first, second, mine in (("excluded", "old", "secret-client", ["old", "new"]),
                                          ("source_rules", "claude:old", "claude:other", ["claude:new"]),
                                          ("phone_allowed_logins", "old", "other", ["new"])):
            with self.subTest(name=name):
                preferences.change(name, [first], apply=True)
                seen = self.values()[name]
                preferences.change(name, [first, second], apply=True)
                for more in (dict(value=mine), dict(reset=True)):
                    with self.assertRaisesRegex(ValueError, "changed since it was read"):
                        dashboard.ACTIONS["set_setting"](dict(name=name, seen=seen, apply=True, **more))
                self.assertEqual(self.values()[name], [first, second])

    def test_opening_something_needs_apply_and_closing_does_not(self):
        for name, opening in (("include_others", True), ("phone_import_at_start", True), ("review_large_changes", False),
                              ("review_captures", False)):
            with self.subTest(name=name):
                preferences.change(name, not opening, apply=True)
                self.assertFalse(preferences.change(name, opening)["applied"])
                self.assertIs(self.values()[name], not opening)
                preferences.change(name, opening, apply=True)
                self.assertTrue(preferences.change(name, not opening)["applied"])

    def test_a_client_gets_no_path_of_a_damaged_file(self):
        proposals.settings_file().write_text("{")
        self.assertIn(str(proposals.settings_file()), {s["name"]: s for s in preferences.listed()}["review_large_changes"]["problem"])
        token = store.WRITER.set(store.CLIENT)
        try:
            self.assertNotIn(os.environ["HOME"], json.dumps(http_api.config()))
        finally:
            store.WRITER.reset(token)
        preferences.change("review_large_changes", True)
        self.assertIs(self.values()["review_large_changes"], True)

    def test_setting_the_rules_of_a_profile_back_names_the_base_rules(self):
        sources.write([("claude", "base")])
        with patch.dict(os.environ, BRAIN_PROFILE="work"):
            preferences.change("source_rules", add=["claude:own"], apply=True)
            self.assertIn("base profile", preferences.change("source_rules", reset=True)["note"])
            done = preferences.change("source_rules", reset=True, apply=True)
        self.assertEqual((done["value"], "base profile" in done["note"]), (["claude:base"], True))

    def test_the_http_app_refuses_every_change(self):
        app = http_api.create_app("secret", "127.0.0.1:8899")
        preferences.change("versions_kept", 20, apply=True)
        with TestClient(app, base_url="http://127.0.0.1:8899", headers={"Authorization": "Bearer secret"}) as client:
            self.assertIn("cli.py settings", client.get("/config").json()["settings_change"])
            for method in ("PATCH", "PUT", "POST", "DELETE"):
                for path, status in (("/config", 405), ("/config/versions_kept", 404)):
                    body = dict(name="versions_kept", value=10, apply=True, versions_kept=10)
                    self.assertEqual(client.request(method, path, json=body).status_code, status, (method, path))
        self.assertEqual(store.versions_kept(), 20)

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
        self.assertEqual([s["name"] for s in run() if not s.get("fixed")], list(preferences.TABLE))
        self.assertEqual([s for s in run() if s.get("fixed")], preferences.ranking())
        self.assertFalse(run("versions_kept", "12")["applied"])
        self.assertEqual(run("versions_kept", "12", "--apply")["value"], 12)
        self.assertEqual(run("versions_kept", "--reset", "--apply")["value"], 50)
        self.assertRaisesRegex(ValueError, "--add", run, "phone_allowed_logins", "a,b")
        self.assertEqual(run("phone_allowed_logins", "--add", "a", "--add", "@b", "--apply")["value"], ["a", "b"])
        shown = run("phone_allowed_logins", "--remove", "a")
        self.assertEqual((shown["applied"], shown["removed"], shown["value"]), (False, ["a"], ["a", "b"]))
        run("excluded", "--add", "one, two", "--apply")
        run("excluded", "--add", "three", "--apply")
        self.assertEqual(run("excluded")["value"], ["one, two", "three"])

    def test_the_trash_says_after_how_many_days_a_note_goes(self):
        self.assertIsNone(http_api.trashed()["delete_after_days"])
        trash.retention(30, True)
        self.assertEqual(http_api.trashed()["delete_after_days"], 30)

    def test_the_trash_says_who_deleted_a_note_and_how_long_it_stays(self):
        key = self.notes("gone")[0]

        def listed():
            return dashboard.load(dict(query="", mode="keyword", tag="", project=""))["trash"][0]
        self.by("cli", brain.forget, key)
        row = listed()
        self.assertEqual((row["deleted_by"], row["days_left"]), ("Command line", None))
        trash.retention(30, True)
        self.assertEqual(listed()["days_left"], 30)
        self.assertEqual(trash.days_left(dict(deleted_at="2000-01-01T00:00:00+00:00"), 30), 0)
        self.assertIsNone(trash.days_left(dict(deleted_at="soon"), 30))
        self.assertEqual(trash.deleted_by(dict(history=[])), "")

    def test_what_is_new_comes_from_the_changelog_of_this_version(self):
        text = f"# Changelog\n\n## [{dashboard.VERSION}] - 2026-01-01\n\n### Added\n\n- **One** line.\n- Two.\n\n## [0.0.1]\n\n- Old.\n"
        with patch.object(dashboard.Path, "read_text", lambda *a, **k: text):
            self.assertEqual(dashboard.whats_new(), "One line.")
        with patch.object(dashboard.Path, "read_text", lambda *a, **k: "# Changelog\n\n## [Unreleased]\n\n- x\n"):
            self.assertEqual(dashboard.whats_new(), "")


class SearchTest(HistoryCase):
    """Notes that only the meaning or only letters find, with made-up closeness, so that no model is needed."""

    def found(self, similarity, letters, long=False):
        import numpy as np

        text = "a garden " * 200 if long else "a garden"
        row = dict(id="a" * 32, project="p", text=text, tags=[], status="active", created_at="2026-01-01")
        with patch.object(brain, "embedding_model", lambda: None), patch.object(brain, "shared", lambda *given: list(given[1]) and np.array([letters])), \
                patch.object(brain.memo, "embed", lambda model, query, texts, embed: (np.array([1.0]), np.array([[similarity]] * len(texts)))):
            return bool(brain.rank([row], "flowers", "", "hybrid", drop_weak=True))

    def test_the_defaults_are_the_measured_values(self):
        self.assertEqual(brain.least_needed(), (0.2, 0.3, 0.34))
        for similarity, letters, long, there in ((0.2, 0, False, True), (0.1999, 0, False, False), (0.3, 0, True, True), (0.2999, 0, True, False), (0, 0.34, False, True), (0, 0.33, False, False)):
            with self.subTest(similarity=similarity, letters=letters, long=long):
                self.assertEqual(self.found(similarity, letters, long), there)

    def test_a_choice_decides_what_is_found(self):
        preferences.change("search_least_meaning", 40)
        self.assertEqual([self.found(*given) for given in ((0.39, 0), (0.4, 0), (0.49, 0, True), (0.5, 0, True), (0, 0.34))], [False, True, False, True, True])
        preferences.change("search_least_letters", 60)
        self.assertEqual([self.found(*given) for given in ((0, 0.59), (0, 0.6), (0.4, 0))], [False, True, True])
        preferences.change("search_least_meaning", reset=True)
        self.assertEqual(brain.least_needed(), (0.2, 0.3, 0.6))

    def test_recall_names_a_higher_setting_when_it_finds_nothing(self):
        def recalled(similarity=0.1):
            import numpy as np

            with patch.object(brain, "model_state", lambda: "ready"), patch.object(brain, "embedding_model", lambda: None), \
                    patch.object(brain, "embed", lambda texts: np.ones((len(texts), 1))), \
                    patch.object(brain.memo, "embed", lambda model, query, texts, embed: (np.array([1.0]), np.array([[similarity]] * len(texts)))):
                return brain.recall("flowers")
        preferences.change("search_least_meaning", 40)
        # Without notes no setting is the reason.
        self.assertNotIn("settings_help", recalled())
        brain.save_memory("a garden")
        self.assertIn("search_least_meaning is 40, above its default of 20,", recalled()["settings_help"])
        self.assertNotIn("letters", recalled()["settings_help"])
        self.assertNotIn("settings_help", recalled(0.5))
        preferences.change("search_least_meaning", 10)
        self.assertNotIn("settings_help", recalled(0.05))
        preferences.change("search_least_meaning", reset=True)
        self.assertEqual(set(recalled()), {"mode", "semantic_model", "results"})

    def test_a_damaged_file_means_the_defaults(self):
        for text in ("{", "[]", "null", '{"meaning": "40"}', '{"meaning": true}', '{"meaning": 0, "letters": 101}'):
            with self.subTest(text):
                search_text.needed_file().parent.mkdir(parents=True, exist_ok=True)
                search_text.needed_file().write_text(text)
                self.assertEqual(search_text.needed(), search_text.NEEDED)

    def test_a_client_reads_what_decides_the_order_and_changes_nothing(self):
        token = store.WRITER.set(store.CLIENT)
        self.addCleanup(store.WRITER.reset, token)
        with patch.object(store, "repository", lambda: "me/notes"):
            told = http_api.config()
        for setting in told["settings"]:
            if setting["name"].startswith("search_"):
                self.assertTrue(setting["about"].endswith(".") and setting["range"] and setting["default"] == setting["value"])
        self.assertEqual({r["name"]: r["value"] for r in told["search_order"] if type(r["value"]) is int},
                         dict(search_fusion=brain.FUSION, search_long_note=search_text.LONG_NOTE, search_part=search_text.PART, search_letters=search_text.MAX_GRAMS))
        self.assertRaisesRegex(ValueError, "Only the user", preferences.change, "search_least_meaning", 40, apply=True)
        self.assertRaisesRegex(ValueError, "Only the user", preferences.change, "search_fusion", 1, apply=True)
        self.assertEqual(search_text.needed(), search_text.NEEDED)


if __name__ == "__main__":
    unittest.main()
