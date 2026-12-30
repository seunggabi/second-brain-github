import json
import os
import sys
import time
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import brain
import digest
import portability
import store
from test_brain import RepositoryTest

SECRET = "password: abcd1234"


class DigestCase(RepositoryTest):
    def save(self, text, project="a", days=0, **fields):
        """Save a note as if it was last changed some days ago."""
        key = brain.remember(text, project, **fields)["id"]
        self.edit(key, created_at=f"{date.today() - timedelta(days=days)}T12:00:00+00:00")
        return key

    def edit(self, key, **fields):
        path = store.entry_path(key)
        self.github.files[path] = store.dump({**json.loads(self.github.files[path]), **fields})
        self.github.commits += 1

    def propose(self, text="Summary of the roof work", project="a", tag="", only=None):
        found = brain.digest(project, tag)
        sources = [brain.Source(id=s["id"], revision=s["revision"]) for s in found["sources"]
                   if only is None or s["id"] in only]
        return brain.save_digest(project, text, found["start"], found["end"], sources, tag)["id"]


class DigestTest(DigestCase):
    def test_sources_stay_in_project_period_and_tag(self):
        kept = self.save("roof is fixed", tags=["home"])
        other = self.save("other project roof", "b", tags=["home"])
        self.save("old roof", days=30)
        self.save("garden")
        brain.forget(self.save("trashed"))
        brain.set_status(self.save("retired"), "deprecated")
        found = brain.digest("a")
        self.assertEqual({s["text"] for s in found["sources"]}, {"roof is fixed", "garden"})
        self.assertEqual(set(found["sources"][0]), {"id", "revision", "date", "status", "text"})
        self.assertEqual([s["id"] for s in brain.digest("a", "home")["sources"]], [kept])
        self.assertEqual(brain.digest("a", start="2020", end="2021")["sources"], [])
        for project in ("", " "):
            with self.assertRaises(ValueError):
                brain.digest(project)
        with self.assertRaisesRegex(ValueError, "after start"):
            brain.digest("a", start="2026-02", end="2026-02")
        commits = self.github.commits
        for key, revision in ((other, 1), (kept, 7), ("0" * 32, 1)):
            with self.assertRaisesRegex(ValueError, "outside this project"):
                brain.save_digest("a", "leak", found["start"], found["end"], [brain.Source(id=key, revision=revision)])
        self.assertEqual(self.github.commits, commits)

    def test_period_uses_local_days(self):
        # Midnight UTC is still the previous day west of Greenwich.
        row = dict(created_at="2026-03-02T00:30:00+00:00")
        with patch.dict(os.environ, TZ="America/New_York"):
            time.tzset()
            self.assertEqual(digest.changed_on(row), "2026-03-01")
        time.tzset()

    def test_limits_and_redaction(self):
        with patch.object(store.guard, "check"):
            self.save(f"{'x' * (digest.SOURCE_CHARS - 5)} {SECRET}")
        for i in range(digest.MAX_SOURCES + 5):
            self.save(f"note {i} " + "y" * 900)
        found = brain.digest("a")
        self.assertLessEqual(sum(len(s["text"]) for s in found["sources"]), digest.TOTAL_CHARS)
        self.assertEqual(len(found["sources"]) + found["omitted"], digest.MAX_SOURCES + 6)
        self.assertGreater(found["omitted"], 5)
        rows = list(store.load().entries.values())
        short = [dict(r, text="z") for r in rows]
        self.assertEqual(len(digest.gather(short)[0]), digest.MAX_SOURCES)
        secret = [r for r in rows if SECRET in r["text"]]
        item = digest.gather(secret)[0][0]
        self.assertTrue(item["truncated"])
        self.assertNotIn("abcd", item["text"])
        self.assertNotIn("pass", item["text"])
        with self.assertRaisesRegex(ValueError, "Not saved"):
            self.propose(SECRET)
        with self.assertRaisesRegex(ValueError, "up to"):
            self.propose("x" * (digest.DIGEST_CHARS + 1))

    def test_proposal_stays_out_until_confirmed(self):
        source = self.save("the roof is fixed")
        key = self.propose()
        commits = self.github.commits

        def seen():
            return [any(r["id"] == key for r in rows) for rows in (
                brain.recall("roof")["results"], brain.recall("fixed", hops=2)["results"],
                brain.search_memories("roof"), brain.list_recent(), brain.connections(source),
                [r for r in store.load().entries.values() if brain.is_current(r, brain.today())])]
        self.assertEqual(seen(), [False] * 6)
        self.assertEqual([s["id"] for s in brain.digest("a")["sources"]], [source])
        self.assertEqual(brain.suggest_links("a")["suggestions"], [])
        self.assertFalse(brain.digest("a")["saved"][0]["confirmed"])
        self.assertEqual(brain.digest("a")["saved"][0]["text"], "Summary of the roof work")
        self.assertEqual(self.propose(), key)
        self.assertEqual(self.github.commits, commits)
        brain.set_status(key, "active")
        self.assertEqual(seen(), [True] * 6)
        self.assertTrue(brain.digest("a")["saved"][0]["confirmed"])
        self.assertEqual([s["id"] for s in brain.digest("a")["sources"]], [source])
        brain.undo(key)
        self.assertEqual(seen(), [False] * 6)
        brain.forget(key)
        self.assertEqual(brain.digest("a")["saved"], [])

    def test_ordinary_drafts_stay_in_recall(self):
        brain.set_status(self.save("roof idea"), "draft")
        self.assertEqual(len(brain.recall("roof")["results"]), 1)

    def test_source_changes_are_reported(self):
        keys = [self.save(f"fact {i}") for i in range(5)]
        key = self.propose()
        changes = lambda: {c["id"]: c["change"] for c in brain.digest("a")["saved"][0]["source_changes"]}
        brain.link(keys[0], keys[1])
        brain.move_task(keys[0], "done")
        self.assertEqual(changes(), {})
        brain.append(keys[1], "more")
        brain.forget(keys[2])
        brain.update(keys[3], project="b")
        brain.set_status(keys[4], "deprecated")
        expected = {keys[1]: "changed", keys[2]: "trashed", keys[3]: "moved", keys[4]: "changed"}
        self.assertEqual(changes(), expected)
        brain.undo(keys[1])
        brain.undo(keys[2])
        self.assertEqual(changes(), {keys[3]: "moved", keys[4]: "changed"})
        brain.set_status(key, "active")
        self.assertIn("sources_changed", brain.review_stale("a")["items"][0]["reasons"])

    def test_source_changed_while_saving(self):
        source = self.save("fact")
        self.github.before_commit = lambda: brain.append(source, "newer")
        with self.assertRaisesRegex(ValueError, "Call digest again"):
            self.propose()

    def test_versions(self):
        self.save("fact", tags=["x"])
        first = self.propose("first")
        self.propose("tagged", tag="x")
        brain.set_status(first, "active")
        second = self.propose("second")
        self.assertEqual([s["id"] for s in brain.digest("a")["saved"]], [second, first])
        self.assertEqual([s["text"] for s in brain.digest("a", "x")["saved"]], ["tagged"])
        brain.set_status(second, "active")
        brain.link(second, first, "supersedes")
        self.assertEqual([s["id"] for s in brain.digest("a")["saved"]], [second])

    def test_largest_digest_fits_the_storage_rules(self):
        rows = [self.save(f"note {i}", tags=["t" * 128]) for i in range(digest.MAX_SOURCES)]
        key = self.propose(tag="t" * 128)
        row = store.load().entries[key]
        self.assertEqual(len(row["links"]), len(rows))
        self.assertIsNone(portability.note_problem(row, {*rows, key}))

    def test_original_format(self):
        self.legacy("one")
        found = brain.digest("a", start="2026-01-01", end="2026-01-03")
        self.assertEqual(len(found["sources"]), 1)
        with self.assertRaisesRegex(ValueError, "migrate"):
            brain.save_digest("a", "sum", found["start"], found["end"], [brain.Source(id=f"{0:032x}", revision=1)])
        with self.assertRaisesRegex(ValueError, "migrate"):
            brain.keep(f"{0:032x}", 1)


