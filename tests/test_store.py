import base64
import contextlib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import limits
import portability
import store
from tests.test_brain import REAL_API, RepositoryTest

NOT_FOUND = json.dumps(dict(data=dict(repository=None), errors=[dict(
    type="NOT_FOUND", path=["repository"], message="Could not resolve to a Repository.")])).encode()


class StoreTest(RepositoryTest):
    def lose_answers(self, saved=True, then=None):
        """Make every commit time out, before or after GitHub applies it."""
        real = self.github.api

        def api(path, payload=None):
            if payload and payload["query"].startswith("mutation"):
                if saved:
                    real(path, payload)
                if then:
                    then()
                raise store.Unconfirmed("GitHub did not respond in time.")
            return real(path, payload)
        return patch.object(store, "api", api)

    def break_note(self, text="{ SECRET-BODY"):
        key = "f" * 32
        self.github.files[store.entry_path(key)] = text
        self.github.commits += 1
        return key, store.entry_path(key)


class UnconfirmedTest(StoreTest):
    def test_saved_commit_is_recognized(self):
        key = brain.remember("one")["id"]
        with self.lose_answers():
            brain.append(key, "two")
        self.assertEqual(brain.get(key)["text"].count("two"), 1)

    def test_unsaved_commit_warns_instead_of_asking_to_retry(self):
        key = brain.remember("one")["id"]
        with self.lose_answers(saved=False), self.assertRaisesRegex(store.Unconfirmed, "may or may not") as caught:
            brain.append(key, "two")
        self.assertNotIn("retry", str(caught.exception))

    def test_unreadable_answer_after_a_commit(self):
        key = brain.remember("one")["id"]
        real = self.github.api
        for answer in (store.Unconfirmed("unreadable"), {"data": None}):
            def api(path, payload=None):
                if payload and payload["query"].startswith("mutation"):
                    real(path, payload)
                    if isinstance(answer, Exception):
                        raise answer
                    return answer
                return real(path, payload)
            with patch.object(store, "api", api):
                brain.append(key, "more")
        self.assertEqual(brain.get(key)["text"].count("more"), 2)

    def test_success_without_json_is_unclear_only_for_writes(self):
        done = subprocess.CompletedProcess([], 0, b"<html>", b"")
        for query, expected in (("mutation", store.Unconfirmed), ("query", RuntimeError)):
            with patch.object(store.subprocess, "run", return_value=done), self.assertRaises(expected) as caught:
                REAL_API("graphql", dict(query=query))
            self.assertIs(type(caught.exception), expected)

    def test_later_writer_makes_it_unknown(self):
        def other():
            self.github.files[store.entry_path("a" * 32)] = store.dump(dict(store.new_entry("x", "p"), id="a" * 32))
            self.github.commits += 1
        with self.lose_answers(then=other), self.assertRaisesRegex(store.Unconfirmed, "may or may not"):
            brain.remember("one")

    def test_how_gh_failures_are_read(self):
        def fail(stdout=b"", stderr=b"", query="mutation"):
            with patch.object(store.subprocess, "run",
                              return_value=subprocess.CompletedProcess([], 1, stdout, stderr)):
                REAL_API("graphql", dict(query=query))

        for expected, options in ((store.NotFound, dict(stdout=NOT_FOUND)),
                                  (store.Unconfirmed, dict(stderr=b"error connecting to api.github.com")),
                                  (store.Unconfirmed, dict(stdout=b'{"message":"Server Error"}',
                                                           stderr=b"gh: Server Error (HTTP 502)")),
                                  (RuntimeError, dict(stderr=b"gh: Bad credentials (HTTP 401)")),
                                  (RuntimeError, dict(stderr=b"error connecting", query="query")),
                                  (store.Unconfirmed, dict(stderr=b"gh: Request Timeout (HTTP 408)")),
                                  (store.Unconfirmed, dict(stdout=b'{"errors":[{"type":"INTERNAL"}]}')),
                                  (RuntimeError, dict(stdout=b'{"errors":[{"type":"FORBIDDEN"}]}'))):
            with self.subTest(options), self.assertRaises(expected) as caught:
                fail(**options)
            self.assertIs(type(caught.exception), expected)


