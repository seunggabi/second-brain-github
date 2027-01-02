import asyncio
import json
import os
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import dashboard
import decisions
import digest
import organize
import reminders
import store
import tasks
import weekly
from tests.test_brain import RepositoryTest


class FilterTest(RepositoryTest):
    def found(self, query):
        return sorted(r["text"] for r in organize.find_memories(query)["results"])

    def test_filters_combine(self):
        # The day of the notes is a local day, as in digest.
        self.day = digest.changed_on(dict(created_at=store.now()))
        brain.remember("red car", project="my app", tags=["Ops"], source="mail")
        brain.remember("red bike", project="my app", tags=["ops", "old"])
        brain.remember("release of notes", project="b")
        brain.remember("the release notes", project="b")
        brain.set_status(brain.remember("red past", project="b")["id"], "deprecated")
        brain.remember("5 tag:x", project=unicodedata.normalize("NFD", "집"))
        for query, expected in {
                'red project:"my app"': ["red bike", "red car"], "red -bike": ["red car"], "TAG:OPS -tag:old": ["red car"],
                "tag:ops tag:old": ["red bike"], "source:MAIL": ["red car"], '"release notes"': ["the release notes"],
                'release -"release notes"': ["release of notes"], "status:deprecated": ["red past"],
                "project:집": ["5 tag:x"], '"tag:x"': ["5 tag:x"], "\\tag:x": ["5 tag:x"],
                f"red after:{self.day}": ["red bike", "red car"], f"red before:{self.day}": [], "tag:ops": ["red bike", "red car"],
                "red after:2999": [], "red before:2999 -source:mail": ["red bike"],
                "-project:b -red": ["5 tag:x"], "project:b project:집 -release": ["5 tag:x"]}.items():
            with self.subTest(query):
                self.assertEqual(self.found(query), expected)

    def test_a_project_left_out_by_a_filter_shows_nowhere(self):
        for text in ("zebra budget", "zebra plan", "zeppelin"):
            brain.remember(text, project="closed", tags=["private"])
        brain.remember("PR = zebra", project="closed", tags=["search-dictionary"])
        brain.remember("zebra garden", project="open")
        for query, expected in {
                "zebra -project:closed": 1, "-project:closed": 1, "zebra project:open": 1, "zebra -budget -project:closed": 1,
                "-garden -project:closed": 0, "-garden project:open": 0, "tag:private -project:closed": 0,
                "-tag:other -project:closed": 1, "zepelin -project:closed": 0, "PR -project:closed": 0,
                "project:closed -project:closed": 0}.items():
            with self.subTest(query):
                result = organize.find_memories(query, expand=True)
                self.assertEqual((result["total"], [r["project"] for r in result["results"]]), (expected, ["open"] * expected))
                self.assertEqual((result["expansions"], result["suggestions"]), ([], []))
                self.assertNotIn("closed", str({k: v for k, v in result.items() if k != "filters"}))

    def test_dictionaries_belong_to_their_project(self):
        for project, text in (("dev", "PR = pull request, merge request\nk8s = cluster\ncluster = kubernetes\nloop = loop, k8s"),
                              ("press", "pr = public relations")):
            brain.remember(text, project=project, tags=["search-dictionary"])
        for project, text in (("dev", "review the pull request"), ("dev", "public relations of dev"), ("dev", "kubernetes"),
                              ("dev", "cluster"), ("dev", "request to pull"), ("press", "public relations plan"),
                              ("press", "pull request of the paper"), ("other", "pull request elsewhere"), ("other", "pr here")):
            brain.remember(text, project=project)

        def found(query, **options):
            return {r["text"] for r in organize.find_memories(query, 50, **options)["results"]
                    if "search-dictionary" not in r.get("tags", [])}
        self.assertEqual(found("PR"), {"review the pull request", "public relations plan", "pr here"})
        self.assertEqual(found("PR review"), {"review the pull request"})
        self.assertEqual(found("PR project:press"), {"public relations plan"})
        self.assertEqual(found("k8s"), {"cluster"})
        self.assertEqual(found("loop"), set())
        for query, options in (("PR", dict(expand=False)), ('"PR"', {})):
            self.assertEqual(found(query, **options), {"pr here"})
            self.assertEqual(organize.find_memories(query, **options)["expansions"], [])
        result = organize.find_memories("PR project:dev")
        self.assertEqual(result["expansions"], [dict(project="dev", word="PR", also=["pull request", "merge request"])])
        self.assertEqual(organize.find_memories("PR")["results"][0]["text"], "pr here")

    def test_parsed_filters_can_be_edited_and_joined(self):
        for query in ('a "b \\" c" -d', 'project:"my app" -tag:"x y"', "\\-x \\tag:y", 'status:Draft after:2026-01',
                      '-"tag:x" a\\b "back\\\\slash"', "http://x.y/z - note:1"):
            with self.subTest(query):
                parts = organize.parse(query)
                again = organize.parse(" ".join(p["text"] for p in parts))
                self.assertEqual([(p["field"], p["value"], p["exclude"]) for p in again],
                                 [(p["field"], p["value"], p["exclude"]) for p in parts])

    def test_malformed_queries_are_refused(self):
        for query in ('"open', '"a"b', '""', "tag:", 'tag:""', "status:wrong", "after:soon", "-after:2026"):
            with self.subTest(query), self.assertRaises(ValueError):
                organize.parse(query)

    def test_a_hidden_digest_stays_hidden(self):
        row = dict(store.new_entry("zebra", "a"), status="draft", source="digest:2026-01-01/2026-01-08:abcd")
        self.github.files[store.entry_path(row["id"])] = store.dump(row)
        self.github.commits += 1
        for query in ("zebra", "status:draft", "source:digest", ""):
            self.assertEqual(organize.find_memories(query)["total"], 0)