class StaleTest(DigestCase):
    def reasons(self, project="a"):
        return {i["text"]: i["reasons"] for i in brain.review_stale(project)["items"]}

    def test_reasons(self):
        past = (date.today() - timedelta(days=1)).isoformat()
        self.save("fresh, for now")
        self.save("plain", days=100)
        self.save("lease", valid_until=past)
        self.save("The office is closed for now", days=40)
        self.save("현재 담당자는 민지다", days=40)
        self.save("old", days=400)
        self.edit(self.save("idea", days=40), status="draft")
        self.edit(self.save("finished", days=400, task=True), task="done")
        self.save("elsewhere", "b", days=400)
        self.assertEqual(self.reasons(), {
            "lease": ["expired"], "The office is closed for now": ["temporary_wording"],
            "현재 담당자는 민지다": ["temporary_wording"], "old": ["unchanged_for_a_year"],
            "idea": ["unconfirmed_draft"]})
        self.assertEqual(brain.review_stale("a", 2)["omitted"], 3)
        self.assertEqual(set(self.reasons("b")), {"elsewhere"})

    def test_keep_update_and_retire(self):
        past = (date.today() - timedelta(days=1)).isoformat()
        keys = [self.save(t, days=400) for t in ("one", "two", "three")]
        lease = self.save("lease", valid_until=past)
        with self.assertRaisesRegex(ValueError, "changed elsewhere"):
            brain.keep(keys[0], 9)
        brain.keep(keys[0], 1)
        brain.update(keys[1], "two, checked")
        brain.set_status(keys[2], "deprecated")
        self.assertNotIn("valid_until", brain.keep(lease, 1))
        self.assertEqual(self.reasons(), {})
        self.assertEqual(brain.history(keys[0])[0]["action"], "keep")
        brain.undo(keys[0])
        with self.assertRaisesRegex(ValueError, "Only a memory in use"):
            brain.keep(keys[2], 2)

    def test_keep_settles_a_digest(self):
        keys = [self.save(f"fact {i}") for i in range(3)]
        key = self.propose()
        with self.assertRaisesRegex(ValueError, "set_status"):
            brain.keep(key, 1)
        brain.set_status(key, "active")
        brain.append(keys[0], "more")
        brain.forget(keys[1])
        item = brain.review_stale("a")["items"][0]
        self.assertEqual({c["change"] for c in item["source_changes"]}, {"changed", "trashed"})
        row = brain.keep(key, item["revision"])
        self.assertEqual({e["target"] for e in row["links"]}, {keys[0], keys[2]})
        self.assertEqual(self.reasons(), {})
        brain.append(keys[0], "again")
        self.assertEqual(brain.review_stale("a")["items"][0]["source_changes"], [dict(id=keys[0], change="changed")])


