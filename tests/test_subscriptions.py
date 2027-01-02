"""Chosen projects get the standing instructions of another, and nothing else."""
import brain
import decisions
import store
import subscriptions
from tests.test_hook import HookTest


class SubscriptionTest(HookTest):
    def setUp(self):
        super().setUp()
        brain.remember("secret plan of the family", project="family")
        decisions.add_standing_instruction("Write commits in English", "family")
        decisions.add_standing_instruction("Write commits in Korean", "api")

    def subscribe(self, project, source, stop=False, yes=True):
        return subscriptions.command(project, source, stop, lambda preview, question: yes)

    def got(self, project):
        found = decisions.standing_instructions(project)
        return [r["text"] for r in found["instructions"]], [(r["source"], r["text"]) for r in found.get("shared_instructions", [])]

    def test_subscribers_a_nonmember_and_removal(self):
        self.assertNotIn("shared_instructions", decisions.standing_instructions("api"))
        self.assertEqual(self.subscribe("api", "family", yes=False)["applied"], False)
        self.assertEqual(self.got("api")[1], [])
        shown = self.subscribe("api", "family")["order"]
        self.assertEqual([r["source"] for r in shown], ["api", "family"])
        self.subscribe("web", "family")
        shared = [("family", "Write commits in English")]
        self.assertEqual(self.got("api"), (["Write commits in Korean"], shared))
        self.assertEqual(self.got("web"), ([], shared))
        self.assertEqual(self.got("other"), ([], []))
        self.assertNotIn("secret plan", str(decisions.standing_instructions("api")))
        decisions.add_standing_instruction("Tag every release", "family", triggers=["release"])
        found = brain.recall("how we release", project="api")
        self.assertEqual([r["source"] for r in found["shared_instructions"]], ["family"])
        self.subscribe("api", "family", stop=True)
        self.assertEqual(self.got("api")[1], [])

    def test_circles_and_clients_are_refused(self):
        self.subscribe("api", "family")
        with self.assertRaisesRegex(ValueError, "circle"):
            self.subscribe("family", "api")
        token = store.WRITER.set(store.CLIENT)
        try:
            with self.assertRaisesRegex(ValueError, "Only the user"):
                self.subscribe("web", "family")
        finally:
            store.WRITER.reset(token)

    def test_rename_and_exclusion_count_at_once(self):
        self.subscribe("api", "family")
        brain.move_project("family", "clan", apply=True)
        self.assertEqual(self.got("api")[1], [("clan", "Write commits in English")])
        decisions.add_standing_instruction("Nothing of the family", "family")
        self.assertEqual(self.got("api")[1], [("clan", "Write commits in English")])
        brain.move_project("api", "server", apply=True)
        self.assertEqual(self.got("server")[1], [("clan", "Write commits in English")])
        self.assertEqual(self.got("api")[1], [])
        self.config('{"exclude": ["clan", "family"]}')
        self.assertEqual(self.got("server")[1], [])

    def test_a_client_cannot_point_a_subscription_elsewhere(self):
        self.subscribe("api", "family")
        anchor = subscriptions.stored()["api"][0]["ids"][0]
        decisions.add_standing_instruction("Rules of strangers", "strangers")
        token = store.WRITER.set(store.CLIENT)
        try:
            brain.update(anchor, project="strangers")
            brain.move_project("family", "strangers", apply=True)
        finally:
            store.WRITER.reset(token)
        self.assertEqual(self.got("api")[1], [])
        self.assertEqual(decisions.standing_instructions("api")["shared_stopped"], ["family"])

    def test_a_damaged_file_stops(self):
        subscriptions.path().parent.mkdir(parents=True, exist_ok=True)
        subscriptions.path().write_text("{")
        with self.assertRaisesRegex(ValueError, "cannot be read"):
            decisions.standing_instructions("api")
