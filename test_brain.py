import base64
import hashlib
import json
import os
import sys
import tempfile
import time
import unicodedata
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import brain
import guard
import store


class FakeGitHub:
    """In-memory repository that enforces the expected head like GitHub does."""

    def __init__(self):
        self.files, self.commits, self.visibility = {"README.md": "x"}, 0, "PRIVATE"
        self.before_commit = None
        self.blob_reads = 0

    @staticmethod
    def sha(text):
        return hashlib.sha1(text.encode()).hexdigest()

    @property
    def head(self):
        return f"head{self.commits}"

    def api(self, path, payload=None):
        if "/git/trees/" in path:
            return dict(truncated=False, tree=[dict(path=p, sha=self.sha(t), type="blob")
                                              for p, t in self.files.items()])
        assert path == "graphql", path
        query, values = payload["query"], payload["variables"]
        if query.startswith("mutation"):
            if self.before_commit:
                hook, self.before_commit = self.before_commit, None
                hook()
            data = values["input"]
            if data["expectedHeadOid"] != self.head:
                raise store.Conflict("changed")
            for item in data["fileChanges"]["deletions"]:
                del self.files[item["path"]]
            for item in data["fileChanges"]["additions"]:
                self.files[item["path"]] = base64.b64decode(item["contents"]).decode()
            self.commits += 1
            return dict(data={})
        if "visibility" in query:
            return dict(data=dict(repository=dict(visibility=self.visibility, defaultBranchRef=dict(
                name="main", target=dict(oid=self.head)))))
        blobs = {self.sha(t): t for t in self.files.values()}
        shas = [part.split('"')[0] for part in query.split('oid:"')[1:]]
        self.blob_reads += len(shas)
        return dict(data=dict(repository={f"b{i}": dict(text=blobs[s], isTruncated=False)
                                          for i, s in enumerate(shas)}))


class RepositoryTest(unittest.TestCase):
    def setUp(self):
        self.github = FakeGitHub()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for item in (patch.object(store, "api", self.github.api),
                     patch.object(brain, "model_state", return_value="missing"),
                     patch.object(brain, "download_model"), patch.object(store.time, "sleep"),
                     patch.dict(os.environ, BRAIN_REPO="user/notes", BRAIN_CACHE_DIR=folder.name)):
            item.start()
            self.addCleanup(item.stop)

    def legacy(self, *texts):
        rows = [dict(id=f"{i:032x}", project="a", text=t, created_at=f"2026-01-0{i + 1}T00:00:00+00:00")
                for i, t in enumerate(texts)]
        self.github.files["memories.json"] = store.dump(rows)
        self.github.commits += 1
        return rows


class CompatibilityTest(RepositoryTest):
    def cycle(self):
        item = brain.save_memory("Python 결정", "a")
        self.assertEqual(set(item), {"id", "created"})
        self.assertFalse(brain.save_memory("Python 결정", "a")["created"])
        brain.save_memory("Python 결정", "b")
        hits = brain.search_memories("결정 python", "a")
        self.assertEqual([r["id"] for r in hits], [item["id"]])
        self.assertIs(brain.update_memory(item["id"], "new", "c", "Python 결정", "a"), True)
        with self.assertRaises(ValueError):
            brain.update_memory(item["id"], "stale", "a", "Python 결정", "a")
        self.assertIs(brain.delete_memory(item["id"]), True)
        self.assertIs(brain.delete_memory(item["id"]), False)
        self.assertEqual(len(brain.search_memories()), 1)

    def test_new_repository(self):
        self.cycle()
        self.assertEqual(json.loads(self.github.files["memories.json"]), {"format": 2})

    def test_original_repository(self):
        self.legacy()
        self.cycle()
        rows = json.loads(self.github.files["memories.json"])
        self.assertEqual(set(rows[0]), {"id", "project", "text", "created_at"})

    def test_original_format_rejects_new_fields(self):
        self.legacy("one")
        with self.assertRaisesRegex(ValueError, "migrate"):
            brain.remember("two", tags=["x"])


