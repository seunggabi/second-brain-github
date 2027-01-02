"""Contact details stay out of every answer to an AI client, and in the notes."""
import json
import os
import re
import unittest
from unittest.mock import patch

from starlette.testclient import TestClient

import brain
import contacts
import digest
import hook
import http_api
import preferences
import store
from tests import test_digest
from tests.test_gate import GateCase, texts

MAIL, PHONE = "jane.doe@example.org", "010-1234-5678"
# Not "1234" alone, which a random ID can hold.
RAW = re.compile(r"jane|example\.org|010.?1234|1234.?5678", re.IGNORECASE)


def masked(text):
    with contacts.answer(True):
        return contacts.mask(text)


class ShapesTest(unittest.TestCase):
    def test_contacts_are_found(self):
        for text in ("010-1234-5678", "01012345678", "010 1234 5678", "010.1234.5678", "02-123-4567", "(02) 123-4567", "031-123-4567", "0505-123-4567",
                     "070-1234-5678", "+82 10-1234-5678", "+82-10-1234-5678", "+821012345678", "0082 10 1234 5678", "+82 (0)10 1234 5678", "+1 415 555 0100", "+1 (415) 555-0100", "(415) 555-0100",
                     "415-555-0100", "1-415-555-0100", "+44 20 7946 0958", "020 7946 0958", "07700 900123", "+49 30 1234567", "030 1234567", "01 23 45 67 89",
                     "+33 1 23 45 67 89", "+81 3-1234-5678", "03-1234-5678", "+4915112345678", "1588-1234", "０１０-１２３４-５６７８", "０１０－１２３４－５６７８"):
            for around in ("{}", "전화 {}로", "call:{}.", "\n{}\n", "({})", "a {}, b", "전화{}입니다", "{}/", "{} 2026"):
                with self.subTest(text, around=around):
                    self.assertNotRegex(masked(around.format(text)).replace("2026", ""), r"\d\d")
        for text in ("a@b.co", "Jane.Doe+x@mail.example.org", "o'neil@example.org", "김철수@예시.한국", "jane＠example.org"):
            for around in ("{}", "메일은 {}으로", "<{}>", "mailto:{}", "{},", "\n{}\n"):
                with self.subTest(text, around=around):
                    self.assertEqual(masked(around.format(text)).count("[masked email 1]"), 1)
                    self.assertNotIn("@", masked(around.format(text)))

    def test_what_is_no_contact_stays(self):
        for text in ("version 1.2.3", "v126.0.6478.127", "10.0.19045.3930", "1.2.3+20240101120000", "0.123456789", "2026-01-02", "01/02/2026", "02.01.2026", "2026-01-02T03:04:05.012345+09:00",
                     "2026-06-15 14:00 Asia/Seoul", "192.168.100.2000", "127.0.0.1:8766", "9f8e7d6c5b4a39281706f5e4d3c2b1a0", "0123456789abcdef0123456789abcdef",
                     "550e8400-e29b-0123-4567-446655440000", "1,000,000 won", "#450", "10:30-11:45", "2024-2026", "1588-1650", "1850-2024", "@jane", "git@github.com:a/b.git", "1.5 @ 20", "pkg@1.2.3"[:3]):
            with self.subTest(text):
                self.assertEqual(masked(text), text)

    def test_one_contact_has_one_placeholder_in_an_answer(self):
        self.assertEqual(masked("a@b.co, A@B.co, c@d.co; 010-1234-5678, +82 10 1234 5678, 02-123-4567"),
                         "[masked email 1], [masked email 1], [masked email 2]; [masked phone 1], [masked phone 1], [masked phone 2]")

    def test_a_long_text_takes_no_time(self):
        import time

        start = time.perf_counter()
        for text in ("0" * 50_000, "+1 " * 20_000, "a." * 30_000, "1-" * 30_000, "가" * 50_000, "0 1 " * 20_000):
            masked(text)
        self.assertLess(time.perf_counter() - start, 8)


