"""The commands, tool signatures, payloads and links in the documents match the code. No network, no accounts."""
import asyncio
import contextlib
import io
import json
import os
import re
import shlex
import tempfile
import unicodedata
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import brain
import cli
import hook
import http_api
import privacy
import sign_in
import trash
from tests.test_brain import RepositoryTest

ROOT = Path(__file__).resolve().parents[1]
DOCS = sorted([*ROOT.glob("*.md"), *ROOT.glob("docs/*.md")])
SETTINGS = {"BRAIN_REPO", "BRAIN_GH_USER", "BRAIN_PORT", "BRAIN_CACHE_DIR"}


def read(name):
    return (ROOT / name).read_text("utf-8")


def blocks(text, language):
    return re.findall(rf"^```{language}\n(.*?)^```", text, re.MULTILINE | re.DOTALL)


def tools():
    return asyncio.run(brain.server.list_tools())


def anchors(text):
    """Return the heading IDs that GitHub would make."""
    text = re.sub(r"^```.*?^```", "", text, flags=re.MULTILINE | re.DOTALL)
    return {re.sub(r"[^\w\- ]", "", h.strip().lower()).replace(" ", "-")
            for h in re.findall(r"^#{1,6} (.+)$", text, re.MULTILINE)}


def broken_links(path, text):
    found = []
    for link in re.findall(r"\]\(([^()\s]+)\)", text):
        if re.match(r"[a-z]+:", link):
            continue
        name, _, anchor = link.partition("#")
        target = path.parent / name if name else path
        if not target.exists() or anchor and target.suffix == ".md" and \
                unicodedata.normalize("NFC", anchor) not in anchors(text if target == path else target.read_text("utf-8")):
            found.append(f"{path.name}: {link}")
    return found


def cli_examples(text):
    """Return the arguments of every `cli.py` line in a shell block."""
    found = []
    for line in "".join(blocks(text, "sh")).splitlines():
        words = shlex.split(line, comments=True)
        for i, word in enumerate(words):
            if word.endswith("cli.py"):
                rest = words[i + 1:]
                end = next((n for n, w in enumerate(rest) if w in ("<", ">")), len(rest))
                # A shell function passes on what the user types, so it is no example.
                if not rest or not rest[0].startswith("$@"):
                    found.append(rest[:end])
    return found


def refused_examples(examples, parser):
    refused = []
    for words in examples:
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            try:
                parser.parse_args(words)
            except SystemExit as end:
                if end.code:
                    refused.append(" ".join(words))
    return refused


def wrong_signatures(text, known):
    """Check `tool(argument, other="")` spans against {tool: argument names}."""
    wrong = []
    for name, inside in re.findall(r"`(\w+)\(([^`)]*)\)`", text):
        if name in known:
            given = {part.split("=")[0].strip() for part in inside.split(",") if part.strip()}
            if given - known[name]:
                wrong.append(f"{name}: {', '.join(sorted(given - known[name]))}")
    return wrong


class DocumentTest(unittest.TestCase):
    def test_links_inside_the_repository_work(self):
        self.assertEqual([b for path in DOCS for b in broken_links(path, path.read_text("utf-8"))], [])

    def test_links_in_messages_of_the_program_name_a_document(self):
        for text in (trash.STAYS, privacy.GUIDANCE[1]):
            linked = re.findall(r"https://github\.com/seunggabi/second-brain-github/blob/main/(\S+)", text)
            self.assertEqual([(ROOT / name).is_file() for name in linked], [True], text)

    def test_command_line_examples_are_accepted(self):
        examples = [words for path in DOCS for words in cli_examples(path.read_text("utf-8"))]
        self.assertGreater(len(examples), 10)
        self.assertEqual(refused_examples(examples, cli.build_parser(tools())), [])

    def test_commands_name_files_that_exist(self):
        found = {name for path in DOCS for name in re.findall(r"\bpython (?:-I )?(\w[\w./-]*\.py)\b", path.read_text("utf-8"))}
        self.assertIn("src/reminders.py", found)
        self.assertEqual([name for name in sorted(found) if not (ROOT / name).is_file()], [])

    def test_tool_signatures_name_real_arguments(self):
        known = {t.name: set(t.inputSchema["properties"]) for t in tools()}
        self.assertEqual([w for path in DOCS for w in wrong_signatures(path.read_text("utf-8"), known)], [])

    def test_client_settings_example_starts_a_real_file_with_known_variables(self):
        examples = [json.loads(b) for b in blocks(read("README.md"), "json") if "mcpServers" in b]
        self.assertTrue(examples)
        for example in examples:
            for server in example["mcpServers"].values():
                self.assertTrue((ROOT / "src" / Path(server["args"][-1]).name).is_file(), server["args"])
                self.assertLessEqual(set(server["env"]), SETTINGS)

    def test_hook_command_uses_accepted_values(self):
        for client, event in re.findall(r"hook\.py --client (\w+) --event (\w+)", read("docs/hooks.md")):
            self.assertIn(client, hook.CLIENTS)
            self.assertIn(event, hook.SECONDS)

    def test_http_route_table_names_the_right_tool(self):
        table = re.findall(r"^\| `(GET|POST) (/[^`?]*)[^`]*` \| `(\w+)`", read("docs/http.md"), re.MULTILINE)
        routes = {(method, path, tool) for method, path, tool, _ in http_api.ROUTES}
        self.assertTrue(table)
        self.assertEqual(set(table) - routes, set())

    def test_a_renamed_parameter_and_a_dead_link_are_caught(self):
        parser = cli.build_parser(tools())
        self.assertEqual(refused_examples([["list_recent", "--count", "5"]], parser), ["list_recent --count 5"])
        self.assertEqual(wrong_signatures("`keep(id, revision)`", dict(keep={"id", "expected_revision"})),
                         ["keep: revision"])
        self.assertEqual(broken_links(ROOT / "README.md", "[a](docs/gone.md) [b](docs/cli.md#gone)"),
                         ["README.md: docs/gone.md", "README.md: docs/cli.md#gone"])