class TypoTest(RepositoryTest):
    NOTES = """Deploy the staging server with Terraform before the release
Kubernetes cluster upgrade needs a maintenance window
The PostgreSQL connection pool is limited to twenty clients
Authentication tokens expire after thirty minutes
Dashboard screenshots live in the documentation folder
Rotate the encryption certificate every quarter
Elasticsearch replica settings for the archive
Customer newsletter template uses the summer palette
Quarterly budget review with the accounting department
Reservation for the restaurant near the station
Ticket ABC-1234 covers the login timeout
Ticket ABC-1243 covers the logout button
Server web-prod-01 runs the public site
Release v2.3.1 fixed the export
Contact Johnson about the garden
Contact Marta about the violin
Contact Marla about the piano
배포 전에 데이터베이스 백업을 확인한다
고객 만족도 조사 결과를 정리한다
회의록 작성 방법과 공유 절차
제주도 여행 숙소 예약 완료
자동차 보험 갱신 안내
프로젝트 일정 관리 도구 비교
냉장고 필터 교체 주기""".split("\n")
    TYPOS = """terrafrom terraform kuberentes kubernetes postgrsql postgresql authentcation authentication dashbord dashboard
certficate certificate elasticserach elasticsearch newletter newsletter acounting accounting resturant restaurant
maintenence maintenance documentaion documentation encrpytion encryption reservaton reservation tempalte template
quaterly quarterly screnshots screenshots conection connection 데이타베이스 데이터베이스 프로잭트 프로젝트 회의룩 회의록
냉장거 냉장고""".split()
    SPACING = ("데이터 베이스", "데이터베이스백업", "고객만족도", "회의 록", "제주도여행", "숙소예약", "자동차보험", "일정관리")
    OTHER = """ABC-1236 ABC-1253 ABD-1234 ABC1234 web-prod-03 web-prod-10 v2.3.4 v2.3.11 4f3a9c1 Maria Jensen stationary
replace Martin certify planet expert reverse customs 소화기 제주시 자전거 회의실""".split()

    def setUp(self):
        super().setUp()
        self.rows = [dict(text=text, tags=[]) for text in self.NOTES]

    def offered(self, query):
        return [s["instead"] for s in organize.suggested(organize.parse(query), self.rows)]

    def test_benchmark(self):
        pairs = list(zip(self.TYPOS[::2], self.TYPOS[1::2]))
        right = [typo for typo, word in pairs if self.offered(typo) == [word]]
        self.assertEqual([typo for typo, word in pairs if self.offered(typo) not in ([], [word])], [])
        self.assertGreaterEqual(len(right), 18, right)
        self.assertEqual({q: self.offered(q) for q in self.OTHER if self.offered(q)}, {})
        # These are found as they are, so nothing is offered.
        for query in self.SPACING:
            self.assertTrue(any(organize.exact_match(query)([r["text"]]) for r in self.rows), query)
            self.assertEqual(self.offered(query), [])

    def test_offered_only_when_nothing_was_found_and_never_used(self):
        brain.remember("Terraform state for ABC-1234", project="p")
        found = organize.find_memories("terrafrom project:p -draft")
        self.assertEqual(found["suggestions"], [
            dict(word="terrafrom", instead="terraform", query="terraform project:p -draft")])
        self.assertEqual(organize.find_memories(found["suggestions"][0]["query"])["total"], 1)
        for query in ('"terrafrom"', "ABC-1235", "terraform", "-terrafrom", "terrafrom project:q"):
            self.assertEqual(organize.find_memories(query)["suggestions"], [], query)
        brain.remember("terrafrom is a typo", project="p")
        self.assertEqual(organize.find_memories("terrafrom")["suggestions"], [])


class BulkCase(RepositoryTest):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, HOME=folder.name, USERPROFILE=folder.name)
        env.start()
        self.addCleanup(env.stop)
        self.settings = Path(folder.name, ".second-brain-github", "hooks.json")
        self.settings.parent.mkdir()

    def exclude(self, *names):
        self.settings.write_text(json.dumps(dict(exclude=names)), "utf-8")

    def state(self):
        return {k: (r["text"], r["project"], sorted(r["tags"])) for k, r in store.load().entries.items()}


