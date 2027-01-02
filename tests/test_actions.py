import base64
import contextlib
import copy
import io
import json
import os
import re
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import yaml

import actions
import brain
import jobs
import maintenance
import phone
import reminders
import store
from tests.test_brain import FakeGitHub, RepositoryTest
from tests.test_phone import SECRET, body

COMMIT = "a" * 40


class Cloud(FakeGitHub):
    """The fake repository with a second branch and issues."""

    def __init__(self):
        super().__init__()
        self.text, self.version, self.issues, self.denied, self.lost, self.after_read = None, 0, [], set(), set(), None
        self.published, self.login, self.has_issues = True, "user", True

    def api(self, path, payload=None):
        if path.startswith(f"repos/{actions.SOURCE}/"):
            if "/contents/" in path:
                name = path.split("/contents/")[1].split("?")[0]
                if not self.published or not (Path(__file__).resolve().parents[1] / name).is_file():
                    raise RuntimeError("GitHub request failed.")
            return dict(sha=COMMIT)
        if path.endswith("/git/trees"):
            self.tree = payload["tree"][0]["content"]
            return dict(sha="t")
        if path.endswith("/git/commits"):
            assert payload["parents"] == []
            return dict(sha="c")
        if path.endswith("/git/refs"):
            self.text = self.tree
            return {}
        query, values = (payload or {}).get("query", ""), (payload or {}).get("variables", {})
        viewer = dict(login="github-actions[bot]" if jobs.RUNNER == "actions" else self.login)
        if query == "query{viewer{login}}":
            return dict(data=dict(viewer=viewer))
        if "states:CLOSED" in query:
            closed = [copy.deepcopy(i) for i in self.issues if "author" in i and i["state"] == "CLOSED"]
            return dict(data=dict(repository=dict(issues=dict(nodes=closed[:-31:-1]))))
        if "labels:[$label]" in query:
            return dict(data=dict(viewer=viewer, repository=dict(issues=dict(pageInfo=dict(hasNextPage=False, endCursor=None), nodes=[
                dict(id=i["id"], number=i["number"], author=i["author"]) for i in self.issues if "author" in i and i["state"] == "OPEN"]))))
        if "on Issue{number" in query:
            return dict(data=dict(node=copy.deepcopy(next(i for i in self.issues if i["id"] == values["id"]))))
        name = next((n for n in ("addComment", "createIssue", "closeIssue", "reopenIssue", "updateIssue", "deleteRef", "issues(first", "jobs.json") if n in query), "")
        if name in self.denied:
            raise RuntimeError("GitHub request failed. SECRET TEXT")
        given = values.get("input", {})
        if name == "createIssue":
            self.issues.append(dict(given, id=f"i{len(self.issues)}", state="OPEN"))
        elif name == "addComment":
            next(i for i in self.issues if i["id"] == given["subjectId"])["comments"]["nodes"].append(dict(body=given["body"]))
        elif name == "closeIssue":
            next(i for i in self.issues if i["id"] == given["issueId"])["state"] = "CLOSED"
        elif name == "reopenIssue":
            next(i for i in self.issues if i["id"] == given["issueId"])["state"] = "OPEN"
        elif name == "updateIssue":
            next(i for i in self.issues if i["id"] == given["id"]).update(state=given["state"], body=given["body"])
        elif name == "deleteRef":
            self.text = None
        elif name == "issues(first":
            start = int(values["after"] or 0)
            return dict(data=dict(repository=dict(id="r", visibility=self.visibility, owner=dict(id="u"), issues=dict(
                nodes=[{"author": dict(__typename="Bot", login="github-actions"), **copy.deepcopy(i)} for i in self.issues[start:start + 2]],
                pageInfo=dict(endCursor=str(start + 2), hasNextPage=start + 2 < len(self.issues))))))
        elif name == "jobs.json":
            ref = self.text is not None and dict(id="ref", target=dict(oid=f"j{self.version}", file=dict(object=dict(text=self.text))))
            if self.after_read:
                hook, self.after_read = self.after_read, None
                hook()
            return dict(data=dict(repository=dict(id="r", visibility=self.visibility, hasIssuesEnabled=self.has_issues, ref=ref or None)))
        elif given.get("branch", {}).get("branchName") == jobs.BRANCH:
            if given["expectedHeadOid"] != f"j{self.version}" or self.text is None:
                raise store.Conflict("changed")
            self.text, self.version = base64.b64decode(given["fileChanges"]["additions"][0]["contents"]).decode(), self.version + 1
            name = "put"
        else:
            if any(a["path"].startswith(".github") for a in given.get("fileChanges", {}).get("additions", [])) and "workflow" in self.denied:
                raise RuntimeError("GitHub request failed.")
            return super().api(path, payload)
        if name in self.lost:
            self.lost.discard(name)
            raise store.Unconfirmed("no answer")
        return dict(data={})


    def send(self, text="Buy paint", by="user", **fields):
        """Open an issue with the form, as on a phone."""
        number = len(self.issues)
        self.issues.append(dict(
            id=f"i{number}", number=number, state="OPEN", title="Note", body=body(text, **fields), fullDatabaseId=str(9000 + number),
            author=dict(__typename="User", login=by), userContentEdits=dict(totalCount=0, nodes=[]),
            timelineItems=dict(nodes=[]), comments=dict(nodes=[])))
        return self.issues[-1]


class ActionsTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        self.github, self.at = Cloud(), datetime.now(timezone.utc)
        for item in (patch.object(store, "api", self.github.api), patch.object(jobs, "now", lambda: self.at),
                     patch.object(brain, "today", lambda: self.at.astimezone().date().isoformat()), patch.object(jobs.clock, "sleep"),
                     patch.object(reminders.subprocess, "run"), patch.object(reminders.sys, "platform", "darwin"),
                     patch.object(jobs, "RUNNER", "computer"), patch.dict(os.environ, TZ="Europe/Berlin")):
            item.start()
            self.addCleanup(item.stop)
        time.tzset()
        self.addCleanup(time.tzset)
        self.shown = reminders.subprocess.run
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.other = folder.name

    def call(self, work, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return work(*args), out.getvalue()

    def on(self, answer="yes"):
        with patch("builtins.input", side_effect=[answer]):
            return self.call(actions.main, ["on"])

    def cloud(self):
        """A run on another machine: its own folder, and the login from the workflow file."""
        file = yaml.safe_load(self.github.files.get(actions.PATH, ""))
        login = file["jobs"]["run"]["steps"][-1]["env"]["BRAIN_LOGIN"] if file else ""
        with patch.dict(os.environ, BRAIN_CACHE_DIR=self.other, BRAIN_LOGIN=login), patch.object(jobs, "RUNNER", "actions"):
            return self.call(actions.main, ["run"])

    def here(self, *flags):
        return self.call(reminders.main, list(flags))

    def row(self, job="reminders"):
        return json.loads(self.github.text)["jobs"][job]

    def test_the_file_is_shown_and_written_only_after_yes(self):
        for answer in ("", "no"):
            code, out = self.on(answer)
            self.assertEqual((code, self.github.commits, self.github.text), (1, 0, None))
        with patch("builtins.input", side_effect=EOFError):
            self.assertEqual(self.call(actions.main, ["on"])[0], 1)
        self.assertIn("contents: write", out)
        self.assertEqual(self.on()[0], 0)
        text = self.github.files[actions.PATH]
        self.assertIn(text, out)
        self.assertIn("\npermissions: {}\n", text)
        self.assertEqual(re.findall(r"^      (\w+): (?:write|read)$", text, re.M), ["contents", "issues"])
        uses = re.findall(r"uses: (\S+)", text)
        self.assertEqual(len(uses), 2)
        for action in uses:
            self.assertRegex(action, "@[0-9a-f]{40}$")
        self.assertIn(f"ref: {COMMIT}\n", text)
        self.assertIn("TZ: Europe/Berlin\n", text)
        brain.remember("a note")
        self.assertEqual(self.call(actions.main, ["off"])[0], 0)
        self.assertEqual((actions.PATH in self.github.files, self.github.text), (False, None))
        self.assertEqual(len(store.load().entries), 1)
        self.assertEqual(self.call(actions.main, ["off"])[0], 0)

    def test_the_log_counts_damaged_notes_and_does_not_name_them(self):
        self.on()
        key = brain.remember("a note")["id"]
        self.assertNotIn("damaged", self.cloud()[1])
        self.github.files[store.entry_path(key)] = "{"
        self.github.commits += 1
        out = self.cloud()[1]
        self.assertIn("1 damaged note file left out.", out)
        self.assertNotIn(key, out)

    def test_setup_that_is_refused_leaves_nothing(self):
        self.github.visibility = "PUBLIC"
        self.assertIn("Only private", self.on()[1])
        self.github.visibility, self.github.published = "PRIVATE", False
        self.assertIn("could not be found", self.on()[1])
        self.github.published, self.github.denied = True, {"workflow"}
        code, out = self.on()
        self.assertEqual((code, self.github.text, self.github.commits), (1, None, 0))
        self.assertIn("--scopes workflow", out)
        self.github.denied = set()
        with patch.object(jobs, "zone_name", return_value="+0100"):
            self.assertIn("TZ=", self.on()[1])
        self.assertIsNone(self.github.text)

    def test_one_issue_for_each_due_date_and_closed_when_resolved(self):
        self.on()
        key = brain.remember("secret plan", "secret project", when=brain.today(), task=True)["id"]
        brain.remember("later", when=(self.at + timedelta(days=5)).date().isoformat())
        others = [brain.remember(f"other {n}", when=brain.today())["id"] for n in range(3)]
        code, out = self.cloud()
        self.assertEqual((code, len(self.github.issues)), (0, 4), out)
        issue = next(i for i in self.github.issues if key in i["body"])
        self.assertEqual((issue["title"], issue["assigneeIds"]), ("1 note is due or overdue.", ["u"]))
        self.assertNotIn("secret", out + json.dumps(self.github.issues) + self.github.text)
        self.at += timedelta(hours=1)
        self.cloud()
        self.assertEqual(len(self.github.issues), 4)
        brain.resolve(key, "done")
        brain.update(others[0], when=(self.at + timedelta(days=1)).date().isoformat())
        brain.forget(others[1])
        self.at += timedelta(hours=1)
        self.assertEqual(self.cloud()[0], 0)
        self.assertEqual([i["state"] for i in self.github.issues if others[2] in i["body"]], ["OPEN"])
        self.assertEqual([i["state"] for i in self.github.issues].count("CLOSED"), 3)
        self.at += timedelta(days=1)
        self.cloud()
        self.assertEqual(len([i for i in self.github.issues if others[0] in i["body"]]), 2, "a new due date is a new issue")

    def test_a_time_is_in_the_issue_and_opens_one_more_when_it_comes(self):
        self.on()
        self.at = datetime.fromisoformat("2030-06-15T08:17:00+02:00")
        with patch.object(brain.tasks, "now", lambda: self.at):
            key = brain.remember("secret call", when="2030-06-15T14:00 Europe/Berlin")["id"]
            for hours, states in ((0, ["OPEN"]), (5, ["OPEN"]), (1, ["CLOSED", "OPEN"]), (1, ["CLOSED", "OPEN"])):
                self.at += timedelta(hours=hours)
                self.cloud()
                found = [i for i in self.github.issues if key in i["body"]]
                self.assertEqual([i["state"] for i in found], states)
        self.assertIn("Due: 2030-06-15 14:00 Europe/Berlin\n", found[0]["body"])
        self.assertNotIn("secret", json.dumps(self.github.issues))

    def test_the_issue_of_an_event_closes_after_its_day(self):
        self.on()
        brain.remember("secret concert", when=brain.today(), when_kind="event")
        self.cloud()
        (issue,) = self.github.issues
        self.assertEqual((issue["title"], issue["state"]), ("1 event is today.", "OPEN"))
        self.assertIn(f"Event: {brain.today()}", issue["body"])
        self.at += timedelta(days=1)
        self.cloud()
        self.assertEqual([i["state"] for i in self.github.issues], ["CLOSED"])

    def test_every_issue_of_a_resolved_note_is_closed(self):
        self.on()
        key = brain.remember("pay", when=brain.today(), task=True)["id"]
        self.cloud()
        [issue] = self.github.issues
        self.github.issues += [dict(issue, id="i1"), dict(issue, id="i2", state="CLOSED")]
        for step, states in ((lambda: None, ["OPEN", "OPEN", "CLOSED"]), (lambda: brain.resolve(key, "done"), ["CLOSED"] * 3)):
            step()
            self.at += timedelta(hours=1)
            self.assertEqual(self.cloud()[0], 0)
            self.assertEqual([i["state"] for i in self.github.issues], states)

    def test_a_weekly_event_gets_an_issue_each_week(self):
        self.on()
        key = brain.remember("choir", when=brain.today(), when_kind="event", task=True)["id"]
        brain.tasks.set_repeat(key, "weekly", "UTC")
        for days, states in ((0, ["OPEN"]), (1, ["CLOSED"]), (6, ["CLOSED", "OPEN"]), (0, ["CLOSED", "OPEN"])):
            self.at += timedelta(days=days)
            self.cloud()
            self.assertEqual([i["state"] for i in self.github.issues if key in i["body"]], states)

    def test_a_note_that_comes_back_is_announced_again(self):
        self.on()
        key = brain.remember("pay", when=brain.today(), task=True)["id"]
        path = next(p for p in self.github.files if key in p)
        for number, (away, back) in enumerate((
                (lambda: brain.resolve(key, "done"), lambda: brain.resolve(key, "reopen")), (lambda: brain.forget(key), lambda: brain.undo(key)),
                (lambda: self.break_file(path), lambda: self.mend_file(path)))):
            with self.subTest(number):
                for step, issues in ((lambda: None, number + 1), (away, number + 1), (back, number + 2), (lambda: None, number + 2)):
                    step()
                    self.at += timedelta(hours=1)
                    code, out = self.cloud()
                    self.assertEqual((code, len(self.github.issues)), (0, issues), out)
                    # A broken file is named by its note ID.
                    self.assertNotIn(key, out)
                self.assertEqual([i["state"] for i in self.github.issues], ["CLOSED"] * (number + 1) + ["OPEN"])
        # What the user closes stays told.
        self.github.issues[-1]["state"] = "CLOSED"
        for step in (lambda: None, lambda: brain.resolve(key, "done"), lambda: brain.resolve(key, "reopen")):
            step()
            self.at += timedelta(hours=1)
            self.cloud()
        self.assertEqual(len(self.github.issues), 4)

    def break_file(self, path):
        self.kept, self.github.files[path], self.github.commits = self.github.files[path], "{", self.github.commits + 1

    def mend_file(self, path):
        self.github.files[path], self.github.commits = self.kept, self.github.commits + 1

    def test_a_mark_in_an_issue_of_somebody_else_counts_for_nothing(self):
        self.on()
        key = brain.remember("pay", when=brain.today())["id"]
        mark = actions.MARK.format(reminders.revision(store.load().entries[key]).strip())
        other = self.github.send(mark, by="friend")
        others = [self.github.send(actions.MARK.format("gone 2026-01-01"), by=by) for by in ("friend", "github-actions", "app", "gone")]
        # A person with the name of the app, another app, and a deleted account.
        others[2]["author"], others[3]["author"] = dict(__typename="Bot", login="app"), None
        self.assertEqual((self.cloud()[0], len(self.github.issues)), (0, 6))
        self.assertEqual({i["state"] for i in (other, *others)}, {"OPEN"})

    def test_off_works_when_it_is_needed_most(self):
        for change in (dict(visibility="PUBLIC"), dict(has_issues=False)):
            with self.subTest(change):
                self.on()
                brain.remember(f"note {change}")
                notes = len(store.load().entries)
                vars(self.github).update(change)
                code, out = self.call(actions.main, ["off"])
                self.assertEqual((code, actions.PATH in self.github.files, self.github.text), (0, False, None), out)
                vars(self.github).update(visibility="PRIVATE", has_issues=True)
                self.assertEqual(len(store.load().entries), notes, "the local copy still has every note")

    def test_off_in_an_empty_repository(self):
        for answer in (None, dict(defaultBranchRef=None)):
            with patch.object(store, "graphql", return_value=dict(repository=answer)):
                code, out = self.call(actions.main, ["off"])
            self.assertEqual((code, "nothing to turn off" in out), (1, True), out)

    def test_a_damaged_count_in_the_list_stops_nothing(self):
        self.on()
        good = json.loads(self.github.text)
        for damaged in ("text", 5, dict(day=5), dict(day="2026-01-01"), []):
            with self.subTest(damaged):
                self.github.text = json.dumps(dict(good, maintenance=damaged))
                code, out = self.here("--maintain")
                self.assertEqual(code, 0, out)
        del good["maintenance"]
        self.github.text = json.dumps(good)
        self.at += timedelta(days=1)
        self.assertEqual(self.here("--maintain")[0], 0)
        self.assertEqual(json.loads(self.github.text)["maintenance"], maintenance.read())

    def test_on_says_how_many_issues_come(self):
        self.assertIn("opens up to 0 issues", self.on("no")[1])
        brain.remember("pay", when=brain.today()), brain.remember("call", when=brain.today())
        self.assertIn("opens up to 2 issues", self.on("no")[1])

    def test_what_the_workflow_may_do(self):
        self.on()
        text = self.github.files[actions.PATH]
        file = yaml.safe_load(text)
        job = file["jobs"].pop("run")
        # YAML reads the word on as true.
        self.assertEqual(file, {"name": "second brain jobs", True: dict(schedule=[dict(cron="17 * * * *")]), "permissions": {},
                                "concurrency": dict(group="second-brain-jobs"), "jobs": {}})
        steps = job.pop("steps")
        self.assertEqual(job, {"runs-on": "ubuntu-latest", "timeout-minutes": 10, "permissions": dict(contents="write", issues="write")})
        self.assertEqual(re.findall(r"\$\{\{.*?\}\}", text), ["${{ github.repository }}", "${{ github.token }}"])
        self.assertEqual([s["run"] for s in steps if "run" in s], ["uv sync --locked --no-dev", "uv run --locked --no-dev python src/actions.py run"])
        self.assertEqual([s["uses"].partition("@")[0] for s in steps if "uses" in s], ["actions/checkout", "astral-sh/setup-uv"])
        self.assertEqual(steps[0]["with"], {"repository": actions.SOURCE, "ref": COMMIT, "persist-credentials": False})
        self.assertEqual(steps[-1]["env"], dict(BRAIN_REPO="${{ github.repository }}", GH_TOKEN="${{ github.token }}", TZ="Europe/Berlin", BRAIN_LOGIN="user"))
        self.assertEqual([s for s in steps[:-1] if "env" in s], [])

    def test_a_cut_between_the_issue_and_the_list(self):
        self.on()
        brain.remember("pay", when=brain.today())
        real = jobs.release
        with patch.object(jobs, "release", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.cloud()
        self.assertEqual((len(self.github.issues), bool(self.row()["lease"])), (1, True))
        self.assertIs(jobs.release, real)
        self.assertIn("reminders: running", self.cloud()[1])
        self.at += timedelta(hours=1)
        self.assertIn("reminders: ran", self.cloud()[1])
        self.assertEqual((len(self.github.issues), self.row()["lease"]), (1, None))
        # The issue was opened, but the answer was lost.
        brain.remember("call", when=brain.today())
        self.github.lost = {"createIssue"}
        self.at += timedelta(hours=1)
        self.assertEqual(self.cloud()[0], 1)
        self.at += timedelta(hours=1)
        self.assertEqual((self.cloud()[0], len(self.github.issues)), (0, 2))

    def test_both_runners_at_the_same_moment(self):
        self.on()
        brain.remember("pay", when=brain.today())
        said = []
        # The other runner takes the job between the read and the write of this one.
        self.github.after_read = lambda: said.append(self.cloud()[1])
        self.assertEqual(self.here()[0], 0)
        self.assertIn("reminders: ran", said[0])
        self.assertEqual((len(self.github.issues), self.shown.call_count), (1, 0))
        self.at += timedelta(hours=1)
        self.here()
        self.assertEqual(self.shown.call_count, 1)
        self.assertIn("reminders: done", self.cloud()[1])
        self.assertEqual(self.here()[0], 0, "a call by hand still works on the computer that took the hour")
        self.assertEqual(self.row()["by"], "computer")

    def test_a_day_is_shared_with_its_counts(self):
        brain.remember("paint the fence by March 5")
        self.here("--maintain")
        self.on()
        self.assertIn("maintain: done", self.cloud()[1])
        self.at += timedelta(days=1)
        self.assertIn("maintain: ran", self.cloud()[1])
        with patch.object(maintenance, "run") as run:
            self.here("--maintain", "--index")
            run.assert_not_called()
        self.assertEqual(maintenance.summary()["day"], brain.today())
        self.assertEqual(jobs.status()["shared"], "Europe/Berlin")
        self.assertNotIn("index", json.loads(self.github.text)["jobs"])
        self.assertNotIn("fence", self.github.text)
        self.call(actions.main, ["off"])
        with patch.object(maintenance, "run") as run:
            self.here("--maintain")
            run.assert_not_called()
        self.assertEqual(jobs.status()["shared"], "")

    def test_a_list_that_cannot_be_read_runs_nothing(self):
        self.on()
        brain.remember("pay", when=brain.today())
        good = self.github.text
        for text in ("{", "[]", json.dumps(dict(json.loads(good), zone="Nowhere/Here")), json.dumps(dict(json.loads(good), jobs={}))):
            with self.subTest(text[:20]):
                self.github.text = text
                self.assertEqual((self.here()[0], self.cloud()[0], self.shown.call_count, self.github.issues), (1, 1, 0, []))
        self.assertEqual(self.on()[0], 0)
        self.assertEqual((self.here()[0], self.shown.call_count), (0, 1))
        self.github.denied = {"jobs.json"}
        self.at += timedelta(hours=1)
        brain.remember("call", when=brain.today())
        self.assertEqual((self.here()[0], self.cloud()[0], self.shown.call_count, self.github.issues), (1, 1, 1, []))
        self.github.denied, self.github.text = set(), None
        self.assertEqual((self.cloud()[0], self.github.issues), (1, []), "a run after turning off does nothing")

    def test_a_repository_that_becomes_public(self):
        self.on()
        brain.remember("pay", when=brain.today())
        self.github.visibility = "PUBLIC"
        with self.assertRaisesRegex(ValueError, "Only private"):
            jobs.shared()
        self.assertEqual((self.cloud()[0], self.github.issues), (1, []))
        # Between the first check and the issue.
        self.github.visibility = "PRIVATE"
        with patch.object(reminders, "due_notes", side_effect=lambda real=reminders.due_notes: (real(), setattr(self.github, "visibility", "PUBLIC"))[0]):
            self.assertEqual((self.cloud()[0], self.github.issues), (1, []))

    def test_a_missing_permission_and_no_text_in_the_log(self):
        self.on()
        key = brain.remember("secret plan", when=brain.today(), task=True)["id"]
        self.github.denied = {"createIssue"}
        code, out = self.cloud()
        self.assertEqual((code, self.github.issues, self.row()["error"]), (1, [], "failed"))
        self.assertIn("reminders: failed (RuntimeError). Check", out)
        self.assertIn("maintain: ran", out, "one failure does not hold back another job")
        self.github.denied = set()
        self.at += timedelta(hours=1)
        self.cloud()
        brain.resolve(key, "done")
        self.github.denied = {"updateIssue"}
        code, more = self.cloud()
        self.assertEqual((code, "close: failed" in more), (1, True))
        with patch.object(reminders, "due_notes", side_effect=ValueError("secret plan")):
            self.at += timedelta(hours=1)
            more += self.cloud()[1]
        self.assertNotRegex(out + more, "(?i)secret")

    def test_two_time_zones(self):
        self.at = datetime(2026, 6, 16, 23, tzinfo=timezone.utc)
        os.environ["TZ"] = "Asia/Seoul"
        time.tzset()
        self.on()
        self.assertEqual(self.here("--maintain")[0], 0)
        self.assertEqual(self.row("maintain")["done"], "maintain@2026-06-17")
        # The laptop travels, and the runner keeps the time zone of the list.
        os.environ["TZ"] = "America/New_York"
        time.tzset()
        with patch.object(maintenance, "run") as run:
            self.here("--maintain")
            self.at += timedelta(hours=6)
            self.here("--maintain")
            run.assert_not_called()
        os.environ["TZ"] = "Asia/Seoul"
        time.tzset()
        self.assertIn("maintain: done", self.cloud()[1])
        self.at += timedelta(hours=12)
        self.assertIn("maintain: ran", self.cloud()[1])

    def test_a_computer_east_of_the_list_does_not_run_its_day_twice(self):
        self.at = datetime(2026, 6, 16, 16, tzinfo=timezone.utc)
        os.environ["TZ"] = "America/New_York"
        time.tzset()
        self.on()
        self.assertIn("maintain: ran", self.cloud()[1])
        # Already the 17th there.
        os.environ["TZ"] = "Asia/Seoul"
        time.tzset()
        self.here("--maintain")
        self.assertEqual((self.row("maintain")["by"], self.row("maintain")["done"]), ("actions", "maintain@2026-06-16"))
        shown = {row["job"]: row for row in jobs.status()["jobs"]}["maintain"]
        self.assertEqual((shown["key"], shown["state"]), ("maintain@2026-06-16", "done"))

    def test_a_lost_answer_for_the_list(self):
        self.on()
        brain.remember("pay", when=brain.today())
        self.github.lost = {"put"}
        self.assertEqual((self.here()[0], self.shown.call_count, self.row()["lease"]), (0, 1, None))

    def test_the_weekly_review_shows_only_how_many_and_writes_no_digest(self):
        self.on()
        self.assertIn("weekly: ran", self.cloud()[1])
        self.assertEqual((self.github.issues, self.row("weekly")["done"]), ([], ""))
        due = [dict(project="garden", start="2026-06-01", end="2026-06-08", last="2026-05-01")]
        commits = self.github.commits
        with patch.object(reminders, "review", return_value=(0, due, "Weekly review: 1 project has enough changes for a new digest.")):
            self.at += timedelta(hours=1)
            self.cloud()
        self.assertEqual((len(self.github.issues), self.github.commits), (1, commits))
        self.assertIn("1 project has enough changes", self.github.issues[0]["title"])
        self.assertIn("This week", self.github.issues[0]["body"])
        self.assertNotIn("garden", json.dumps(self.github.issues) + self.github.text)
        # A run that was cut off after the issue and before the list.
        with patch.object(jobs, "RUNNER", "actions"), patch.object(reminders, "review", return_value=(0, due, "Weekly review")):
            actions.weekly_review()
        self.assertEqual(len(self.github.issues), 1)
        self.at += timedelta(days=7)
        self.cloud()
        self.assertEqual(self.github.issues[0]["state"], "CLOSED")

    def test_a_note_from_a_phone_is_saved_and_announced_in_one_run(self):
        self.on()
        issue = self.github.send("secret plan", due=brain.today())
        code, out = self.cloud()
        [row] = store.load().entries.values()
        self.assertEqual((code, row["text"], issue["state"]), (0, "secret plan", "CLOSED"), out)
        self.assertEqual([c["body"] for c in issue["comments"]["nodes"]], [f"Saved as note {row['id']}.\n\n{phone.version(issue)}"])
        self.assertIn("phone: 1 saved, 0 refused, 0 unfinished, 0 left alone\n", out)
        self.assertIn(row["id"], self.github.issues[1]["body"])
        self.at += timedelta(hours=1)
        self.assertIn("phone: 0 saved", self.cloud()[1])
        self.assertEqual((len(store.load().entries), len(self.github.issues)), (1, 2))

    def test_only_the_owner_is_imported_there_and_the_log_only_counts(self):
        self.on()
        self.github.send("secret one"), self.github.send(f"secret two {SECRET}"), self.github.send("secret three", by="friend")
        phone.command(allow=["friend"])
        with patch.dict(os.environ, BRAIN_CACHE_DIR=self.other):
            # Even settings on that machine allow nobody else.
            phone.command(allow=["friend"])
        self.github.lost = {"addComment"}
        code, out = self.cloud()
        self.assertEqual((code, [r["text"] for r in store.load().entries.values()]), (0, ["secret one"]))
        self.assertEqual(out.splitlines()[0], "phone: 1 saved, 1 refused, 1 unfinished, 1 left alone")
        self.assertNotRegex(out, "(?i)secret|ghp_|note |issue|looks like")

    def test_a_repository_of_another_owner(self):
        for repo, owner, saved in (("boss/notes", "boss", {"from me": False, "from the owner": True}), ("acme/notes", "stranger", {"from me": False})):
            for runner in ("actions", "computer"):
                with self.subTest(repo=repo, runner=runner), patch.dict(os.environ, BRAIN_REPO=repo), patch.object(store, "api", (cloud := Cloud()).api):
                    self.github, cloud.login = cloud, "Me"
                    self.on()
                    self.assertIn('BRAIN_LOGIN: "Me"\n', cloud.files[actions.PATH])
                    cloud.send("from the owner", by=owner), cloud.send("from me", by="me")
                    if runner == "actions":
                        self.assertIn(f"phone: {len(saved)} saved, 0 refused, 0 unfinished, {2 - len(saved)} left alone\n", self.cloud()[1])
                    else:
                        phone.command()
                    self.assertEqual({r["text"]: store.from_others(r) for r in store.load().entries.values()}, saved)

    def test_a_login_that_is_not_one_of_a_person(self):
        for login in ("", "app[bot]", 'x"\n          EVIL: "1', "${{ github.actor }}", "a" * 51):
            self.github.login = login
            self.assertIn("GitHub login", self.on()[1])
            self.assertEqual((self.github.commits, self.github.text), (0, None))
        self.github.login = "1e5"
        self.on()
        self.github.send()
        self.github.files[actions.PATH] = self.github.files[actions.PATH].replace("1e5", "")
        code, out = self.cloud()
        self.assertEqual((code, len(store.load().entries)), (1, 0), "nothing is saved as text by others by mistake")
        self.assertIn("phone: failed (ValueError)", out)

    def test_an_import_that_stops_early_is_a_failure(self):
        self.on()
        brain.remember("pay", when=brain.today())
        self.github.send("one"), self.github.send("two")
        real = store.graphql

        def away(query, **values):
            if values.get("id") == "i1":
                raise RuntimeError("secret plan")
            return real(query, **values)
        with patch.object(store, "graphql", away):
            code, out = self.cloud()
        self.assertEqual((code, out.splitlines()[0]), (1, "phone: 1 saved, 0 refused, 0 unfinished, 0 left alone, stopped early"))
        self.assertIn("reminders: ran", out)
        self.assertNotIn("secret", out)

    def test_a_failed_import_does_not_stop_the_reminders(self):
        self.on()
        brain.remember("pay", when=brain.today())
        with patch.object(phone, "import_notes", side_effect=RuntimeError("secret plan")):
            code, out = self.cloud()
        self.assertEqual((code, len(self.github.issues)), (1, 1))
        self.assertIn("phone: failed (RuntimeError). Check", out)
        self.assertIn("reminders: ran", out)
        self.assertNotIn("secret", out)

    def test_the_original_format_does_not_fail_every_hour(self):
        self.legacy("old")
        issue = self.github.send()
        self.assertIn("phone: needs the current storage format\n", self.cloud()[1])
        self.assertEqual((issue["state"], issue["comments"]["nodes"]), ("OPEN", []))

    def test_the_computer_and_the_workflow_import_at_the_same_moment(self):
        self.on()
        home = os.environ["BRAIN_CACHE_DIR"]

        def here():
            with patch.dict(os.environ, BRAIN_CACHE_DIR=home), patch.object(jobs, "RUNNER", "computer"):
                phone.import_notes()
        # Each has its own folder, so no lock is shared. The second one runs between the read and the commit of the first.
        for first, second in ((here, self.cloud), (self.cloud, here)):
            with self.subTest(first=first.__name__):
                before, ran = set(store.load().entries), []
                issue = self.github.send(f"note for {first.__name__}", due=brain.today())
                self.github.before_commit = lambda: (second(), ran.append(set(store.load().entries) - before))
                first()
                [key] = set(store.load().entries) - before
                self.assertEqual(ran, [{key}], "the second one saved it first")
                self.assertFalse(store.from_others(store.load().entries[key]))
                self.assertEqual((issue["state"], {c["body"] for c in issue["comments"]["nodes"]}), ("CLOSED", {f"Saved as note {key}.\n\n{phone.version(issue)}"}))
                self.assertEqual(sum(key in i["body"] for i in self.github.issues), 1, "one reminder")
                self.at += timedelta(hours=1)

    def test_without_the_workflow_nothing_changes(self):
        brain.remember("pay", when=brain.today())
        commits = self.github.commits
        self.assertEqual(self.here("--weekly", "--maintain")[0], 0)
        self.assertEqual((self.github.text, self.github.commits, self.shown.call_count), (None, commits, 1))
        self.assertEqual(jobs.status()["shared"], "")


if __name__ == "__main__":
    unittest.main()