class BrokenFileTest(StoreTest):
    def test_a_wrong_answer_is_not_kept(self):
        key, second = brain.remember("fine")["id"], brain.remember("second")["id"]
        path, real = store.entry_path(key), self.github.api

        def wrong(address, payload=None):
            if "/git/blobs/" in address:
                return dict(content=base64.b64encode(b"cut off").decode())
            out = real(address, payload)
            for name, blob in ((out.get("data") or {}).get("repository") or {}).items() if payload else ():
                if re.fullmatch(r"b\d+", name) and blob and "fine" in blob["text"]:
                    blob["text"] = "cut off"
            return out
        store.cache_path(store.repository()).unlink()
        with patch.object(store, "api", wrong), contextlib.redirect_stderr(io.StringIO()) as out:
            self.assertEqual(list(store.load().entries), [second])
            # A save must not turn the wrong content into the known one.
            brain.append(second, "more")
        self.assertIn(path, out.getvalue())
        self.assertEqual(set(store.load().entries), {key, second})

    def test_the_rest_stays_usable(self):
        key = brain.remember("fine")["id"]
        good = json.loads(self.github.files[store.entry_path(key)])
        other = "f" * 32
        twin = dict(good, id=other)
        bad = ["{ SECRET-BODY", "[]", json.dumps(dict(twin, text="\ud800")), json.dumps(dict(twin, history=[{}])),
               json.dumps(dict(twin, history=[dict(action="update", at="x", before={})])), json.dumps(dict(good, id=other, links=[{}])), json.dumps({"id": other}),
               json.dumps(good)]
        for text in bad:
            _, path = self.break_note(text)
            out = io.StringIO()
            with self.subTest(text[:20]), contextlib.redirect_stderr(out):
                self.assertEqual([r["id"] for r in brain.list_recent()], [key])
                brain.append(key, "more")
            self.assertIn(path, out.getvalue())
            self.assertNotIn("SECRET-BODY", out.getvalue())
            self.assertEqual(self.github.files[path], text)

    def test_writes_that_would_lose_it_are_refused(self):
        brain.remember("fine")
        key, path = self.break_note()
        row = dict(store.new_entry("new", "p"), id=key)
        with contextlib.redirect_stderr(io.StringIO()):
            for call in (lambda: store.mutate(lambda _: (None, {key: row})), store.rollback,
                         lambda: store.rollback(True), lambda: portability.export_notes("never.json")):
                with self.assertRaisesRegex(ValueError, path):
                    call()
            self.github.files[store.INDEX] = "[]"
            self.github.commits += 1
            for call in (lambda: store.migrate(True), lambda: store.rollback(True)):
                with self.assertRaisesRegex(ValueError, path):
                    call()
        self.assertEqual(self.github.files[path], "{ SECRET-BODY")


