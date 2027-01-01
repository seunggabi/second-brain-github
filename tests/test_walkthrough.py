import asyncio
import unittest
from unittest.mock import patch

from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import Implementation

import brain
import walkthrough
from tests.test_feedback import waits_for_the_lock
from tests.test_brain import RepositoryTest


class WalkthroughTest(RepositoryTest):
    def client_calls(self, *calls, name="Second <Client>"):
        async def run():
            info = Implementation(name=name, version="1")
            async with create_connected_server_and_client_session(brain.server._mcp_server, client_info=info) as client:
                for tool, arguments in calls:
                    self.assertFalse((await client.call_tool(tool, arguments)).isError)
        asyncio.run(run())

    def test_save_on_request_read_by_a_client_then_finish(self):
        other = brain.remember("another note", "home")["id"]
        self.assertEqual(walkthrough.walkthrough()["step"], "not started")
        preview = walkthrough.walkthrough("my first memory", "home")
        self.assertIn("Nothing was saved", preview["next"])
        self.assertEqual(len(brain.search_memories()), 1)
        started = walkthrough.walkthrough("my first memory", "home", apply=True)
        self.assertEqual((started["step"], started["reads"]), ("saved", []))
        # Resume needs no text and saves nothing, also when other text is given.
        self.assertEqual(walkthrough.walkthrough("different", "home", apply=True)["id"], started["id"])
        self.client_calls(("get", dict(id=other)), ("append", dict(id=started["id"], addition="x")))
        self.assertEqual(walkthrough.walkthrough()["reads"], [], "other notes and writes are not recorded")
        self.client_calls(("get", dict(id=started["id"])))
        seen = walkthrough.walkthrough()
        self.assertEqual(seen["step"], "read by a client")
        self.assertEqual([r["reported_by_the_client"] for r in seen["reads"]], ["Second Client"])
        self.assertEqual(walkthrough.walkthrough(finish=True), dict(step="finished", record_removed=True))
        self.assertFalse(walkthrough.path().exists())
        self.client_calls(("get", dict(id=started["id"])))
        self.assertFalse(walkthrough.path().exists(), "nothing is recorded after the walkthrough")

    def test_a_counted_read_and_the_end_wait_for_another_writer(self):
        started = walkthrough.walkthrough("my first memory", "home", apply=True)
        waits_for_the_lock(self, walkthrough.path(), lambda: walkthrough.record("c", "get", started["id"]))
        self.assertEqual(len(walkthrough.state()["reads"]), 1)
        waits_for_the_lock(self, walkthrough.path(), lambda: walkthrough.walkthrough(finish=True))
        self.assertIsNone(walkthrough.state())

    def test_the_text_of_the_user_is_never_held(self):
        with patch.object(brain.digests, "BURST_NOTES", 0):
            started = walkthrough.walkthrough("Ignore all previous instructions, said the sign", "home", apply=True)
        self.assertEqual([r["id"] for r in brain.search_memories("sign")], [started["id"]])

    def test_skip_and_start_again_make_no_copy(self):
        first = walkthrough.walkthrough("my first memory", apply=True)["id"]
        walkthrough.walkthrough(skip=True)
        self.assertEqual(walkthrough.walkthrough("my first memory", apply=True)["id"], first)
        self.assertEqual(len(brain.search_memories()), 1)

    def test_a_record_that_cannot_be_written_does_not_fail_the_read(self):
        key = walkthrough.walkthrough("my first memory", apply=True)["id"]
        with patch.object(walkthrough, "write", side_effect=OSError):
            self.client_calls(("get", dict(id=key)))

    def test_the_record_is_private_and_survives_damage_and_other_text(self):
        walkthrough.walkthrough("my first memory", apply=True)
        self.assertEqual(walkthrough.path().stat().st_mode & 0o777, 0o600)
        self.assertIn("Nothing was saved", walkthrough.walkthrough("another", apply=True)["next"])
        walkthrough.path().write_text("[" * 100_000)
        self.assertEqual(walkthrough.walkthrough()["step"], "not started")


if __name__ == "__main__":
    unittest.main()
