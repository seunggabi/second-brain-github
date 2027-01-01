"""An import does not bring back by itself what the user deleted for good."""
import contextlib
import io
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
import store
import trash
from tests.test_brain import RepositoryTest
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
        run = lambda command: self.assertEqual(cli.main([*command, "--json"]), 0)
        with contextlib.redirect_stdout(io.StringIO()):
            for command in commands:
                run([*command, "--apply"])
            self.purge_everything()
            for command in commands:
                run([*command, "--apply"])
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
        with patch.object(store, "graphql", graphql), self.assertRaisesRegex(RuntimeError, "GitHub request failed"):
            obsidian.import_vault(str(vault), apply=True)
        self.assertEqual((store.load().entries, self.github.commits), ({}, commits))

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
