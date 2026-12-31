"""The commands, tool signatures, payloads and links in the documents match the code. No network, no accounts."""
import asyncio
import contextlib
import io
import json
import os
import re
import shlex
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import cli
import hook
import http_api
from test_brain import RepositoryTest

ROOT = Path(__file__).parent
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

    def test_command_line_examples_are_accepted(self):
        examples = [words for path in DOCS for words in cli_examples(path.read_text("utf-8"))]
        self.assertGreater(len(examples), 10)
        self.assertEqual(refused_examples(examples, cli.build_parser(tools())), [])

    def test_tool_signatures_name_real_arguments(self):
        known = {t.name: set(t.inputSchema["properties"]) for t in tools()}
        self.assertEqual([w for path in DOCS for w in wrong_signatures(path.read_text("utf-8"), known)], [])

    def test_client_settings_example_starts_a_real_file_with_known_variables(self):
        examples = [json.loads(b) for b in blocks(read("README.md"), "json") if "mcpServers" in b]
        self.assertTrue(examples)
        for example in examples:
            for server in example["mcpServers"].values():
                self.assertTrue((ROOT / Path(server["args"][-1]).name).is_file(), server["args"])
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


if __name__ == "__main__":
    unittest.main()
