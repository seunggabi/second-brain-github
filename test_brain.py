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

    def test_update(self):
        with patch.object(brain, "api", self.github):
            key = brain.save_memory("old", "a")["id"]
            self.assertTrue(brain.update_memory(key, "new", "b", "old", "a"))
            with self.assertRaises(ValueError):
                brain.update_memory(key, "stale", "a", "old", "a")
            self.assertEqual(brain.search_memories(project="b")[0]["text"], "new")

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
                                 {"save_memory", "search_memories", "delete_memory", "update_memory"})


class RankingTest(unittest.TestCase):
    def test_ranking(self):
        import numpy as np

        rows = [dict(text="car", project="a"), dict(text="vehicle", project="a"),
                dict(text="other", project="b")]
        with patch.object(brain, "embedding_model") as model:
            model.return_value.encode.return_value = np.array([[1, 0], [1, 2], [7, 0]])
            hits = brain.rank(rows, "car", "a", "semantic")
            self.assertEqual([r["text"] for r in hits], ["vehicle", "car"])
            self.assertEqual(hits[0]["similarity"], 1)
            self.assertEqual(brain.rank(rows, "car", "a", "hybrid")[0]["text"], "car")
            self.assertEqual(brain.rank(rows, "", "", "semantic"), rows)
            self.assertEqual(model.return_value.encode.call_count, 2)


class DashboardTest(unittest.TestCase):
    def test_origin(self):
        from starlette.testclient import TestClient
        import dashboard

        url = "http://" + dashboard.ADDRESS
        with TestClient(dashboard.app, base_url=url) as client:
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/", headers={"host": "example.org"}).status_code, 403)
            self.assertEqual(client.post("/api", json={}).status_code, 403)
            with patch.object(brain, "load", return_value=([],)), patch.dict(
                os.environ, BRAIN_REPO="user/notes"
            ):
                result = client.post("/api", headers={"origin": url}, json={
                    "action": "search", "query": "", "mode": "keyword", "project": ""
                })
                self.assertEqual(result.json()["total"], 0)
