"""An import does not bring back by itself what the user deleted for good."""
import contextlib
import io
import subprocess
import tempfile
import time
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import brain
import calendar_import
import cli
import mail
import notion
import obsidian
import portability
import store
import trash
from tests.test_brain import REAL_API, RepositoryTest
from tests.test_calendar_import import day, event, ics
from tests.test_mail import mbox, message

PAGE = "Plan " + "0" * 31 + "a.md"


class PurgedImportTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def purge_everything(self):
        for key in list(store.load().entries):
            brain.forget(key)
        trash.purge([brain.Source(id=k, revision=r["revision"]) for k, r in store.load().entries.items()], True)

    def check(self, run):
        """Import, delete for good, import again: by default only named, on request saved."""
        run(apply=True)
        self.assertEqual(len(brain.live(store.load())), 1)
        self.purge_everything()
        commits = self.github.commits
        for apply in (False, True):
            report = run(apply=apply)
            self.assertIn("1 deleted for good before", report["summary"])
        self.assertEqual((store.load().entries, self.github.commits), ({}, commits))
        run(apply=True, include_deleted=True)
        self.assertEqual(len(brain.live(store.load())), 1)
        self.assertNotIn("deleted for good", run(apply=True)["summary"])
        return report

    def test_calendar(self):
        file = self.folder / "events.ics"
        file.write_bytes(ics(event("a@x.com", day("20270105"), "Dentist")).encode())
        report = self.check(lambda **options: calendar_import.import_calendar(
            str(file), today="2027-01-01", local=ZoneInfo("Asia/Seoul"), **options))
        self.assertEqual([e["title"] for e in report["deleted_before"]], ["Dentist"])

    def test_notion(self):
        export = self.folder / "export.zip"
        with zipfile.ZipFile(export, "w") as archive:
            archive.writestr(PAGE, "# Plan\n\nBuy slates\n")
        report = self.check(lambda **options: notion.import_export(str(export), **options))
        self.assertEqual(report["deleted_before"], [PAGE])

    def test_obsidian(self):
        vault = self.folder / "vault"
        vault.mkdir()
        (vault / "roof.md").write_text("Buy slates\n")
        report = self.check(lambda **options: obsidian.import_vault(str(vault), **options))
        self.assertEqual(report["deleted_before"], ["roof.md"])

    def test_mail(self):
        zone = patch.dict("os.environ", TZ="Asia/Seoul")
        zone.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(zone.stop)
        file = self.folder / "mail.mbox"
        file.write_bytes(mbox(message("<1@x>")))
        report = self.check(lambda **options: mail.save_mail([file], subjects=["trip"], **options))
        self.assertEqual([n["status"] for n in report["notes"]], ["deleted before"])

    def test_mail_that_is_read_with_more_of_its_thread(self):
        file = self.folder / "mail.mbox"
        rows = [message("<1@x>", "one"), message("<2@x>", "two", "Re: Trip", In_Reply_To="<1@x>"), message("<3@x>", "three", "Re: Trip", In_Reply_To="<2@x>")]
        file.write_bytes(mbox(rows[2]))
        mail.save_mail([file], subjects=["trip"], apply=True)
        self.purge_everything()
        file.write_bytes(mbox(*rows))
        # The thread has another first message now.
        self.assertEqual([n["status"] for n in mail.save_mail([file], subjects=["trip"], apply=True)["notes"]], ["deleted before"])
        self.assertEqual([n["status"] for n in mail.save_mail([file], subjects=["trip"], apply=True, include_deleted=True)["notes"]], ["new"])

    def chain(self, *keys):
        """Return a run over these messages. Each one names only the one before."""
        words = dict(zip("abcd", ("apple", "banana", "cherry", "damson")))
        file = self.folder / "mail.mbox"
        file.write_bytes(mbox(*(message(f"<{k}@x>", words[k], "Re: Trip", In_Reply_To=f"<{chr(ord(k) - 1)}@x>" if k > "a" else None) for k in keys)))

        def run(**options):
            return [(n["id"], n["status"]) for n in mail.save_mail([file], subjects=["trip"], **options)["notes"]]
        return run, lambda: sorted("".join(k for k in words if words[k] in r["text"]) for r in brain.live(store.load()))

    def test_mail_of_a_thread_in_two_notes_when_one_or_both_are_deleted(self):
        for deleted, left, after in (("a", ["c"], ["ab", "c"]), ("c", ["a"], ["abc"]), ("ac", [], ["abc"])):
            with self.subTest(deleted):
                # Each part starts with an empty repository.
                self.doCleanups()
                self.setUp()
                saved = {k: self.chain(k)[0](apply=True)[0][0] for k in "ac"}
                for key in (saved[k] for k in deleted):
                    brain.forget(key)
                    trash.purge([brain.Source(id=key, revision=store.load().entries[key]["revision"])], True)
                rows, commits = store.load().entries, self.github.commits
                # What is left takes no reply either, because nobody can tell it from what was deleted.
                for keys in ("abc", "abcd"):
                    run, notes = self.chain(*keys)
                    shown = run()
                    self.assertEqual([status for _, status in shown], ["deleted before"])
                    self.assertEqual(run(apply=True), shown)
                    self.assertEqual((notes(), store.load().entries, self.github.commits), (left, rows, commits))
                # A file with nothing new says nothing about it.
                for key in left:
                    self.assertEqual(self.chain(key)[0](apply=True), [(saved[key], "unchanged")])
                run, notes = self.chain(*"abc")
                shown = run(include_deleted=True)
                self.assertEqual(run(apply=True, include_deleted=True), shown)
                self.assertEqual(notes(), after)
                self.assertEqual([status for _, status in run(apply=True)], ["unchanged"])

    def test_deleted_mail_is_known_through_messages_that_are_not_chosen(self):
        self.chain("c")[0](apply=True)
        self.purge_everything()
        file = self.folder / "mail.mbox"
        file.write_bytes(mbox(*(message(f"<{k}@x>", k * 9, "Re: Trip", f"{k}@example.com", In_Reply_To=f"<{b}@x>" if b else None) for k, b in (("a", ""), ("b", "a"), ("c", "b"), ("d", "c")))))
        self.assertEqual([n["status"] for n in mail.save_mail([file], senders=["d@"], apply=True)["notes"]], ["deleted before"])

    def test_mail_that_was_saved_in_two_notes_stays_deleted(self):
        self.chain("c")[0](apply=True)
        (key, _), = self.chain(*"abc")[0](apply=True)
        brain.forget(key)
        trash.purge([brain.Source(id=key, revision=store.load().entries[key]["revision"])], True)
        for keys in ("a", "ab", "b", "abc"):
            run, notes = self.chain(*keys)
            self.assertEqual((run(), run(apply=True), notes()), ([(key, "deleted before")], [(key, "deleted before")], ["c"]))

    def test_questions_about_deleted_mail(self):
        """A thread with nothing new needs none, and 50 messages share one."""
        file = self.folder / "mail.mbox"
        rows = [message(f"<{n}@x>", f"Word {n}", "Trip", In_Reply_To=f"<{n - 1}@x>" if n else None) for n in range(200)]
        for count, questions in ((100, 2), (200, 4), (200, 0)):
            file.write_bytes(mbox(*rows[:count]))
            with patch.object(store, "graphql", wraps=store.graphql) as asked:
                mail.save_mail([file], subjects=["trip"], apply=True)
            self.assertEqual(sum("history(" in c.args[0] for c in asked.call_args_list), questions)

    def test_the_commands_take_the_option(self):
        export, vault = self.folder / "export.zip", self.folder / "vault"
        with zipfile.ZipFile(export, "w") as archive:
            archive.writestr(PAGE, "# Plan\n\nBuy slates\n")
        vault.mkdir()
        (vault / "roof.md").write_text("Order the roofer\n")
        (self.folder / "events.ics").write_bytes(ics(event("a@x.com", f";VALUE=DATE:{date.today() + timedelta(days=3):%Y%m%d}", "Dentist")).encode())
        (self.folder / "mail.mbox").write_bytes(mbox(message("<1@x>")))
        commands = [["calendar_import", str(self.folder / "events.ics")], ["notion", str(export)], ["obsidian", str(vault)],
                    ["mail", str(self.folder / "mail.mbox"), "--subject", "trip"]]
        run = lambda command, code=0: self.assertEqual(cli.main([*command, "--json"]), code, command)
        with contextlib.redirect_stdout(io.StringIO()):
            for command in commands:
                run([*command, "--apply"])
            self.purge_everything()
            for command in commands:
                run(command, 3)
                run([*command, "--apply"], 3)
            self.assertEqual(store.load().entries, {})
            for command in commands:
                run([*command, "--include-deleted"])
                run([*command, "--include-deleted", "--apply"])
        self.assertEqual(len(brain.live(store.load())), 4)

    def test_a_history_that_cannot_be_read_saves_nothing(self):
        vault = self.folder / "vault"
        vault.mkdir()
        (vault / "roof.md").write_text("Buy slates\n")
        real = store.graphql

        def graphql(query, **variables):
            if "history(first:1" in query:
                raise RuntimeError("GitHub request failed.")
            return real(query, **variables)

        commits = self.github.commits
        with patch.object(store, "graphql", graphql), self.assertRaisesRegex(RuntimeError, "GitHub request failed.*--include-deleted"):
            obsidian.import_vault(str(vault), apply=True)
        self.assertEqual((store.load().entries, self.github.commits), ({}, commits))

    def vault(self, count=1):
        vault = self.folder / "vault"
        vault.mkdir()
        for number in range(count):
            (vault / f"{number}.md").write_text(f"note {number}\n")
        return str(vault)

    def test_a_slow_history_is_asked_in_smaller_groups(self):
        vault, real, asked = self.vault(120), store.graphql, []

        def graphql(query, **variables):
            if "history(first:1" in query:
                asked.append(query.count("history(first:1"))
                if asked[-1] > 12:
                    raise RuntimeError("GitHub request failed.")
            return real(query, **variables)

        with patch.object(store, "graphql", graphql):
            self.assertNotIn("deleted for good", obsidian.import_vault(vault)["summary"])
        self.assertEqual(asked, [50, 25] + [12] * 10)

    def test_a_history_without_an_answer_saves_nothing(self):
        vault, real, commits = self.vault(), store.graphql, self.github.commits
        api = self.github.api
        answers = [dict(data=dict(repository=dict(object=o))) for o in (None, dict(h0=None), dict(h0=dict(nodes=None)))]
        for answer in (*answers, dict(data=None), dict(errors=[])):
            def answered(path, payload=None):
                return answer if "history(first:1" in str(payload) else api(path, payload)

            with patch.object(store, "api", answered), self.assertRaisesRegex(RuntimeError, "no history"):
                obsidian.import_vault(vault, apply=True)
        self.assertEqual((store.load().entries, self.github.commits), ({}, commits))

    def test_a_refused_request_is_not_asked_again_in_smaller_groups(self):
        vault, fake, asked = self.vault(120), self.github.api, []
        answers = ((b"gh: Bad credentials (HTTP 401)", b""), (b"gh: Forbidden (HTTP 403)", b""),
                   (b"gh: Not Found (HTTP 404)", b""), (b"gh: no", b'{"errors":[{"type":"INSUFFICIENT_SCOPES"}]}'))
        for stderr, body in answers:
            def run(args, **options):
                asked.append(1)
                return subprocess.CompletedProcess(args, 1, b"HTTP/2.0 200 OK\r\n\r\n" + body, stderr)

            def api(path, payload=None):
                if "history(first:1" not in str(payload):
                    return fake(path, payload)
                with patch.object(store.subprocess, "run", run):
                    return REAL_API(path, payload)

            with patch.object(store, "api", api), self.assertRaises(RuntimeError) as raised:
                obsidian.import_vault(vault)
            self.assertNotIn("--include-deleted", str(raised.exception))
        self.assertEqual(len(asked), len(answers))

    def test_a_second_file_with_the_text_of_a_deleted_note(self):
        vault = Path(self.vault())
        obsidian.import_vault(str(vault), apply=True)
        self.purge_everything()
        # One name sorts before the file of the deleted note, and one after it.
        for name in ("!.md", "z.md"):
            (vault / name).write_text("note 0\n")
            report = obsidian.import_vault(str(vault), apply=True)
            self.assertEqual(report["deleted_before"], ["0.md"], name)
            self.assertEqual([(s["path"], "deleted for good" in s["reason"]) for s in report["skipped"]], [(name, True)])
            self.assertEqual(store.load().entries, {})
            (vault / name).unlink()

    def test_a_link_to_a_left_out_page_comes_back_with_the_page(self):
        other, export = "Roof " + "0" * 31 + "b.md", self.folder / "export.zip"
        pages = {PAGE: f"# Plan\n\n[Roof]({other.replace(' ', '%20')})\n", other: "# Roof\n\nSlates\n"}

        def run(*names, **options):
            with zipfile.ZipFile(export, "w") as archive:
                for name in names:
                    archive.writestr(name, pages[name])
            return notion.import_export(str(export), apply=True, **options)

        run(other)
        self.purge_everything()
        self.assertEqual(run(PAGE, other)["deleted_before"], [other])
        run(PAGE, other, include_deleted=True)
        rows = {r["text"].split()[1]: r for r in store.load().entries.values()}
        self.assertEqual([e["target"] for e in rows["Plan"]["links"]], [rows["Roof"]["id"]])

    def test_an_import_that_stops_halfway_is_finished_without_doubles(self):
        vault = self.vault(3)
        obsidian.import_vault(vault, apply=True)
        brain.forget(next(k for k, r in store.load().entries.items() if r["text"].startswith("note 0")))
        trash.purge([brain.Source(id=k, revision=r["revision"]) for k, r in store.load().entries.items() if r.get("deleted_at")], True)
        for number in (3, 4):
            (Path(vault) / f"{number}.md").write_text(f"note {number}\n")
        real, writes = self.github.api, []

        def fail_on_second_commit(path, payload=None):
            if payload and payload["query"].startswith("mutation"):
                writes.append(path)
                if len(writes) == 2:
                    raise RuntimeError("connection lost")
            return real(path, payload)

        with patch.object(portability, "BATCH_NOTES", 1):
            with patch.object(store, "api", fail_on_second_commit), contextlib.suppress(RuntimeError):
                obsidian.import_vault(vault, apply=True)
            obsidian.import_vault(vault, apply=True)
        self.assertEqual(sorted(r["text"].strip() for r in store.load().entries.values()), [f"note {n}" for n in (1, 2, 3, 4)])

    def test_a_retry_of_the_calendar_import_sees_a_purge_that_came_in_between(self):
        file = self.folder / "events.ics"
        file.write_bytes(ics(event("a@x.com", day("20270105"), "Dentist"), event("b@x.com", day("20270106"), "Vet")).encode())
        run = lambda: calendar_import.import_calendar(str(file), today="2027-01-01", local=ZoneInfo("Asia/Seoul"), apply=True)
        real, done = self.github.api, []

        def another_computer_first(path, payload=None):
            if payload and payload["query"].startswith("mutation") and not done:
                done.append(True)
                with patch.object(store, "api", real):
                    run()
                    self.purge_everything()
                raise store.Conflict("changed")
            return real(path, payload)

        with patch.object(store, "api", another_computer_first):
            report = run()
        self.assertEqual((len(report["deleted_before"]), store.load().entries, done), (2, {}, [True]))

    def test_a_broken_note_file_is_not_called_deleted_or_overwritten(self):
        vault = self.vault()
        obsidian.import_vault(vault, apply=True)
        path = store.entry_path(next(iter(store.load().entries)))
        self.github.files[path] = "broken"
        self.github.commits += 1
        commits = self.github.commits
        for options in ({}, dict(include_deleted=True)):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaisesRegex(ValueError, "Broken note file"):
                obsidian.import_vault(vault, apply=True, **options)
        self.assertEqual((self.github.files[path], self.github.commits), ("broken", commits))

    def test_a_large_import_asks_the_history_in_few_requests(self):
        vault = self.folder / "vault"
        vault.mkdir()
        for number in range(120):
            (vault / f"{number}.md").write_text(f"note {number}\n")
        queries, real = [], store.graphql

        def graphql(query, **variables):
            queries.append("history(first:1" in query)
            return real(query, **variables)

        with patch.object(store, "graphql", graphql):
            obsidian.import_vault(str(vault))
        self.assertEqual(sum(queries), 3)


if __name__ == "__main__":
    unittest.main()