class AnswersTest(GateCase):
    def library(self):
        k = super().library()
        # Each place where a note can hold a contact, and a text in which any cut goes through one.
        many = f"roof garden {MAIL} {PHONE} " * 60
        for name in ("plain", "other", "theirs", "twin", "job", "task", "decision", "rule", "profile", "digest"):
            row = store.load().entries[k[name]]
            self.edit(k[name], text=f"{row['text']} {many}\n{many}", tags=[*row["tags"], f"by {MAIL}"], project=row["project"])
        row = store.load().entries[k["rule"]]
        self.edit(k["rule"], text=(text := f"Answer {MAIL} in short words"), approved=store.approval(dict(row, text=text)))
        row = store.load().entries[k["job"]]
        self.edit(k["job"], history=[dict(h, before=dict(h["before"], text=many)) for h in row["history"]])
        return k

    def changed(self, k):
        return {**self.arguments(k), "suggest_links": dict(project="p")}

    def test_every_tool_gives_placeholders(self):
        met = set()
        for name in self.tools():
            with self.subTest(name):
                contacts.switch(False)
                plain = json.dumps(self.client(name, self.changed(self.library())[name]), ensure_ascii=False)
                contacts.switch(True)
                k = self.library()
                before = {key: row["text"] for key, row in store.load().entries.items()}
                said = json.dumps(self.client(name, self.changed(k)[name]), ensure_ascii=False)
                self.assertIsNone(RAW.search(said), said[:600])
                if RAW.search(plain):
                    met.add(name)
                    self.assertIn("[masked ", said)
                # What the tool did not change itself is as it was.
                after = store.load().entries
                self.assertTrue(all(MAIL in after[key]["text"] for key, text in before.items() if MAIL in text and after[key]["text"] != "new"))
        # Most of them met a contact without the mask, so that the check means something.
        self.assertLessEqual({"search_memories", "recall", "get", "list_recent", "history", "brief", "digest", "connections", "explore_memory", "find_memories", "bulk_edit",
                              "standing_instructions", "list_tags", "suggest_merges", "get_prompt_capsule", "list_decisions", "append"}, met)

    def test_off_and_unset_are_the_same_as_without_it(self):
        k = self.library()
        for name in self.tools().keys() - test_digest.HiddenEverywhereTest.WRITES:
            given = {a: b for a, b in self.arguments(k)[name].items() if a != "apply"}
            with patch.object(contacts, "result", lambda found: found), patch.object(contacts, "mask", lambda text: text):
                wanted = self.client(name, given)
            self.assertEqual(self.client(name, given), wanted, name)
            contacts.switch(False)
            self.assertEqual(self.client(name, given), wanted, name)
            contacts.file().unlink()

    def test_no_argument_of_a_tool_brings_a_placeholder_into_a_note(self):
        contacts.switch(True)
        for name, schema in self.tools().items():
            for argument, value in texts(schema):
                with self.subTest(name, argument=argument):
                    k = super().library()
                    given = self.arguments(k)[name]
                    self.client(name, {**given, argument: value("[masked email 1]")})
                    self.assertNotIn("[masked", json.dumps([{a: b for a, b in r.items() if a != "history"} for r in store.load().entries.values()]))

    def test_an_edit_with_a_placeholder_is_refused_and_an_append_is_not(self):
        contacts.switch(True)
        key = brain.remember(f"Ask {MAIL} about the roof", "p")["id"]
        text = self.client("get", dict(id=key))[0]["text"]
        self.assertEqual(text, "Ask [masked email 1] about the roof")
        for name, given in (("update", dict(id=key, content=text + " soon")), ("remember", dict(content=text)), ("update", dict(id=key, content="Ask (masked email 1) soon")), ("remember", dict(content="Ask Masked Email 1")), ("save_memory", dict(text=text)),
                            ("update_memory", dict(memory_id=key, text="x", project="p", expected_text=text, expected_project="p"))):
            self.assertIn(contacts.BACK, self.client(name, given)[1])
        # Turned off in the middle of the session.
        contacts.switch(False)
        self.assertIn(contacts.BACK, self.client("update", dict(id=key, content=text + " soon"))[1])
        self.assertIsNone(self.client("remember", dict(content="The sign [masked email 1] means a hidden address"))[1])
        contacts.switch(True)
        self.assertIsNone(self.client("append", dict(id=key, addition="done"))[1])
        self.assertIn(MAIL, store.load().entries[key]["text"])
        # The user may write what they like.
        brain.update(key, "see [masked email 1]")

    def test_a_repeated_answer_and_an_error_are_masked_too(self):
        contacts.switch(True)
        key = brain.remember(f"Ask {MAIL}", MAIL)["id"]
        said = self.client("recall", dict(query="x", project="no such one"))[1]
        self.assertIn("[masked email 1]", said)
        self.assertNotIn(MAIL, said)
        token = brain.operations.CURRENT.set("one")
        self.addCleanup(brain.operations.CURRENT.reset, token)
        for _ in range(2):
            self.assertIn("[masked email 1]", json.dumps(self.client("append", dict(id=key, addition="x"))[0]))

    def test_every_address_of_the_http_server(self):
        contacts.switch(True)
        address = "127.0.0.1:8899"
        with TestClient(http_api.create_app("token", address), base_url="http://" + address, headers=dict(authorization="Bearer token")) as web:
            k, met = self.library(), 0
            for path in {r.path for r in web.app.app.routes} - {"/mcp"}:
                answer = web.get(path, params=dict({"/recall": dict(query="roof")}.get(path, {}), **(dict(id=k["plain"]) if path in ("/entry", "/entry/history", "/connections") else dict(project="p") if path == "/digest" else {})))
                self.assertIsNone(RAW.search(answer.text), (path, answer.text[:300]))
                met += "[masked" in answer.text
            self.assertGreaterEqual(met, 7)
            contacts.switch(False)
            first = web.post("/append", json=dict(id=k["plain"], addition="x"), headers={"idempotency-key": "a"})
            self.assertIn(MAIL, first.text)
            contacts.switch(True)
            again = web.post("/append", json=dict(id=k["plain"], addition="x"), headers={"idempotency-key": "a"})
            self.assertEqual((again.headers["Idempotency-Replayed"], RAW.search(again.text)), ("true", None))

    def test_automatic_recall_and_its_preview(self):
        self.library()
        text = hook.compose("p", store.load())["text"]
        self.assertIn(MAIL, text)
        contacts.switch(True)
        found = hook.compose("p", store.load())
        self.assertTrue(found["masked"])
        self.assertIsNone(RAW.search(found["text"]))
        folder = self.home / "p"
        folder.mkdir()
        with patch.object(hook, "project_for", return_value="p"):
            self.assertEqual(hook.preview("claude", str(folder))["text"], found["text"])

    def test_a_damaged_file_gives_nothing_out(self):
        key = brain.remember(f"Ask {MAIL}", "p")["id"]
        contacts.switch(True)
        contacts.file().write_text("{")
        for result, error in (self.client("get", dict(id=key)), self.client("list_recent", {})):
            self.assertEqual((result, error), (None, contacts.UNREADABLE))
        with self.assertRaisesRegex(RuntimeError, "nothing is given out"):
            hook.compose("p", store.load())
        self.assertTrue({s["name"]: s for s in preferences.listed()}["mask_contacts"]["problem"])

    def test_secrets_are_still_taken_out_first(self):
        text = digest.excerpt(f"password=hunter2hunter2 {MAIL}", 200)["text"]
        with contacts.answer(True):
            self.assertEqual(digest.excerpt(f"password=hunter2hunter2 {MAIL}", 200)["text"], text.replace(MAIL, "[masked email 1]"))


if __name__ == "__main__":
    unittest.main()
