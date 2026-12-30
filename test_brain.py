import os
import sys
import unittest
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import brain


@patch.dict(os.environ, BRAIN_REPO="user/notes")
class StorageTest(unittest.TestCase):
    def setUp(self):
        self.file = None

    def github(self, path, payload=None):
        if path == "repos/user/notes":
            return {"visibility": "private", "default_branch": "main"}
        if path.endswith("contents?ref=main"):
            return [{"name": "memories.json"}] if self.file else []
        if payload:
            self.assertEqual(path, "repos/user/notes/contents/memories.json")
            self.assertEqual(payload.get("sha"), "current" if self.file else None)
            self.file = dict(sha="current", encoding="base64", content=payload["content"])
            return {}
        self.assertTrue(path.endswith("memories.json?ref=main"))
        return self.file

    def test_cycle(self):
        with patch.object(brain, "api", self.github):
            item = brain.save_memory("Python 결정", "a")
            self.assertFalse(brain.save_memory("Python 결정", "a")["created"])
            brain.save_memory("Python 결정", "b")
            hits = brain.search_memories("결정 python", "a")
            self.assertEqual([r["id"] for r in hits], [item["id"]])
            self.assertTrue(brain.delete_memory(item["id"]))
            self.assertFalse(brain.delete_memory(item["id"]))
            self.assertEqual(len(brain.search_memories()), 1)

    def test_public(self):
        with patch.object(brain, "api", return_value={"visibility": "public"}) as api:
            with self.assertRaises(ValueError):
                brain.save_memory("test")
            api.assert_called_once_with("repos/user/notes")

    def test_conflict(self):
        with patch.object(brain, "api", side_effect=RuntimeError("409")) as api:
            with self.assertRaises(RuntimeError):
                brain.write("path", "main", "old", [])
            api.assert_called_once()
            self.assertEqual(api.call_args.args[1]["sha"], "old")


class TransportTest(unittest.IsolatedAsyncioTestCase):
    async def test_tools(self):
        params = StdioServerParameters(command=sys.executable, args=["brain.py"])
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as client:
                await client.initialize()
                tools = await client.list_tools()
                self.assertEqual({t.name for t in tools.tools},
                                 {"save_memory", "search_memories", "delete_memory"})
