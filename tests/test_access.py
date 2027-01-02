"""What each registered AI client may read and change. Two registrations, and the same rule for every tool."""
import contextlib
import json
import os
import unittest
from unittest.mock import patch

from starlette.testclient import TestClient

import access
import brain
import hook
import http_api
import organize
import outbox
import preferences
import projects
import store
from tests.test_gate import GateCase, texts

SECRET = "zephyr"


@contextlib.contextmanager
def registered(name):
    with patch.dict(os.environ, BRAIN_REGISTRATION=name):
        yield


class AccessCase(GateCase):
    def rights(self, *entries):
        preferences.change("client_rights", list(entries), apply=True)

    def library(self):
        """Add notes of a closed project to those of GateCase, tied to the open ones in each way."""
        k = super().library()
        k["closed note"] = brain.remember(f"{SECRET} plain garden note about the roof", "closed", tags=["mine", f"{SECRET}-tag"], when=k["on"], task=True)["id"]
        k["both"] = brain.remember(f"{SECRET} garden note of two projects", "p")["id"]
        self.edit(k["both"], tags=["in-project:closed"])
        k["moved"] = brain.remember(f"{SECRET} text from before garden", "closed")["id"]
        brain.update(k["moved"], content="open garden text", project="p")
        brain.link(k["job"], k["closed note"], "depends_on")
        brain.link(k["plain"], k["closed note"])
        brain.link(k["closed note"], k["other"])
        brain.decisions.add_standing_instruction(f"{SECRET} rule", "closed")
        return k

    def closed(self, k):
        return {k["closed note"], k["both"], "closed"}