class MigrationTest(RepositoryTest):
    def test_round_trip(self):
        rows = self.legacy("하나", "two")
        before = dict(self.github.files)
        self.assertEqual(store.migrate()["status"], "dry run")
        self.assertEqual(self.github.files, before)
        self.assertEqual(store.migrate(apply=True), dict(status="migrated", memories=2))
        self.assertEqual(self.github.files[store.BACKUP], before["memories.json"])
        # The previous release refuses to write unless this file is a list.
        self.assertNotIsInstance(json.loads(self.github.files["memories.json"]), list)
        found = store.load().entries
        self.assertEqual([(r["id"], r["created_at"]) for r in rows],
                         [(k, found[k]["created_at"]) for k in (r["id"] for r in rows)])
        self.assertEqual(store.migrate(apply=True)["status"], "already current")
        brain.save_memory("after", "a")
        self.assertEqual(store.rollback()["memories"], 3)
        texts = {r["text"] for r in json.loads(self.github.files["memories.json"])}
        self.assertEqual(texts, {"하나", "two", "after"})
        self.assertFalse([p for p in self.github.files if p.startswith("entries/")])

    def test_interrupted(self):
        self.legacy("one")
        before = dict(self.github.files)
        self.github.before_commit = lambda: setattr(self.github, "commits", 99)
        with self.assertRaises(store.Conflict):
            store.migrate(apply=True)
        self.assertEqual(self.github.files, before)

    def test_beyond_original_limit(self):
        self.legacy("one")
        store.migrate(apply=True)
        for i in range(12):
            brain.save_memory(f"{i}" + "x" * 90_000)
        self.assertEqual(len(store.load().entries), 13)


class StorageTest(RepositoryTest):
    def test_public(self):
        self.github.visibility = "PUBLIC"
        with self.assertRaisesRegex(ValueError, "private"):
            brain.save_memory("test")
        self.assertEqual(self.github.commits, 0)

    def test_access_is_checked_even_with_a_cache(self):
        brain.save_memory("cached")
        store.load()
        self.github.visibility = "PUBLIC"
        with self.assertRaises(ValueError):
            brain.search_memories()

    def test_cache_reads_only_changes(self):
        brain.save_memory("one")
        store.load()
        reads = self.github.blob_reads
        store.load()
        self.assertEqual(self.github.blob_reads, reads)
        brain.save_memory("two")
        store.load()
        self.assertEqual(self.github.blob_reads, reads + 1)
        self.assertEqual(store.cache_path("user/notes").stat().st_mode & 0o077, 0)

    def test_concurrent_writers_keep_both(self):
        self.github.before_commit = lambda: brain.save_memory("theirs")
        brain.save_memory("mine")
        self.assertEqual({r["text"] for r in brain.list_recent()}, {"mine", "theirs"})

    def test_concurrent_edit_of_one_memory_is_rejected(self):
        key = brain.save_memory("old")["id"]
        self.github.before_commit = lambda: brain.update(key, "theirs")
        with self.assertRaisesRegex(ValueError, "elsewhere"):
            brain.update_memory(key, "mine", "default", "old", "default")
        self.assertEqual(brain.get(key)["text"], "theirs")

    def test_both_conflict_errors_are_recognized(self):
        for kind, message in (("STALE_DATA", "Expected branch to point to a but it did not"),
                              ("FORBIDDEN", "is at a746c4 but expected d0f01a")):
            with patch.object(store.subprocess, "run") as run:
                run.return_value.returncode = 1
                run.return_value.stdout = json.dumps(dict(errors=[dict(type=kind, message=message)])).encode()
                self.assertRaises(store.Conflict, API, "graphql", {})
                run.return_value.stdout = b'{"errors":[{"type":"FORBIDDEN","message":"No access"}]}'
                with self.assertRaises(RuntimeError) as caught:
                    API("graphql", {})
                self.assertNotIsInstance(caught.exception, store.Conflict)

    def test_token_is_passed_by_environment_only(self):
        store.account_token.cache_clear()
        self.addCleanup(store.account_token.cache_clear)
        with patch.dict(os.environ, BRAIN_GH_USER="me"), patch.object(store.subprocess, "run") as run:
            run.return_value.returncode, run.return_value.stdout = 0, "{}"
            API("user")
            self.assertNotIn("GH_TOKEN", run.call_args_list[0].kwargs)
            self.assertEqual(run.call_args.kwargs["env"]["GH_TOKEN"], "{}")
            self.assertNotIn("{}", run.call_args.args[0])


API = store.api