class ProjectTest(BulkCase):
    def listed(self):
        return {p["project"]: p for p in brain.list_projects()}

    def test_a_merge_says_that_an_excluded_alias_hides_the_target_too(self):
        for project in ("acme", "garden", "other"):
            brain.remember(f"note {project}", project)
        organize.set_project("acme", aliases=["client"], apply=True)
        seen = lambda: {r["project"] for r in organize.permitted(store.load()).values()}
        self.assertNotIn("exclusion_spreads", brain.move_project("acme", "garden"))
        self.exclude("client")
        self.assertEqual(seen(), {"garden", "other"})
        # A new name hides nothing that was seen before, and a merge that hides nothing more says nothing.
        self.assertNotIn("exclusion_spreads", brain.move_project("acme", "fresh"))
        self.assertNotIn("exclusion_spreads", brain.move_project("other", "garden"))
        shown = brain.move_project("acme", "garden")
        self.assertIn("left out too", shown["exclusion_spreads"])
        with patch.object(organize, "excluded", side_effect=ValueError("A folder cannot be read")):
            self.assertIn("unknown whether", brain.move_project("acme", "garden")["exclusion_spreads"])
            self.assertNotIn("exclusion_spreads", brain.move_project("acme", "fresh"))
        # Notes in the trash are hidden anyway.
        gone = brain.remember("old plan", "shed")["id"]
        self.assertIn("exclusion_spreads", brain.move_project("acme", "shed"))
        brain.forget(gone)
        self.assertNotIn("exclusion_spreads", brain.move_project("acme", "shed"))
        # An AI client reads this, so it does not learn the name.
        self.assertNotIn("client", shown["exclusion_spreads"])
        self.assertFalse({"exclusion", "refused"} & set(shown))
        done = brain.move_project("acme", "garden", apply=True)
        self.assertEqual((done["applied"], done["exclusion_spreads"], seen()), (True, shown["exclusion_spreads"], {"other"}))
        self.assertNotIn("exclusion_spreads", brain.move_project("other", "garden"))

    def test_the_id_and_every_old_name_survive_a_rename_and_a_merge(self):
        brain.remember("rent is due", project="home", tags=["capsule:project:home", "capsule-slot:decisions"])
        note = brain.list_recent(project="home")[0]["id"]
        brain.set_status(note, "canonical")
        nfd = unicodedata.normalize("NFD", "우리 집")
        commits, asked = self.github.commits, dict(description="Our flat", aliases=[nfd, "Flat", "Flat "])
        shown = organize.set_project("home", **asked)
        self.assertEqual((shown["before"], shown["after"]["aliases"], self.github.commits), ({}, ["우리 집", "Flat"], commits))
        key = organize.set_project("home", **asked, apply=True)["after"]["id"]
        self.assertFalse(organize.set_project("flat", **asked)["changed"])
        brain.remember("other", project="work")
        organize.set_project("work", "Office", apply=True)

        brain.move_project("home", "nest", apply=True)
        self.assertEqual(self.listed()["nest"], dict(project="nest", memories=2, id=key, description="Our flat",
                                                     aliases=["우리 집", "Flat", "home"], archived=False))
        for name in ("home", nfd, "FLAT", key, "nest"):
            with self.subTest(name):
                self.assertIn("rent", brain.get_prompt_capsule("project", name)["text"])
                self.assertEqual([r["id"] for r in brain.search_memories("rent", name)], [note])
                self.assertEqual(organize.find_memories(f'rent project:"{name}"')["total"], 1)
                self.assertEqual(len(brain.recall("rent", project=name)["results"]), 1)
                self.assertEqual(len(brain.list_recent(project=name)), 2)
        # A new project with the old name is its own project again.
        brain.remember("new start", project="home")
        self.assertEqual([r["text"] for r in brain.list_recent(project="home")], ["new start"])

        brain.move_project("nest", "work", apply=True)
        self.assertEqual(self.listed()["work"]["description"], "Office")
        self.assertEqual(self.listed()["work"]["aliases"], ["우리 집", "Flat", "home", "nest"])
        for name in (key, "nest", "flat"):
            self.assertEqual(len(brain.list_recent(project=name)), 4)
        organize.set_project("work", aliases=["office"], apply=True)
        self.assertEqual(self.listed()["work"]["aliases"], ["office"])
        self.assertEqual(len(brain.list_recent(project=key)), 4)

    def test_a_read_of_an_unknown_project_names_the_known_ones(self):
        brain.remember("Paint the fence", "garden", ["yard"])
        brain.remember("The invoice number", "work")
        organize.set_project("work", aliases=["office"], apply=True)
        brain.forget(brain.remember("Gone", "trashed plan")["id"])
        waiting = brain.save_memory("Wait", "held plan")["id"]
        store.mutate(lambda s: (None, {waiting: digest.hold(s.entries[waiting], "burst")}), owns=store.ANY)
        said = "There is no project '{}'. Known projects: 'garden', 'work'."
        reads = (lambda p: brain.recall("fence", project=p), lambda p: brain.list_recent(project=p), brain.brief, brain.digest,
                 brain.review_stale, brain.review_held, brain.suggest_links, brain.suggest_merges, tasks.blocked_tasks,
                 organize.list_tags, organize.check_links, decisions.list_decisions, decisions.calibration)
        for number, read in enumerate(reads):
            with self.subTest(number):
                for name in ("garden", "office"):
                    read(name)
                for name in ("gardn", "trashed plan"):
                    with self.assertRaises(ValueError) as caught:
                        read(name)
                    self.assertEqual(str(caught.exception), said.format(name))
        # A search says no more about a project with only held notes. The two reads that count or list them do.
        self.assertRaisesRegex(ValueError, "There is no project 'held plan'", brain.recall, "wait", project="held plan")
        self.assertEqual((brain.brief("held plan")["waiting"]["held"], len(brain.review_held("held plan")["items"])), (1, 1))
        self.assertEqual([r["text"] for r in brain.list_recent(project="trashed plan", in_trash=True)], ["Gone"])
        self.assertEqual(brain.list_recent(project="garden", in_trash=True), [])
        # The original tool keeps its answer, and a write still makes a project.
        self.assertEqual(brain.search_memories("fence", "gardn"), [])
        brain.remember("First note", "new plan")

    def test_an_unknown_project_when_there_are_none_or_many(self):
        self.assertRaisesRegex(ValueError, "There is no project 'x'. No project exists yet. Saving a note creates its project.$", brain.recall, "a", project="x")
        rows = [store.new_entry("note", f"p{i:02}") for i in range(32)]
        store.mutate(lambda s: (None, {r["id"]: r for r in rows}))
        self.assertRaisesRegex(ValueError, "'p29' and 2 more, see list_projects.$", brain.recall, "a", project="x")

    def test_a_project_that_the_hooks_leave_out_is_not_named(self):
        for project in ("garden", "secret"):
            brain.remember("Paint the fence", project, ["yard"])
        reads = (organize.list_tags, organize.check_links, tasks.blocked_tasks, brain.brief, brain.digest, brain.review_stale,
                 lambda p: brain.recall("fence", project=p), lambda p: brain.list_recent(project=p), decisions.list_decisions)
        for hidden, said in (({"secret"}, " Known projects: 'garden'."), ({"secret", "garden"}, "")):
            with patch.object(organize, "left_out", return_value=hidden):
                for number, read in enumerate(reads):
                    with self.subTest(number, hidden=hidden):
                        self.assertRaisesRegex(ValueError, f"^There is no project 'gardn'.{said}$", read, "gardn")
                        read("secret")
        with patch.object(organize, "left_out", side_effect=ValueError("not readable")):
            self.assertRaisesRegex(ValueError, "^There is no project 'gardn'.$", brain.brief, "gardn")

    def test_aliases_that_could_mean_two_projects(self):
        for name in ("App", "app", "b"):
            brain.remember("note of " + name, project=name)
        organize.set_project("App", aliases=["shared"], apply=True)
        self.assertEqual([r["text"] for r in brain.list_recent(project="app")], ["note of app"])
        brain.forget(brain.remember("Gone", "trashed plan")["id"])
        for alias in ("b", "SHARED", "a" * 32, "trashed plan"):
            with self.subTest(alias), self.assertRaisesRegex(ValueError, "already"):
                organize.set_project("app", aliases=[alias])
        # A project that already has the name of a trashed one as an alias can still be saved.
        brain.remember("late", project="app", tags=["project-alias:trashed plan"])
        organize.set_project("app", "About it", aliases=["trashed plan"], apply=True)
        # Another computer or an import can still bring the same alias.
        brain.remember("late", project="b", tags=["project-alias:Shared"])
        with self.assertRaisesRegex(ValueError, "More than one"):
            brain.recall("note", project="shared")
        self.assertEqual(len(brain.recall("note", project="App")["results"]), 1)

    def test_a_note_in_several_projects(self):
        note, other = brain.remember("shared plan", project="a")["id"], brain.remember("plan of b", project="b")["id"]
        trashed = brain.remember("old plan", project="a")["id"]
        with self.assertRaisesRegex(ValueError, "exists"):
            organize.bulk_edit([note], add_projects=["bb"])
        done = organize.bulk_edit([note, trashed], add_projects=["b"], apply=True)
        self.assertEqual(done["notes"][0]["added"], ["in-project:b"])
        self.assertEqual({p: v["memories"] for p, v in self.listed().items()}, dict(a=2, b=3))
        self.assertEqual({r["id"] for r in brain.search_memories("plan", "b")}, {note, other, trashed})
        self.assertEqual(organize.find_memories("plan -project:b")["total"], 0)
        brain.forget(trashed)
        report = brain.move_project("b", "c")
        self.assertEqual((report["notes"], report["notes_added_from_other_projects"]), (3, 2))
        self.assertEqual(brain.move_project("b", "c", apply=True)["notes"], 3)
        brain.undo(trashed)
        self.assertEqual({r["id"] for r in brain.search_memories("plan", "c")}, {note, other, trashed})
        self.assertNotIn("b", self.listed())
        brain.move_project("c", "a", apply=True)
        self.assertEqual(self.listed()["a"], dict(project="a", memories=3))
        self.assertNotIn("in-project", json.dumps([r["tags"] for r in store.load().entries.values()]))

    def test_an_excluded_project_hides_its_notes_everywhere_in_a_change(self):
        note = brain.remember("private plan", project="a")["id"]
        brain.remember("x", project="closed")
        brain.update(note, tags=["in-project:closed", "t"])
        organize.set_project("closed", aliases=["shut"], apply=True)
        self.exclude("closed")
        self.assertEqual(organize.list_tags(), [])
        for change in (lambda: organize.bulk_edit([note], ["u"]), lambda: organize.set_project("closed", "d"),
                       lambda: organize.set_project("shut", "d")):
            with self.assertRaisesRegex(ValueError, "not found"):
                change()
        mine = brain.remember("mine", project="b")["id"]
        for name in ("closed", "shut"):
            with self.assertRaisesRegex(ValueError, "cannot be moved"):
                organize.bulk_edit([mine], add_projects=[name])

    def test_an_archived_project_is_read_only_by_name(self):
        old = brain.remember("lease plan", project="old", when=brain.today())["id"]
        both = brain.remember("shared plan", project="old")["id"]
        brain.remember("new plan", project="new")
        organize.bulk_edit([both], add_projects=["new"], apply=True)
        links = brain.link(both, old)
        self.assertTrue(links["created"])
        organize.set_project("old", archived=True, apply=True)
        for found in (lambda p: brain.search_memories("plan", p), lambda p: brain.recall("plan", project=p)["results"],
                      lambda p: organize.find_memories("plan" + (p and " project:old"))["results"]):
            self.assertEqual({r["text"] for r in found("")}, {"new plan", "shared plan"})
            self.assertEqual({r["text"] for r in found("old")}, {"lease plan", "shared plan"})
        self.assertEqual((brain.brief()["upcoming"], reminders.due_notes()), ([], []))
        self.assertEqual(len(brain.brief("old")["upcoming"]), 1)
        self.assertEqual([n["id"] for n in brain.connections(both)], [old])
        self.assertTrue(self.listed()["old"]["archived"])
        self.assertTrue(brain.move_project("new", "old")["target_archived"])
        organize.set_project("old", archived=False, apply=True)
        self.assertEqual(len(brain.search_memories("plan")), 3)


