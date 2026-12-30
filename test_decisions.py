import unittest

import brain
import decisions
from test_brain import RepositoryTest


class DecisionTest(RepositoryTest):
    def test_record_resolve_and_agenda(self):
        item = decisions.record_decision("The release ships in March", 70, "2020-03-01", "a")
        self.assertEqual((item["confidence"], item["outcome"], item["source"]), (70, None, "stated"))
        self.assertEqual([r["id"] for r in brain.brief("a")["overdue"]], [item["id"]])
        decisions.resolve_decision(item["id"], "wrong", "slipped")
        done = decisions.resolve_decision(item["id"], "right")
        self.assertEqual((done["outcome"], done["due"]), ("right", "2020-03-01"))
        self.assertEqual(sum(t.startswith("outcome:") for t in done["tags"]), 1)
        self.assertIn("Outcome wrong: slipped", done["text"])
        self.assertEqual(brain.brief("a")["overdue"], [])
        self.assertEqual(decisions.list_decisions("a"), [])
        self.assertEqual(len(decisions.list_decisions("a", "resolved")), 1)

    def test_calibration(self):
        for i, outcome in enumerate(("right", "mixed", "unknown")):
            item = decisions.record_decision(f"p{i}", 80, "2030", "a")
            decisions.resolve_decision(item["id"], outcome)
        other = decisions.record_decision("q", 100, "2030", "b", "inferred")
        decisions.resolve_decision(other["id"], "wrong")
        result = decisions.calibration("a")
        top = result["stated"][-1]
        self.assertEqual((top["count"], top["unknown"], top["accuracy"]), (3, 1, 0.75))
        self.assertEqual((result["stated"][0]["count"], result["stated"][0]["accuracy"]), (0, None))
        self.assertEqual(sum(b["count"] for b in result["inferred"]), 0)
        brain.update(other["id"], tags=["decision", "confidence:1e2", "outcome:wrong"])
        self.assertEqual(decisions.calibration("b")["left_out"], 1)

    def test_invalid_input(self):
        for args in (("x", 101, "2030"), ("x", 50, "")):
            with self.assertRaises(ValueError):
                decisions.record_decision(*args)
        note = brain.save_memory("plain", "a")
        with self.assertRaises(ValueError):
            decisions.resolve_decision(note["id"], "right")
        with self.assertRaises(ValueError):
            decisions.set_standing_instruction(note["id"], "stop")


class StandingTest(RepositoryTest):
    def texts(self, prompt="", project="a"):
        return [r["text"] for r in decisions.standing_instructions(project, prompt)["instructions"]]

    def test_scope_triggers_and_dismissal(self):
        always = decisions.add_standing_instruction("Write tests", "a")
        decisions.add_standing_instruction("Check the runbook", "a", ["deploy", "배포"])
        decisions.add_standing_instruction("Other project", "b")
        self.assertEqual(self.texts("redeployment"), ["Write tests"])
        self.assertEqual(self.texts("Deploy now"), ["Write tests", "Check the runbook"])
        self.assertEqual(self.texts("배포를 해줘"), ["Write tests", "Check the runbook"])
        self.assertEqual(self.texts(), self.texts())
        with self.assertRaises(ValueError):
            decisions.standing_instructions(" ")
        for action, until in (("snooze", "2999"), ("stop", "")):
            decisions.set_standing_instruction(always["id"], action, until)
            self.assertEqual(self.texts(), [])
            decisions.set_standing_instruction(always["id"], "resume")
            self.assertEqual(self.texts(), ["Write tests"])
        brain.set_status(always["id"], "draft")
        self.assertEqual(self.texts(), [])
        self.github.visibility = "PUBLIC"
        with self.assertRaises(ValueError):
            self.texts()

    def test_limits(self):
        ids = [decisions.add_standing_instruction(f"rule {i}", "a")["id"] for i in range(10)]
        with self.assertRaises(ValueError):
            decisions.add_standing_instruction("one more", "a")
        decisions.set_standing_instruction(ids[0], "stop")
        decisions.add_standing_instruction("one more", "a")
        with self.assertRaises(ValueError):
            decisions.set_standing_instruction(ids[0], "resume")
        brain.remember("through another tool", "a", ["standing"])
        self.assertEqual((len(self.texts()), decisions.standing_instructions("a")["omitted"]), (10, 1))
        for i in range(5):
            decisions.add_standing_instruction(str(i) * 1000, "c")
        self.assertEqual((len(self.texts(project="c")), decisions.standing_instructions("c")["omitted"]), (4, 1))
        with self.assertRaises(ValueError):
            decisions.add_standing_instruction("x" * 1001, "d")


if __name__ == "__main__":
    unittest.main()
