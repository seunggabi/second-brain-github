import unittest

import brain
import cli
import feed
from test_brain import RepositoryTest


class FeedTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        brain.remember("before registration", "work")
        feed.add("tool", ["work"])

    def kinds(self, batch):
        return [event["type"] for event in batch["events"]]

    def test_events_hold_no_text_and_come_again_until_confirmed(self):
        self.assertEqual(feed.read("tool")["events"], [])
        key = brain.remember("synthetic words", "work")["id"]
        brain.remember("elsewhere", "home")
        first = feed.read("tool")
        self.assertEqual([(e["note"], e["type"]) for e in first["events"]], [(key, "created")])
        self.assertNotIn("synthetic", str(first))
        # A lost reply or a restart reads the same events with the same IDs.
        self.assertEqual(feed.read("tool"), first)
        self.assertEqual(feed.read("tool", first["cursor"])["events"], [])
        self.assertEqual(feed.read("tool", first["cursor"])["events"], [])
        with self.assertRaisesRegex(ValueError, "Unknown cursor"):
            feed.read("tool", "0" * 32)

    def test_a_consumer_that_fell_behind_gets_the_newest_state_in_batches(self):
        keys = [brain.remember(f"note {n}", "work")["id"] for n in range(feed.BATCH + 2)]
        brain.append(keys[0], "more")
        brain.append(keys[0], "and more")
        first = feed.read("tool")
        second = feed.read("tool", first["cursor"])
        self.assertEqual((len(first["events"]), first["more"], len(second["events"]), second["more"]),
                         (feed.BATCH, True, 2, False))
        brain.delete_memory(keys[1])
        brain.append(keys[2], "changed")
        self.assertEqual(sorted(self.kinds(feed.read("tool", second["cursor"]))), ["changed", "removed"])

    def test_a_dropped_project_sends_nothing_and_a_removed_tool_is_refused(self):
        brain.remember("work news", "work")
        batch = feed.read("tool")
        feed.add("tool", ["home"])
        brain.remember("more work", "work")
        self.assertEqual(feed.read("tool")["events"], [])
        with self.assertRaisesRegex(ValueError, "Unknown cursor"):
            feed.read("tool", batch["cursor"])
        feed.state_path("tool").write_text("{}")
        with self.assertRaisesRegex(ValueError, "damaged"):
            feed.read("tool")
        cli.main(["feed", "remove", "tool"])
        with self.assertRaisesRegex(ValueError, "not registered"):
            feed.read("tool")


if __name__ == "__main__":
    unittest.main()