class BulkEditTest(BulkCase):
    def test_edit_is_one_commit_and_can_be_undone(self):
        a, b, c = (brain.remember(t, project="p", tags=["x"])["id"] for t in ("one", "two", "three"))
        before, commits = self.state(), self.github.commits
        shown = organize.bulk_edit([a, b, a], ["new"], ["x"], "q")
        self.assertEqual((shown["count"], shown["applied"], self.github.commits), (2, False, commits))
        self.assertEqual(shown["notes"][0], dict(id=a, title="one", project="p", new_project="q", added=["new"],
                                                 removed=["x"]))
        done = organize.bulk_edit([a, b], ["new"], ["x"], "q", apply=True)
        self.assertEqual(self.github.commits, commits + 1)
        self.assertEqual(self.state(), {a: ("one", "q", ["new"]), b: ("two", "q", ["new"]), c: before[c]})
        self.assertEqual(organize.bulk_edit([a, b], ["new"], ["x"], "q", apply=True)["count"], 0)
        self.assertEqual(self.github.commits, commits + 1)
        brain.append(b, "later")
        self.assertEqual(organize.undo_bulk(done["group"])["kept"], [b])
        organize.undo_bulk(done["group"], apply=True)
        self.assertEqual(self.state()[a], before[a])
        self.assertEqual(self.state()[b][1:], ("q", ["new"]))
        self.assertEqual(self.state()[c], before[c])
        with self.assertRaisesRegex(ValueError, "no such"):
            organize.undo_bulk("2026-01-01")

    def test_undo_restores_every_kind_of_note(self):
        def rows():
            return {k: {a: b for a, b in r.items() if a not in ("history", "revision", "updated_at")}
                    for k, r in store.load().entries.items()}
        rule = decisions.add_standing_instruction("Always use tabs", "p")["id"]
        capsule = brain.remember("cap", project="p", tags=["capsule:project:p"])["id"]
        note = brain.remember("source", project="p", tags=["x"])["id"]
        found = brain.digest("p")
        summary = brain.save_digest("p", "sum", found["start"], found["end"], [brain.Source(id=note, revision=1)])["id"]
        brain.set_status(summary, "active")
        before, commits = rows(), self.github.commits
        self.assertEqual(organize.bulk_edit([rule, summary, note], project="q")["cannot_move"], [rule, summary])
        self.assertEqual(organize.bulk_edit([capsule, note], project="q")["capsule_tag_stays"], [capsule])
        self.assertEqual([organize.bulk_edit([note], **change)["digests_hidden"]
                          for change in (dict(project="q"), dict(add_tags=["t"]))], [1, 0])
        self.exclude("p")
        with self.assertRaisesRegex(ValueError, "not found"):
            organize.bulk_edit([note], project="q")
        self.exclude()
        self.assertNotIn("capsule_tag_stays", organize.bulk_edit([capsule, note], ["t"]))
        with self.assertRaisesRegex(ValueError, "cannot be moved"):
            organize.bulk_edit([rule, note], project="q", apply=True)
        self.assertEqual(self.github.commits, commits)
        for ids, change in (([capsule, note], dict(project="q")), ([rule, capsule, note, summary], dict(add_tags=["t"]))):
            done = organize.bulk_edit(ids, apply=True, **change)
            self.assertNotEqual(rows(), before)
            organize.undo_bulk(done["group"], apply=True)
            self.assertEqual(rows(), before)
        done = organize.rename_tag("x", "y", apply=True)
        organize.undo_bulk(done["group"], apply=True)
        self.assertEqual(rows(), before)

    def test_nothing_changes_when_one_note_cannot(self):
        a, b = brain.remember("same", project="p")["id"], brain.remember("same", project="r")["id"]
        c = brain.remember("fine", project="p")["id"]
        commits = self.github.commits
        # Neither is in the new project yet: they collide with each other.
        self.assertEqual(organize.bulk_edit([a, b, c], project="q")["conflicts"], [dict(id=b, same_text_as=a)])
        for arguments, problem in (((([a, b, c]), None, None, "q"), "same text"), (([a, "0" * 32], ["t"]), "not found"),
                                   (([], ["t"]), "at least one"), (([a],), "Nothing"), (([a], ["t"], ["t"]), "at once"),
                                   (([a], ["capsule:core"]), "special"), (([a], None, ["Standing"]), "special"),
                                   (([a], None, ["auto-capture"]), "special")):
            with self.subTest(problem), self.assertRaisesRegex(ValueError, problem):
                organize.bulk_edit(*arguments, apply=True)
        self.assertEqual(self.github.commits, commits)

    def test_excluded_projects_are_never_mentioned(self):
        a, hidden = brain.remember("one", project="open")["id"], brain.remember("private text", project="closed")["id"]
        self.exclude("closed")
        errors = []
        for key in (hidden, "0" * 32):
            with self.assertRaises(ValueError) as caught:
                organize.bulk_edit([a, key], ["t"], apply=True)
            errors.append(str(caught.exception).replace(key, "ID"))
        self.assertEqual(*errors)
        with self.assertRaisesRegex(ValueError, "cannot be moved"):
            organize.bulk_edit([a], project="closed")
        self.settings.write_text("{", "utf-8")
        with self.assertRaisesRegex(ValueError, "cannot be read"):
            organize.bulk_edit([a], ["t"])

    def test_a_hidden_digest_cannot_be_selected(self):
        row = dict(store.new_entry("zebra", "a"), status="draft", source="digest:2026-01-01/2026-01-08:abcd")
        self.github.files[store.entry_path(row["id"])] = store.dump(row)
        self.github.commits += 1
        with self.assertRaisesRegex(ValueError, "not found"):
            organize.bulk_edit([row["id"]], ["t"])

    def test_a_concurrent_edit_is_kept(self):
        a = brain.remember("one", project="p")["id"]
        self.github.before_commit = lambda: brain.append(a, "meanwhile")
        organize.bulk_edit([a], ["t"], apply=True)
        self.assertIn("meanwhile", self.state()[a][0])
        self.assertEqual(self.state()[a][2], ["t"])


