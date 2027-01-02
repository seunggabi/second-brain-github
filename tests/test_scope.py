"""Notes of one Git branch stay on that branch."""
import contextlib
import io
from unittest.mock import patch

import brain
import cli
import hook
import scope
import store
from tests.test_hook import HookTest


class BranchTest(HookTest):
    def setUp(self):
        super().setUp()
        self.head("main")
        brain.remember("for every branch", project="acme")
        self.plan = brain.remember("plan of the payments branch", project="acme")["id"]

    def head(self, branch, folder=None):
        git = (folder or self.project) / ".git"
        if git.is_file():
            git = self.project / ".git" / "worktrees" / folder.name
        (git / "HEAD").write_text(f"ref: refs/heads/{branch}\n" if branch else "0" * 40 + "\n")

    def command(self, *argv, answer="y"):
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value=answer), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as problems, \
                patch.object(cli, "at_terminal"):
            code = cli.main(["branch", str(self.project), *argv])
        return code, out.getvalue() + problems.getvalue()

    def tagged(self):
        return [t for t in store.load().entries[self.plan]["tags"] if t.startswith("git-branch:")]

    def test_without_a_mark_nothing_is_read(self):
        with patch.object(scope, "current", side_effect=AssertionError("read")):
            self.assertIn("plan of the payments", self.context())
            self.assertEqual(len(brain.search_memories("plan")), 1)
        with_folder, without = [], []
        snapshot = store.load()
        self.assertEqual(hook.compose("acme", snapshot, None, with_folder, str(self.project)), hook.compose("acme", snapshot, None, without))
        self.assertEqual(with_folder, without)
        self.assertNotIn("shared_instructions", brain.recall("plan", project="acme"))

    def test_a_plain_tag_is_no_mark_and_a_token_stays_out(self):
        brain.update(self.plan, tags=["git-branch:cleanup"])
        self.assertIn("plan of the payments", self.context())
        token = "ghp_" + "a1B2" * 9
        self.head(f"fix/{token}")
        code, said = self.command("--scope", self.plan)
        self.assertEqual(code, 1, said)
        self.assertNotIn(token[:12], said + self.command()[1])
        self.assertEqual(self.tagged(), ["git-branch:cleanup"])

    def test_preview_scope_switch_and_promote(self):
        self.head("payments")
        code, said = self.command("--scope", self.plan, answer="n")
        self.assertEqual((code, self.tagged()), (0, []), said)
        self.assertIn("local/acme:payments", said)
        self.command("--scope", self.plan)
        self.assertEqual(self.tagged(), ["git-branch:local/acme:payments"])
        self.assertIn("plan of the payments", self.context())
        for other in ("main", "payments-renamed", None):
            self.head(other)
            text = self.context()
            self.assertIn("for every branch", text)
            self.assertNotIn("plan of the payments", text)
        self.assertIn("local/acme:payments", self.command()[1])
        self.command("--promote", self.plan)
        self.assertEqual(self.tagged(), [])
        self.assertIn("plan of the payments", self.context())

    def test_two_worktrees_of_one_project(self):
        second = self.home / "other" / "acme"
        self.worktree(second, "acme")
        self.head("release", second)
        self.head("payments")
        self.command("--scope", self.plan)
        self.assertIn("plan of the payments", self.context())
        self.assertNotIn("plan of the payments", self.context(cwd=str(second)))
        self.assertIn("plan of the payments", hook.preview("claude", str(self.project))["text"])
        self.assertNotIn("plan of the payments", hook.preview("claude", str(second))["text"])

    def test_no_git_data_and_a_linked_head_show_nothing(self):
        self.command("--scope", self.plan)
        head = self.project / ".git" / "HEAD"
        target = self.home / "elsewhere"
        target.write_text("ref: refs/heads/main\n")
        head.unlink()
        self.assertIsNone(scope.current(str(self.project)))
        head.symlink_to(target)
        self.assertIsNone(scope.current(str(self.project)))
        self.assertNotIn("plan of the payments", self.context())

    def test_a_client_neither_takes_the_branch_away_nor_asks_past_it(self):
        self.command("--scope", self.plan)
        token = store.WRITER.set(store.CLIENT)
        try:
            brain.update(self.plan, tags=[])
            self.assertEqual(self.tagged(), ["git-branch:local/acme:main"])
            brain.undo(self.plan, to_revision=1)
            self.assertEqual(self.tagged(), ["git-branch:local/acme:main"])
            self.assertEqual(brain.search_memories("payments"), [])
            self.assertNotIn(self.plan, str(brain.list_recent()))
            self.assertNotIn(self.plan, str(brain.recall("plan of the payments branch")))
            with self.assertRaisesRegex(ValueError, "reserved"):
                brain.remember("other", project="acme", tags=["git-branch:local/acme:main"])
        finally:
            store.WRITER.reset(token)
        self.assertEqual(len(brain.search_memories("payments")), 1)