class RightsTest(AccessCase):
    def test_no_tool_tells_about_a_closed_project(self):
        self.rights("codex:p:edit", "codex:q:edit", "codex:default:edit", "codex:z:edit", "codex:closed:deny")
        met = set()
        for name in self.tools():
            for more in ({}, dict(id="closed note"), dict(id="both"), dict(id="moved"), dict(source_id="closed note"), dict(query=SECRET)):
                k = self.library()
                given = self.arguments(k)[name]
                if not set(more) <= set(given):
                    continue
                given = {**given, **{a: k.get(b, b) for a, b in more.items()}}
                # They repeat what was asked.
                asked = {v for v in more.values()} and {k.get(b, b) for b in more.values()}
                with registered("codex"), self.subTest(name, **more):
                    before = {key: store.load().entries.get(key) for key in (k["closed note"], k["both"])}
                    found = json.dumps(self.client(name, given), ensure_ascii=False)
                    for word in {SECRET, k["closed note"], k["both"], '"closed"'} - asked:
                        self.assertNotIn(word, found, found[:500])
                    self.assertEqual({key: store.load().entries.get(key) for key in before}, before)
                with registered("claude"):
                    self.assertNotIn(SECRET, json.dumps(self.client(name, given)).replace(json.dumps(SECRET), ""))
                met.add(name)
        self.assertEqual(met, set(self.tools()))

    def test_counts_are_those_of_a_repository_without_the_closed_notes(self):
        self.rights("codex:p:read", "codex:q:read")
        k = self.library()
        with registered("codex"):
            counts = {r["project"]: r["memories"] for r in self.client("list_projects", {})[0]["result"]}
            self.assertEqual(set(counts), {"p", "q"})
            seen = self.client("list_recent", dict(n=100))[0]["result"]
            self.assertEqual(counts["p"] + counts["q"], sum("hidden_from_recall" not in r for r in seen))
            self.assertNotIn(f"{SECRET}-tag", json.dumps(self.client("list_tags", {})[0]))
            self.assertEqual(self.client("get", dict(id=k["closed note"]))[1], self.client("get", dict(id="0" * 32))[1])

    def test_read_writes_nothing_by_any_tool(self):
        self.rights("codex:*:read", "claude:*:edit")
        for name, given in self.arguments(self.library()).items():
            k = self.library()
            commits = self.github.commits
            with registered("codex"), self.subTest(name):
                self.client(name, self.arguments(k)[name])
                self.assertEqual(self.github.commits, commits)
            with registered("nobody"), self.subTest(name, registration="unknown"):
                self.client(name, self.arguments(k)[name] if name not in ("digest",) else dict(project="p"))
                self.assertEqual(self.github.commits, commits)
        with registered("claude"):
            self.assertIsNone(self.client("append", dict(id=k["plain"], addition="x"))[1])

    def test_two_registrations_and_a_batch_with_mixed_rights(self):
        self.rights("codex:a:edit", "codex:b:read", "claude:b:edit")
        a, b = (brain.remember(f"note {p}", p)["id"] for p in "ab")
        commits = self.github.commits
        with registered("codex"):
            self.assertEqual({r["id"] for r in self.client("list_recent", {})[0]["result"]}, {a, b})
            said = self.client("bulk_edit", dict(ids=[a, b], add_tags=["x"], apply=True))[1]
            self.assertIn(access.NOT_ALLOWED, said)
            self.assertEqual(self.client("bulk_edit", dict(ids=[a, b], add_tags=["x"]))[0]["cannot_change"], [b])
            for name, given in (("update", dict(id=a, project="b")), ("update", dict(id=a, project="c")), ("remember", dict(content="new", project="c")),
                                ("link", dict(source_id=b, target_id=a)), ("move_project", dict(source="a", target="a2", apply=True))):
                self.assertTrue(self.client(name, given)[1], name)
            self.assertEqual(self.github.commits, commits)
            self.assertIsNone(self.client("bulk_edit", dict(ids=[a], add_tags=["x"], apply=True))[1])
        with registered("claude"):
            self.assertIn("not found", self.client("get", dict(id=a))[1])
            self.assertIsNone(self.client("append", dict(id=b, addition="x"))[1])

    def test_the_name_that_a_client_gives_itself_counts_for_nothing(self):
        self.rights("codex:*:edit")
        key = brain.remember("note", "a")["id"]
        with patch.object(brain.proposals, "client_name", return_value="codex"):
            self.assertIn("not found", self.client("get", dict(id=key))[1])
            self.assertEqual(self.client("identity", {})[0]["rights"], dict(registration="unknown", projects={}, others="deny"))
        with registered("codex"):
            self.assertEqual(self.client("identity", {})[0]["rights"], dict(registration="codex", projects=dict(a="edit"), others="edit"))

    def test_a_rule_follows_the_other_names_of_a_project(self):
        self.rights("codex:old:deny", "codex:*:edit")
        key = brain.remember("note", "old")["id"]
        organize.set_project("old", "words", apply=True)
        brain.move_project("old", "new", apply=True)
        for name in ("new", "old", "OLD"):
            with registered("codex"), self.subTest(name):
                self.assertIn("not found", self.client("get", dict(id=key))[1])
                self.assertIn(access.NOT_ALLOWED, self.client("remember", dict(content="x", project=name))[1])

    def test_no_write_of_a_limited_client_changes_a_right(self):
        """Rights follow the names of a project, so no tool may change what brain.about_projects reads."""
        alias = "project-alias:zs"

        def described():
            k = self.library()
            k["zs"] = brain.remember(f"{SECRET} of zs", "zs")["id"]
            organize.set_project("p", "about p", aliases=["p-old"], apply=True)
            k["about"] = next(key for key, r in store.load().entries.items() if "project-profile" in r["tags"] and r["project"] == "p")
            # A name that the user took away, which an undo or a status could bring back.
            k["gone alias"] = brain.remember("once described p", "p")["id"]
            self.edit(k["gone alias"], status="deprecated", tags=[alias])
            k["took alias away"] = brain.remember("described p before", "p")["id"]
            row = store.load().entries[k["took alias away"]]
            self.edit(k["took alias away"], revision=2, history=[dict(action="update", at=store.now(), before={a: b for a, b in dict(row, tags=[alias]).items() if a not in ("id", "history")})])
            return k

        def rights():
            entries = store.load().entries
            right = access.judge(entries, access.parsed(access.read())["codex"])
            return {name: right(name) for name in ("p", "q", "zs", "closed", "p-old", "default", "z", "new")}
        tries = [("set_project", dict(project="p", aliases=["zs"], apply=True)), ("set_project", dict(project="p", aliases=["zs"])), ("set_project", dict(project="p", aliases=[], apply=True)),
                 ("remember", dict(content="x", project="p", tags=[alias])), ("remember", dict(content="x", project="p", tags=["project-profile", alias])),
                 ("update", dict(id="about", tags=[alias])), ("update", dict(id="about", tags=[])), ("update", dict(id="about", project="q")), ("update", dict(id="about", content="x", tags=["project-profile"])), ("append", dict(id="about", addition=alias)),
                 ("bulk_edit", dict(ids=["about"], add_tags=[alias], apply=True)), ("bulk_edit", dict(ids=["about"], remove_tags=["project-alias:p-old"], apply=True)), ("bulk_edit", dict(ids=["about"], project="q", apply=True)),
                 ("rename_tag", dict(source="mine", target=alias, apply=True)), ("rename_tag", dict(source="project-alias:p-old", target="x", apply=True)),
                 ("undo", dict(id="about")), ("undo", dict(id="took alias away")), ("undo", dict(id="took alias away", to_revision=1)), ("set_status", dict(id="gone alias", status="active")), ("set_status", dict(id="about", status="deprecated")), ("set_status", dict(id="about", status="draft")),
                 ("forget", dict(id="about")), ("delete_memory", dict(memory_id="about")), ("link", dict(source_id="plain", target_id="about", type="supersedes")), ("link", dict(source_id="plain", target_id="gone alias")),
                 ("move_project", dict(source="p", target="zs", apply=True)), ("undo", dict(group="latest", apply=True)), ("record_decision", dict(prediction=alias, confidence=50, review_on="2030-01-01", project="p")),
                 ("save_memory", dict(text=alias, project="p-old")), ("remember", dict(content="x", project="p-old"))]
        for rule in (["codex:p:edit"], ["codex:p:edit", "codex:*:deny"], ["codex:p:edit", "codex:q:edit", "codex:zs:read"]):
            self.rights(*rule)
            k = described()
            calls = [*tries, *((name, given) for name, given in self.arguments(k).items())]
            for name, given in calls:
                k = described()
                given = self.arguments(k)[name] if (name, given) not in tries else {
                    a: [k.get(x, x) for x in b] if a == "ids" else k.get(b, b) if a.endswith("id") else b for a, b in given.items()}
                before, note = rights(), store.load().entries[k["zs"]]
                with registered("codex"), self.subTest(name, rule=rule, given=str(given)[:120]):
                    _, error = self.client(name, given)
                    self.assertNotIn("zs", (error or "").replace(alias, ""))
                    if rule[-1] != "codex:zs:read":
                        self.assertIn("not found", self.client("get", dict(id=k["zs"]))[1])
                self.assertEqual(rights(), before)
                self.assertEqual(store.load().entries[k["zs"]], note)
        # The description itself may change, and the user may still give names.
        with registered("codex"):
            self.assertIsNone(self.client("set_project", dict(project="p", description="new words", apply=True))[1])
        organize.set_project("p", aliases=["p-old", "p-older"], apply=True)

    def test_a_withdrawn_right_counts_at_once_also_for_a_repeated_answer(self):
        self.rights("codex:a:edit")
        key = brain.remember("note", "a")["id"]
        token = brain.operations.CURRENT.set("one")
        try:
            with registered("codex"):
                self.assertIsNone(self.client("append", dict(id=key, addition="x"))[1])
                self.rights("codex:b:edit")
                self.assertIn("may not read now", self.client("append", dict(id=key, addition="x"))[1])
        finally:
            brain.operations.CURRENT.reset(token)
        with registered("codex"):
            self.assertIn("not found", self.client("get", dict(id=key))[1])

    def test_a_change_keeps_the_history_that_the_client_does_not_see(self):
        self.rights("codex:p:edit")
        k = self.library()
        with registered("codex"):
            self.assertNotIn(SECRET, json.dumps(self.client("history", dict(id=k["moved"]))))
            self.assertIsNone(self.client("append", dict(id=k["moved"], addition="more"))[1])
        self.assertEqual([h["action"] for h in store.load().entries[k["moved"]]["history"]], ["update", "append"])

    def test_a_session_of_another_computer_goes_by_its_id(self):
        self.rights("remote-s1:a:read")
        key = brain.remember("note", "a")["id"]
        for session, there in (("s1", True), ("s2", False)):
            token = store.REMOTE.set((session, "s1"))
            try:
                with registered("codex"):
                    self.assertEqual(self.client("get", dict(id=key))[1] is None, there)
            finally:
                store.REMOTE.reset(token)

    def test_every_address_of_the_http_server(self):
        self.rights("http:p:read", "http:q:read")
        k, address = self.library(), "127.0.0.1:8899"
        with registered("http"), TestClient(http_api.create_app("token", address), base_url="http://" + address, headers=dict(authorization="Bearer token")) as web:
            for path in {r.path for r in web.app.app.routes} - {"/mcp"}:
                for key in (k["closed note"], k["plain"]):
                    answer = web.get(path, params={"/recall": dict(query="garden"), "/digest": dict(project="p")}.get(path, dict(id=key) if path in ("/entry", "/entry/history", "/connections") else {}))
                    self.assertNotIn(SECRET, answer.text, path)
                    self.assertFalse(any(x in answer.text for x in (k["closed note"], k["both"])), path)

    def test_the_session_hook_of_a_client(self):
        self.library()
        self.rights("claude:p:read")
        for client, there in (("claude", True), ("codex", False)):
            text = hook.compose("p", hook.load_for(client))["text"]
            self.assertEqual(bool(text), there)
            self.assertNotIn(SECRET, text)

    def test_unset_and_damaged(self):
        key = brain.remember("note", "a")["id"]
        self.assertIs(access.rules(), None)
        self.assertIsNone(self.client("get", dict(id=key))[1])
        self.assertNotIn("rights", self.client("identity", {})[0])
        access.file().parent.mkdir(parents=True, exist_ok=True)
        access.file().write_text("{")
        self.assertIn(access.UNREADABLE, self.client("get", dict(id=key))[1])
        # The user still reads everything and can repair it.
        self.assertEqual(brain.get(key)["text"], "note")
        self.rights("codex:a:read")
        for wrong in (["a"], ["codex:a:write"], ["codex::read"], ["codex:a:read", "codex:a:edit"]):
            with self.assertRaisesRegex(ValueError, "Nothing was changed"):
                preferences.change("client_rights", wrong, apply=True)

    def test_no_client_reads_or_changes_the_rights(self):
        self.rights("codex:a:read")
        token = store.WRITER.set(store.CLIENT)
        try:
            self.assertNotIn("client_rights", json.dumps(preferences.listed()))
            with self.assertRaisesRegex(ValueError, "Only the user"):
                preferences.change("client_rights", [], apply=True)
        finally:
            store.WRITER.reset(token)


if __name__ == "__main__":
    unittest.main()
