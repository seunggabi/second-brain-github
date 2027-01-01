import asyncio
import contextlib
import json
import os
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp.shared.memory import create_connected_server_and_client_session
from starlette.testclient import TestClient

import brain
import care
import digest
import feedback
import http_api
import operations
import store
from tests.test_brain import RepositoryTest


@contextlib.contextmanager
def unreadable(*files):
    """Make a read of these files fail. A patch, because root and Windows read a file without any permission."""
    real = Path.read_text

    def failing(file, *args, **kwargs):
        if file in files:
            raise PermissionError(13, "Permission denied", str(file))
        return real(file, *args, **kwargs)
    with patch.object(Path, "read_text", failing):
        yield


@contextlib.contextmanager
def failing_once(owner, name, file, nth):
    """Make only the nth read or write of this file fail, as with too many open files or a full disk."""
    real, seen = getattr(owner, name), []

    def failing(given, *args, **kwargs):
        if given == file:
            seen.append(given)
            if len(seen) == nth:
                raise OSError(24, "Too many open files")
        return real(given, *args, **kwargs)
    with patch.object(owner, name, failing):
        yield


class OperationTest(RepositoryTest):
    def call(self, key, name, **arguments):
        """Call a tool the way a client of the MCP server does, with the ID beside the arguments."""
        from mcp import types

        async def run():
            async with create_connected_server_and_client_session(brain.server._mcp_server) as session:
                meta = types.RequestParams.Meta(**{operations.META: key}) if key else None
                request = types.CallToolRequest(method="tools/call", params=types.CallToolRequestParams(name=name, arguments=arguments, _meta=meta))
                return await session.send_request(types.ClientRequest(request), types.CallToolResult)
        found = asyncio.run(run())
        return found.isError, found.content[0].text if found.content else "", found.structuredContent

    def test_a_repeated_request_writes_once_and_gets_the_first_answer(self):
        key = brain.remember("The roof", project="p")["id"]
        for name, arguments in (("append", dict(id=key, addition="is green")), ("save_memory", dict(text="new", project="p")),
                                ("record_decision", dict(prediction="It rains", confidence=60, review_on="2030-01-01", project="p"))):
            with self.subTest(name):
                first, commits = self.call(name, name, **arguments), self.github.commits
                self.assertFalse(first[0], first[1])
                self.assertEqual((self.call(name, name, **arguments), self.github.commits), (first, commits))
        self.assertEqual(brain.get(key)["text"].count("is green"), 1)
        failed, text, _ = self.call("append", "append", id=key, addition="is red")
        self.assertTrue(failed and "used for another request" in text, text)
        # Without an ID each request counts, as before.
        self.call(None, "append", id=key, addition="is wide")
        self.call(None, "append", id=key, addition="is wide")
        self.assertEqual(brain.get(key)["text"].count("is wide"), 2)
        self.assertEqual(os.stat(operations.path()).st_mode & 0o777, 0o600)

    def test_a_request_that_wrote_nothing_can_run_again(self):
        key = brain.remember("The roof", project="p")["id"]
        self.assertTrue(self.call("a", "append", id="none", addition="x")[0])
        self.assertFalse(self.call("a", "append", id=key, addition="x")[0])
        with patch.object(store, "commit", side_effect=RuntimeError("no network")):
            self.assertTrue(self.call("b", "append", id=key, addition="is new")[0])
        self.assertFalse(self.call("b", "append", id=key, addition="is new")[0])
        self.assertEqual(brain.get(key)["text"].count("is new"), 1)

    def test_a_lost_answer_does_not_write_again(self):
        key = brain.remember("The roof", project="p")["id"]
        real = store.commit

        def lost(*args):
            real(*args)
            raise RuntimeError("no network")
        with patch.object(store, "commit", lost):
            self.assertTrue(self.call("a", "append", id=key, addition="is green")[0])
        brain.append(key, "later")
        failed, text, _ = self.call("a", "append", id=key, addition="is green")
        self.assertTrue(failed and "saved already" in text and key in text, text)
        self.assertEqual(brain.get(key)["text"].count("is green"), 1)

    def test_a_record_of_an_earlier_version_of_the_program_still_counts(self):
        key = brain.remember("The roof", project="p")["id"]
        first = self.call("a", "append", id=key, addition="is green")
        real = store.commit

        def lost(*args):
            real(*args)
            raise RuntimeError("no network")
        with patch.object(store, "commit", lost):
            self.call("b", "append", id=key, addition="is wide")
        records = json.loads(operations.path().read_text())
        for row in records.values():
            row["notes"] = {k: tries[0][1] for k, tries in row.pop("tries").items()}
            del row["head"], row["resumes"]
        operations.path().write_text(json.dumps(records))
        self.assertEqual(self.call("a", "append", id=key, addition="is green"), first)
        self.assertIn("saved already", self.call("b", "append", id=key, addition="is wide")[1])
        self.assertEqual([brain.get(key)["text"].count(w) for w in ("is green", "is wide")], [1, 1])

    @unittest.skipIf(os.geteuid() == 0, "root can write in every folder")
    def test_a_client_that_asks_for_the_guarantee_gets_an_error_without_a_record(self):
        key = brain.remember("The roof", project="p")["id"]
        folder = operations.path().parent
        self.addCleanup(folder.chmod, 0o700)
        folder.chmod(0o500)
        self.assertTrue(self.call("a", "append", id=key, addition="is green")[0])
        self.assertNotIn("green", brain.get(key)["text"])

    def test_a_move_that_was_cut_off_goes_on_with_the_same_id(self):
        def move():
            return self.call("m", "move_project", source="old", target="new", apply=True)
        places = lambda: sorted(r["project"] for r in store.load().entries.values() if r["text"] != "kept")
        real = store.commit
        for i in range(5):
            brain.save_memory(f"note {i}", "old")
        # In the trash and added to the project from another one: such a note keeps its times too.
        added = brain.save_memory("kept", "other")["id"]
        brain.update(added, tags=["in-project:old"])
        brain.forget(added)
        with patch.object(store, "commit", side_effect=RuntimeError("no network")):
            self.assertTrue(move()[0])
        self.assertEqual(places(), ["old"] * 5)

        def once(*args):
            result = real(*args)
            # The program ends right after its first commit.
            stopped.start()
            return result
        stopped = patch.object(store, "load", side_effect=store.Offline("no network"))
        with patch.object(store, "FILES_PER_COMMIT", 2):
            with patch.object(store, "commit", once):
                self.assertIn("stopped after 2 notes", move()[1])
            stopped.stop()
            self.assertEqual(places(), ["new"] * 2 + ["old"] * 3)
            self.assertFalse(move()[0])
        self.assertEqual(places(), ["new"] * 5)
        commits = self.github.commits
        self.assertFalse(move()[0])
        self.assertEqual(self.github.commits, commits)

    def test_a_move_that_an_earlier_version_of_the_program_was_cut_off_in_goes_on(self):
        places, real = lambda: [r["project"] for r in store.load().entries.values()], store.commit
        # The first record held the time of each note, and the next one also its revision.
        for shape in ("times", "versions"):
            source, target = f"{shape}-old", f"{shape}-new"
            for i in range(5):
                brain.save_memory(f"note {i}", source)

            def move():
                return self.call(shape, "move_project", source=source, target=target, apply=True)
            with self.subTest(shape), patch.object(store, "FILES_PER_COMMIT", 2):
                with patch.object(store, "commit", side_effect=lambda *args: [real(*args), self.fail("lost")]):
                    self.assertTrue(move()[0])
                self.assertEqual(places().count(target), 2)
                records = json.loads(operations.path().read_text())
                row = records[operations.Operation(shape).key]
                row["notes"] = {k: tries[0][1] if shape == "times" else tries[0] for k, tries in row.pop("tries").items()}
                del row["head"], row["resumes"]
                operations.path().write_text(json.dumps(records))
                failed, text, _ = move()
                self.assertFalse(failed, text)
                self.assertEqual((places().count(source), places().count(target)), (0, 5))
                # The same old record, and now no note is left.
                operations.path().write_text(json.dumps(records))
                self.assertIn("saved already", move()[1])

    def test_a_move_says_saved_already_only_when_nothing_is_left(self):
        def move(key):
            return self.call(key, "move_project", source="old", target="new", apply=True)
        places = lambda: sorted(r["project"] for r in store.load().entries.values())
        real = store.commit
        for i in range(5):
            brain.save_memory(f"note {i}", "old")
        for landed in range(4):
            with self.subTest(landed=landed), patch.object(store, "FILES_PER_COMMIT", 2):
                left = [landed]

                def commit(*args):
                    if left[0]:
                        left[0] -= 1
                        real(*args)
                        if left[0] or landed < 3:
                            return
                    raise RuntimeError("no network")
                with patch.object(store, "commit", commit):
                    self.assertTrue(move(str(landed))[0])
                self.assertEqual(places().count("new"), min(5, 2 * landed))
                failed, text, _ = move(str(landed))
                self.assertEqual((failed, "saved already" in text), (landed == 3,) * 2, text)
                self.assertEqual(places(), ["new"] * 5)
            brain.move_project("new", "old", apply=True)
        # One note went back since then, so this is not true for every note any more.
        with patch.object(store, "commit", side_effect=lambda *args: [real(*args), self.fail("lost")]):
            move("back")
        brain.update(next(iter(store.load().entries)), project="old")
        self.assertFalse(move("back")[0])
        self.assertEqual(places(), ["new"] * 5)

    def test_a_move_in_the_original_format_is_known_by_the_project(self):
        self.legacy("one", "two")

        def move():
            return self.call("m", "move_project", source="a", target="b", apply=True)
        with patch.object(store, "commit", side_effect=RuntimeError("no network")):
            self.assertTrue(move()[0])
        real = store.commit

        def lost(*args):
            real(*args)
            raise RuntimeError("no network")
        with patch.object(store, "commit", lost):
            self.assertIn("no network", move()[1])
        self.assertIn("saved already", move()[1])

    def test_two_programs_that_write_at_the_same_moment_keep_both_records(self):
        both, real = threading.Barrier(2), operations.read

        def read():
            found = real()
            # Without a lock both read before one of them writes.
            with contextlib.suppress(threading.BrokenBarrierError):
                both.wait(0.5)
            return found

        def write(key):
            operation = operations.Operation(key, "append")
            operation.tries = {}
            operation.write(None)
        with patch.object(operations, "read", read):
            threads = [threading.Thread(target=write, args=(key,)) for key in "ab"]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(len(operations.read()), 2)

    def test_old_records_go_and_the_file_goes_with_the_local_copy(self):
        self.call("a", "save_memory", text="The zebra", project="p")
        data = json.loads(operations.path().read_text())
        for row in data.values():
            row["at"] = "2020-01-01T00:00:00+00:00"
        operations.path().write_text(json.dumps(data))
        self.call("b", "save_memory", text="The roof", project="p")
        self.assertNotIn("zebra", operations.path().read_text())
        self.assertEqual(len(operations.read()), 1)
        self.assertIn(operations.path().name, care.disk_use(clear=True)["cleared"])
        self.assertTrue(operations.path().exists())
        care.disk_use(clear=True, apply=True)
        self.assertFalse(operations.path().exists())

    def test_the_spare_file_stays_after_a_read_error_and_goes_when_it_is_surely_broken(self):
        spare = operations.spare()
        spare.parent.mkdir(parents=True)
        self.call("a", "save_memory", text="The zebra", project="p")
        spare.write_text(operations.path().read_text())
        with unreadable(spare):
            operations.drop_spare()
        self.assertTrue(spare.exists())
        for broken in (b"{", b"\xff", b"[]"):
            spare.write_bytes(broken)
            operations.drop_spare()
            self.assertFalse(spare.exists(), broken)
        # The lock stays behind, and is private like the records.
        self.assertEqual(spare.with_suffix(".lock").stat().st_mode & 0o777, 0o600)

    def test_a_request_with_an_id_stops_while_the_records_cannot_be_read(self):
        key = brain.remember("walk", "p")["id"]
        first = self.call("a", "append", id=key, addition="once")
        with unreadable(operations.path()):
            # The same request again, and another one, which must not write the file anew.
            for name, addition in (("a", "once"), ("b", "other")):
                failed, text, _ = self.call(name, "append", id=key, addition=addition)
                self.assertTrue(failed and str(operations.path()) in text, text)
            with self.web() as web:
                answer = web.post("/append", json=dict(id=key, addition="web"), headers={"Idempotency-Key": "k"})
                self.assertEqual(answer.status_code, 400)
                self.assertIn("cannot be read", answer.text)
            # A tool that only reads has nothing to stop for.
            self.assertFalse(self.call("r", "search_memories", query="walk")[0])
            # Without an ID nobody asked for the record.
            self.assertFalse(self.call(None, "append", id=key, addition="plain")[0])
        self.assertEqual(self.call("a", "append", id=key, addition="once"), first)
        # Requests with an ID write in the cache only, so the other place does not stop them.
        with unreadable(operations.spare()):
            self.assertFalse(self.call("c", "append", id=key, addition="more")[0])
        self.assertEqual([brain.get(key)["text"].count(w) for w in ("once", "other", "web", "plain", "more")], [1, 0, 0, 1, 1])

    def test_an_error_of_the_record_before_the_change_writes_nothing_and_after_it_is_no_error(self):
        import hook

        key = brain.remember("walk", "p")["id"]
        # The reads are those of the first look, of begin and of finish. The writes are those of begin and of finish.
        for owner, name, count, before_the_change in ((Path, "read_text", 2, True), (Path, "read_text", 3, False),
                                                      (hook, "replace", 1, True), (hook, "replace", 2, False)):
            with self.subTest(name=name, nth=count):
                word = f"{name} {count}"
                with self.web() as web:
                    def post():
                        return web.post("/append", json=dict(id=key, addition=f"web {word}"), headers={"Idempotency-Key": word})
                    with failing_once(owner, name, operations.path(), count):
                        first = post()
                    second = post()
                self.assertEqual((first.status_code, second.status_code), (400 if before_the_change else 200, 200), first.text)
                if before_the_change:
                    self.assertIn("same operation ID", first.text)
                else:
                    self.assertEqual(second.json(), first.json())
                with failing_once(owner, name, operations.path(), count):
                    failed, text, _ = self.call(word, "append", id=key, addition=f"mcp {word}")
                self.assertEqual(failed, before_the_change, text)
                failed, text, _ = self.call(word, "append", id=key, addition=f"mcp {word}")
                # Without the result the record still says that it was saved.
                self.assertTrue(not failed if before_the_change else "saved already" in text, text)
                stored = brain.get(key)["text"]
                self.assertEqual((stored.count(f"web {word}"), stored.count(f"mcp {word}")), (1, 1))

    def test_a_read_error_does_not_drop_the_other_records(self):
        key = brain.remember("walk", "p")["id"]
        first = self.call("a", "append", id=key, addition="once")
        with unreadable(operations.path()):
            self.call("b", "append", id=key, addition="other")
        self.assertEqual(self.call("a", "append", id=key, addition="once"), first)
        self.assertEqual(brain.get(key)["text"].count("once"), 1)

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "the file can be read without a permission")
    def test_a_file_without_a_permission_stops_a_request_with_an_id(self):
        key = brain.remember("walk", "p")["id"]
        self.call("a", "append", id=key, addition="once")
        self.addCleanup(operations.path().chmod, 0o600)
        operations.path().chmod(0o000)
        self.assertIn("cannot be read", self.call("a", "append", id=key, addition="once")[1])
        self.assertEqual(brain.get(key)["text"].count("once"), 1)

    def test_a_broken_file_of_records_is_written_anew(self):
        # Nothing can be read from it any more, so keeping it would only stop every later change.
        self.call("a", "save_memory", text="The zebra", project="p")
        operations.path().write_bytes(b"{")
        self.assertFalse(self.call("b", "save_memory", text="The roof", project="p")[0])
        self.assertEqual(list(json.loads(operations.path().read_text())), [operations.Operation("b").key])

    def test_no_caller_chooses_the_account(self):
        given = dict(text="new", project="p")
        self.assertFalse(self.call(None, "save_memory", **given, actor="someone", account="someone", owner="someone")[0])
        [row] = store.load().entries.values()
        self.assertNotIn("someone", str(self.github.files) + str(row) + Path(store.activity_path()).read_text())
        for name, arguments in (("remember", dict(content="x")), ("append", dict(id=row["id"], addition="x"))):
            for field in ("actor", "account", "repository"):
                failed, text, _ = self.call(None, name, **arguments, **{field: "someone"})
                self.assertTrue(failed and "Unknown" in text, text)
        with self.web() as web:
            answer = web.post("/append", json=dict(id=row["id"], addition="x", actor="someone"))
            self.assertEqual(answer.status_code, 400)
        self.assertEqual(brain.get(row["id"])["text"], "new")

    def web(self):
        return TestClient(http_api.create_app("token", "127.0.0.1:8899"), base_url="http://127.0.0.1:8899",
                          headers=dict(authorization="Bearer token"))

    def test_an_account_without_access_gets_nothing_that_is_stored_here(self):
        key = brain.remember("The zebra roof", project="p")["id"]
        self.call("a", "append", id=key, addition="is green")
        with self.web() as web:
            def post():
                return web.post("/append", json=dict(id=key, addition="is wide"), headers={"Idempotency-Key": "k"})
            self.assertEqual(post().status_code, 200)
            self.assertEqual(post().headers["Idempotency-Replayed"], "true")
            with patch.object(store, "graphql", side_effect=store.NotFound("Repository not found, or this account cannot read it.")):
                answers = [self.call("a", "append", id=key, addition="is green")[1], post().text, *(web.get(p).text for p in ("/list", "/trash", "/brief", f"/entry?id={key}"))]
                # This one reads the local copy without asking, and gives no text back.
                answers.append(str(feedback.preview("zebra")))
                for ask in (store.load, lambda: brain.recall("zebra")):
                    with self.assertRaises(ValueError) as problem:
                        ask()
                    answers.append(str(problem.exception))
            self.assertNotIn("zebra", "".join(answers))
        # After a restart of the server the same key is still known.
        with self.web() as web:
            self.assertEqual(web.post("/append", json=dict(id=key, addition="is wide"), headers={"Idempotency-Key": "k"}).status_code, 200)
        self.assertEqual(brain.get(key)["text"].count("is wide"), 1)


if __name__ == "__main__":
    unittest.main()
