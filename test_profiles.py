import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).parent
SHOW = """import json, profiles, store, hook
print(json.dumps([profiles.PROBLEM, *(str(f()) for f in (store.repository, lambda: store.cache_path(store.repository()),
      hook.home, lambda: sorted(hook.settings()[0])))]))"""
SAVE = """import contextlib, os, sys, unittest.mock as mock
import brain, limits, store
from test_brain import FakeGitHub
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


class ProfileTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.base = self.home / ".second-brain-github"

    def run_python(self, *arguments, **env):
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("BRAIN_", "GH_"))}
        return subprocess.run([sys.executable, *arguments], cwd=HERE, capture_output=True, text=True,
                              env=dict(kept, HOME=str(self.home), USERPROFILE=str(self.home), **env))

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
        change = "import json, hook; hook.configure(exclude='mine'); print(json.dumps(hook.raw_settings()))"
        done = self.run_python("-c", change, BRAIN_PROFILE="work")
        self.assertEqual(json.loads(done.stdout), {"exclude": ["both", "mine"], "review": True}, done.stderr)
        self.assertEqual(json.loads(shared.read_text()), {"exclude": ["both"], "review": True})

    def test_profiles_share_nothing(self):
        for name, repo, account in (("work", "corp/notes", "worker"), ("private", "me/notes", "me")):
            self.assertEqual(self.cli("profile_add", name, repo, account)[0], 0)
        self.assertEqual(self.cli("profile_add", "work", "x/y", "z")[0], 1)
        self.base.joinpath("hooks.json").write_text('{"exclude": ["both"]}')
        self.base.joinpath("profiles/work/hooks.json").write_text('{"exclude": ["mine"]}')
        cache = self.home / ".cache/second-brain-github/profiles"
        work = [None, "corp/notes", str(cache / "work/corp__notes.json"), str(self.base / "profiles/work"), "['mine']"]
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
