"""An import does not bring back by itself what the user deleted for good."""
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import brain
import calendar_import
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
