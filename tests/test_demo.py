import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import demo

SRC = Path(__file__).resolve().parents[1] / "src"


class DemoTest(unittest.TestCase):
    def test_search_edit_undo_and_leave(self):
        with tempfile.TemporaryDirectory() as folder:
            home, temporary = Path(folder, "home"), Path(folder, "tmp")
            home.mkdir()
            temporary.mkdir()
            (home / "keep").write_text("mine")
            # A gh that the demo must never start: it would reach the real account.
            fake, marker = Path(folder, "bin"), Path(folder, "gh-ran")
            fake.mkdir()
            (fake / "gh").write_text(f"#!/bin/sh\ntouch '{marker}'\n")
            (fake / "gh").chmod(0o755)
            env = dict(PATH=f"{fake}{os.pathsep}{os.environ['PATH']}", HOME=str(home), TMPDIR=str(temporary))
            process = subprocess.Popen([sys.executable, str(SRC / "demo.py")], env=env, stdout=subprocess.PIPE,
                                       text=True)
            self.addCleanup(process.stdout.close)
            self.addCleanup(process.kill)
            process.stdout.readline()
            origin, token = process.stdout.readline().split()[1].split("/#token=")
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def call(action, **data):
                request = urllib.request.Request(f"{origin}/api", json.dumps(dict(action=action, **data)).encode(), {
                    "Origin": origin, "Content-Type": "application/json", "X-Brain-Token": token})
                while True:
                    try:
                        with opener.open(request, timeout=30) as response:
                            return json.load(response)
                    except urllib.error.URLError as error:
                        if not isinstance(error.reason, ConnectionRefusedError):
                            raise
                        self.assertIsNone(process.poll(), "the demo stopped")
                        time.sleep(0.1)

            def load(query=""):
                return call("load", query=query, mode="keyword", project="", tag="")["rows"]

            self.assertEqual(len(load()), len(demo.NOTES))
            note, = load("tomatoes")
            # The change by an AI client has its sign and can be taken back.
            self.assertEqual(note["text"], demo.CHANGE)
            change, = call("detail", id=note["id"])["history"]
            self.assertEqual(change["text"], demo.CHANGED[0])
            self.assertIn("claude-code", change["by"])
            session, = call("captures")["waiting"]
            self.assertEqual(session["project"], "garden")
            for text in demo.SESSION:
                self.assertIn(text, session["text"])
            call("settle_capture", key=session["key"], text=session["text"])
            self.assertEqual(call("captures")["waiting"], [])
            self.assertEqual(load("shed")[0]["status"], "draft")
            # Nobody downloads the model, and the page must not say that somebody does.
            self.assertEqual(call("load", query="books", mode="hybrid", project="", tag="")["model"], "missing")
            call("append", id=note["id"], text="and only at the roots")
            self.assertIn("only at the roots", load("tomatoes")[0]["text"])
            call("undo", id=note["id"], expected=load("tomatoes")[0]["revision"])
            self.assertNotIn("only at the roots", load("tomatoes")[0]["text"])
            process.send_signal(signal.SIGHUP)
            process.wait()
            self.assertFalse(marker.exists())
            self.assertEqual(list(temporary.glob("second-brain-demo-*")), [])
            self.assertEqual([p.name for p in home.rglob("*")], ["keep"])

    def test_the_folders_of_the_user_are_not_opened(self):
        code = """
import os, sys
real = os.environ["REAL"]
def watch(event, args):
    if event in ("open", "os.listdir", "os.scandir", "os.mkdir", "os.rename", "os.remove"):
        if any(isinstance(a, (str, os.PathLike)) and os.fspath(a).startswith(real) for a in args):
            os.write(2, f"OPENED {event} {args[0]}\\n".encode())
sys.addaudithook(watch)
import demo, uvicorn
uvicorn.Server.run = lambda self: print("ready", flush=True)
demo.main()
"""
        with tempfile.TemporaryDirectory() as folder:
            real, temporary = Path(folder, "real"), Path(folder, "tmp")
            temporary.mkdir()
            private = {real / ".second-brain-github" / "hooks.json": '{"exclude": ["/mine"]}',
                       real / ".second-brain-github" / "hooks" / "mine.review": '{"text": "mine"}',
                       real / ".second-brain-github" / "profiles" / "mine" / "profile.json": '{"repo": "me/mine", "account": "me"}',
                       real / ".claude" / "projects" / "mine.jsonl": "mine"}
            for file, text in private.items():
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(text)
            env = os.environ | dict(HOME=str(real), REAL=str(real), TMPDIR=str(temporary), BRAIN_PROFILE="mine",
                                    CLAUDE_CONFIG_DIR=str(real / ".claude"), DEVIN_PROJECT_DIR=str(real),
                                    PYTHONDONTWRITEBYTECODE="1")
            done = subprocess.run([sys.executable, "-c", code], cwd=SRC, env=env, capture_output=True, text=True, timeout=50)
            self.assertIn("ready", done.stdout, done.stderr)
            self.assertNotIn("OPENED", done.stderr)
            self.assertEqual({f: f.read_text() for f in real.rglob("*") if f.is_file()}, private)

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "Windows has no SIGHUP")
    def test_closed_terminal_during_a_request_ends_the_demo(self):
        code = """
import os, signal, uvicorn
start = uvicorn.Config.__init__
def config(self, app, **options):
    async def closing(scope, receive, send):
        if scope["type"] == "http":
            os.kill(os.getpid(), signal.SIGHUP)
        await app(scope, receive, send)
    start(self, closing, **options)
uvicorn.Config.__init__ = config
import demo
demo.main()
"""
        with tempfile.TemporaryDirectory() as folder:
            process = subprocess.Popen([sys.executable, "-c", code], cwd=SRC, env=os.environ | dict(TMPDIR=folder),
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            self.addCleanup(process.stdout.close)
            self.addCleanup(process.kill)
            process.stdout.readline()
            page = process.stdout.readline().split()[1].split("#")[0]
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            while process.poll() is None:
                try:
                    opener.open(page, timeout=30).close()
                    break
                except OSError as error:
                    if not isinstance(getattr(error, "reason", error), ConnectionRefusedError):
                        break
                    time.sleep(0.1)
            process.wait(30)
            self.assertEqual(list(Path(folder).glob("second-brain-demo-*")), [])

    def test_other_computers_and_programs_are_refused(self):
        code = """
import demo, socket, subprocess, sys
sys.addaudithook(demo.refuse_outside)
for blocked in (lambda: socket.create_connection(("192.0.2.1", 443), 1),
                lambda: socket.getaddrinfo("example.com", 443), lambda: subprocess.run(["true"])):
    try:
        blocked()
    except RuntimeError:
        print("refused")
"""
        done = subprocess.run([sys.executable, "-c", code], cwd=SRC, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.stdout.split(), ["refused"] * 3, done.stderr)


if __name__ == "__main__":
    unittest.main()
