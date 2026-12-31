"""The packaged server, installed in a folder with a difficult name: stdio start, CRUD and a clean stdout."""
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_contract import sandbox, serve

ROOT = Path(__file__).parent
# Windows allows no double quote in a file name.
FOLDER = "my brain's home & %PATH% $(x) 기억" if sys.platform == "win32" else "my brain's \"home\" $(x) 기억"


def install(folder):
    """Copy what package.json publishes, without test files."""
    target = Path(folder) / FOLDER
    target.mkdir()
    for name in json.loads((ROOT / "package.json").read_text("utf-8"))["files"]:
        for path in ROOT.glob(name):
            if path.is_file():
                (target / name).parent.mkdir(exist_ok=True)
                shutil.copy(path, target / path.relative_to(ROOT))
    return target


class CompatibilityTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.server = install(folder.name) / "brain.py"

    def test_core_operations(self):
        async def run():
            async with serve(self.server) as server:
                saved = await server.call("save_memory", text="path test 기억", project="a")
                self.assertIsInstance(saved, dict, saved)
                self.assertIs(saved["created"], True)
                found = await server.call("search_memories", query="path test", project="a")
                self.assertEqual([r["id"] for r in found], [saved["id"]])
                self.assertIs(await server.call("update_memory", memory_id=saved["id"], text="changed",
                                                project="a", expected_text="path test 기억",
                                                expected_project="a"), True)
                self.assertIs(await server.call("delete_memory", memory_id=saved["id"]), True)
                self.assertEqual(await server.call("search_memories", project="a"), [])

        asyncio.run(run())

    def test_stdout_holds_only_protocol_messages(self):
        messages = [
            dict(id=1, method="initialize", params=dict(protocolVersion="2025-06-18", capabilities={},
                                                        clientInfo=dict(name="t", version="1"))),
            dict(method="notifications/initialized"),
            dict(id=2, method="tools/call", params=dict(name="save_memory", arguments=dict(text="x"))),
            dict(id=3, method="tools/call", params=dict(name="recall", arguments=dict(query="x"))),
            dict(id=4, method="tools/call", params=dict(name="get", arguments=dict(id="bad"))),
        ]
        with sandbox() as (folder, env, _):
            # A print that nobody flushes would otherwise arrive after the answers, or never.
            env["PYTHONUNBUFFERED"] = "1"
            process = subprocess.Popen([sys.executable, str(self.server)], env=env, cwd=folder, text=True,
                                       encoding="utf-8", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL)
            self.addCleanup(process.stdout.close)
            self.addCleanup(process.kill)
            lines = []
            for message in messages:
                process.stdin.write(json.dumps(dict(jsonrpc="2.0", **message)) + "\n")
                process.stdin.flush()
                while "id" in message:
                    lines.append(process.stdout.readline())
                    self.assertTrue(lines[-1], "the server stopped")
                    if json.loads(lines[-1]).get("id") == message["id"]:
                        break
            process.stdin.close()
            lines += process.stdout.read().splitlines()
            self.assertEqual(process.wait(), 0)
        self.assertTrue(all(json.loads(line)["jsonrpc"] == "2.0" for line in lines))


if __name__ == "__main__":
    unittest.main()