class LifecycleTest(RepositoryTest):
    def test_history_and_undo(self):
        key = brain.remember("v1", tags=["#a", "a"])["id"]
        brain.update(key, "v2", expected_revision=1)
        with self.assertRaises(ValueError):
            brain.update(key, "v3", expected_revision=1)
        brain.append(key, "more")
        self.assertEqual([h["action"] for h in brain.history(key)], ["append", "update"])
        self.assertEqual(brain.get(key, revision=1)["text"], "v1")
        self.assertEqual(brain.undo(key)["text"], "v2")
        self.assertEqual(brain.undo(key, to_revision=1)["tags"], ["a"])
        brain.forget(key)
        self.assertEqual(brain.list_recent(), [])
        self.assertEqual(len(brain.list_recent(in_trash=True)), 1)
        for read in (lambda: brain.get(key), lambda: brain.connections(key), lambda: brain.append(key, "x")):
            self.assertRaises(ValueError, read)
        self.assertNotIn("deleted_at", brain.undo(key))
        self.assertEqual(brain.get(key)["text"], "v1")

    def test_validity(self):
        brain.remember("lived in Boston", valid_from="2018", valid_until="2020-06")
        find = lambda on: len(brain.recall("boston", as_of=on)["results"])
        self.assertEqual([find(d) for d in ("2017-12-31", "2018-01-01", "2020-05-31", "2020-06-01", "")],
                         [0, 1, 1, 0, 0])
        for bad in ("2026-02-30", "soon"):
            self.assertRaises(ValueError, brain.remember, "x", when=bad)

    def test_links(self):
        a, b, c = (brain.save_memory(t)["id"] for t in ("alpha", "beta", "gamma"))
        self.assertRaises(ValueError, brain.link, a, a)
        self.assertTrue(brain.link(a, b)["created"])
        self.assertFalse(brain.link(a, b)["created"])
        brain.link(b, c)
        brain.link(c, a)
        self.assertEqual(len(brain.recall("alpha", hops=3)["results"]), 3)
        brain.forget(c)
        self.assertEqual([n["id"] for n in brain.connections(b)], [a])
        self.assertEqual(brain.unlink(b, a)["removed"], 1)
        brain.link(a, b, "supersedes")
        self.assertEqual(brain.recall("beta")["results"], [])

    def test_agenda(self):
        yesterday = (date.fromisoformat(brain.today()) - timedelta(days=1)).isoformat()
        tomorrow = (date.fromisoformat(brain.today()) + timedelta(days=1)).isoformat()
        late = brain.remember("late", when=yesterday)["id"]
        brain.remember("soon", when=tomorrow)
        task = brain.remember("task", task=True)["id"]
        found = brain.brief()
        self.assertEqual([len(found[k]) for k in ("overdue", "upcoming", "open_tasks")], [1, 1, 1])
        self.assertRaises(ValueError, brain.resolve, late, "snooze", yesterday)
        brain.resolve(late, "snooze", tomorrow)
        brain.move_task(task, "done")
        found = brain.brief()
        self.assertEqual([len(found[k]) for k in ("overdue", "upcoming", "open_tasks")], [0, 1, 0])

    def test_capsule(self):
        for text, slot in (("me", "identity"), ("dup", "principles"), ("dup2", "principles")):
            key = brain.remember(text, tags=["capsule:core", "capsule-slot:" + slot])["id"]
            brain.set_status(key, "canonical")
        brain.remember("draft", tags=["capsule:core", "capsule-slot:preferences"])
        first = brain.get_prompt_capsule("core")
        self.assertEqual(first["text"], "## identity\nme")
        self.assertEqual(first["omitted"], ["preferences", "constraints", "principles"])
        brain.save_memory("unrelated")
        self.assertEqual(brain.get_prompt_capsule("core"), first)


class GuardTest(RepositoryTest):
    SECRETS = ["key sk-" + "a1" * 12, "DB_PASSWORD=hunter", "비밀번호는 abcd1234", "postgres://u:pw@h/db",
               "card 4111 1111 1111 1111", "900101-1234567", "-----BEGIN PRIVATE KEY-----\nabc",
               "db_password=hunter", '{"password": "correct horse"}', "AWS_SECRET_ACCESS_KEY=abc",
               "redis://:hunter@h/0", "wJalrXUtnFEMI/K7MDENG/bPxRfiCY" + "EXAMPLEKEY",
               unicodedata.normalize("NFD", "비밀번호는 abcd1234"), "pass\u200bword: abcd1234", "ｐａｓｓｗｏｒｄ： abcd1234", "DB_PASSWORD: abcd1234", "client_secret: abc12345", "AWS_KEY=abcdef",
               "pass\u3164word: abcd1234", "note\u200bsk-" + "a1" * 12,
               "DB_PASSWORD" + " " * 30 + "= hunter", "password:" + "\t" * 20 + "abcd1234", "token" + "\n" * 20 + "= abcd1234"]
    SAFE = ["비밀번호 변경 방법", "How to reset a password", "id 550e8400-e29b-41d4-a716-446655440000",
            "order 1234567890123", "Password: required for login",
            "The token budget is 2000 per call", "commit " + "0123456789abcdef" * 2 + "01234567",
            "src/components/settings/AccountPanel2/IndexFile.tsx", "Secret: the cafe behind the station"]

    def test_every_write_path(self):
        key = brain.save_memory("plain")["id"]
        for text in self.SECRETS:
            for call in (lambda: brain.save_memory(text), lambda: brain.remember("x", tags=[text]),
                         lambda: brain.remember("x", source=text), lambda: brain.remember("x", project=text),
                         lambda: brain.append(key, text), lambda: brain.update(key, text),
                         lambda: brain.update_memory(key, text, "default", "plain", "default")):
                with self.assertRaisesRegex(ValueError, "Not saved") as caught:
                    call()
                self.assertNotIn(text, str(caught.exception))
            self.assertEqual(guard.find(guard.redact(text)), [])
        self.assertEqual(self.github.commits, 1)
        for text in self.SAFE:
            self.assertEqual(guard.find(text), [])


    def test_hostile_input_is_fast(self):
        for text in ("a-" * 50_000, "token" * 20_000, "password" + " " * 90_000, " \n" * 45_000, "a " * 45_000, "secret-" * 14_000, "aA1" * 33_000,
                     "4" * 99_000, "eyJ" + "a" * 99_000, "://" + "a" * 99_000, "bearer " * 14_000, "sk-" * 33_000,
                     "-----BEGIN PRIVATE KEY-----" * 3_000, "4 " * 49_000):
            start = time.perf_counter()
            guard.find(text)
            self.assertLess(time.perf_counter() - start, 1, text[:12])

    def test_old_secret_can_still_be_removed(self):
        rows = self.legacy("DB_PASSWORD=hunter")
        store.migrate(apply=True)
        brain.set_status(rows[0]["id"], "deprecated")
        brain.forget(rows[0]["id"])
        self.assertEqual(brain.list_recent(), [])


