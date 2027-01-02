import contextlib
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import store
from tests.test_brain import FakeGitHub

ROOT = Path(__file__).resolve().parents[1]
NOTE, OTHER = "a" * 32, "b" * 32
# A stand-in for gh that asks the test process, so that two real processes share the same two repositories.
GH = """#!{python} -IS
import json, os, socket, sys
args = sys.argv[1:]
if args[:2] == ["auth", "token"]:
    print("token-of-" + args[-1]); sys.exit()
with socket.socket(socket.AF_UNIX) as link:
    link.connect({socket!r})
    link.sendall(json.dumps([args, sys.stdin.read() if "--input" in args else "", os.environ.get("GH_TOKEN")]).encode() + b"\\n")
    code, out, err = json.loads(link.makefile().read())
sys.stdout.write(out); sys.stderr.write(err); sys.exit(code)
"""
RUN = """import json, sys
import brain, share, store
share.person = lambda: None
name, arguments = json.loads(sys.argv[1])
try:
    print("RESULT" + json.dumps(getattr(share, name)(**arguments)))
except (ValueError, RuntimeError) as error:
    print("ERROR" + type(error).__name__ + ": " + str(error))
"""


class ShareCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.mine, self.team = FakeGitHub(), FakeGitHub()
        self.repos = {"me/private-diary": self.mine, "club/notes": self.team}
        self.numbers, self.messages, self.calls = {"me/private-diary": 1, "club/notes": 2}, [], []
        # Called with (repository, what is asked, payload) before and after each request. What it returns is the answer.
        self.before = self.after = lambda *about: None
        self.lock, case = threading.RLock(), self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                with case.lock:
                    self.wfile.write(json.dumps(case.answer(*json.loads(self.rfile.readline()))).encode())
        server = socketserver.ThreadingUnixStreamServer(str(self.home / "s"), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        (self.home / "bin").mkdir()
        gh = self.home / "bin/gh"
        gh.write_text(GH.format(python=os.path.realpath(sys.executable), socket=str(self.home / "s")))
        gh.chmod(0o700)
        team = self.home / ".second-brain-github/profiles/team"
        team.mkdir(parents=True)
        (team / "profile.json").write_text(json.dumps(dict(repo="club/notes", account="me-at-club")))
        self.add(self.mine, NOTE, text="The printer needs A4 paper.\nAsk Mina for the key.", project="secret-garden", tags=["office", "capsule:core"],
                 source="https://intra.example/page", links=[dict(target=OTHER, type="relates_to")],
                 history=[dict(action="update", at="2026-01-02T00:00:00+00:00", by="brain", client="Odd Client", reason="old reason",
                               before=self.row(text="The first draft said something else."))], revision=2)
        self.add(self.mine, OTHER, text="Another note of mine.", project="secret-garden")

    @staticmethod
    def row(**fields):
        return {**dict(revision=1, project="p", text="x", tags=[], status="active", links=[], created_at="2026-01-02T03:04:05+00:00"), **fields}

    def add(self, github, key, **fields):
        github.files["memories.json"] = store.dump(dict(format=2))
        github.files[store.entry_path(key)] = store.dump(dict(dict(history=[]), **self.row(**fields), id=key))
        github.commits += 1

    def change(self, github, key, **fields):
        path = store.entry_path(key)
        row = json.loads(github.files[path])
        github.files[path] = store.dump({**row, "revision": row["revision"] + 1, **fields})
        github.commits += 1

    def notes(self, github):
        return {r["id"]: r for p, t in github.files.items() if p.startswith("entries/") for r in [json.loads(t)]}

    def answer(self, args, body, token):
        path, payload = args[args.index("github.com") + 1], json.loads(body) if body else None
        values = (payload or {}).get("variables", {})
        repo = (values.get("input", {}).get("branch", {}).get("repositoryNameWithOwner") or "/".join(filter(None, (values.get("owner"), values.get("name"))))
                or "/".join(path.split("?")[0].split("/")[1:3]))
        writes = bool(payload) and payload["query"].startswith("mutation")
        what = "write" if writes else path.split("/")[3].split("?")[0] if path.count("/") > 2 else "read" if payload else "about"
        self.calls.append((repo, what, token))
        if given := self.before(repo, what, payload):
            return given
        github = self.repos[repo]
        try:
            if what == "about":
                found = dict(id=self.numbers[repo], permissions=dict(push=github.permission != "READ"))
            elif what == "collaborators":
                found = [dict(login="mina"), dict(login="me-at-club")]
            else:
                found = github.api(path, payload)
        except store.Conflict:
            return [1, "HTTP/2.0 200 OK\r\n\r\n" + json.dumps(dict(errors=[dict(type="STALE_DATA")])), "gh: stale"]
        if writes:
            self.messages.append((repo, values["input"]["message"]))
        return self.after(repo, what, payload) or [0, "HTTP/2.0 200 OK\r\n\r\n" + json.dumps(found), ""]

    def start(self, name, answers="y\ny\n", **arguments):
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("BRAIN_", "GH_", "GITHUB_"))}
        process = subprocess.Popen([sys.executable, "-c", RUN, json.dumps([name, arguments])], cwd=ROOT / "src", text=True, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(
                                       kept, HOME=str(self.home), USERPROFILE=str(self.home), BRAIN_REPO="me/private-diary", BRAIN_GH_USER="me",
                                       PATH=f"{self.home / 'bin'}{os.pathsep}{os.environ['PATH']}"))
        process.stdin.write(answers)
        process.stdin.close()
        process.stdin = None
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def run_share(self, name="share", answers="y\ny\n", **arguments):
        arguments = {"id": NOTE, **(dict(to="team") if name == "share" else {}), **arguments}
        out, err = self.start(name, answers, **arguments).communicate(timeout=50)
        self.shown, said = out, out.rsplit("RESULT", 1)
        if len(said) == 2:
            return json.loads(said[1])
        self.assertIn("ERROR", out, err)
        return out.rsplit("ERROR", 1)[1]

    def mark(self):
        return self.notes(self.mine)[NOTE].get("shared", [])

    def one_copy(self):
        self.assertEqual(len(self.notes(self.team)), 1)
        return next(iter(self.notes(self.team).values()))


