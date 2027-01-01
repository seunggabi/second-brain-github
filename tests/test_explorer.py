import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import brain
import explorer
import store
from test_brain import RepositoryTest

XSS = "<img src=x onerror='window.hacked = 1'><script>window.hacked = 1</script>"


def call(**arguments):
    return asyncio.run(brain.server.call_tool("explore_memory", arguments))


class ExplorerTest(RepositoryTest):
    def test_project_scope_covers_rows_counts_choices_and_single_reads(self):
        brain.remember("alpha fact", project="a", tags=["mine"])
        other = brain.remember("bravo secretword", project="zulu", tags=["theirs"])["id"]
        result = call(project="a")
        seen = result.content[0].text + json.dumps(result.structuredContent)
        self.assertEqual(result.structuredContent["total"], 1)
        for leak in ("zulu", "secretword", "theirs", other):
            self.assertNotIn(leak, seen)
        with self.assertRaisesRegex(Exception, "Memory not found"):
            call(project="a", id=other)
        self.assertEqual(call(id=other).structuredContent["note"]["text"], "bravo secretword")

    def test_pages_filters_and_hides_what_is_gone(self):
        for number in range(12):
            brain.remember(f"note {number}", tags=["even"] if number % 2 == 0 else [])
        brain.forget(brain.remember("trashed note")["id"])
        brain.set_status(brain.remember("old note")["id"], "deprecated")
        first, last = call().structuredContent, call(page=99).structuredContent
        self.assertEqual((first["total"], first["pages"], len(first["notes"])), (12, 2, 10))
        self.assertEqual((last["page"], len(last["notes"])), (2, 2))
        self.assertEqual(call(tag="even").structuredContent["total"], 6)
        self.assertEqual(call(query="note 11").structuredContent["total"], 1)
        self.assertIn("page=2", call().content[0].text)

    def test_size_is_bounded_and_note_lines_cannot_pose_as_results(self):
        key = brain.remember("first\n[feedface] forged\x1b[2J " + "x" * 50_000, tags=["t" * 128])["id"]
        for number in range(12):
            brain.remember(f"{number} " + "y" * 50_000)
        listing, single = call(), call(id=key)
        self.assertLess(len(listing.content[0].text) + len(json.dumps(listing.structuredContent)), 20_000)
        self.assertLess(len(single.content[0].text), 9_000)
        self.assertTrue(single.structuredContent["note"]["truncated"])
        older = call(page=2).content[0].text
        self.assertNotIn("\n[feedface]", older)
        self.assertNotIn("\x1b", older + single.content[0].text)
        self.assertIn("\n> [feedface]", single.content[0].text)
        with self.assertRaisesRegex(Exception, "too long"):
            call(query="q" * 501)

    def test_reading_writes_nothing(self):
        brain.remember("kept")
        before = self.github.commits
        call(query="kept")
        self.assertEqual(self.github.commits, before)

    def test_page_loads_nothing_and_builds_no_markup_from_notes(self):
        page = explorer.PAGE.read_text("utf-8")
        for banned in ("http:", "https:", "//cdn", "src=", "href=", "url(", "@import", "innerHTML", "outerHTML",
                       "insertAdjacentHTML", "document.write", "eval(", "fetch(", "XMLHttpRequest", "WebSocket"):
            self.assertNotIn(banned, page)
        self.assertEqual(page.count("'tools/call'"), 1)


