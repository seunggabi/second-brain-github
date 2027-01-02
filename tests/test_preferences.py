import asyncio
import contextvars
import json
import os
import subprocess
import sys
import threading
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import brain
import choices
import cli
import dashboard
import decisions
import digest
import excluded
import hook
import http_api
import preferences
import profiles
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
                      phone_import_at_start=True, phone_allowed_logins=["octocat"], excluded=["client"], source_rules=["claude:a"], recall_budgets=["claude:1500", "codex:800"],
                      search_least_meaning=40, search_least_letters=60, set_clear_dates=True, rank_by_votes=True, keep_unsent=True, mask_contacts=True, local_copy=False, client_rights=["claude:a:read"],
                      snippet_length=400, old_note_days=180, decision_review_days=60, trigger_least_meaning=35, burst_notes=40)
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
                              ("review_captures", False), ("mask_contacts", False), ("local_copy", False)):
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

    def test_setting_the_rules_of_a_profile_back_gives_the_default(self):
        sources.write([("claude", "base")])
        with patch.dict(os.environ, BRAIN_PROFILE="work"):
            sources.write([("codex", "work")])
            asked = preferences.change("source_rules", reset=True)
            done = preferences.change("source_rules", reset=True, apply=True)
            self.assertEqual((done["value"], sources.rules()), (None, None))
            self.assertEqual((asked["applied"], asked["note"]), (False, preferences.ALL_HERE))
            # A damaged file of the profile is not set back without the question.
            (profiles.home() / "sources.json").write_text("{")
            self.assertFalse(preferences.change("source_rules", reset=True)["applied"])
        self.assertEqual(sources.rules(), [("claude", "base")])
        # A second "allow" must not win over the first, which would read as every source.
        with patch.dict(os.environ, BRAIN_PROFILE="work"):
            (profiles.home() / "sources.json").write_text('{"allow": ["claude:one"], "allow": null}')
            with self.assertRaises(RuntimeError):
                sources.rules()
        # The base profile has no other rules behind it, so null there is damage.
        (profiles.base() / "sources.json").write_text('{"allow": null}')
        with self.assertRaises(RuntimeError):
            sources.rules()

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
        read, both = excluded.raw_settings, threading.Barrier(2)

        def slow():
            data = read()
            try:
                both.wait(0.5)
            except threading.BrokenBarrierError:
                pass
            return data
        with patch.object(excluded, "raw_settings", slow):
            threads = [threading.Thread(target=excluded.configure, kwargs={key: True}) for key in ("review", "include_others")]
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


