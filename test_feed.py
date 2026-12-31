import unittest
from unittest.mock import patch

import brain
import cli
import feed
import hook
import organize
import store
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

    @patch.object(brain.digests, "BURST_NOTES", 1000)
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

    def test_a_note_that_was_sent_but_not_confirmed_is_still_reported_gone(self):
        key = brain.remember("short lived", "work")["id"]
        feed.read("tool")
        brain.delete_memory(key)
        for _ in range(2):
            self.assertEqual(self.kinds(feed.read("tool")), ["removed"])

    def test_a_second_project_of_a_note_counts_too(self):
        key = brain.remember("shared later", "home")["id"]
        organize.bulk_edit([key], add_projects=["work"], apply=True)
        first = feed.read("tool")
        self.assertEqual([(e["note"], e["type"]) for e in first["events"]], [(key, "created")])
        feed.add("tool", ["work", "home"])
        self.assertEqual(feed.read("tool")["events"][0]["type"], "changed", "unconfirmed events come again")
        feed.add("tool", ["work"])
        organize.bulk_edit([key], remove_projects=["work"], apply=True)
        self.assertEqual(self.kinds(feed.read("tool")), ["removed"])

    def test_a_note_shared_with_an_excluded_project_is_not_announced(self):
        brain.remember("other", "closed")
        key = brain.remember("secret side", "work")["id"]
        organize.bulk_edit([key], add_projects=["closed"], apply=True)
        with patch.object(hook, "settings", return_value=({"closed"}, [], {}, [])):
            self.assertEqual(feed.read("tool")["events"], [])
        self.assertEqual(self.kinds(feed.read("tool")), ["created"])

    def test_two_repositories_do_not_share_a_consumer(self):
        with patch.object(store, "repository", return_value="octo/elsewhere"):
            with self.assertRaisesRegex(ValueError, "not registered"):
                feed.read("tool")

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