class TagTest(BulkCase):
    def test_list_shows_counts_and_spellings(self):
        nfd = unicodedata.normalize("NFD", "여행")
        for text, tags in (("a", ["Front End"]), ("b", ["front-end", "standing"]), ("c", ["front-end", "여행"]), ("d", [nfd])):
            brain.remember(text, project="p", tags=tags)
        brain.remember("e", project="closed", tags=["private", "front_end"])
        brain.remember("f", project="p", tags=["capsule:project:closed"])
        self.exclude("closed")
        found = {t["tag"]: (t["memories"], t["variants"]) for t in organize.list_tags()}
        self.assertEqual(found, {"Front End": (1, ["front-end"]), "front-end": (2, ["Front End"]),
                                 "여행": (1, [nfd]), nfd: (1, ["여행"])})

    def test_merge_is_previewed_repeatable_and_undone(self):
        a, b, c = (brain.remember(t, project="p", tags=tags)["id"] for t, tags in (
            ("a", ["Ops", "z"]), ("b", ["Ops", "ops"]), ("c", ["ops"])))
        trashed = brain.remember("d", project="p", tags=["Ops"])["id"]
        brain.forget(trashed)
        hidden = brain.remember("private", project="closed", tags=["Ops"])["id"]
        self.exclude("closed")
        before, commits = self.state(), self.github.commits
        shown = organize.rename_tag("Ops", "ops")
        self.assertEqual({k: shown[k] for k in ("count", "target_in_use", "has_both", "in_trash")},
                         dict(count=2, target_in_use=2, has_both=1, in_trash=1))
        self.assertNotIn(hidden, str(shown))
        self.assertNotIn("closed", str(shown))
        self.assertEqual(self.github.commits, commits)
        done = organize.rename_tag("Ops", "ops", apply=True)
        self.assertEqual(self.state(), {**before, a: ("a", "p", ["ops", "z"]), b: ("b", "p", ["ops"])})
        self.assertEqual(organize.rename_tag("Ops", "ops", apply=True)["count"], 0)
        self.assertEqual(self.github.commits, commits + 1)
        organize.undo_bulk(done["group"], apply=True)
        self.assertEqual(self.state(), before)

    def test_forms_of_unicode_are_one_tag_and_reserved_tags_stay(self):
        nfd = unicodedata.normalize("NFD", "여행")
        key = brain.remember("a", project="p", tags=[nfd])["id"]
        organize.rename_tag("여행", "여행", apply=True)
        self.assertEqual(self.state()[key][2], ["여행"])
        for source, target in (("capsule:core", "x"), ("x", "Capsule-Slot:identity"), ("standing", "x")):
            with self.assertRaisesRegex(ValueError, "special"):
                organize.rename_tag(source, target)