class CacheTest(StoreTest):
    def test_copy_stays_but_is_not_read_when_the_repository_is_gone(self):
        brain.remember("private text")
        path = store.cache_path("user/notes")
        for error in (store.Unconfirmed("offline"), RuntimeError("Bad credentials"), store.NotFound("Gone.")):
            with patch.object(store, "api", side_effect=error), self.assertRaises(type(error)) as caught:
                brain.list_recent()
            self.assertTrue(path.exists())
        self.assertIn(str(path), str(caught.exception))
        self.assertNotIn("private text", str(caught.exception))

    def test_broken_index_is_named_with_its_cause(self):
        for text, cause in (("\ufeff[]", "byte order mark"), ("{ SECRET-BODY", "line 1, column 3"),
                            ("null", "not a list"), ('[{"id": "a"}, 1]', "row 2 is not an object"),
                            ('["SECRET-BODY"]', "row 1 is not an object"), ('[{"text": "x"}]', "row 1 has no id")):
            self.github.files[store.INDEX] = text
            self.github.commits += 1
            with self.subTest(text), self.assertRaisesRegex(ValueError, "memories.json in user/notes is broken") \
                    as caught:
                brain.list_recent()
            self.assertIn(cause, str(caught.exception))
            self.assertNotIn("SECRET-BODY", str(caught.exception))

    def test_incomplete_cache_is_ignored(self):
        brain.remember("one")
        path = store.cache_path("user/notes")
        base = dict(version=1, repo="user/notes")
        for extra in ({}, dict(head="x"), dict(blobs={}), dict(head="x", blobs=[]), dict(head="x", blobs={"a": "b"})):
            path.write_text(json.dumps({**base, **extra}), "utf-8")
            with self.subTest(extra):
                self.assertEqual(len(brain.list_recent()), 1)


    def texts(self):
        return {r["text"] for r in store.load().entries.values()}

    def test_a_changed_text_is_read_again_and_never_sent_back(self):
        key, _ = brain.remember("Garden plan")["id"], brain.remember("other")
        path, name = store.cache_path("user/notes"), store.entry_path(key)
        path.write_text(path.read_text("utf-8").replace("Garden", "Gxrden"), "utf-8")
        reads = self.github.blob_reads
        brain.append(key, "more")
        self.assertIn("Garden plan", self.github.files[name])
        self.assertEqual(self.github.blob_reads, reads + 1)

    def test_an_empty_text_in_the_copy_or_from_github_is_named_and_read_again(self):
        key = brain.remember("Garden plan")["id"]
        path, name = store.cache_path("user/notes"), store.entry_path(key)
        cached = json.loads(path.read_text("utf-8"))
        cached["blobs"][name][1] = ""
        path.write_text(json.dumps(cached), "utf-8")
        self.assertEqual(self.texts(), {"Garden plan"})
        # GitHub answers with an empty text for a file that is not empty.
        path.unlink()
        real, raw = self.github.api, []

        def api(where, payload=None):
            if "/git/blobs/" in where:
                raw.append(where)
                return dict(content="")
            answer = real(where, payload)
            if "isTruncated" in str(payload):
                for blob in answer["data"]["repository"].values():
                    blob["text"] = "" if "Garden" in blob["text"] else blob["text"]
            return answer
        for _ in range(2):
            out = io.StringIO()
            with patch.object(store, "api", api), contextlib.redirect_stderr(out):
                self.assertEqual(store.load().skipped, (name,))
            self.assertIn(f"Skipped a broken note file: {name}", out.getvalue())
        self.assertEqual(len(raw), 2)
        # The next answer is right again.
        self.assertEqual(self.texts(), {"Garden plan"})

    def test_a_copy_of_another_repository_or_version_is_not_used(self):
        brain.remember("one")
        path = store.cache_path("user/notes")
        good = json.loads(path.read_text("utf-8"))
        foreign = dict(good, blobs={store.entry_path("a" * 32): ["x", "theirs"]})
        for copy in (dict(foreign, repo="user/other"), dict(foreign, version=0), dict(foreign, version=2)):
            path.write_text(json.dumps(copy), "utf-8")
            self.assertEqual(self.texts(), {"one"})
            self.assertEqual(json.loads(path.read_text("utf-8")), good)

    def test_a_forced_push_replaces_the_copy(self):
        brain.remember("one")
        before = dict(self.github.files)
        brain.remember("two")
        self.assertEqual(self.texts(), {"one", "two"})
        # Back to an older commit, with another note on top.
        row = dict(store.new_entry("three", "p"), id="a" * 32)
        self.github.files = {**before, store.entry_path(row["id"]): store.dump(row)}
        self.github.commits = 90
        self.assertEqual(self.texts(), {"one", "three"})

    def test_an_interrupted_read_keeps_the_old_copy_and_goes_on(self):
        brain.remember("one")
        path = store.cache_path("user/notes")
        for first in (False, True):
            with self.subTest(first=first):
                if first:
                    path.unlink()
                old = store.read_cache("user/notes") or dict(head="", blobs={})
                for i in range(300):
                    row = dict(store.new_entry(f"new {first} {i}", "p"), id=f"{i + 1000 * first:032x}")
                    self.github.files[store.entry_path(row["id"])] = store.dump(row)
                self.github.commits += 1
                real, asked = self.github.api, []

                def api(path, payload=None):
                    if "isTruncated" in str(payload):
                        asked.append(payload)
                        if len(asked) == 2:
                            raise store.Offline("GitHub did not respond in time.")
                    return real(path, payload)
                if not first:
                    os.utime(path, (1_700_000_000, 1_700_000_000))
                with patch.object(store, "api", api), self.assertRaises(store.Offline) as caught:
                    store.load()
                self.assertEqual("last read from GitHub at 2023-11-1" in str(caught.exception), not first)
                self.assertEqual("last read" in str(caught.exception), not first)
                copy = store.read_cache("user/notes")
                self.assertEqual((copy["head"], copy["blobs"], len(copy["pending"])), (old["head"], old["blobs"], 250))
                missing, reads = len(self.github.files) - 1 - len(old["blobs"]) - 250, self.github.blob_reads
                self.assertEqual(len(store.load().entries), len(self.github.files) - 2)
                self.assertEqual(self.github.blob_reads - reads, missing)
                self.assertEqual(store.read_cache("user/notes")["pending"], {})

    def test_no_answer_and_a_limit_say_how_old_the_copy_is(self):
        brain.remember("one")
        for error in (store.Offline("GitHub did not respond in time."), limits.RateLimited(2_000_000_000)):
            for _ in range(2):
                with patch.object(store, "api", side_effect=error), self.assertRaises(type(error)) as caught:
                    brain.search_memories("one")
                self.assertRegex(str(caught.exception), r"last read from GitHub at \d{4}-\d\d-\d\d .*was not used\.$")
                self.assertEqual(str(caught.exception).count("last read"), 1)
        store.cache_path("user/notes").unlink()
        with patch.object(store, "api", side_effect=store.Offline("No answer.")), self.assertRaisesRegex(store.Offline, "^No answer.$"):
            brain.search_memories("one")