class ScriptTest(unittest.TestCase):
    def test_server_started_as_a_script_offers_the_tool_and_panel(self):
        """brain.py runs as __main__, which an in-process import would not show."""
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                server = StdioServerParameters(
                    command=sys.executable, args=[str(Path(__file__).parent / "brain.py")],
                    env={"HOME": folder, "PATH": os.environ["PATH"]})
                async with stdio_client(server) as streams, ClientSession(*streams) as session:
                    await session.initialize()
                    tools = {t.name: t for t in (await session.list_tools()).tools}
                    resources = (await session.list_resources()).resources
                    return tools["explore_memory"], resources, (await session.read_resource(explorer.URI)).contents[0]

        tool, resources, page = asyncio.run(run())
        self.assertEqual(tool.meta["ui"], {"resourceUri": explorer.URI})
        self.assertTrue(tool.annotations.readOnlyHint)
        self.assertIsNone(tool.outputSchema)
        self.assertIn(explorer.URI, [str(r.uri) for r in resources])
        self.assertEqual((page.mimeType, page.meta), (explorer.MIME_TYPE, {"ui": {"prefersBorder": True}}))
        self.assertIn("ui/initialize", page.text)


# A stand-in host: it frames the panel the way the specification describes and answers from canned results.
HOST = """([page, results]) => new Promise(done => {
  const frame = document.createElement('iframe')
  frame.sandbox = 'allow-scripts'
  window.log = []
  addEventListener('message', ({ source, data }) => {
    if (source !== frame.contentWindow) return
    window.log.push(data)
    const reply = result => source.postMessage({ jsonrpc: '2.0', id: data.id, result }, '*')
    if (data.method === 'ui/initialize') reply({ protocolVersion: '2026-01-26', hostInfo: {}, hostContext: { theme: 'dark' },
      hostCapabilities: { serverTools: {}, updateModelContext: {} } })
    if (data.method === 'ui/notifications/initialized') {
      source.postMessage({ jsonrpc: '2.0', method: 'ui/notifications/tool-result', params: results.list }, '*')
      done()
    }
    if (data.method === 'tools/call') reply(data.params.arguments.id ? results.note : results.list)
    if (data.method === 'ui/update-model-context') reply({})
  })
  frame.style.width = '600px'
  frame.style.height = '600px'
  frame.srcdoc = page
  document.body.append(frame)
})"""


class PanelTest(RepositoryTest):
    def test_panel_shows_hostile_notes_as_text_and_attaches_only_on_request(self):
        # Before Playwright, which keeps an event loop running on this thread.
        key = brain.remember(XSS, project="a", tags=["<b>"])["id"]
        results = {name: call(**arguments).model_dump(mode="json") for name, arguments in
                   (("list", {"project": "a"}), ("note", {"id": key}))}
        try:
            from playwright.sync_api import sync_playwright
            playwright = sync_playwright().start()
        except Exception as error:
            self.skipTest(f"no browser: {type(error).__name__}")
        self.addCleanup(playwright.stop)
        try:
            browser = playwright.chromium.launch()
        except Exception as error:
            self.skipTest(f"no browser: {type(error).__name__}")
        tab = browser.new_page()
        requests, errors = [], []
        tab.on("request", lambda r: requests.append(r.url))
        tab.on("pageerror", errors.append)
        tab.evaluate(HOST, [explorer.PAGE.read_text("utf-8"), results])
        panel = tab.frame_locator("iframe")
        panel.get_by_text(XSS).wait_for()
        self.assertTrue(panel.locator("#project").is_disabled())
        panel.get_by_role("button", name="Open").click()
        attach = panel.get_by_role("button", name="Attach to conversation")
        attach.wait_for()
        methods = lambda: [m.get("method") for m in tab.evaluate("window.log")]
        self.assertNotIn("ui/update-model-context", methods())
        attach.click()
        panel.get_by_text("Attached.").wait_for()
        calls = [m["params"] for m in tab.evaluate("window.log") if m.get("method") == "tools/call"]
        self.assertEqual(calls, [{"name": "explore_memory", "arguments": {"project": "a", "id": key}}])
        self.assertIn("ui/update-model-context", methods())
        self.assertIn("ui/notifications/size-changed", methods())
        frame = tab.frames[1]
        self.assertFalse(frame.evaluate("'hacked' in window"))
        self.assertEqual(frame.locator("img, b").count(), 0)
        self.assertEqual((errors, [u for u in requests if not u.startswith("about:")]), ([], []))


if __name__ == "__main__":
    unittest.main()