class NumbersTest(HistoryCase):
    """The five values that were fixed before. Each is read where it counts, and the defaults are the values of then."""

    def test_the_defaults_are_the_values_of_before(self):
        self.assertEqual({name: preferences.TABLE[name].default for name in choices.RANGES},
                         dict(old_note_days=365, burst_notes=30, trigger_least_meaning=40, snippet_length=200, decision_review_days=30))
        self.assertEqual((digest.STALE_DAYS, digest.BURST_MINUTES), (dict(draft=30, temporary=30, unchanged=365), 10))

    def test_both_ends_of_each_range_are_taken_and_nothing_beyond(self):
        for name, (low, high) in choices.RANGES.items():
            for value in (low, high):
                with self.subTest(name=name, value=value):
                    self.assertEqual(preferences.change(name, str(value), apply=True)["value"], value)
            for value in (low - 1, high + 1, 0, -1, True, 1.5, "x"):
                with self.subTest(name=name, value=value), self.assertRaisesRegex(ValueError, f"{low} to {high}.*Nothing was changed"):
                    preferences.change(name, value, apply=True)
            self.assertEqual(choices.chosen(name, None), high)

    def test_a_looser_limit_asks_and_a_stricter_one_does_not(self):
        for name, looser, stricter in (("burst_notes", 60, 10), ("trigger_least_meaning", 30, 100)):
            with self.subTest(name=name):
                self.assertFalse(preferences.change(name, looser)["applied"])
                self.assertEqual(choices.read(choices.path, choices.RANGES).get(name), None)
                self.assertTrue(preferences.change(name, stricter)["applied"])
                # Back to the default is looser too.
                self.assertFalse(preferences.change(name, reset=True)["applied"])
                self.assertEqual(choices.chosen(name, None), stricter)

    def test_an_ai_client_changes_none_of_them(self):
        token = store.WRITER.set(store.CLIENT)
        self.addCleanup(store.WRITER.reset, token)
        for name, (low, high) in choices.RANGES.items():
            for more in (dict(value=low), dict(value=high), dict(reset=True)):
                with self.subTest(name=name, **more), self.assertRaisesRegex(ValueError, "Only the user"):
                    preferences.change(name, apply=True, **more)
        self.assertFalse(choices.path().exists())

    def test_what_is_damaged_or_out_of_range_means_the_default(self):
        choices.path().parent.mkdir(parents=True, exist_ok=True)
        for text in ("", "{", "[]", "null", "\ud800".encode("utf-8", "surrogatepass"), '{"burst_notes": 1000000}', '{"burst_notes": 0}', '{"burst_notes": "20"}', '{"burst_notes": true}',
                     '{"burst_notes": 20.0}', '{"burst_notes": NaN}', "[" * 100_000):
            with self.subTest(text=text[:30]):
                choices.path().write_bytes(text if isinstance(text, bytes) else text.encode())
                self.assertEqual(choices.chosen("burst_notes", 30), 30)
        # One wrong number, or one that only a newer version knows, leaves the others alone.
        choices.path().write_text('{"burst_notes": 1000000, "later": 1, "snippet_length": 400}')
        self.assertEqual((choices.chosen("burst_notes", 30), choices.chosen("snippet_length", 200)), (30, 400))
        preferences.change("old_note_days", 90)
        self.assertEqual(json.loads(choices.path().read_text()), dict(snippet_length=400, old_note_days=90))

    def broken(self, file):
        """Break the file in the two ways that differ from having none, and put it back to one without a chosen number."""
        file.parent.mkdir(parents=True, exist_ok=True)
        for name in ("half a file", "no right to read"):
            file.write_text('{"burst_notes": 10, "snippet_length": 400, "meaning": 40, "letters": 60}')
            if name == "half a file":
                file.write_text('{"burst_notes": 10, "snip')
            elif os.geteuid():
                file.chmod(0)
            else:
                continue
            with self.subTest(name, file=file.name):
                yield name
            file.unlink(missing_ok=True)

    def test_a_file_that_cannot_be_read_is_named_and_a_change_asks_first(self):
        def command(*words):
            return cli.settings_command(**{k: v for k, v in vars(cli.build_parser([]).parse_args(["settings", *words])).items() if k != "_command"})

        def page(**given):
            return dashboard.ACTIONS["set_setting"](dict(given, seen=None))
        for file, name, value, names in ((choices.path(), "burst_notes", 20, list(choices.RANGES)),
                                         (search_text.needed_file(), "search_least_meaning", 30, ["search_least_meaning", "search_least_letters"])):
            for _ in self.broken(file):
                listed = {s["name"]: s for s in dashboard.ACTIONS["settings"]({})}
                self.assertEqual([n for n, s in listed.items() if "problem" in s], [n for n in listed if n in names])
                for shown in (listed[name], command(name)):
                    self.assertIn(f"{file} cannot be read", shown["problem"])
                    self.assertIsNone(shown["value"])
                before = file.stat()
                for done in (page(name=name, value=str(value)), command(name, str(value)), page(name=name, reset=True), command(name, "--reset")):
                    self.assertEqual((done["applied"], done["note"]), (False, preferences.LOST))
                self.assertEqual((file.stat().st_size, file.stat().st_ino), (before.st_size, before.st_ino))
                # Everything else goes on with the defaults.
                self.assertEqual((choices.chosen("burst_notes", 30), search_text.needed()), (30, search_text.NEEDED))
                brain.recall("garden"), brain.review_stale(), digest.burst(store.load())
                done = page(name=name, value=str(value), apply=True)
                self.assertEqual((done["applied"], done["value"], "note" in done, "problem" in done), (True, value, False, False))
        # Without a file nothing is wrong and nothing is lost.
        self.assertFalse([s for s in preferences.listed() if "problem" in s])
        self.assertTrue(command("snippet_length", "300")["applied"])

    def test_the_question_says_looser_also_when_the_file_cannot_be_read(self):
        for _ in self.broken(choices.path()):
            for name, looser, stricter in (("burst_notes", 60, 10), ("trigger_least_meaning", 30, 100)):
                self.assertIn("looser than the default", preferences.change(name, looser)["note"])
                self.assertEqual(preferences.change(name, stricter)["note"], preferences.LOST)

    def test_a_settings_folder_that_cannot_be_read_stops_nothing(self):
        choices.path().parent.mkdir(parents=True, exist_ok=True)
        with patch.object(Path, "is_dir", side_effect=PermissionError), patch.object(Path, "read_text", side_effect=PermissionError):
            self.assertEqual(choices.numbers(), {})

    def test_a_folder_in_the_place_of_a_file_is_named_and_stays(self):
        for file, name in ((choices.path(), "snippet_length"), (search_text.needed_file(), "search_least_meaning")):
            file.mkdir(parents=True)
            self.assertIn(f"{file} is a folder", preferences.shown(name)["problem"])
            for apply in (False, True):
                with self.assertRaisesRegex(ValueError, "is a folder"):
                    preferences.change(name, reset=True, apply=apply)
            self.assertTrue(file.is_dir())

    def test_readers_never_see_half_a_file_and_writers_keep_the_other_numbers(self):
        preferences.change("snippet_length", 100)
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import preferences\n"
                "for n in range(40): preferences.change(sys.argv[2], int(sys.argv[3]) + n, apply=True)")
        src = os.path.dirname(choices.__file__)
        writers = [subprocess.Popen([sys.executable, "-c", code, src, name, low]) for name, low in (("old_note_days", "90"), ("decision_review_days", "1"))]
        while any(w.poll() is None for w in writers):
            self.assertEqual(choices.chosen("snippet_length", None), 100)
        self.assertEqual([w.returncode for w in writers], [0, 0])
        self.assertEqual(choices.read(choices.path, choices.RANGES), dict(snippet_length=100, old_note_days=129, decision_review_days=40))

    def test_a_note_is_old_after_the_chosen_days(self):
        key = self.notes("Plain old fence")[0]

        def reasons(days):
            day = (date.fromisoformat(brain.today()) - timedelta(days=days)).isoformat() + "T12:00:00+00:00"
            row = dict(store.load().entries[key], created_at=day, updated_at=day)
            return [why for _, why in digest.stale(SimpleNamespace(entries={key: row}), "", brain.today())]
        self.assertEqual([reasons(n) for n in (362, 367)], [[], [["unchanged_for_a_year"]]])
        for chosen in choices.RANGES["old_note_days"]:
            preferences.change("old_note_days", chosen)
            self.assertEqual([reasons(n) for n in (chosen - 3, chosen + 2)], [[], [["unchanged_for_long"]]])

    def test_a_burst_waits_from_the_chosen_number(self):
        for most in choices.RANGES["burst_notes"]:
            with self.subTest(most=most):
                preferences.change("burst_notes", most, apply=True)
                new = {f"{n:032x}": store.new_entry(f"note {n}", "p") for n in range(most)}
                self.assertTrue(digest.burst(SimpleNamespace(entries=new)))
                new.popitem()
                self.assertFalse(digest.burst(SimpleNamespace(entries=new)))
                checked = {k: dict(r, history=[dict(action="keep", at=store.now())]) for k, r in new.items()}
                self.assertFalse(digest.kept_in_burst(SimpleNamespace(entries=checked)))
                checked["last"] = dict(store.new_entry("last", "p"), history=[dict(action="keep", at=store.now())])
                self.assertTrue(digest.kept_in_burst(SimpleNamespace(entries=checked)))
        # The loosest value still holds what an AI client writes.
        self.assertEqual(["held" in brain.remember(f"fact {n}", "p") for n in range(62)], [False] * 60 + [True] * 2)

    def test_a_trigger_comes_up_from_the_chosen_closeness(self):
        import numpy as np

        def fits(score):
            vectors = {"flight": (1.0, 0.0), "plane": (score, (1 - score * score) ** 0.5)}
            return bool(decisions.closeness("plane", ["flight"], lambda texts: np.array([vectors[t] for t in texts]))["flight"])
        self.assertEqual([fits(n) for n in (0.39, 0.4)], [False, True])
        for chosen in (30, 70):
            preferences.change("trigger_least_meaning", chosen, apply=True)
            self.assertEqual([fits(n) for n in (chosen / 100 - 0.01, chosen / 100)], [False, True])

    @unittest.skipUnless(brain.model_state() == "ready", "embedding model is not cached")
    def test_the_lowest_closeness_does_not_bring_up_a_trigger_for_everything(self):
        tune = Path(__file__).parents[1].joinpath("benchmarks/standing.txt").read_text("utf-8").split("\n[tune]\n")[1].split("\n[held]")[0]
        rows = [line.split("|") for line in tune.strip().splitlines()]
        preferences.change("trigger_least_meaning", 30, apply=True)
        counted = lambda at: [bool(decisions.closeness(q, [row[0]], brain.embed)[row[0]]) for row in rows for q in row[at].split(";")]
        meant, others = counted(1), counted(2)
        self.assertGreater(sum(meant) / len(meant), 0.4)
        self.assertLess(sum(others) / len(others), 0.05)

    def test_a_snippet_has_the_chosen_length(self):
        brain.remember("garden " * 400, "p")
        quoted = lambda: [len(brain.recall("garden")["results"][0]["snippet"]), len(dashboard.ask(dict(question="garden", project="p"))["evidence"][0]["snippet"])]
        # A cut at a space is one letter shorter.
        for chosen in (None, *choices.RANGES["snippet_length"]):
            if chosen:
                preferences.change("snippet_length", chosen)
            for length in quoted():
                self.assertIn(length, range((chosen or 200) - 1, (chosen or 200) + 1))

    def test_the_first_review_of_a_decision_is_suggested_after_the_chosen_days(self):
        key = decisions.record_decision("Ships in March", 70, "2020-03-01", "a")["id"]
        suggested = lambda: decisions.next_interval(store.load().entries[key])
        self.assertEqual(suggested(), 30)
        for chosen in (1, 365):
            preferences.change("decision_review_days", chosen)
            self.assertEqual(suggested(), chosen)
            # What the page offers has to be accepted.
            self.assertTrue(decisions.review(key, suggested())["changed"])
            self.assertEqual(suggested(), max(1, chosen // 2))
            brain.undo(key)

    def test_the_list_for_review_names_the_days_beside_the_fixed_reason(self):
        with patch.object(store, "now", lambda: (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()):
            brain.remember("Plain old fence", "p")
        told = lambda: [(i["reasons"], i.get("old_after_days")) for i in brain.review_stale()["items"]]
        self.assertEqual(told(), [(["unchanged_for_a_year"], None)])
        preferences.change("old_note_days", 90)
        self.assertEqual(told(), [(["unchanged_for_long"], 90)])
        self.assertEqual(brain.recall("fence")["results"][0]["may_be_outdated"], ["unchanged_for_long"])

    def test_each_call_reads_the_numbers_at_most_once(self):
        """With whole, missing and damaged files, and a recall that also compares triggers of two projects."""
        import numpy as np

        self.notes(*(f"garden {n}" for n in range(25)))
        for project in ("p", "default"):
            decisions.add_standing_instruction(f"Water it in {project}", project, ["flowers"])
        calls, read = [], choices.read
        embed = lambda texts: np.ones((len(texts), 1))
        runs = dict(recall=lambda: brain.recall("garden", topK=20, project="p"), list=brain.review_stale,
                    page=lambda: dashboard.load(dict(query="garden", mode="keyword", tag="", project="")),
                    ask=lambda: dashboard.ask(dict(question="garden", project="a"))["evidence"],
                    start=lambda: hook.start("claude", dict(source="startup"), ["/p"]))
        for text in (None, '{"snippet_length": 400}', '{"snippet_length": 4', ""):
            if text is not None:
                choices.path().write_text(text)
            for name, run in runs.items():
                calls.clear()
                with self.subTest(name, text=text), patch.object(choices, "read", lambda file, ranges: calls.append(ranges) or read(file, ranges)), \
                        patch.object(hook, "project_for", lambda folder: "p"), patch.object(brain, "embed", embed), \
                        patch.object(brain, "search", lambda rows, *_, **__: (rows, "hybrid")):
                    found = run()
                    self.assertTrue(found)
                    if name == "recall":
                        self.assertEqual((found["standing_instruction"]["matched"], len(found["general_instructions"])), ("similar meaning", 1))
                    self.assertLessEqual(len([r for r in calls if r is choices.RANGES]), 1)

    def test_a_search_reads_its_least_values_as_often_for_many_results_as_for_one(self):
        import numpy as np

        self.notes(*(f"garden {n} " + "and more " * 200 for n in range(25)))
        calls, read = [], choices.read
        # What the model finds without a word of the query needs the least values, in a long note too.
        ranked = lambda count: lambda rows, *_, **__: ([dict(r, similarity=0.9, part=r["text"][:300]) for r in rows[:count]], "hybrid")
        runs = dict(recall=lambda: brain.recall("flowers", topK=25)["results"],
                    ask=lambda: dashboard.ask(dict(question="flowers", project="a"))["evidence"],
                    page=lambda: [r for r in dashboard.load(dict(query="flowers", mode="hybrid", tag="", project=""))["rows"]])
        for name, run in runs.items():
            seen = []
            for count in (1, 25):
                calls.clear()
                with patch.object(choices, "read", lambda file, ranges: calls.append(ranges) or read(file, ranges)), patch.object(brain, "search", ranked(count)), \
                        patch.object(brain, "embed", lambda texts: np.ones((len(texts), 1))):
                    found = run()
                seen.append((len(found), len([r for r in calls if r is search_text.RANGES])))
            with self.subTest(name):
                self.assertGreater(seen[1][0], 1)
                self.assertEqual([reads for _, reads in seen], [1, 1])


if __name__ == "__main__":
    unittest.main()
