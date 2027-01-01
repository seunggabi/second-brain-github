import asyncio
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import brain
import cli
import completions
import store
from tests import test_portability
from tests.test_brain import RepositoryTest


SECRET = test_portability.SECRET


class Terminal(io.StringIO):
    def isatty(self):
        return True


class CliTest(RepositoryTest):
    run_cli = test_portability.CommandLineTest.run_cli
    ok = test_portability.CommandLineTest.ok

    def error(self, *arguments):
        code, out, err = self.run_cli(*arguments, "--json")
        self.assertEqual(out, "")
        self.assertNotIn("hunter", err)
        return code, json.loads(err)["error"]["code"]

    def test_download_is_joined_when_search_finds_nothing_without_the_model(self):
        brain.save_memory("car")
        with patch.dict(brain._download) as download:
            download["thread"] = thread = Mock()
            thread.is_alive.side_effect = lambda: not thread.join.called
            code, out, err = self.run_cli("search_memories", "--query", "automobile", "--mode", "semantic")
            self.assertEqual((code, out), (1, ""))
            self.assertIn("The search model is not ready", err)
            thread.join.assert_called_once()
            thread.is_alive.side_effect = None
            thread.is_alive.return_value = True
            self.assertIn("Try other words", err)
            thread.join.side_effect = KeyboardInterrupt
            with patch.object(cli.os, "_exit") as leave:
                self.run_cli("search_memories", "--query", "x", "--mode", "hybrid")
            leave.assert_called_once_with(130)

    @unittest.skipIf(sys.platform == "win32", "needs POSIX signals")
    def test_one_interrupt_ends_the_wait_for_the_download(self):
        # Like huggingface_hub, the download runs in pool threads that a normal exit waits for.
        script = """
import signal, threading, time
from concurrent.futures import ThreadPoolExecutor
import brain, cli

# A test run in the background ignores SIGINT, and a child process inherits that.
signal.signal(signal.SIGINT, signal.default_int_handler)

def download():
    with ThreadPoolExecutor(1) as pool:
        pool.submit(time.sleep, 60).result()

brain._download["thread"] = threading.Thread(target=download, daemon=True)
brain._download["thread"].start()
print("saved")
cli.wait_for_download()
"""
        # The same as in a background run, also when this test runs in the foreground.
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.SIG_IGN))
        with subprocess.Popen([sys.executable, "-c", script], cwd=Path(cli.__file__).parent, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            # Ends the wait for the start, which is slow when many tests start at once, and the one on leaving this block.
            watchdog = threading.Timer(120, process.kill)
            watchdog.start()
            self.addCleanup(watchdog.cancel)
            self.assertIn("Press Ctrl+C", process.stderr.readline())
            process.send_signal(signal.SIGINT)
            out, _ = process.communicate(timeout=30)
        self.assertEqual((process.returncode, out), (130, "saved\n"))

    def test_interrupt_with_a_closed_pipe_still_exits_130(self):
        closed = Mock()
        closed.flush.side_effect = BrokenPipeError
        thread = Mock()
        thread.join.side_effect = KeyboardInterrupt
        with patch.dict(brain._download, thread=thread, error=None), patch.object(cli.sys, "stdout", closed), \
                patch.object(cli.sys, "stderr", io.StringIO()), patch.object(cli.os, "_exit") as leave:
            cli.wait_for_download()
        leave.assert_called_once_with(130)

    def test_pages_stay_stable_while_notes_change(self):
        with patch.object(store, "now", return_value="2026-01-01T00:00:00+00:00"):
            keys = {brain.remember(f"note {i}")["id"] for i in range(5)}
        first = self.ok("list_page", "--limit", "2")
        seen = [r["id"] for r in first["results"]]
        brain.forget(seen[-1])
        brain.remember("added later")
        cursor = first["next_cursor"]
        while cursor:
            page = self.ok("list_page", "--limit", "2", "--cursor", cursor)
            seen += [r["id"] for r in page["results"]]
            cursor = page["next_cursor"]
        self.assertEqual((len(seen), set(seen)), (5, keys))
        self.assertEqual(len(self.ok("list_page", "--in_trash")["results"]), 1)

    def test_errors_are_json_without_secrets(self):
        self.assertEqual(self.error("get", "missing"), (1, "failed"))
        self.assertEqual(self.error("save_memory", SECRET), (1, "failed"))
        self.assertEqual(self.error("list_page", "--cursor", SECRET), (1, "failed"))
        self.assertEqual(self.ok("list_page", "--project", "no notes")["results"], [])
        self.assertEqual(self.error("list_page", "--limit", "0"), (1, "failed"))
        self.assertEqual(self.error("list_recent", "--n", SECRET), (2, "usage"))
        self.assertEqual(self.error(SECRET), (2, "usage"))
        with patch.object(store, "load", side_effect=KeyError(SECRET)):
            self.assertEqual(self.error("list_page"), (1, "unexpected"))
            self.assertEqual(self.error("list_recent"), (1, "unexpected"))

    def test_conflict_has_its_own_exit_code(self):
        with patch.object(store, "commit", side_effect=store.Conflict("changed")):
            self.assertEqual(self.error("save_memory", "x"), (4, "conflict"))

    def test_permanent_delete_needs_yes(self):
        key = self.legacy("one")[0]["id"]
        self.assertEqual(self.error("delete_memory", key), (2, "confirmation_required"))
        self.assertIn(key, self.github.files["memories.json"])
        self.assertTrue(self.ok("delete_memory", key, "--yes"))
        self.assertNotIn(key, self.github.files["memories.json"])

    def test_progress_stays_off_standard_output(self):
        brain.remember("one")
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "notes.json")
            self.ok("export", path)
            brain.forget(brain.list_recent()[0]["id"])
            self.github.files = {"README.md": "x"}
            self.github.commits += 1
            with patch.object(io, "StringIO", Terminal):
                code, out, err = self.run_cli("import", path, "--apply", "--json")
            self.assertEqual((code, json.loads(out)["imported"]), (0, 1))
            self.assertIn("Saved 1 of 1 notes.", err)
            code, out, err = self.run_cli("rollback", path, "--json")
            self.assertEqual((code, len(json.loads(out)["remove"]), err), (0, 1, ""))
            self.assertEqual(self.ok("rollback", path, "--apply")["removed"], 1)
            self.assertEqual(self.ok("list_recent"), [])

    @patch("profiles.home", return_value=Path("/nonexistent"))
    def test_move_project_writes_only_with_apply(self, _):
        brain.remember("one", project="우리 집")
        self.assertEqual(self.ok("move_project", "우리 집", "new home")["applied"], False)
        self.assertEqual(self.ok("list_projects"), [dict(project="우리 집", memories=1)])
        self.assertEqual(self.ok("move_project", "우리 집", "new home", "--apply")["notes"], 1)
        self.assertEqual(self.ok("list_projects"), [dict(project="new home", memories=1)])

    def test_help_and_completions_read_nothing(self):
        with patch.object(store, "api", side_effect=AssertionError), \
                patch("socket.socket.connect", side_effect=AssertionError):
            code, out, _ = self.run_cli("help_json")
            about = json.loads(out)
            self.assertEqual((code, about["version"]), (0, 1))
            commands = {c["name"]: {a["name"]: a for a in c["arguments"]} for c in about["commands"]}
            self.assertEqual(commands["set_status"]["status"]["choices"], ["active", "canonical", "draft", "deprecated"])
            self.assertEqual(commands["bulk_edit"]["ids"]["repeatable"], True)
            self.assertLessEqual({t.name for t in asyncio.run(brain.server.list_tools())}, set(commands))
            for shell in completions.SHELLS:
                code, out, _ = self.run_cli("completions", shell)
                self.assertEqual(code, 0)
                self.assertIn("move_project", out)
            self.assertEqual(self.run_cli("completions", "bash", "--name", "x; rm")[0], 1)

    def complete(self, shell, *words):
        script = self.run_cli("completions", shell, "--name", "my-brain")[1]
        given = " ".join(f"'{w}'" for w in ("my-brain", *words))
        program = shutil.which("pwsh" if shell == "powershell" else shell)
        if shell == "bash":
            run = [program, "--norc", "--noprofile", "-c", script + f"\nCOMP_WORDS=({given}); COMP_CWORD={len(words)}\n"
                   '_my_brain_complete; printf "%s\\n" "${COMPREPLY[@]}"']
        elif shell == "zsh":
            run = [program, "-f", "-c", script + "\ncompadd() { shift; print -l -- $@ }; _files() { print FILES }\n"
                   f"words=({given}); CURRENT={len(words) + 1}; _my_brain_complete"]
        elif shell == "fish":
            run = [program, "--no-config", "-c", script + f"\ncomplete -C 'my-brain {' '.join(words)}' | string split -f1 \\t; true"]
        else:
            line = "my-brain " + " ".join(words)
            run = [program, "-NoProfile", "-Command", script + f"\n(TabExpansion2 '{line}' {len(line)}).CompletionMatches"
                   " | ForEach-Object { $_.CompletionText }"]
        with tempfile.TemporaryDirectory() as home:
            done = subprocess.run(run, capture_output=True, text=True, 
                                  # No program on PATH: completion cannot start gh, git or anything that uses the network.
                                  env=dict(HOME=home, PATH=os.path.join(home, "no-programs")))
            # compinit complains about a broken link that another program left in the folders of the shell.
            errors = [line for line in done.stderr.splitlines() if not line.startswith("compinit:")]
            self.assertEqual((done.returncode, errors), (0, []))
            if shell in ("bash", "zsh"):
                self.assertEqual(os.listdir(home), [])
            elif shell == "fish":
                # fish makes its own empty folders.
                self.assertEqual([p for p in Path(home).rglob("*") if p.is_file()], [])
        return done.stdout.split()

    def test_completion_in_clean_shells(self):
        for shell, program in (("bash", "bash"), ("zsh", "zsh"), ("fish", "fish"), ("powershell", "pwsh")):
            with self.subTest(shell):
                if not shutil.which(program):
                    self.skipTest(f"{program} is not installed")
                self.assertIn("move_project", self.complete(shell, "mov"))
                self.assertIn("--apply", self.complete(shell, "move_project", "a", "b", "--"))
                self.assertIn("semantic", self.complete(shell, "search_memories", "--mode", ""))
                self.assertIn("deprecated", self.complete(shell, "set_status", "id", ""))
                self.assertNotIn("--apply", self.complete(shell, "recall", "x", "--"))

    def test_reads_match_the_mcp_tools(self):
        a, b = (brain.remember(t, project="p", tags=["x"])["id"] for t in ("one", "two"))
        brain.link(a, b)
        for name, arguments, flags in (
                ("get", dict(id=a), [a]), ("list_recent", dict(project="p"), ["--project", "p"]),
                ("search_memories", dict(query="one"), ["--query", "one"]), ("recall", dict(query="one"), ["one"]),
                ("connections", dict(id=a), [a]), ("history", dict(id=a), [a]), ("list_projects", {}, []),
                ("brief", {}, [])):
            with self.subTest(name):
                result = asyncio.run(brain.server.call_tool(name, arguments))
                # Compare with the text an MCP client receives, not with the helper the command line uses.
                sent = result[1].get("result", result[1]) if isinstance(result, tuple) else json.loads(result[0].text)
                self.assertEqual(self.ok(name, *flags), sent)


if __name__ == "__main__":
    unittest.main()
