import json
import os
import subprocess
import sys
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from starlette.testclient import TestClient

import brain
import dashboard
import store
from test_brain import RepositoryTest


class DashboardTest(unittest.TestCase):
    def test_origin(self):
        url = "http://" + dashboard.ADDRESS
        with TestClient(dashboard.app, base_url=url) as client:
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/", headers={"host": "example.org"}).status_code, 403)
            self.assertEqual(client.post("/api", json={}).status_code, 403)

    def test_port_is_followed_by_the_checks(self):
        code = ("import dashboard as d; from starlette.testclient import TestClient as T\n"
                "own, old = (T(d.app, base_url=f'http://127.0.0.1:{p}') for p in (8811, 8765))\n"
                "call = lambda p: own.post('/api', json=dict(action='model'), "
                "headers=dict(origin=f'http://127.0.0.1:{p}')).status_code\n"
                "print(own.get('/').status_code, old.get('/').status_code, call(8811), call(8765))")
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                                env={**os.environ, "BRAIN_PORT": "8811"})
        self.assertEqual(result.stdout.split(), ["200", "403", "200", "403"], result.stderr)

    def test_scripts_need_a_fresh_nonce(self):
        with TestClient(dashboard.app, base_url="http://" + dashboard.ADDRESS) as client:
            first, second = client.get("/"), client.get("/")
        policy = first.headers["content-security-policy"]
        self.assertNotIn("unsafe-inline", policy)
        nonce = policy.split("script-src 'nonce-")[1].split("'")[0]
        self.assertEqual(first.text.count("<script"), first.text.count(f'<script nonce="{nonce}"'))
        self.assertNotIn(nonce, second.text)


class ActionTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        self.client = TestClient(dashboard.app, base_url="http://" + dashboard.ADDRESS,
                                 headers=dict(origin="http://" + dashboard.ADDRESS))

    def call(self, action, expect=200, **data):
        response = self.client.post("/api", json=dict(action=action, **data))
        self.assertEqual(response.status_code, expect, response.text)
        return response.json()

    def load(self, query="", project="", tag="", mode="hybrid"):
        return self.call("load", query=query, project=project, tag=tag, mode=mode)

    def save(self, text, project="a", tags=(), due="", task=False):
        return self.call("save", text=text, project=project, tags=list(tags), due=due, task=task)["id"]

    def edit(self, note, expect=200, **fields):
        data = dict(id=note["id"], text=note["text"], project=note["project"], tags=note.get("tags", []),
                    due=note.get("due", ""), status=note["status"], task=note.get("task"),
                    expected={k: note[k] for k in ("revision", "text", "project")})
        return self.call("edit", expect, **{**data, **fields})

    def test_load(self):
        late = (date.today() - timedelta(days=1)).isoformat()
        self.save("fix the roof", tags=["home"], due=late, task=True)
        self.save("제주 여행", project="b")
        self.call("delete", id=self.save("old"))
        data = self.load()
        self.assertEqual((data["total"], data["format"], data["projects"], data["tags"]), (2, 2, ["a", "b"], ["home"]))
        self.assertEqual([r["text"] for r in data["agenda"]["overdue"] + data["tasks"]], ["fix the roof"] * 2)
        self.assertEqual([r["text"] for r in data["trash"]], ["old"])
        self.assertNotIn("history", data["rows"][0])
        self.assertEqual([r["text"] for r in self.load(tag="home")["rows"]], ["fix the roof"])
        found = self.load("제주")
        self.assertEqual((len(found["rows"]), found["mode"], found["model"]), (1, "keyword", "missing"))

    def test_broken_model_falls_back_to_keywords(self):
        self.save("a car")
        self.call("load", 400, query="car", project="", tag="", mode="magic")
        with patch.object(brain, "model_state", return_value="ready"), \
                patch.object(brain, "embedding_model", side_effect=ValueError("/private/path")):
            data = self.load("car")
        self.assertEqual((len(data["rows"]), data["mode"], data["model"]), (1, "keyword", "failed"))

    def test_edit_is_one_undoable_commit(self):
        key = self.save("one", tags=["x"], due="2026-01-02", task=True)
        note, commits = self.call("detail", id=key)["note"], self.github.commits
        self.edit(note)
        self.assertEqual(self.github.commits, commits)
        changed = self.edit(note, text="two", tags=[], due="", task=None, status="canonical")
        self.assertEqual(self.github.commits, commits + 1)
        self.assertFalse({"due", "task", "tags"} & set(changed))
        self.assertEqual(self.edit(note, 409, text="three")["kind"], "conflict")
        self.assertEqual(self.call("detail", id=key)["history"][0]["text"], "one")
        restored = self.call("undo", id=key, expected=changed["revision"])
        self.assertEqual((restored["text"], restored["due"], restored["task"]), ("one", "2026-01-02", "todo"))
        self.edit(restored, 400, text="password: abcd1234")
        self.edit(restored, 400, task="later")
        self.save("taken")
        self.edit(restored, 400, text="taken")

    def test_lifecycle(self):
        one, two = self.save("one"), self.save("two")
        self.call("append", id=one, text="more")
        self.call("move", id=one, state="blocked")
        self.call("move", 400, id=one, state="later")
        self.call("link", 400, id=one, target=two, type="likes")
        self.call("link", id=one, target=two, type="follows")
        self.assertEqual(self.call("detail", id=two)["links"][0]["direction"], "incoming")
        self.assertEqual(self.call("unlink", id=two, target=one, type="follows"), dict(removed=1))
        gone = self.call("forget", id=one)["revision"]
        self.call("detail", 400, id=one)
        restored = self.call("undo", id=one, expected=gone)
        self.assertEqual(restored["task"], "blocked")
        self.assertIn("changed elsewhere", self.call("undo", 400, id=one, expected=gone)["error"])
        self.assertEqual(self.load()["trash"], [])
        first = self.call("detail", id=one)["history"][-1]
        self.assertEqual(self.call("undo", id=one, revision=first["revision"],
                                   expected=restored["revision"])["text"], "one")

    def test_undo_refuses_a_newer_change(self):
        key = brain.save_memory("one")["id"]
        seen = brain.append(key, "mine")["revision"]
        self.github.before_commit = lambda: brain.append(key, "theirs")
        with self.assertRaisesRegex(ValueError, "changed elsewhere"):
            brain.undo(key, expected_revision=seen)
        with self.assertRaisesRegex(ValueError, "changed elsewhere"):
            brain.undo(key, expected_revision=seen)
        self.assertNotIn("theirs", brain.undo(key)["text"])

    def test_undo_expecting_a_revision_needs_the_new_format(self):
        self.legacy("one")
        with self.assertRaisesRegex(ValueError, "migrate"):
            brain.undo(f"{0:032x}", expected_revision=1)

    def test_old_secret_allows_other_edits_but_new_ones_are_refused(self):
        with patch.object(store.guard, "check"):
            key = self.save("password: abcd1234", tags=["x"])
        note = self.call("detail", id=key)["note"]
        note = self.edit(note, status="draft")
        self.assertEqual(note["status"], "draft")
        commits = self.github.commits
        for field, value in (("text", "password: wxyz9876"), ("project", "password: wxyz9876"),
                             ("tags", ["x", "password: wxyz9876"])):
            self.assertIn("Not saved", self.edit(note, 400, **{field: value})["error"])
        self.assertEqual(self.github.commits, commits)

    def test_original_format(self):
        self.legacy("one", "two")
        self.assertEqual(self.load()["format"], 1)
        note = self.call("detail", id=f"{0:032x}")["note"]
        self.edit(note, text="changed")
        self.assertEqual(self.edit(note, 409, text="stale")["kind"], "conflict")
        self.assertIn("migrate", self.edit(dict(note, text="changed"), 400, tags=["x"])["error"])
        self.save("three")
        self.call("delete", id=note["id"])
        self.assertEqual({r["text"] for r in self.load()["rows"]}, {"two", "three"})
        self.assertIsInstance(json.loads(self.github.files["memories.json"]), list)

    def test_unclear_write_and_missing_repository_keep_their_text(self):
        key = brain.remember("one")["id"]
        real = self.github.api

        def lost(path, payload=None):
            if payload and payload["query"].startswith("mutation"):
                raise store.Unconfirmed("GitHub did not respond in time.")
            return real(path, payload)
        with patch.object(store, "api", lost):
            body = self.call("append", 502, id=key, text="two")
        self.assertEqual(body["kind"], "unconfirmed")
        self.assertIn("may or may not", body["error"])
        with patch.object(store, "api", side_effect=store.NotFound("Repository not found.")):
            body = self.call("load", 404, query="", project="", tag="", mode="hybrid")
        self.assertEqual(body["kind"], "missing")
        self.assertIn(str(store.cache_path("user/notes")), body["error"])

    def test_errors_name_the_cause_without_details(self):
        blank = dict(query="", project="", tag="", mode="hybrid")
        with patch.object(store, "api", side_effect=RuntimeError("GitHub request failed.")):
            with patch.object(dashboard.shutil, "which", return_value=None):
                self.assertEqual(self.call("load", 502, **blank)["kind"], "install")
            for code, kind in ((1, "signin"), (0, "github")):
                with patch.object(dashboard.shutil, "which", return_value="gh"), \
                        patch.object(dashboard.subprocess, "run") as run:
                    run.return_value.returncode = code
                    self.assertEqual(self.call("load", 502, **blank)["kind"], kind)
        with patch.object(store, "api", side_effect=KeyError("/private/path")):
            self.assertNotIn("private", json.dumps(self.call("load", 500, **blank)))
        broken = self.client.post("/api", content="{", headers={"content-type": "application/json"})
        self.assertEqual((broken.status_code, broken.json()["kind"]), (500, "unknown"))
        self.call("format_disk", 500)
        with patch.dict(os.environ, BRAIN_REPO=""):
            self.assertIn("BRAIN_REPO", self.call("load", 400, **blank)["error"])


if __name__ == "__main__":
    unittest.main()