class LinkTest(BulkCase):
    def test_orphans_and_broken_links(self):
        def note(text, project="p", **more):
            return brain.remember(text, project=project, **more)["id"]
        alone, a, b = note("alone"), note("cycle a"), note("cycle b")
        brain.link(a, b)
        brain.link(b, a)
        plan, gone, again = note("points on"), note("Budget\nold"), note("Budget\nnew")
        brain.link(plan, gone)
        brain.link(again, a)
        brain.forget(gone)
        closed = note("private title", "closed")
        source = note("points in")
        brain.link(source, closed)
        row = store.load().entries[source]
        missing = dict(row, links=[*row["links"], dict(target="f" * 32, type="relates_to")])
        self.github.files[store.entry_path(source)] = store.dump(missing)
        self.github.commits += 1
        commits = self.github.commits
        self.exclude("closed")
        found = organize.check_links()
        self.assertEqual([r["id"] for r in found["unlinked"]], [alone])
        broken = {r["target"]: (r["reason"], [t["id"] for t in r["possible_targets"]]) for r in found["broken_links"]}
        self.assertEqual(broken, {gone: ("in the trash", [again]), closed: ("unavailable", []), "f" * 32: ("unavailable", [])})
        self.assertNotIn("private", str(found))
        self.assertNotIn("closed", str(found))
        self.assertEqual(self.github.commits, commits)

    def test_names_in_the_text(self):
        def note(text, project="p", **more):
            return brain._save(text, project, **more)["id"]
        target = note("body", source="obsidian/Sub/여행 Plan.md")
        note("여행 plan\nother project", "q")
        text = "see [[여행 plan#Day 1|the plan]] and [[Nowhere]] ![[pic.png]] `[[code]]`\n```\n[[ -f x ]]\n```"
        row = note(text)
        names = {r["name"]: [t["id"] for t in r["possible_targets"]] for r in organize.check_links()["unlinked_names"]}
        self.assertEqual(names, {"여행 plan": [target], "Nowhere": []})
        brain.link(row, target)
        self.assertEqual([r["name"] for r in organize.check_links("p")["unlinked_names"]], ["Nowhere"])