class SharingTest(ShareCase):
    def test_only_what_was_shown_leaves(self):
        done = self.run_share(project="office")
        self.assertEqual(done["status"], "shared", done)
        copy = self.one_copy()
        self.assertEqual({k: v for k, v in copy.items() if k not in ("id", "updated_at")}, self.row(
            text="The printer needs A4 paper.\nAsk Mina for the key.", project="office", tags=["office"], history=[], created_at="2026-01-02T00:00:00+00:00"))
        for part in ("club/notes", "mina", "me-at-club", "The printer needs A4 paper.\nAsk Mina for the key.", "Git history", "Stays here"):
            self.assertIn(part, self.shown)
        everything = json.dumps([self.team.files, [m for r, m in self.messages if r == "club/notes"]])
        for word in (NOTE, OTHER, "secret-garden", "private-diary", "intra.example", "Odd Client", "old reason", "first draft", "capsule", '"me"'):
            self.assertNotIn(word, everything)
        [mark] = self.mark()
        self.assertEqual((mark["repo"], mark["id"], "ended" in mark), ("club/notes", copy["id"], False))
        self.assertEqual(self.notes(self.mine)[NOTE]["revision"], 2)
        # Each repository is used with its own account.
        self.assertEqual({(r, t) for r, _, t in self.calls}, {("me/private-diary", "token-of-me"), ("club/notes", "token-of-me-at-club")})
        self.assertIn("shared there already", self.run_share()["status"])
        self.one_copy()

    def test_no_answer_sends_nothing(self):
        for answers in ("", "y\nn\n"):
            self.assertEqual(self.run_share(answers=answers)["status"], "Nothing was sent.")
        self.assertEqual((self.notes(self.team), self.mark()), ({}, []))
        self.assertEqual(self.run_share(answers="n\ny\n")["status"], "shared")
        self.assertEqual(self.one_copy()["tags"], [])


if __name__ == "__main__":
    unittest.main()
