import http.client
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHOW = """import json, profiles, store, hook, excluded
print(json.dumps([profiles.PROBLEM, *(str(f()) for f in (store.repository, lambda: store.cache_path(store.repository()),
      hook.home, lambda: sorted(excluded.settings()[0])))]))"""
SAVE = """import contextlib, os, sys, unittest.mock as mock
import brain, limits, store
from tests.test_brain import FakeGitHub
github, sent = FakeGitHub(), []
def run(args, **options):
    if "token" in args:
        return mock.Mock(returncode=0, stdout="token-of-" + args[-1])
    import json
    sent.append(options["env"]["GH_TOKEN"])
    body = json.dumps(github.api(args[4], json.loads(options["input"]) if options["input"] else None))
    return mock.Mock(returncode=0, stdout=body.encode(), stderr=b"")
with mock.patch.object(store.subprocess, "run", run):
    for text in sys.argv[1:]:
        brain.remember(text)
    print(sorted(r["text"] for r in store.load().entries.values()), set(sent))"""


SERVE = """import json, sys, threading, unittest.mock as mock
import uvicorn
# The first connection must stay open for as long as a busy computer needs to start the second server.
config = uvicorn.Config
uvicorn.Config = lambda *args, **options: config(*args, timeout_keep_alive=600, **options)
import brain, hook, http_api, store
from tests.test_brain import FakeGitHub
github, seen = FakeGitHub(), set()
def run(args, **options):
    if "token" in args:
        return mock.Mock(returncode=0, stdout="token-of-" + args[-1])
    sent = json.loads(options["input"]) if options["input"] else None
    target = (sent or {}).get("variables", {})
    seen.add((options["env"]["GH_TOKEN"], target.get("name") or target.get("input", {}).get("branch", {}).get(
        "repositoryNameWithOwner") or args[4]))
    return mock.Mock(returncode=0, stdout=json.dumps(github.api(args[4], sent)).encode(), stderr=b"")
store.subprocess = mock.Mock(wraps=store.subprocess, run=run)
threading.Thread(target=http_api.main, args=(["--port", "0"],), daemon=True).start()
for line in sys.stdin:
    command, value = json.loads(line)
    if command == "save":
        brain.remember(value)
    if command == "capture":
        (hook.home() / "hooks").mkdir(parents=True, exist_ok=True)
        hook.save("claude", dict(text=value, project="p", key="a" * 16, kept=dict(project="p", folder="/")))
    if command == "waiting":
        (hook.home() / "hooks").mkdir(parents=True, exist_ok=True)
        (hook.home() / "hooks" / value).write_text("not sent")
    print("::" + json.dumps(dict(notes=sorted(r["text"] for r in store.load().entries.values()), sent=sorted(seen),
                                 waiting=sorted(p.name for p in (hook.home() / "hooks").glob("*")))), flush=True)
"""


class ProfileTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.base = self.home / ".second-brain-github"

    def run_python(self, *arguments, input=None, **env):
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("BRAIN_", "GH_"))}
        return subprocess.run([sys.executable, *arguments], cwd=ROOT / "src", capture_output=True, text=True, input=input,
                              env=dict(kept, HOME=str(self.home), USERPROFILE=str(self.home), PYTHONPATH=str(ROOT), **env))

    def show(self, **env):
        done = self.run_python("-c", SHOW, **env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def cli(self, *arguments, **env):
        done = self.run_python("cli.py", *arguments, "--json", **env)
        return done.returncode, json.loads(done.stdout or done.stderr)

    def test_without_a_profile_nothing_changes(self):
        cache = self.home / ".cache/second-brain-github"
        self.assertEqual(self.show(BRAIN_REPO="me/notes"),
                         [None, "me/notes", str(cache / "me__notes.json"), str(self.base), "[]"])

    def test_a_change_in_a_new_profile_keeps_the_shared_exclusions(self):
        self.assertEqual(self.cli("profile_add", "work", "corp/notes", "worker")[0], 0)
        shared = self.base / "hooks.json"
        shared.write_text('{"exclude": ["both"], "review": true}')
        change = "import json, hook, excluded; excluded.configure(exclude='mine'); print(json.dumps(excluded.raw_settings()))"
        done = self.run_python("-c", change, BRAIN_PROFILE="work")
        self.assertEqual(json.loads(done.stdout), {"exclude": ["both", "mine"], "review": True}, done.stderr)
        self.assertEqual(json.loads(shared.read_text()), {"exclude": ["both"], "review": True})

    def test_later_shared_exclusions_reach_a_profile(self):
        self.assertEqual(self.cli("profile_add", "work", "corp/notes", "worker")[0], 0)
        shared = self.base / "hooks.json"
        shared.write_text('{"exclude": ["both"]}')

        def run(change="None"):
            done = self.run_python("-c", f"import json, hook, excluded; {change}; print(json.dumps([excluded.raw_settings(), sorted(excluded.settings()[0])]))", BRAIN_PROFILE="work")
            self.assertEqual(done.returncode, 0, done.stderr)
            return json.loads(done.stdout)
        def run_text(code):
            return self.run_python("-c", code, BRAIN_PROFILE="work").stdout.strip()
        run("excluded.configure(review=True)")
        shared.write_text('{"exclude": ["both", "later"]}')
        self.assertEqual(run(), [dict(exclude=["both", "later"], review=True), ["both", "later"]])
        # What the user takes out here stays out, also when the shared list grows again.
        self.assertEqual(run("excluded.configure(include='later')")[1], ["both"])
        shared.write_text('{"exclude": ["both", "later", "last"]}')
        self.assertEqual(run("excluded.configure(exclude='mine')")[1], ["both", "last", "mine"])
        for broken in ("{", '{"exclude": "last"}'):
            shared.write_text(broken)
            done = self.run_python("-c", "import excluded; excluded.settings()", BRAIN_PROFILE="work")
            self.assertIn("nothing was recalled or saved", done.stderr)
        # A record that is left from a list of the profile which the user deleted does not take anything out.
        shared.write_text('{"exclude": ["both", "last"]}')
        (self.base / "profiles/work/hooks.json").unlink()
        shared.rename(self.base / "away")
        run("excluded.configure(review=False)")
        (self.base / "away").rename(shared)
        self.assertEqual(run()[1], ["both", "last"])
        run("excluded.configure(exclude='mine')")
        # A shared file that is away during a change does not bring back what was taken out.
        shared.write_text('{"exclude": ["both", "last"]}')
        run("excluded.configure(include='last')")
        shared.rename(self.base / "away")
        run("excluded.configure(review=False)")
        (self.base / "away").rename(shared)
        self.assertEqual(run()[1], ["both", "mine"])
        run("excluded.configure(exclude='last')")
        # Another key that is wrong does not stop a profile while the whole list of exclusions can be read.
        shared.write_text('{"exclude": ["both", "last", "new"], "review": "yes", "projects": []}')
        self.assertEqual(run()[1], ["both", "last", "mine", "new"])
        # It says so, on the page, in the settings of the command line and in the log of a session.
        done = self.run_python("-c", "import json, dashboard, preferences; print(json.dumps([dashboard.captures()['notice'], preferences.shown('excluded')['note']]))",
                               BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")
        for told in json.loads(done.stdout):
            self.assertIn(f"The shared file {shared} is not valid. The profile work goes on", told, done.stderr)
        for unsure in ('{"exclude": ["both"], "exlude": ["secret"]}', '{"exclude": ["both"], "exclude": []}',
                       '{"exclude": ["a*"], "review": 1}', '{"review": 1}'):
            shared.write_text(unsure)
            done = self.run_python("-c", "import excluded; excluded.settings()", BRAIN_PROFILE="work")
            self.assertIn("nothing was recalled or saved", done.stderr, unsure)
        # The command and the page name the shared file, and a session of the client goes on without a recall.
        shared.write_text("{")
        done = self.run_python("-c", """import json, dashboard, organize
try: organize.excluded({"a"})
except ValueError as error: print(json.dumps([dashboard.captures()["problem"], str(error)]))""", BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")
        for told in json.loads(done.stdout):
            self.assertIn(f"The shared file {shared} is not valid, so the profile work waits for it", told)
        done = self.run_python("hook.py", "--client", "claude", "--event", "start", BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)
        # A wrong entry in the shared list itself closes too, and the file is named.
        shared.write_text('{"exclude": ["a*"]}')
        done = self.run_python("-c", "import excluded; excluded.settings()", BRAIN_PROFILE="work")
        self.assertIn(f"The shared file {shared} is not valid", done.stderr)
        # An AI client gets neither the path, which holds the name of the account, nor the profile. The user gets both.
        shared.write_text("{")
        done = self.run_python("-c", """import json, hook, organize, store, excluded
def told():
    found = []
    for ask in (excluded.settings, lambda: organize.excluded({"a"})):
        try: ask()
        except (RuntimeError, ValueError) as error: found.append(str(error))
    return found
user = told()
store.WRITER.set(store.CLIENT)
print(json.dumps([user, told()]))""", BRAIN_PROFILE="work")
        user, client = json.loads(done.stdout)
        self.assertEqual((len(user), len(client)), (2, 2))
        for text in user:
            self.assertIn(f"{shared} is not valid, so the profile work", text)
        for text in client:
            self.assertNotIn(str(self.home), text)
            self.assertNotIn("profile work", text)
        # A list that was written by hand, or by an earlier version, counts together with the shared one.
        shared.write_text('{"exclude": ["both"]}')
        (self.base / "profiles/work/hooks.shared.json").unlink()
        (self.base / "profiles/work/hooks.json").write_text('{"exclude": ["mine"]}')
        self.assertEqual(run()[1], ["both", "mine"])
        self.assertEqual(run("excluded.configure(include='both')")[1], ["mine"])
        self.assertEqual(run()[1], ["mine"])
        # A file that somebody wrote by hand takes nothing out, whatever the record of the file before it says.
        shared.write_text('{"exclude": ["both"]}')
        run("excluded.configure(include='both')")
        own, record = self.base / "profiles/work/hooks.json", self.base / "profiles/work/hooks.shared.json"
        own.unlink()
        own.write_text('{"exclude": ["mine"]}')
        self.assertEqual(run()[1], ["both", "mine"])
        # Also not when the shared file is away during the next change.
        shared.rename(self.base / "away")
        run("excluded.configure(review=True)")
        (self.base / "away").rename(shared)
        self.assertEqual(run()[1], ["both", "mine"])
        # The page, the settings, doctor and the log then say why it counts again.
        told = "import excluded; print(excluded.shared_note())"
        run("excluded.configure(include='both')")
        self.assertEqual(run_text(told), "")
        own.write_text('{"exclude": ["mine", "more"]}')
        self.assertIn(f"The shared file {shared} has excluded what you had taken out of the profile work", run_text(told))
        run("excluded.configure(include='both'); excluded.configure(include='more')")
        self.assertEqual(run_text(told), "")
        # The record of the version before names no file, so it takes nothing out, and that is said.
        run("excluded.configure(include='both')")
        record.write_text('["both"]')
        self.assertEqual(run()[1], ["both", "mine"])
        self.assertIn("what you had taken out", run_text(told))
        # Also in the log of a session in the folder that is stopped by it.
        (self.home / "both").mkdir()
        payload = json.dumps(dict(session_id="s", cwd=str(self.home / "both"), source="startup"))
        self.run_python("hook.py", "--client", "claude", "--event", "start", input=payload, BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")
        self.assertIn("what you had taken out", (self.base / "profiles/work/hooks.log").read_text())
        record.write_text('[]')
        self.assertEqual(run_text(told), "")
        # A damaged list of the profile allows nothing, also when the shared one is fine.
        (self.base / "profiles/work/hooks.json").write_text("{")
        done = self.run_python("-c", """import json, brain, dashboard, hook, organize, excluded
found = [brain.lost_exclusion("a", "b")["exclusion"], dashboard.captures()["problem"]]
for ask in (excluded.settings, lambda: organize.excluded({"a"})):
    try: ask()
    except (RuntimeError, ValueError) as error: found.append(str(error))
print(json.dumps(found))""", BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")
        self.assertEqual([("cannot be read" in t or "not valid" in t) for t in json.loads(done.stdout)], [True] * 4, done.stderr)

    def test_a_stop_between_the_two_files_leaves_out_more_and_not_less(self):
        self.assertEqual(self.cli("profile_add", "work", "corp/notes", "worker")[0], 0)
        shared = self.base / "hooks.json"

        def run(code):
            done = self.run_python("-c", "import json, hook, excluded; " + code, BRAIN_PROFILE="work")
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout
        # A record is left from a list which the user deleted, and the shared file is away while the next one is written.
        shared.write_text('{"exclude": ["both"]}')
        run("excluded.configure(include='both')")
        (self.base / "profiles/work/hooks.json").unlink()
        shared.rename(self.base / "away")
        run("""
real, calls = excluded.replace, []
def replace(*given):
    calls.append(1)
    if len(calls) == 2: raise OSError
    real(*given)
excluded.replace = replace
try: excluded.configure(review=True)
except OSError: pass""")
        (self.base / "away").rename(shared)
        self.assertEqual(json.loads(run("print(json.dumps(sorted(excluded.settings()[0])))")), ["both"])

    def test_what_waits_stays_while_an_exclusion_counts_only_in_doubt(self):
        self.assertEqual(self.cli("profile_add", "work", "corp/notes", "worker")[0], 0)
        shared, kept = self.base / "hooks.json", self.base / "profiles/work/hooks"
        shared.write_text('{"exclude": ["a"]}')

        def run(code):
            done = self.run_python("-c", "import json, hook, excluded; " + code, BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout.strip()
        run("excluded.configure(include='a')")
        # The record of the version before.
        (self.base / "profiles/work/hooks.shared.json").write_text('["a"]')
        kept.mkdir(exist_ok=True)
        item = dict(client="claude", text="x", project="a", folder=str(self.home), folders=[str(self.home)], at="2027-01-01T00:00:00")
        unsent, review = kept / "one.unsent", kept / "two.review"
        for file in (unsent, review):
            file.write_text(json.dumps(dict(item, secrets=0)))
        send = f"import pathlib; file = pathlib.Path({str(unsent)!r}); print(hook.may_send(file, json.loads(file.read_text())))"
        self.assertEqual(run(send), "None")
        # Another change does not turn the doubt into a decision.
        run("excluded.configure(review=True)")
        run("hook.discard_excluded()")
        self.assertEqual((run(send), unsent.exists(), review.exists()), ("None", True, True))
        # The user excludes it in the program.
        run("excluded.configure(exclude='a'); hook.discard_excluded()")
        self.assertEqual((unsent.exists(), review.exists()), (False, False))

    def test_a_write_during_a_read_leaves_nothing_out(self):
        self.assertEqual(self.cli("profile_add", "work", "corp/notes", "worker")[0], 0)
        (self.base / "hooks.json").write_text('{"exclude": ["both"]}')
        own = self.base / "profiles/work/hooks.json"

        def run(code):
            done = self.run_python("-c", "import json, hook, excluded; " + code, BRAIN_PROFILE="work")
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout.strip()
        own.write_text('{"exclude": ["mine"]}')
        # Another program writes after this one read hooks.json and before it reads the record.
        self.assertIn("both", run("""
real = excluded.copied_record
def late():
    excluded.copied_record = real
    excluded.configure(review=True)
    return real()
excluded.copied_record = late
print(excluded.raw_settings()["exclude"])"""))

    def test_a_damaged_record_leaves_nothing_out(self):
        self.assertEqual(self.cli("profile_add", "work", "corp/notes", "worker")[0], 0)
        (self.base / "hooks.json").write_text('{"exclude": ["both"]}')
        (self.base / "profiles/work/hooks.json").write_text('{"exclude": ["mine"]}')

        def run(code):
            done = self.run_python("-c", "import json, hook, excluded; " + code, BRAIN_PROFILE="work")
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout.strip()
        (self.base / "profiles/work/hooks.shared.json").write_text('{"hooks": "q", "shared": [["a"]], "doubt": [{}]}')
        self.assertIn("both", run("excluded.shared_note(); excluded.doubted(); print(excluded.raw_settings()['exclude'])"))

    def test_a_cursor_or_devin_session_in_a_folder_left_out_in_doubt_keeps_what_waits(self):
        self.assertEqual(self.cli("profile_add", "work", "corp/notes", "worker")[0], 0)
        (self.base / "hooks.json").write_text('{"exclude": ["a"]}')
        (self.home / "a").mkdir()

        def run(*arguments, **given):
            done = self.run_python(*arguments, BRAIN_PROFILE="work", BRAIN_REPO="corp/notes", DEVIN_PROJECT_DIR=str(self.home / "a"), **given)
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout.strip()
        run("-c", "import excluded; excluded.configure(include='a')")
        for client in ("cursor", "devin"):
            with self.subTest(client):
                # The record of the version before, so the exclusion counts again only in doubt.
                (self.base / "profiles/work/hooks.shared.json").write_text('["a"]')
                payload = json.dumps(dict(session_id=client, **(dict(workspace_roots=[str(self.home / "a")]) if client == "cursor" else {})))
                file = Path(run("-c", f"import hook, json; print(hook.session_files({client!r}, json.loads({payload!r}))[2])")).with_suffix(".unsent")
                item = dict(client=client, text="x", project="p", folder=str(self.home), folders=[str(self.home)], at="2027-01-01T00:00:00")

                def end():
                    file.write_text(json.dumps(item))
                    # A session that was turned away once is not looked at again.
                    for mark in file.parent.glob("*.blocked"):
                        mark.unlink()
                    run("hook.py", "--client", client, "--event", "end", input=payload)
                    return file.exists()
                self.assertTrue(end())
                # Excluded by the user in the program, it goes as before.
                run("-c", "import excluded; excluded.configure(exclude='a')")
                self.assertFalse(end())
                run("-c", "import excluded; excluded.configure(include='a')")

    def test_the_end_of_a_doubt(self):
        self.assertEqual(self.cli("profile_add", "work", "corp/notes", "worker")[0], 0)
        shared, own = self.base / "hooks.json", self.base / "profiles/work/hooks.json"
        record, kept = self.base / "profiles/work/hooks.shared.json", self.base / "profiles/work/hooks"
        shared.write_text('{"exclude": ["a"]}')

        def run(code):
            done = self.run_python("-c", "import json, pathlib, hook, excluded; " + code, BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout.strip()

        def doubt():
            run("excluded.configure(include='a')")
            record.write_text('["a"]')
        kept.mkdir(exist_ok=True)
        item = dict(client="claude", text="x", project="a", folder=str(self.home), folders=[str(self.home)], at="2027-01-01T00:00:00")
        unsent, other = kept / "one.unsent", kept / "two.unsent"
        doubt()
        # Neither counted nor deleted when too many wait.
        unsent.write_text(json.dumps(item))
        os.utime(unsent, (1, 1))
        other.write_text(json.dumps(dict(item, project="p")))
        run("hook.UNSENT = 1; hook.drop_unsent()")
        self.assertEqual((unsent.exists(), other.exists()), (True, True))
        # The user allows it between the two reads of the settings.
        self.assertEqual(run(f"""
real = excluded.raw_settings
def late():
    excluded.raw_settings = real
    data = real()
    excluded.configure(include='a')
    return data
excluded.raw_settings = late
print('a' in excluded.sure_settings()[0])"""), "False")
        # Added again on the command line, although the list holds it already.
        doubt()
        run("excluded.configure(review=True)")
        self.assertEqual(self.cli("settings", "excluded", "--add", "a", "--apply", BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")[0], 0)
        self.assertEqual(run("print(sorted(excluded.doubted()))"), "[]")
        self.assertFalse(unsent.exists())
        # Without a list of its own, the profile has taken nothing out.
        doubt()
        run("excluded.configure(review=True)")
        own.unlink()
        self.assertEqual(run("print(sorted(excluded.doubted()))"), "[]")
        # A broken list says how to repair it.
        own.write_text("{")
        payload = json.dumps(dict(session_id="s", cwd=str(self.home), source="startup"))
        self.run_python("hook.py", "--client", "claude", "--event", "start", input=payload, BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")
        self.assertIn("hooks.json is not valid", (self.base / "profiles/work/hooks.log").read_text().splitlines()[-1])

    def test_the_log_names_the_shared_file_that_stops_a_profile(self):
        self.assertEqual(self.cli("profile_add", "work", "corp/notes", "worker")[0], 0)
        (self.base / "hooks.json").write_text("{")
        payload = json.dumps(dict(session_id="s", cwd=str(self.home), source="startup"))
        self.run_python("hook.py", "--client", "claude", "--event", "start", input=payload, BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")
        line = (self.base / "profiles/work/hooks.log").read_text().splitlines()[-1]
        self.assertIn(f"The shared file {self.base / 'hooks.json'} is not valid", line)

    def test_a_broken_list_stops_a_cursor_or_devin_session_and_keeps_what_waits(self):
        self.assertEqual(self.cli("profile_add", "work", "corp/notes", "worker")[0], 0)
        (self.base / "profiles/work/hooks.json").write_text("{")

        def run(*arguments, **given):
            return self.run_python(*arguments, BRAIN_PROFILE="work", BRAIN_REPO="corp/notes", DEVIN_PROJECT_DIR=str(self.home), **given).stdout.strip()
        for client in ("cursor", "devin"):
            with self.subTest(client):
                payload = json.dumps(dict(session_id=client, **(dict(workspace_roots=[str(self.home)]) if client == "cursor" else {})))
                file = Path(run("-c", f"import hook, json; print(hook.session_files({client!r}, json.loads({payload!r}))[2])")).with_suffix(".unsent")
                file.write_text("{}")
                run("hook.py", "--client", client, "--event", "end", input=payload)
                self.assertTrue(file.exists())
                self.assertTrue(list(file.parent.glob("*.blocked")))

    def test_a_doubt_is_previewed_and_survives_a_shared_file_that_is_away(self):
        self.assertEqual(self.cli("profile_add", "work", "corp/notes", "worker")[0], 0)
        shared = self.base / "hooks.json"
        shared.write_text('{"exclude": ["a"]}')

        def run(code):
            done = self.run_python("-c", "import hook, excluded; " + code, BRAIN_PROFILE="work")
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout.strip()
        run("excluded.configure(include='a')")
        (self.base / "profiles/work/hooks.json").write_text("{}")
        shared.rename(self.base / "away")
        run("excluded.configure(review=True)")
        (self.base / "away").rename(shared)
        self.assertEqual(run("print(sorted(excluded.doubted()))"), "['a']")
        run("excluded.configure(review=False)")
        # Without --apply nothing is settled, and the answer says so.
        code, said = self.cli("settings", "excluded", "--add", "a", BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")
        self.assertEqual((code, said["applied"], run("print(sorted(excluded.doubted()))")), (0, False, "['a']"))
        code, said = self.cli("settings", "excluded", "--add", " a ", "--apply", BRAIN_PROFILE="work", BRAIN_REPO="corp/notes")
        self.assertEqual((code, said["applied"], run("print(sorted(excluded.doubted()))")), (0, True, "[]"))
        run("excluded.configure(include='a')")
        (self.base / "profiles/work/hooks.json").write_text("{}")
        run("excluded.configure(review=True)")
        # The notice holds also when the shared file lets go of the entry: it does not say that the file still has it.
        shared.write_text('{"exclude": []}')
        self.assertIn("has excluded what you had taken out", run("print(excluded.shared_note())"))

    def test_profiles_share_nothing(self):
        for name, repo, account in (("work", "corp/notes", "worker"), ("private", "me/notes", "me")):
            self.assertEqual(self.cli("profile_add", name, repo, account)[0], 0)
        self.assertEqual(self.cli("profile_add", "work", "x/y", "z")[0], 1)
        self.base.joinpath("hooks.json").write_text('{"exclude": ["both"]}')
        self.base.joinpath("profiles/work/hooks.json").write_text('{"exclude": ["mine"]}')
        cache = self.home / ".cache/second-brain-github/profiles"
        work = [None, "corp/notes", str(cache / "work/corp__notes.json"), str(self.base / "profiles/work"), "['both', 'mine']"]
        self.assertEqual(self.show(BRAIN_PROFILE="work"), work)
        # A program that the first one starts inherits its settings and must end up in the same place.
        self.assertEqual(self.show(BRAIN_PROFILE="work", BRAIN_REPO="corp/notes", BRAIN_GH_USER="worker",
                                   BRAIN_CACHE_DIR=str(cache / "work")), work)
        self.assertEqual(self.show(BRAIN_PROFILE="private")[1:], [
            "me/notes", str(cache / "private/me__notes.json"), str(self.base / "profiles/private"), "['both']"])
        code, shown = self.cli("profile", BRAIN_PROFILE="work")
        self.assertEqual((code, shown["profile"], shown["repo"], shown["account"], shown["profiles"]),
                         (0, "work", "corp/notes", "worker", ["private", "work"]))

    def test_writes_name_the_identity_and_use_only_its_token_and_copy(self):
        for name, account in (("a", "one"), ("b", "two")):
            self.cli("profile_add", name, "same/notes", account)
        for name, account in (("a", "one"), ("b", "two"), ("a", "one")):
            done = self.run_python("-c", SAVE, f"note of {name}", "more", BRAIN_PROFILE=name)
            self.assertEqual(done.stdout.strip(), f"['more', 'note of {name}'] {{'token-of-{account}'}}", done.stderr)
            self.assertEqual(done.stderr.count(f"Writing to same/notes as {account} (profile {name})."), 1)
        root = self.home / ".cache/second-brain-github"
        self.assertEqual([p.name for p in root.iterdir()], ["profiles"])
        for name, other in (("a", "b"), ("b", "a")):
            text = (root / "profiles" / name / "same__notes.json").read_text("utf-8")
            self.assertIn(f"note of {name}", text)
            self.assertNotIn(f"note of {other}", text)

    def test_an_ai_client_can_ask_where_a_save_goes(self):
        self.cli("profile_add", "work", "corp/notes", "worker")
        code, shown = self.cli("identity", BRAIN_PROFILE="work")
        self.assertEqual((code, shown), (0, dict(repository="corp/notes", account="worker", profile="work")))
        shown = self.run_python("-c", "import brain; print(brain.server.instructions)").stdout
        self.assertIn("identity names the repository, account and profile", shown)

    def start(self, name):
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("BRAIN_", "GH_"))}
        process = subprocess.Popen([sys.executable, "-c", SERVE], cwd=ROOT / "src", text=True, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=dict(kept, HOME=str(self.home), USERPROFILE=str(self.home), PYTHONPATH=str(ROOT), BRAIN_PROFILE=name))

        def stop():
            process.kill()
            process.communicate()
        self.addCleanup(stop)
        address = token = None
        while not (address and token):
            line = process.stdout.readline()
            self.assertTrue(line, "the server ended")
            if line.startswith("REST: "):
                address = line.split("//")[1].strip()
            if line.startswith("Token file: "):
                token = Path(line.split(": ", 1)[1].strip())

        def ask(command, value=""):
            process.stdin.write(json.dumps([command, value]) + "\n")
            process.stdin.flush()
            while not (line := process.stdout.readline()).startswith("::"):
                self.assertTrue(line, "the server ended")
            return json.loads(line[2:])
        return ask, address, token

    def fetch(self, connection, token):
        # The server prints its address before it accepts requests, but the port already queues them.
        connection.request("GET", "/list", headers={"Authorization": f"Bearer {token}"})
        answer = connection.getresponse()
        return answer.status, answer.read().decode()

    def test_a_running_program_keeps_its_profile_when_another_one_starts(self):
        for name, repo, account in (("a", "one/first", "alice"), ("b", "two/second", "bob")):
            self.cli("profile_add", name, repo, account)
        ask_a, address_a, token_a = self.start("a")
        ask_a("save", "note of a")
        ask_a("waiting", "unsent-of-a")
        client = http.client.HTTPConnection(address_a, timeout=20)
        self.addCleanup(client.close)
        self.assertIn("note of a", self.fetch(client, token_a.read_text())[1])

        ask_b, address_b, token_b = self.start("b")
        found = ask_b("save", "note of b")
        self.assertEqual((found["notes"], found["waiting"]), (["note of b"], []))
        # The connection that was open before the switch still reaches the first profile, and only that one.
        status, text = self.fetch(client, token_a.read_text())
        self.assertEqual((status, "note of a" in text, "note of b" in text), (200, True, False))
        self.assertNotEqual(token_a.parent, token_b.parent)
        for address, token, own in ((address_b, token_a, "b"), (address_a, token_b, "a")):
            other = http.client.HTTPConnection(address, timeout=20)
            self.addCleanup(other.close)
            status, text = self.fetch(other, token.read_text())
            self.assertEqual((status, "note of" in text), (401, False), own)

        found = ask_a("capture", "captured by a, long enough")
        self.assertEqual(found["notes"], ["captured by a, long enough", "note of a"])
        self.assertIn("unsent-of-a", found["waiting"])
        for found, account, repo in ((found, "alice", "first"), (ask_b("read"), "bob", "second")):
            self.assertEqual({token for token, _ in found["sent"]}, {f"token-of-{account}"})
            self.assertTrue(all(repo in target for _, target in found["sent"]), found["sent"])
        found = ask_b("read")
        self.assertEqual((found["notes"], found["waiting"]), (["note of b"], []))

    def test_wrong_profiles_stop_every_read(self):
        self.cli("profile_add", "work", "corp/notes", "worker")
        (self.base / "profiles/bad").mkdir()
        (self.base / "profiles/bad/profile.json").write_text('{"repo": 1}')
        for env, problem in ((dict(BRAIN_PROFILE="none"), "no profile"), (dict(BRAIN_PROFILE="../work"), "must be a name"),
                             (dict(BRAIN_PROFILE="bad"), "cannot be read"),
                             (dict(BRAIN_PROFILE="work", BRAIN_REPO="me/notes"), "different values"),
                             (dict(BRAIN_PROFILE="work", BRAIN_GH_USER="me"), "different values")):
            with self.subTest(problem):
                for command in ("list_projects", "profile"):
                    code, out = self.cli(command, **env)
                    self.assertEqual(code, 1)
                    self.assertIn(problem, out["error"]["message"])


if __name__ == "__main__":
    unittest.main()