def launcher():
    """Return the commands and options that lib/cli.js accepts."""
    source = read("lib/cli.js")
    commands = re.search(r"const COMMANDS = \{(.*?)\};", source, re.DOTALL)[1]
    options = re.search(r"options: \{(.*?)\} \}\);", source, re.DOTALL)[1]
    return ({part.split(":")[0].strip() for part in commands.split(",")},
            {"--" + name for name in re.findall(r'"?([a-z-]+)"?: (?:flag|text)', options)})


def wrong_launcher_uses(text):
    """Check every launcher command line, and every option that the install and command sections of README name."""
    commands, options = launcher()
    wrong = []
    for rest in re.findall(r"second-brain-github\.js([^`|\n]*)", text):
        words = rest.split()
        if words and not words[0].startswith("-") and words[0] not in commands:
            wrong.append(words[0])
        wrong += [w for w in words if w.startswith("--") and w not in options]
    for section in re.findall(r"^## (?:Install|Commands)\n(.*?)^## ", text, re.MULTILINE | re.DOTALL):
        for span in re.findall(r"`(--[^`]*)`", section):
            wrong += [w for w in re.findall(r"--[a-z-]+", span) if w not in options]
    return wrong


class LauncherTest(unittest.TestCase):
    def test_documented_launcher_commands_and_options_exist(self):
        self.assertEqual({p.name: w for p in DOCS if (w := wrong_launcher_uses(p.read_text("utf-8")))}, {})

    def test_the_readme_keeps_its_install_commands(self):
        section = re.search(r"^## Install\n(.*?)^## ", read("README.md"), re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(section, "README has no Install section")
        self.assertIn("node bin/second-brain-github.js", "".join(blocks(section[1], "sh")))

    def test_a_renamed_option_or_command_is_caught(self):
        readme = read("README.md")
        self.assertIn("--no-capture", readme)
        self.assertIn("--without-capture", wrong_launcher_uses(readme.replace("--no-capture", "--without-capture")))
        self.assertEqual(wrong_launcher_uses("`node bin/second-brain-github.js remove`"), ["remove"])


class ExampleRunTest(RepositoryTest):
    def test_command_line_examples_run_on_the_fake_repository(self):
        ids = dict(SOURCE_ID=brain.remember("first note", "old name")["id"],
                   TARGET_ID=brain.remember("holiday plans", "home")["id"])
        ids["ID"] = ids["SOURCE_ID"]
        ids["CITE"] = f"{ids['ID']}:1"
        ids.update({f"ID{n}": brain.remember(f"note {n} of a group", "alpha", tags=["old"])["id"] for n in (1, 2)})
        ids.update({name: brain.remember(name, "home", when="2030-01-31", task=True)["id"] for name in ("TASK_ID", "NEEDED_ID", "CLAIMED_ID")})
        ids["NEEDED_ID:REVISION"] = f"{ids['NEEDED_ID']}:1"
        ids["HANDOFF_ID"] = brain.handoff.draft_handoff("printer", "Go on", [], [], "Look", [brain.Source(id=brain.remember("printer log", "printer")["id"], revision=1)])["id"]
        ids["OWED_ID"] = brain.remember("a promise", "home", owed_by="Robin")["id"]
        ids["NEXT_CURSOR"] = cli.list_page(1, "", "", "", False)["next_cursor"]
        rubbish = brain.remember("rubbish", "home")["id"]
        ids["ID:REVISION"] = f"{rubbish}:{brain.forget(rubbish)['revision']}"
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        vault = Path(folder.name, "Vault")
        (vault / "Projects" / "Private").mkdir(parents=True)
        for name in ("Projects/plan.md", "Projects/Private/diary.md", "ideas.md"):
            (vault / name).write_text(f"An idea from {name}", "utf-8")
        ids["THREAD_ID"] = "t1"
        remote = sign_in.Sessions(sign_in.state_path())
        remote.add_client("c", "A client", [])
        page = remote.ask("c", ["read"], resource="https://memory.example.org")
        remote.decide(remote.page(page)["pairing"], True)
        remote.open("c", remote.page(page)["secret"])
        ids["SESSION_ID"] = next(iter(remote.read()["sessions"]))
        turn = dict(sender="human", text="Plan a trip")
        Path(folder.name, "conversations.json").write_text(
            json.dumps([dict(uuid="t1", chat_messages=[turn, turn, turn])]), "utf-8")
        Path(folder.name, "mail.mbox").write_text(
            "From a Mon Mar 02 05:05:07 2026\nFrom: Alice <a@example.org>\nSubject: Trip to Busan\nX-Gmail-Labels: Travel\n"
            "Date: Mon, 02 Mar 2026 14:05:07 +0900\nMessage-ID: <1@example.org>\n\nTuesday?\n", "utf-8")
        with zipfile.ZipFile(Path(folder.name, "Export.zip"), "w") as archive:
            for name in ("Projects/Plan", "Private/Diary"):
                archive.writestr(f"{name} {name.encode().hex().ljust(32, 'a')[:32]}.md", f"# {name}")
        Path(folder.name, "events.ics").write_text(
            "BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:1\nDTSTART;VALUE=DATE:20300131\nSUMMARY:Trip\nEND:VEVENT\nEND:VCALENDAR\n", "utf-8")
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(folder.name)
        examples = [words for path in DOCS for words in cli_examples(path.read_text("utf-8"))]
        # restic is not installed everywhere. test_care.py covers what it does. test_calendar_import.py does it for the address of a calendar.
        with patch.dict(os.environ, HOME=folder.name), patch("care.restic_drill", return_value=dict(refused=[])), \
                patch("calendar_import.ask_address"), patch("calendar_import.download", return_value=Path(folder.name, "events.ics").read_bytes()):
            for words in examples:
                # These need a session that an AI client opened, a model on disk, a thread or issues on GitHub, a copied page, a terminal, a mail server or restic. Their own tests run them.
                if "--help" in words or "--scope" in words or "--promote" in words or "--restic" in words or "SESSION" in words or words[0].startswith(("model_", "compare_", "github_", "phone_", "save_page", "mailbox", "notion_pages", "team", "share", "unshare")):
                    continue
                words = [ids.get(w, os.path.expanduser(w)) for w in words]
                if words[0] == "export":
                    # Two sections write the same file, and a reader follows one of them.
                    Path(words[1]).unlink(missing_ok=True)
                if words == ["import", "notes.json"]:
                    # The guide loads the file into another repository. Rollback needs notes that the import added.
                    self.github.files = {"README.md": "x"}
                    self.github.commits += 1
                problems, answer = io.StringIO(), io.StringIO()
                with self.subTest(" ".join(words)), patch("sys.stdin", io.StringIO("a note from standard input")), \
                        contextlib.redirect_stdout(answer), contextlib.redirect_stderr(problems):
                    self.assertEqual(cli.main(words), 0, problems.getvalue())
                    if words[0] == "bulk_edit" and "--apply" in words:
                        ids["GROUP"] = re.search(r"^group: (.+)$", answer.getvalue(), re.MULTILINE)[1]


class SetupStepsTest(RepositoryTest):
    def run_after(self, guide):
        """Run a read command with only the variables that the guide tells the reader to export."""
        exported = dict(re.findall(r'^export (\w+)="([^"]*)"', "".join(blocks(guide, "sh")), re.MULTILINE))
        with patch.dict(os.environ):
            for name in SETTINGS - {"BRAIN_CACHE_DIR"}:
                os.environ.pop(name, None)
            os.environ.update(exported)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return cli.main(["list_projects"])

    def test_the_command_line_guide_has_every_setup_step(self):
        guide = read("docs/cli.md")
        self.assertEqual(self.run_after(guide), 0)
        self.assertNotEqual(self.run_after(re.sub(r"^export BRAIN_REPO.*\n", "", guide, flags=re.MULTILINE)), 0)


def summary_line(changelog, version):
    """Return the line under the heading of a version, None without a heading, or "" when it is no summary of one line."""
    found = changelog.split(f"\n## [{version}]", 1)
    if len(found) == 1:
        return None
    lines = [*found[1].splitlines()[1:], "", ""]
    while lines and not lines[0].strip():
        del lines[0]
    first, after = lines[0].strip(), lines[1].strip()
    return first if first and not first.startswith(("#", "-", "*")) and len(first) <= 200 and not after else ""


class ReleaseSummaryTest(unittest.TestCase):
    def test_a_released_version_has_one_line_under_its_heading(self):
        version = json.loads((ROOT / "package.json").read_text("utf-8"))["version"]
        self.assertNotEqual(summary_line((ROOT / "CHANGELOG.md").read_text("utf-8"), version), "")
        self.assertEqual(summary_line("\n## [1.0.0] - 2027\n\nSettings.\n\n### Added\n", "1.0.0"), "Settings.")
        for bad in ("\n### Added\n\n- One.\n", "\nTwo\nlines.\n"):
            self.assertEqual(summary_line("\n## [1.0.0] - 2027\n" + bad, "1.0.0"), "")


if __name__ == "__main__":
    unittest.main()