class ConversionTest(StoreTest):
    def publish_after_first_commit(self):
        real = self.github.api

        def api(path, payload=None):
            result = real(path, payload)
            if payload and payload["query"].startswith("mutation"):
                self.github.visibility = "PUBLIC"
            return result
        return patch.object(store, "api", api)

    def test_migrate_stops_when_made_public(self):
        self.legacy("one", "two")
        commits = self.github.commits
        with self.publish_after_first_commit(), self.assertRaisesRegex(ValueError, "private"):
            store.migrate(True)
        self.assertEqual(self.github.commits, commits + 1)

    def test_rollback_stops_when_made_public_and_can_be_finished(self):
        brain.remember("one")
        brain.remember("two")
        commits = self.github.commits
        with self.publish_after_first_commit(), self.assertRaisesRegex(ValueError, "private"):
            store.rollback(True)
        self.assertEqual(self.github.commits, commits + 1)
        self.github.visibility = "PRIVATE"
        self.assertEqual(store.rollback()["status"], "dry run")
        self.assertEqual(store.rollback(True)["status"], "rolled back")
        self.assertFalse([p for p in self.github.files if p.startswith("entries/")])
        self.assertEqual(len(brain.list_recent()), 2)
        self.assertEqual(store.rollback(True)["status"], "already original")

    def test_interrupted_rollback_cleanup_is_finished(self):
        brain.remember("one")
        real = self.github.api

        def api(path, payload=None):
            if payload and "Remove format 2" in str(payload["variables"]):
                raise RuntimeError("Connection lost.")
            return real(path, payload)
        with patch.object(store, "api", api), self.assertRaisesRegex(RuntimeError, "lost"):
            store.rollback(True)
        self.assertTrue([p for p in self.github.files if p.startswith("entries/")])
        self.assertEqual(store.rollback(True)["status"], "rolled back")
        self.assertFalse([p for p in self.github.files if p.startswith("entries/")])