class SuggestionTest(DigestCase):
    def test_keyword_suggestions(self):
        one = self.save("The API uses PostgreSQL for storage")
        two = self.save("PostgreSQL storage for the API needs backups")
        self.save("The API uses PostgreSQL for storage", "b")
        self.save("Team lunch on Friday")
        commits = self.github.commits
        found = brain.suggest_links("a")
        self.assertEqual((found["mode"], found["compared"], self.github.commits), ("keyword", 3, commits))
        pair, = found["suggestions"]
        self.assertEqual({pair["source"]["id"], pair["target"]["id"]}, {one, two})
        self.assertEqual(pair["shared_words"], ["api", "postgresql", "storage"])
        self.assertTrue(brain.link(pair["source"]["id"], pair["target"]["id"], pair["type"])["created"])
        self.assertEqual(brain.suggest_links("a")["suggestions"], [])
        with self.assertRaises(ValueError):
            brain.suggest_links("")

    def test_semantic_suggestions_are_bounded_and_redacted(self):
        import numpy as np

        with patch.object(store.guard, "check"):
            for i in range(4):
                self.save(f"note {i} {SECRET}")
        with patch.object(brain, "model_state", return_value="ready"), \
                patch.object(brain, "embed", side_effect=lambda texts: np.array([[1.0, 0.0]] * len(texts))):
            found = brain.suggest_links("a", 2)
            self.assertEqual(brain.suggest_links("empty")["suggestions"], [])
        self.assertEqual((found["mode"], len(found["suggestions"])), ("semantic", 2))
        self.assertNotIn("abcd1234", json.dumps(found))


class TransportTest(unittest.IsolatedAsyncioTestCase):
    async def test_tools_are_served(self):
        params = StdioServerParameters(command=sys.executable, args=["brain.py"],
                                       env=dict(PATH=os.environ["PATH"], BRAIN_REPO=""))
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as client:
                await client.initialize()
                tools = {t.name for t in (await client.list_tools()).tools}
                self.assertLessEqual({"digest", "save_digest", "review_stale", "keep", "suggest_links"}, tools)
                result = await client.call_tool("digest", dict(project="a"))
                self.assertIn("BRAIN_REPO", str(result.content))


if __name__ == "__main__":
    unittest.main()