class TransportTest(unittest.IsolatedAsyncioTestCase):
    async def test_tools(self):
        params = StdioServerParameters(command=sys.executable, args=["brain.py"])
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as client:
                await client.initialize()
                tools = {t.name: t for t in (await client.list_tools()).tools}
                self.assertLessEqual({
                    "save_memory", "search_memories", "delete_memory", "update_memory", "remember", "append",
                    "update", "set_status", "forget", "undo", "recall", "get", "list_recent", "history",
                    "list_projects", "link", "unlink", "connections", "brief", "resolve", "get_prompt_capsule",
                }, set(tools))
                self.assertEqual(list(tools["update_memory"].inputSchema["properties"]), [
                    "memory_id", "text", "project", "expected_text", "expected_project"])


class RankingTest(unittest.TestCase):
    def test_ranking(self):
        import numpy as np

        rows = [dict(text="car", project="a"), dict(text="vehicle", project="a"),
                dict(text="other", project="b")]
        with patch.object(brain, "embedding_model") as model:
            model.return_value.encode.return_value = np.array([[1, 0], [1, 2], [7, 0]])
            hits = brain.rank(rows, "car", "a", "semantic")
            self.assertEqual([r["text"] for r in hits], ["vehicle", "car"])
            self.assertEqual(hits[0]["similarity"], 1)
            self.assertEqual(brain.rank(rows, "car", "a", "hybrid")[0]["text"], "car")
            self.assertEqual(brain.rank(rows, "", "", "semantic"), rows)
            self.assertEqual(model.return_value.encode.call_count, 2)

    def test_decomposed_korean_matches(self):
        rows = [dict(text=unicodedata.normalize("NFD", "제주 여행"), project="a")]
        self.assertEqual(brain.rank(rows, "제주", "", "keyword"), rows)

    @unittest.skipUnless(brain.model_state() == "ready", "embedding model is not cached")
    def test_korean_quality(self):
        rows = [dict(text=t, project="a") for t in (
            "비밀번호 변경 방법", "빵 만드는 레시피", "자동차 엔진오일 교체 주기", "제주도 여행 일정",
            "된장국 레시피", "강아지 예방접종 날짜")]
        for query, expected in {"요리": {"빵 만드는 레시피", "된장국 레시피"}, "차량 정비": {"자동차 엔진오일 교체 주기"},
                                "관광": {"제주도 여행 일정"}, "반려견": {"강아지 예방접종 날짜"},
                                "비밀번호를 바꾸는 방법": {"비밀번호 변경 방법"}}.items():
            with self.subTest(query):
                hits = brain.rank(rows, query, "", "semantic")
                self.assertEqual({r["text"] for r in hits[:len(expected)]}, expected)


class DashboardTest(unittest.TestCase):
    def test_origin(self):
        from starlette.testclient import TestClient
        import dashboard

        url = "http://" + dashboard.ADDRESS
        with TestClient(dashboard.app, base_url=url) as client:
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/", headers={"host": "example.org"}).status_code, 403)
            self.assertEqual(client.post("/api", json={}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