class UnreadableDateTest(BulkCase):
    READ = dict(
        recall=[dict(query="tea"), dict(query="tea", after="2020"), dict(query="tea", hops=2, before="2999")],
        search_memories=[{}, dict(query="tea")], find_memories=[dict(query="tea"), dict(query="tea after:2020 before:2999")],
        list_recent=[{}, dict(after="2020"), dict(before="2999")], brief=[{}, dict(project="p")], digest=[dict(project="p")],
        review_stale=[{}, dict(project="p")], suggest_links=[dict(project="p")], suggest_merges=[dict(project="p")],
        review_held=[{}], list_projects=[{}], list_tags=[{}], check_links=[{}], get_prompt_capsule=[dict(kind="core")],
        list_decisions=[{}], calibration=[{}], standing_instructions=[dict(project="p", prompt="tea")], blocked_tasks=[{}], issue_work=[dict(repo="a/b", number=5)],
        get=[None], history=[None], connections=[None], explore_memory=[None, dict(project="p")])

    def test_one_note_without_a_readable_date_stops_no_read(self):
        good = brain.remember("good tea", project="p")["id"]
        old = brain.remember("old tea", project="p")["id"]
        self.age(old, created_at="2020-06-01T00:00:00+00:00", updated_at="2020-06-01T00:00:00+00:00")
        for value in ("yesterday", "", "0001-01-01T00:00:00", "2026-13-45T00:00:00+00:00"):
            for field in ("created_at", "updated_at"):
                bad = brain.remember(f"bad tea {value} {field}", project="p", task=True)["id"]
                self.age(bad, **{field: value})
                for name, calls in self.READ.items():
                    for given in calls:
                        with self.subTest(value=value, field=field, tool=name, given=given):
                            found = asyncio.run(brain.server.call_tool(name, dict(id=bad) if given is None else given))
                            self.assertFalse(getattr(found, "isError", False))
                # Without a range the note is still found. A range leaves it out if the day it was made is unknown.
                known = field == "updated_at"
                for reads in (lambda **r: brain.recall("tea", topK=50, **r)["results"], lambda **r: brain.list_recent(50, **r),
                              lambda after="": organize.find_memories("tea" + " after:" * bool(after) + after, 50)["results"]):
                    self.assertIn(bad, [r["id"] for r in reads()])
                    self.assertEqual({good, bad} & {r["id"] for r in reads(after="2020")}, {good, bad} if known else {good})
                # Its age is unknown, and the other notes are still judged.
                self.assertEqual([r["id"] for r in brain.brief()["waiting"]["stale"]["first"]], [old])
                self.assertEqual([r["id"] for r in brain.review_stale()["items"]], [old])
                # An empty updated_at means that the note never changed, so the day it was made counts.
                self.assertEqual({r["id"] for r in brain.digest("p")["sources"]}, {good, bad} if known and not value else {good})
                self.github.files.pop(store.entry_path(bad))
                self.github.commits += 1

    def test_one_note_without_a_readable_date_stops_no_write_and_no_screen(self):
        old = brain.remember("old tea", project="p")["id"]
        self.age(old, created_at="2020-06-01T00:00:00+00:00")
        for value in ("yesterday", "", "0001-01-01T00:00:00", "2026-13-45T00:00:00+00:00"):
            for field in ("created_at", "updated_at"):
                # A time of the last change would hide the damaged time of creation.
                name, damage = f"{value} {field}", {"updated_at": None, field: value}
                bad = brain.remember(f"bad tea {name}, call tomorrow", project="p", when=brain.today(), task=True)["id"]
                plain = brain.remember(f"plain tea {name}, call tomorrow", project="p")["id"]
                self.age(bad, **damage)
                self.age(plain, **damage)
                for tool, given in dict(remember=dict(content=f"new {name}", project="p"), save_memory=dict(text=f"saved {name}", project="p"),
                                        append=dict(id=plain, addition="more"), update=dict(id=bad, tags=["t"])).items():
                    with self.subTest(value=value, field=field, tool=tool):
                        self.age(bad, **damage)
                        found = asyncio.run(brain.server.call_tool(tool, given))
                        self.assertFalse(getattr(found, "isError", False))
                self.age(bad, **damage)
                self.age(plain, **damage)
                with self.subTest(value=value, field=field), tempfile.TemporaryDirectory() as folder, \
                        patch.object(reminders, "notify") as notify:
                    shown = dashboard.load(dict(query="", mode="keyword", tag="", project=""))
                    self.assertLessEqual({bad, plain, old}, {r["id"] for r in shown["rows"]})
                    self.assertEqual([dashboard.detail(k)["note"]["id"] for k in (bad, plain)], [bad, plain])
                    self.assertTrue(weekly.week(store.load(), "")["recent"])
                    path = Path(folder, "tasks.ics")
                    tasks.export_calendar(path)
                    self.assertEqual(1, path.read_bytes().count(b"DTSTAMP:2"))
                    self.assertGreaterEqual(reminders.remind(), 1)
                    store.cache_path(store.repository()).with_suffix(".weekly").unlink(missing_ok=True)
                    self.assertGreaterEqual(reminders.remind_weekly(), 1)
                    self.assertEqual(notify.call_count, 2)
                for key in (bad, plain):
                    self.github.files.pop(store.entry_path(key))
                self.github.commits += 1

    def age(self, key, **fields):
        path = store.entry_path(key)
        self.github.files[path] = store.dump({**json.loads(self.github.files[path]), **fields})
        self.github.commits += 1


if __name__ == "__main__":
    unittest.main()