class OldRowTest(StoreTest):
    def put(self, *rows):
        self.github.files[store.INDEX] = store.dump(list(rows))
        self.github.commits += 1

    def row(self, **fields):
        return {**dict(id="1" * 32, project="p", text="SECRET-BODY", created_at="2026-01-01T00:00:00+00:00"),
                **fields}

    def test_backups_are_never_overwritten_and_revisions_continue(self):
        key = brain.remember("one", tags=["first"])["id"]
        brain.append(key, "two")
        store.rollback(True)
        first = self.github.files[store.ROLLBACK_BACKUP]
        store.migrate(True)
        self.assertEqual(brain.get(key)["revision"], 3)
        with self.assertRaises(ValueError):
            brain.update(key, "stale", expected_revision=1)
        kept = self.github.files[store.BACKUP]
        brain.append(key, "three")
        store.rollback(True)
        store.migrate(True)
        self.assertEqual(self.github.files[store.ROLLBACK_BACKUP], first)
        self.assertEqual(self.github.files[store.BACKUP], kept)
        self.assertEqual(len([p for p in self.github.files if p.startswith("backup/")]), 4)
        self.assertEqual(brain.get(key)["revision"], 5)

    def test_odd_rows_are_named_and_nothing_changes(self):
        dashed = "12345678-1234-1234-1234-123456789012"
        missing = self.row()
        del missing["created_at"]
        for row, problem in ((self.row(id="A" * 32), "id is not"), (self.row(id=dashed), "id is not"),
                             (missing, "created_at"), (self.row(created_at=None), "created_at"),
                             (self.row(tags="x"), "wrong type"), (self.row(text="SECRET-BODY \ud800"), "surrogate")):
            self.github.files[store.INDEX] = json.dumps([row])
            self.github.commits += 1
            commits = self.github.commits
            for apply in (False, True):
                with self.subTest(problem, apply=apply), self.assertRaisesRegex(ValueError, problem) as caught:
                    store.migrate(apply)
                self.assertIn(row["id"][:8], str(caught.exception))
                self.assertNotIn("SECRET-BODY", str(caught.exception))
            self.assertEqual(self.github.commits, commits)

    def test_old_row_with_tags_can_be_read_and_migrated(self):
        self.put(self.row(tags=["x"]))
        self.assertEqual(brain.list_recent()[0]["tags"], ["x"])
        self.assertEqual(store.migrate(True)["status"], "migrated")
        self.assertEqual(brain.list_recent()[0]["tags"], ["x"])

    def test_saving_keeps_unknown_fields_of_other_notes(self):
        self.put(self.row(pinned=True))
        brain.save_memory("another")
        rows = json.loads(self.github.files[store.INDEX])
        self.assertEqual([r.get("pinned") for r in rows if r["id"] == "1" * 32], [True])


class RecordTest(StoreTest):
    def test_broken_import_record_is_named(self):
        brain.remember("one")
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "notes.json")
            portability.export_notes(path)
            self.github.files = {"README.md": "x"}
            self.github.commits += 1
            portability.import_notes(path, True)
            record = next(p for p in self.github.files if p.startswith("imports/"))
            self.github.files = {"README.md": "x"}
            for text in ("{", "{}", "[]", '{"added": []}'):
                self.github.files[record] = text
                self.github.commits += 1
                for call in (portability.rollback_import, portability.import_notes):
                    with self.subTest(text, call=call.__name__), self.assertRaisesRegex(ValueError, record):
                        call(path, True)


class ChildInputTest(unittest.TestCase):
    def test_gh_never_reads_the_protocol_on_stdin(self):
        done = subprocess.CompletedProcess([], 0, b"HTTP/2.0 200 OK\r\n\r\n{}", b"")
        with tempfile.TemporaryDirectory() as cache, patch.dict(os.environ, BRAIN_CACHE_DIR=cache, BRAIN_GH_USER=""), \
                patch.object(subprocess, "run", return_value=done) as run:
            store.api("repos/a/b")
        self.assertEqual(run.call_args.kwargs.get("stdin"), subprocess.DEVNULL)

    def test_the_token_lookup_never_reads_it_either(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "token", "")) as run:
            # Without the cache, so that no token stays for another test.
            store.account_token.__wrapped__("u")
        self.assertEqual(run.call_args.kwargs.get("stdin"), subprocess.DEVNULL)

if __name__ == "__main__":
    unittest.main()
