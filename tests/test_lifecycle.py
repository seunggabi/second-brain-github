"""Random sequences of edits, deletes, links, restores and a migration, compared with a small reference model."""
import json
import random
import unittest

import brain
import store
from tests.test_brain import RepositoryTest

# Add the seed of every failure here. The failure message prints the shortest sequence of steps.
REGRESSION_SEEDS = ()
SEEDS = (*REGRESSION_SEEDS, *range(20))
STEPS = 60
MIGRATE = "migrate"
PROJECTS = ("alpha", "beta", "gamma")
LINKS = ("relates_to", "follows", "caused_by")


class Model:
    """What the repository must hold: for each ID its revision, its state now and every state before."""

    def __init__(self):
        self.notes = {}

    def add(self, key, text, project):
        self.notes[key] = dict(revision=1, now=(text, project, False, frozenset()), past=[])

    def change(self, key, text=None, project=None, deleted=None, links=None):
        old = self.notes[key]["now"]
        new = tuple(old[i] if value is None else value for i, value in enumerate((text, project, deleted, links)))
        self.notes[key]["past"].append(old)
        self.notes[key].update(revision=self.notes[key]["revision"] + 1, now=new)

    def alive(self):
        return [k for k, note in self.notes.items() if not note["now"][2]]


def shrink(steps, fails):
    """Leave out ever smaller runs of steps for as long as the rest still fails."""
    size = len(steps) // 2
    while size:
        start = 0
        while start < len(steps):
            shorter = steps[:start] + steps[start + size:]
            if fails(shorter):
                steps = shorter
            else:
                start += size
        size //= 2
    return steps


class ShrinkTest(unittest.TestCase):
    def test_only_the_steps_that_make_it_fail_remain(self):
        self.assertEqual(shrink(list(range(60)), lambda steps: {7, 41} <= set(steps)), [7, 41])


class LifecycleTest(RepositoryTest):
    def test_random_sequences(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                sequence = list(range(STEPS))
                sequence.insert(random.Random(seed).randrange(STEPS // 3), MIGRATE)
                if failure := self.replay(seed, sequence):
                    short = shrink(sequence, lambda steps: self.replay(seed, steps))
                    self.fail(f"seed {seed}, shortest sequence {short}: {self.replay(seed, short) or failure}")

    def replay(self, seed, sequence):
        """Run the steps on a new repository and return the first failure, or None."""
        self.github.files = {"README.md": "x"}
        self.github.commits += 1
        model, log = Model(), []
        # The first notes are in the original format, so that the migration has something to keep.
        for row in self.legacy("legacy one", "legacy two"):
            model.add(row["id"], row["text"], row["project"])
        versioned = False
        try:
            for step in sequence:
                if step == MIGRATE:
                    before = set(store.load().entries)
                    store.migrate(apply=True)
                    self.assertEqual(set(store.load().entries), before, "IDs changed")
                    versioned = True
                    log.append(MIGRATE)
                    continue
                # A generator for each step: leaving one out does not change what the others draw.
                rng = random.Random(f"{seed}:{step}")
                log.append((self.step if versioned else self.legacy_step)(rng, model, step))
                self.compare(model, f"step {step}: {log[-5:]}", versioned)
        except Exception as error:
            return f"after {log[-5:]}: {type(error).__name__}: {error}"

    def legacy_step(self, rng, model, step):
        """The original tools on the original format: no history or revisions, and delete removes the note."""
        op = rng.choice(["save", "update", "delete"] if model.notes else ["save"])
        text, project = f"old {step}", rng.choice(PROJECTS)
        if op == "save":
            model.add(brain.save_memory(text, project)["id"], text, project)
            return op
        key = rng.choice(list(model.notes))
        if op == "update":
            old_text, old_project = model.notes[key]["now"][:2]
            brain.update_memory(key, text, project, old_text, old_project)
            model.notes[key]["now"] = (text, project, False, frozenset())
        else:
            self.assertIs(brain.delete_memory(key), True)
            del model.notes[key]
        return f"legacy {op}"

    def step(self, rng, model, step):
        ops = ["remember", "update", "forget", "undo", "link", "unlink", "delete"]
        op = rng.choice(ops if model.notes else ["remember"])
        if op == "remember":
            project = rng.choice(PROJECTS)
            model.add(brain.remember(f"note {step}", project)["id"], f"note {step}", project)
            return op
        key, other = rng.choice(list(model.notes)), rng.choice(list(model.notes))
        text, project, deleted, links = model.notes[key]["now"]
        if op == "update":
            text, project = f"edit {step}", rng.choice(PROJECTS)
            if deleted:
                self.refused(brain.update, key, content=text, project=project)
            else:
                brain.update(key, content=text, project=project)
                model.change(key, text=text, project=project)
        elif op == "forget":
            if deleted:
                self.refused(brain.forget, key)
            else:
                brain.forget(key)
                model.change(key, deleted=True)
        elif op == "delete":
            self.assertIs(brain.delete_memory(key), not deleted)
            if not deleted:
                model.change(key, deleted=True)
        elif op == "undo":
            if not model.notes[key]["past"]:
                self.refused(brain.undo, key)
            else:
                brain.undo(key)
                model.change(key, *model.notes[key]["past"][-1])
        elif op == "link":
            kind = rng.choice(LINKS)
            if key == other or deleted or model.notes[other]["now"][2]:
                self.refused(brain.link, key, other, kind)
            else:
                brain.link(key, other, kind)
                if (other, kind) not in links:
                    model.change(key, links=links | {(other, kind)})
        elif key != other and not deleted and not model.notes[other]["now"][2]:
            brain.unlink(key, other)
            for source, target in ((key, other), (other, key)):
                held = model.notes[source]["now"][3]
                kept = frozenset(edge for edge in held if edge[0] != target)
                if kept != held:
                    model.change(source, links=kept)
        return op

    def refused(self, call, *args, **kwargs):
        with self.assertRaises(ValueError):
            call(*args, **kwargs)

    def compare(self, model, where, versioned):
        rows = store.load().entries
        self.assertEqual(set(rows), set(model.notes), where)
        for key, note in model.notes.items():
            row = rows[key]
            links = frozenset((e["target"], e["type"]) for e in row["links"])
            self.assertEqual((row["revision"], (row["text"], row["project"], bool(row.get("deleted_at")), links)),
                             (note["revision"], note["now"]), where)
            self.assertLessEqual({target for target, _ in links}, set(rows), f"{where}: phantom edge")
        alive = set(model.alive())
        for project in PROJECTS:
            expected = {k for k in alive if model.notes[k]["now"][1] == project}
            if expected:
                self.assertEqual({r["id"] for r in brain.list_recent(100, project)}, expected, where)
            else:
                self.assertRaisesRegex(ValueError, "There is no project", brain.list_recent, 100, project)
            self.assertEqual({r["id"] for r in brain.search_memories("", project, 100)}, expected, where)
        for key in alive if versioned else ():
            self.assertLessEqual({n["id"] for n in brain.connections(key)}, alive, f"{where}: link to the trash")


if __name__ == "__main__":
    unittest.main()
