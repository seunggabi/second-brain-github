import contextlib
import hashlib
import html
import http.client
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import tomllib
import urllib.error
import urllib.request
from collections import Counter
from datetime import date, timedelta, timezone
from pathlib import Path
from typing import get_args

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

import brain
import dates
import decisions
import excluded
import feedback
import hook
import jobs
import limits
import links as proposed_links
import operations
import organize
import outbox
import overview
import phone
import portability
import proposals
import push
import search_text
import storage
import store
import tasks
import trash
import webpage
import weekly
import preferences
import projects as whole_projects

HOST = "127.0.0.1"
PORT = int(os.environ.get("BRAIN_PORT") or 8765)
ADDRESS = f"{HOST}:{PORT}"
PAGE = Path(__file__).parent / "index.html"
# Setup copies the files of the root beside the program. In the source they are one folder up.
ROOT = PAGE.parent if PAGE.with_name("pyproject.toml").exists() else PAGE.parents[1]
MODES = ("hybrid", "semantic", "keyword")
STATUSES = brain.digests.STATUSES
# Any local account can reach the port and forge Host and Origin, so requests also carry this per-run secret.
TOKEN = secrets.token_urlsafe(32)
# The largest real request is an edit in the original format: a 950 KB note sent twice.
BODY_LIMIT = 2 * 1024 * 1024
# What the page sets anew for each try of the same change.
PER_TRY = ("operation", "again", "not_secret")
# The keys of changes that are being written now.
RUNNING, LOCK = set(), threading.Lock()
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
RELEASE = "https://api.github.com/repos/seunggabi/second-brain-github/releases/latest"
# The file is chosen from this table, never named after what a cookie says.
LANGUAGES = {"ko": "korean.json", "es": "spanish.json"}


def whats_new():
    """Return the first line under the heading of this version in CHANGELOG.md, or "" when there is none."""
    try:
        section = (ROOT / "CHANGELOG.md").read_text("utf-8").split(f"\n## [{VERSION}]", 1)[1].split("\n## ", 1)[0]
    except (OSError, ValueError, IndexError):
        return ""
    return next((line.strip().lstrip("- ").replace("**", "") for line in section.splitlines()[1:]
                 if line.strip() and not line.startswith("#")), "")


def translated(page, language):
    """Return the page in the language. Only its source changes, never a note, and what the file does not list stays English."""
    if language not in LANGUAGES:
        return page
    name = LANGUAGES[language]
    try:
        words = json.loads(PAGE.with_name(name).read_text("utf-8"))
        said = "const SAID = " + json.dumps(dict(words["server"]), ensure_ascii=False)
        # Longest first, so that a sentence wins over a word at its start.
        listed = "|".join(map(re.escape, sorted(words["page"], key=len, reverse=True)))
        return re.sub(listed, lambda found: words["page"][found[0]], page).replace("const SAID = {}", said) if listed else page
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
        # Without its words the page still has to open, or nobody could change the language back.
        logging.getLogger(__name__).warning("%s cannot be used, so the page is in English: %s", name, type(error).__name__)
        return page


def asked(header):
    """Return the language of the page that an Accept-Language header wants most, or "en"."""
    # Browsers send far less, so a longer header is not read at all.
    if len(header) > 1000:
        return "en"
    best, most = "en", 0
    for part in header.split(","):
        tag, _, weight = part.partition(";")
        language = tag.strip().lower().split("-")[0]
        name, _, value = weight.partition("=")
        try:
            weight = float(value) if name.strip().lower() == "q" else 1
        except ValueError:
            continue
        # Of two with the same weight the first wins.
        if language in ("en", *LANGUAGES) and most < weight <= 1:
            best, most = language, weight
    return best


# /clip is the small page that the bookmark opens, and /push.js shows the push messages.
BESIDE = {"/clip": "clip.html", "/push.js": "push_worker.js"}


async def index(request):
    name = BESIDE.get(request.url.path, PAGE.name)
    page = PAGE.with_name(name).read_text("utf-8")
    # A chosen language stays. Without one the browser says which to use.
    chosen = request.cookies.get("brain_lang")
    page = translated(page, chosen if chosen in ("en", *LANGUAGES) else asked(request.headers.get("accept-language", "")))
    page = page.replace("__NEW__", html.escape(whats_new())).replace("__MIGRATE__", html.escape(store.MIGRATE)).replace("__VERSION__", html.escape(VERSION))
    return HTMLResponse(page.replace("__NONCE__", request.state.nonce), media_type="text/javascript" if name.endswith(".js") else None)


def known(value, allowed):
    # MCP checks these choices for its clients, but direct calls into brain.py skip that.
    if value not in allowed:
        raise ValueError("Unknown choice.")
    return value


def about(snapshot, notes):
    """Return {project: count, description, aliases, archived}. A note in several projects counts in each."""
    known_ones, counts = brain.about_projects(snapshot), Counter(p for r in notes for p in brain.projects_of(r))
    return {name: dict(brain.project_view(known_ones.get(name)), memories=n) for name, n in counts.items()}


def held(snapshot, project):
    """List the notes that wait for a decision, with their whole text, because the user must read it before releasing it."""
    rows = [r for r in brain.digests.waiting(snapshot) if brain.in_project(r, project)]
    return [dict(id=r["id"], revision=r["revision"], text=r["text"], project=r["project"], created_at=r["created_at"],
                 **brain.digests.held_view(r), earlier=[dict(revision=b["revision"], text=b["text"]) for b in brain.digests.earlier_orders(r)])
            for r in sorted(rows, key=lambda r: r["created_at"])]


def accept_links(pairs):
    made = proposed_links.accept([(p["source"], p["target"]) for p in pairs], True)
    return dict(made, changed=made["applied"])


def ai_changes(snapshot, project):
    """Add the held notes to the changes of AI tools, because the user can release them there."""
    return overview.changes(snapshot, project, [r["id"] for r in brain.digests.waiting(snapshot) if brain.in_project(r, project)], True)


def settle_held(data):
    brain.settle_held([brain.Source(id=data["id"], revision=data["revision"])], known(data["how"], ("release", "reject")))
    return dict(id=data["id"], revision=data["revision"] + 1)


def due_text(data, row=None):
    """Return the due date of a form with its time. A page that was opened before an update sends no time."""
    clock, _, place = (data.get("due_time") or "").partition(" ")
    if not clock:
        return data["due"]
    if not data["due"]:
        raise ValueError("A time needs a due date.")
    # Without a zone in the note this computer names it. A browser can use an old name that other systems do not have.
    if not tasks.is_clock((row or {}).get("due_time")) and jobs.zone_name()[0] not in "+-":
        place = ""
    return f"{data['due']}T{clock} {place}"


def written(data):
    """Return when a draft that this browser kept was written, or "" for one of today. A time that cannot be true counts as today."""
    at = brain.read_time(data.get("written"))
    return at.astimezone(timezone.utc).isoformat() if at and brain.digests.FIRST_DAY <= at.date().isoformat() < brain.today() else ""


def save(data):
    """Save what the user typed. Only automatic notes are held for review, so this is not brain.remember.

    task: a state of the board, or true for the first one. written: for a kept draft, see written.
    """
    since = written(data)
    text, project = brain.clean(data["text"], data["project"])
    task = known(data["task"], brain.TASKS) if isinstance(data["task"], str) else "todo" if data["task"] else None
    due = due_text(data) or None
    sure = dates.certain(text, brain.today(), weekly.local_day(since)) if not due and task != "done" and dates.sets_due() else None
    return dict(brain._save(text, project, sure=sure, written=since, tags=brain.clean_tags(data["tags"]), due=due, task=task), project=project)


def named_dates(snapshot, row):
    """Return the days that the text names, if the note could still get a due date."""
    if snapshot.format == 1 or row.get("due") or row.get("task") == "done" or row["status"] == "deprecated" or brain.digests.is_digest(row):
        return []
    return dates.proposed(row["text"], weekly.local_day(row["created_at"]), brain.today())


def receipt(key):
    """Say how a note was stored, and which other note of its project is most like it."""
    snapshot = store.load()
    row = brain.pick(snapshot, key)
    made = bool(row["history"]) and row["history"][-1]["action"] == brain.DATED
    out = dict(note=brain.view(row), dates=named_dates(snapshot, row), date_set=made)
    if made and (clock := dates.CLOCK.search(row["text"])):
        out["time_not_set"] = clock[0].strip()
    near = [snapshot.entries[pair["source" if pair["target"]["id"] == key else "target"]["id"]]
            for pair in brain.digests.suggest(snapshot, row["project"], 5, near=key)[0]]
    try:
        near = list(filter(overview.may_show(snapshot), near))
    except ValueError:  # Settings of the hooks that cannot be read do not say what to leave out.
        near = []
    if near:
        out["similar"] = dict(id=near[0]["id"], **brain.glimpse(near[0]))
    return out


def review(snapshot, on, project, numbers=None):
    """List automatic drafts, then notes that may be out of date. The rules are those of review_stale."""
    if snapshot.format == 1:
        return []
    stale = {r["id"]: reasons for r, reasons in brain.digests.stale(snapshot, "", on, numbers=numbers)}
    draft = lambda r: r["status"] == "draft" and "auto-capture" in r["tags"]
    rows = [r for r in brain.live(snapshot) if draft(r) or r["id"] in stale]
    # A changed source takes a confirmed digest out of recall, and only the user can say whether it still holds.
    rows += [r for r in brain.digests.kept(snapshot) if "sources_changed" in stale.get(r["id"], [])
             and not brain.digests.text_withheld(snapshot, r)]
    rows = overview.in_view(snapshot, rows, project)
    rows.sort(key=lambda r: (not draft(r), r.get("updated_at") or r["created_at"]))
    return [dict(brain.view(tasks.current(r)), reasons=stale.get(r["id"], [])) for r in rows]


def narrow(snapshot, notes, query):
    """Apply the filters in a query. Returns (notes, the words to look for, the parts of the query, what is wrong)."""
    try:
        parts = organize.parse(query)
    except ValueError as error:
        return [], "", [], str(error)
    if all(p["field"] == "text" and not p["exclude"] for p in parts):
        return notes, query, parts, ""
    # As in organize.find_memories.
    words = " ".join('"' + p["value"].replace('"', " ") + '"' if p["phrase"] else p["value"].replace('"', " ")
                     for p in parts if p["field"] == "text" and not p["exclude"])
    try:
        named = [dict(p, value=brain.named_project(snapshot, p["value"])) if p["field"] == "project" else p for p in parts]
    except ValueError as error:
        return [], "", parts, str(error)
    return list(filter(organize.matcher(named), notes)), words, parts, ""


def rename_tag(data):
    """Rename or merge a tag, and name the saved searches of the page that look for the old one."""
    wanted, using = organize.fold(data["source"]), []
    for search in data["searches"]:
        try:
            parts = organize.parse(search.get("query", ""))
        except ValueError:
            parts = []
        if wanted in [organize.fold(v) for v in (search.get("tag", ""), *(p["value"] for p in parts if p["field"] == "tag"))]:
            using.append(search["name"])
    return dict(organize.rename_tag(data["source"], data["target"], "", data.get("apply") is True), searches=using)


# The first batch of the list. A quote takes the model about a millisecond, and a library can hold many long notes.
QUOTED = 30


def quoted(row, query, size, least):
    """Quote the place of a long note that matched, when the start of the note, which the list shows, does not hold it."""
    quote = brain.evidence(row, query, False, size, least)["snippet"] if "part" in row else ""
    return dict(quote=quote) if quote and quote not in " ".join(row["text"][:400].split()) else {}


def waits(snapshot, row):
    """Return the tasks that this one waits for, and whether each still holds it up. The rules are those of blocked_tasks."""
    found = [snapshot.entries.get(key) for key in tasks.prerequisites(row)]
    return [dict(id=r["id"], **brain.glimpse(r), open=tasks.is_open(r)) for r in found if r and not r.get("deleted_at")]


def searched(rows, query, project, mode, **more):
    """Return the notes, the mode that was used, and whether the model is broken."""
    try:
        return *brain.search(rows, query, project, mode, **more), False
    except Exception:
        # A damaged or unloadable model must not take exact word search down with it.
        return *brain.search(rows, query, project, "keyword", **more), True


# What the list leaves out. A decision with an outcome is no finished task here.
LEAVES_OUT = dict(no_tasks=lambda r: brain.digests.kind_of(r) == "task",
                  no_done=lambda r: brain.digests.kind_of(r) == "task" and r["task"] == "done")


def load(data):
    """Return everything the page shows from one read of the repository."""
    snapshot, on, kept = store.load(), brain.today(), trash.days()
    # The list of proposals is asked for right after this and would read all notes once more.
    with contextlib.suppress(ValueError):
        proposals.on() and proposals.equal_notes(snapshot)
    notes = brain.stored(snapshot)
    query, mode, tag = data["query"], known(data["mode"], MODES), data["tag"]
    # A page that was opened before an update sends no kind.
    kind = known(data.get("kind") or None, (None, *get_args(brain.KINDS), *LEAVES_OUT))
    fits = (lambda r: not LEAVES_OUT[kind](r)) if kind in LEAVES_OUT else lambda r: brain.of_kind(r, kind)
    wanted, query, parts, wrong = narrow(
        snapshot, [r for r in notes if (not tag or tag in r["tags"]) and fits(r)], query)
    # As in organize.find_memories: an archived project shows only when it is named.
    shown = brain.unarchived(snapshot, notes)
    if not data["project"] and not any(p["field"] == "project" and not p["exclude"] for p in parts):
        wanted = brain.unarchived(snapshot, wanted)
    rows, used, broken = searched(wanted, query, data["project"], mode, explain=data.get("explain") is True)
    rows = feedback.ranked(query, rows)
    deleted = [r for r in snapshot.entries.values() if r.get("deleted_at")]
    decided = decisions.decisions(data.get("decision_project", ""), snapshot)
    current = [r for r in overview.in_view(snapshot, brain.live(snapshot), data["project"]) if brain.is_current(r, on)]
    # A day that starts after midnight still shows the events of the date before.
    before = (date.fromisoformat(on) - timedelta(days=1)).isoformat()
    earlier = [e for e in (tasks.upcoming(r, before) for r in current if r.get("task") != "done")
               if brain.is_event(e) and tasks.day_here(e) == before]
    numbers = brain.choices.numbers()
    size, least = brain.snippet_length(numbers), brain.least_needed()
    return dict(
        decisions={state: decisions.in_state(decided, state) for state in ("open", "resolved")},
        calibration=decisions.calibrate(decided, snapshot),
        # The page keeps drafts, searches and templates in the browser under this name. Without one it keeps none.
        account=os.environ.get("BRAIN_GH_USER", ""), repo=snapshot.repo, format=snapshot.format, total=len(shown), today=on,
        projects=sorted({p for r in notes for p in brain.projects_of(r)}), about=about(snapshot, notes), held=held(snapshot, data["project"]), tags=sorted({t for r in notes for t in r["tags"]}),
        filters=parts, query_error=wrong, mode=used, model="failed" if broken else brain.model_state(), rows=[dict(brain.view(tasks.current(r)), **brain.hidden_mark(snapshot, r), **(quoted(r, query, size, least) if i < QUOTED else {})) for i, r in enumerate(rows)],
        tasks=[dict(brain.view(tasks.current(r)), waits=waits(snapshot, r)) for r in shown if r.get("task")],
        review=review(snapshot, on, data["project"], numbers),
        agenda=brain.agenda(current, on), earlier_events=[brain.view(e) for e in earlier],
        trash=[dict(brain.view(r), **brain.hidden_mark(snapshot, r), deleted_by=trash.deleted_by(r), back=trash.comes_back(r), days_left=trash.days_left(r, kept))
               for r in sorted(deleted, key=lambda r: r["deleted_at"], reverse=True)],
        trash_days=kept)


EVIDENCE = 10


def ask(data):
    """Return the notes of one project that may answer a question: those that recall finds, but not counted as a recall.

    No model writes an answer, so neither the question nor a note leaves this computer.
    """
    question, project = data["question"].strip(), data["project"].strip()
    if not question or not project:
        raise ValueError("Choose a project and enter a question.")
    snapshot, on = store.load(), brain.today()
    rows = [r for r in brain.live(snapshot) if brain.is_current(r, on) and brain.in_project(r, project)]
    brain.settle_ties(rows)
    found, used, _ = searched(rows, question, project, "hybrid", drop_weak=True)
    by_id = brain.named(rows, question) is not None
    # The rule of settings_help in recall.
    strict = {f"search_least_{k}": [v, search_text.NEEDED[k]] for k, v in search_text.needed().items()
              if v > search_text.NEEDED[k]} if used == "hybrid" and rows and not found else {}
    size, least = brain.snippet_length(), brain.least_needed()
    return dict(question=question, project=project, mode=used, more=max(0, len(found) - EVIDENCE), strict=strict, evidence=[
        dict({k: brain.view(r).get(k) for k in ("id", "status", "created_at")}, title=organize.title(r),
             **brain.evidence(r, question, by_id and i == 0, size, least), **store.mark(r)) for i, r in enumerate(found[:EVIDENCE])])


def newest(data):
    """Return the number of the newest release, or "" before the first one. The page asks only while the user wants it.

    This does not go through store.api, which would send the account of the user.
    """
    request = urllib.request.Request(RELEASE, headers={"User-Agent": "second-brain-github", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            # Only a number reaches the page, whatever the answer holds.
            found = re.fullmatch(r"v?(\d{1,6}\.\d{1,6}\.\d{1,6})", json.loads(answer.read(2_000_000))["tag_name"])
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return dict(version="")
        found = None
    except (OSError, http.client.HTTPException, RuntimeError, ValueError, KeyError, TypeError):
        # The demo refuses every connection with a RuntimeError.
        found = None
    if not found:
        raise ValueError("GitHub did not say which release is the newest. Nothing else is affected.")
    return dict(version=found[1])


def facts(snapshot, version):
    """Everything about one version of a note but its text, with links in words."""
    found = {k: v for k, v in brain.view(version).items() if k not in ("id", "text", "revision", "created_at", "updated_at", "due_at")}
    if tasks.is_repeat(found.get("repeat")):
        rule = found["repeat"]
        found["repeat"] = ", ".join(filter(None, (rule["every"], rule["occurrence"], rule["timezone"], rule.get("note"))))
    if version["links"]:
        def said(row):
            start = brain.glimpse(row, 60) if row else dict(text="a missing note")
            return start["text"] + (" (written by someone else)" if "from_others" in start else "")
        texts = {n["target"]: said(snapshot.entries.get(n["target"])) for n in version["links"]}
        found["links"] = [f"{n['type']}: {texts[n['target']]}" for n in version["links"]]
    return found


def detail(key):
    snapshot = store.load()
    row = brain.pick(snapshot, key)
    past = [dict(action=h["action"], at=h["at"], revision=h["before"]["revision"], text=h["before"]["text"],
                 trashed=bool(h["before"].get("deleted_at")), facts=facts(snapshot, h["before"]),
                 saved=h["before"].get("updated_at") or h["before"]["created_at"], **store.mark(row)) for h in reversed(row["history"])]
    programs = overview.programs(row)
    for change, place in zip(past, reversed(range(len(past)))):
        # An older change does not say who made it, but the log of this computer may.
        if by := store.signer(row["history"][place]) or programs.get(place):
            change["by"] = by
        if reason := store.why(row["history"][place]):
            change["reason"] = reason
    states = [*(h["before"] for h in row["history"]), row][::-1]
    still = brain.idle(row)
    for change, after, before in zip(past, states, states[1:]):
        values = [decisions.decision(r)["outcome"] for r in (before, after)]
        if values[0] != values[1] or change["action"] == "resolve" and "decision" in after["tags"]:
            change["outcome"] = values
    # The start and the end of a rename say nothing to the user.
    past = [change for change, place in zip(past, reversed(range(len(past)))) if place not in still]
    def origin(n):
        source, target = (key, n["id"]) if n["direction"] == "outgoing" else (n["id"], key)
        return proposed_links.origin(brain.made(snapshot.entries[source], target, n["type"]))
    links = [dict(n, project=snapshot.entries[n["id"]]["project"], **origin(n), **brain.glimpse(snapshot.entries[n["id"]])) for n in brain.neighbors(snapshot, key)]
    out = dict(note=dict(brain.view(tasks.current(row)), **brain.hidden_mark(snapshot, row)), history=past, links=links,
               facts=facts(snapshot, row))
    if by := "Phone" if str(row.get("source")).startswith("phone:") else programs.get(-1):
        out["created_by"] = by
    out["dates"] = named_dates(snapshot, row)
    if brain.digests.is_digest(row):
        out["digest"] = dict(sources=brain.digests.cited(snapshot, row), notes=brain.digests.annotations(row),
                             earlier=brain.digests.earlier_notes(snapshot, row))
    if "decision" in row["tags"]:
        found = decisions.decision(row)
        out["decision"] = dict(confidence=found["confidence"], outcome=found["outcome"],
                               reviews=len(decisions.reviews(row)), next_interval=decisions.next_interval(row))
    return out


GRAPH_NOTES, GRAPH_DEPTH, GRAPH_SUGGESTED = 40, 3, 5


def graph(data):
    """Return the notes around one note and their links, each once. Notes that recall leaves out are not followed."""
    snapshot, start, depth = store.load(), data["id"], data["depth"]
    if type(depth) is not int or not 1 <= depth <= GRAPH_DEPTH:
        raise ValueError(f"Choose 1 to {GRAPH_DEPTH} steps.")
    first = brain.pick(snapshot, start)
    rows = {r["id"]: r for r in brain.live(snapshot) if not data["project"] or brain.in_project(r, first["project"])} | {start: first}
    links = {(r["id"], e["target"], e["type"]) for r in rows.values() for e in r["links"] if e["target"] in rows and e["target"] != r["id"]}
    beside = {}
    for source, target, _ in sorted(links):
        beside.setdefault(source, []).append(target)
        beside.setdefault(target, []).append(source)
    steps, edge, more = {start: 0}, [start], False
    for step in range(1, depth + 1):
        found = [k for k in dict.fromkeys(t for key in edge for t in beside.get(key, [])) if k not in steps]
        room = GRAPH_NOTES - len(steps)
        more, edge = more or len(found) > room, found[:room]
        steps.update((k, step) for k in edge)

    pairs = brain.digests.suggest(snapshot, first["project"], GRAPH_SUGGESTED, near=start)[0]
    near = [p for p in pairs if p["source"]["id"] in rows and p["target"]["id"] in rows]
    for pair in near:
        for end in ("source", "target"):
            steps.setdefault(pair[end]["id"], 1)
    return dict(notes=[dict(id=k, project=rows[k]["project"], step=step, **brain.glimpse(rows[k])) for k, step in steps.items()],
                links=[dict(source=s, target=t, type=kind, added=linked_on(rows[s], t, kind)) for s, t, kind in sorted(links) if s in steps and t in steps],
                suggested=[dict(source=p["source"]["id"], target=p["target"]["id"], words=p["shared_words"]) for p in near], more=more)


# Notes that one search for a path reaches at most.
PATH_NOTES = 500


def walkable(snapshot):
    """Return {ID: note} of the notes that a path may pass: those that recall may show, outside excluded projects."""
    live = brain.live(snapshot)
    closed = excluded.hidden_projects(snapshot, {p for r in live for p in brain.projects_of(r)})
    return {r["id"]: r for r in live if closed.isdisjoint(brain.projects_of(r))}


def path_ends(data):
    """Return the notes with these words that can be the other end of a path from a note, in any of its projects."""
    snapshot, start = store.load(), data["id"]
    brain.pick(snapshot, start)
    rows = walkable(snapshot)
    found = dict.fromkeys(r["id"] for project in (brain.projects_of(rows[start]) if start in rows else ())
                          for r in load(dict(query=data["query"], mode="keyword", project=project, tag=""))["rows"])
    return dict(rows=[dict(id=k, **brain.glimpse(rows[k])) for k in found if k in rows and k != start])


def path(data):
    """Return a shortest path of links between two notes inside a project that both are in. Links are walked in both directions.

    Only notes that recall may show are walked, so nothing tells of a way through another one. Of equally short paths,
    the one through the older notes wins, decided from the older end on, so both ends get the same path.
    """
    snapshot, start, end = store.load(), data["id"], data["to"]
    if start == end:
        raise ValueError("Choose two different memories.")
    brain.pick(snapshot, start)
    rows = walkable(snapshot)
    shared = set(brain.projects_of(rows[start])) & set(brain.projects_of(rows[end])) if start in rows and end in rows else set()
    if not shared:
        raise ValueError("Both memories must be in the same project and visible to recall.")
    age = lambda k: (rows[k]["created_at"], k)
    # Searched from the older end, whichever was chosen first.
    first, last = sorted((start, end), key=age)
    ways = [way_between({k: r for k, r in rows.items() if brain.in_project(r, project)}, first, last, age) for project in sorted(shared)]
    found = [way for way in ways if way]
    if not found:
        return dict(status="limit", limit=PATH_NOTES) if None in ways else dict(status="none")
    way = min(found, key=lambda way: (len(way), [age(k) for k in way]))
    if way[0] != start:
        way.reverse()
    steps = [{a, b} for a, b in zip(way, way[1:])]
    links = sorted({(k, e["target"], e["type"]) for k in way for e in rows[k]["links"] if {k, e["target"]} in steps})
    return dict(status="found",
                notes=[dict(id=k, project=rows[k]["project"], **brain.glimpse(rows[k])) for k in way],
                links=[dict(source=s, target=t, type=kind, added=linked_on(rows[s], t, kind)) for s, t, kind in links])


def way_between(rows, first, last, age):
    """Return the IDs from first to last, [] when no links join them, or None when the limit stopped the search."""
    beside = {}
    for key, row in rows.items():
        for e in row["links"]:
            if e["target"] in rows and e["target"] != key:
                beside.setdefault(key, set()).add(e["target"])
                beside.setdefault(e["target"], set()).add(key)
    came, queue = {first: None}, [first]
    for key in queue:
        for other in sorted(beside.get(key, ()), key=age):
            if other in came:
                continue
            if other != last and len(came) >= PATH_NOTES:
                return None
            came[other] = key
            if other == last:
                way = [last]
                while came[way[-1]]:
                    way.append(came[way[-1]])
                return way[::-1]
            queue.append(other)
    return []


def linked_on(row, target, type):
    change = brain.made(row, target, type)
    return change["at"] if change else None


def seen(row, expected):
    """Refuse to write over a version that the reader has not seen."""
    # The original format has no revisions, so the text and project are compared as well.
    if any(row[k] != expected[k] for k in ("revision", "text", "project")):
        raise store.Conflict("This memory changed elsewhere.")


def as_seen(action):
    """Run a change of one note only while the note has the revision that the page showed."""
    def run(data):
        def check(snapshot, _):
            if snapshot.entries[data["id"]]["revision"] != data["seen"]:
                raise store.Conflict("This memory changed elsewhere.")
        with store.checked(check if "seen" in data else None):
            return action(data)
    return run


def confirmed_delete(data, delete):
    """Return a preview instead, with applied false, while other notes depend on this one and the user has not agreed."""
    preview, done = organize.deleting([data["id"]], data.get("agreed"), lambda: delete(data["id"]))
    return preview or done


# {key: (the request, the text that was refused), both as a hash}. In memory only, and each key works once.
OFFERS, OFFERS_KEPT = {}, 50


def by_hand(action):
    """Let the user save once what was refused only because a long name looks like a random token.

    The refusal brings a key, and the same request with that key passes if it would write exactly the text that was refused.
    """
    def run(data):
        key = data.get("not_secret")
        request = hashlib.sha256(json.dumps({k: v for k, v in data.items() if k not in PER_TRY}, sort_keys=True).encode()).hexdigest()
        offered = OFFERS.pop(key, None) if isinstance(key, str) else None
        hand = dict(allowed=offered[1] if offered and offered[0] == request else None, refused=None)
        token = store.HAND.set(hand)
        try:
            return action(data)
        except ValueError as error:
            if text := hand["refused"]:
                key = secrets.token_urlsafe(32)
                OFFERS[key] = request, hashlib.sha256(text.encode()).hexdigest()
                for old in list(OFFERS)[:-OFFERS_KEPT]:
                    OFFERS.pop(old, None)
                error.offer = dict(key=key, parts=brain.guard.random_tokens(text))
            raise
        finally:
            store.HAND.reset(token)
    return run


def undo(data):
    """Undo a change. by_hand tells when only a long name stops it, and then says what the user can do. AI clients do not come here."""
    try:
        return by_hand(lambda d: brain.undo(d["id"], d.get("revision", 0), d["expected"]))(data)
    except ValueError as error:
        if hasattr(error, "offer"):
            raise ValueError("The earlier text holds a part that looks like a random token. If it is an ordinary name, you can put the text back "
                             "yourself: copy it from the history of this memory, choose Edit and save it there.") from None
        raise


def resolve(data):
    expected = data["expected"]
    row, changed = decisions.resolve(data["id"], data["outcome"], data["notes"], lambda row: seen(row, expected),
                                     data.get("since", expected["text"]))
    return dict(row, changed=changed)


def perform(data):
    """Run an action. operation: a random key that the page gives to one change and sends again with a retry of it.

    again: this is such a retry, because the answer to the first try was lost.
    """
    if not data.get("operation"):
        return ACTIONS[data["action"]](data)
    operation = operations.Operation(data["operation"], {k: v for k, v in data.items() if k not in PER_TRY})
    operation.optional, operation.again = True, data.get("again") is True
    operation.edit = data["action"] == "edit"
    with LOCK:
        if operation.key in RUNNING:
            raise store.Unconfirmed("The first try is still running, so it may or may not have been saved. Try again in a moment.")
        RUNNING.add(operation.key)
    try:
        operation.earlier()
        # The thread has its own copy of the context, so this ends with the request.
        operations.CURRENT.set(operation)
        return ACTIONS[data["action"]](data)
    except operations.Repeated as error:
        # The page then asks `landed`, which also tells whether something followed.
        raise store.Unconfirmed("An earlier try may or may not have been saved. Read the note. If the text is missing, close the note, open it again and add it there.") from error
    finally:
        with LOCK:
            RUNNING.discard(operation.key)


def landed(data):
    """Tell whether a try whose answer was lost was saved: True with the note, False, or None when nobody can know.

    None stands for a try that may still arrive, still runs, has no record, or is older than the records or the history. latest: whether the try is
    still the latest change of the note. was: the text before the try, and text: what it added. The original format keeps no history, so there they decide.
    there: whether the note still holds what a saved try added. False after an undo or an edit, None when only parts of the text say so.
    """
    # As append stores it. A browser leaves some blanks that Python strips.
    operation, text = operations.Operation(data["try"]), data.get("text", "").strip()
    # Asked first, because a run that ends in between has written what is read next.
    with LOCK:
        running = operation.key in RUNNING
    snapshot = store.load()
    row = brain.pick(snapshot, data["id"])
    if operation.key in operations.UNRECORDED:
        return dict(saved=None, note=None, latest=False)
    found = operation.landed(snapshot)
    saved = row["id"] in found or snapshot.format == 1 and "was" in data and row["text"].startswith(data["was"]) and (
        f"] {text}" in row["text"][len(data["was"]):])
    # A running one tries again when another device was faster.
    failed = not running and operation.failed(snapshot) and (snapshot.format == 2 or text not in row["text"])
    wrote, latest = operation.wrote(row, snapshot.format), found.get(row["id"], False)
    # With its date, because the same words can stand there from another day.
    date = wrote["text"].removesuffix(f"] {text}")[-10:] if wrote else brain.today()
    there = latest or f"\n\n[{date}] {text}\n\n" in f"\n\n{row['text']}\n\n"
    return dict(saved=True if saved else False if failed else None, note=brain.view(row) if saved else None, latest=latest,
                there=True if there else None if text in row["text"] else False)


def annotate(data):
    """Add a note about one line of a digest and one of its sources to the end of its text."""
    digests, kind, said = brain.digests, known(data["kind"], brain.digests.KINDS), " ".join(data["note"].split())
    claim = " ".join(data["claim"].split())[:digests.CLAIM_CHARS]

    def change(snapshot):
        row = brain.pick(snapshot, data["id"])
        if not digests.is_digest(row):
            raise ValueError("This memory is not a digest.")
        if digests.text_withheld(snapshot, row):
            raise ValueError(digests.WITHHELD)
        if data["source"] not in digests.drawn_from(row) or not claim or claim not in " ".join(row["text"].split()):
            raise ValueError("This line or source is no longer in the digest.")
        if kind == "Correction" and not said:
            raise ValueError("Enter the correction.")
        last = [a for a in digests.annotations(row) if (a["claim"], a["source"]) == (claim, data["source"])][-1:]
        # The same note again is a retry, also on another day.
        if last and (last[0]["kind"], last[0]["note"]) == (kind, said):
            return dict(brain.view(row), changed=False), {}
        row = store.revise(row, "annotate", text=digests.annotated(row, brain.today(), kind, claim, data["source"], said))
        return dict(brain.view(row), changed=True), {row["id"]: row}
    return store.mutate(change, "Note on a digest")


def hidden_by_folders(exclude):
    """Return the renamed projects and earlier names that are left out, for what the page says about an excluded folder."""
    if not any(map(excluded.is_path, exclude)):
        return []
    try:
        snapshot = store.load()
        names = {n for project, about in brain.about_projects(snapshot).items() if about["aliases"] for n in (project, *about["aliases"])}
        return sorted(organize.excluded(names, snapshot))
    except (RuntimeError, ValueError, OSError):
        return []


def refused_names(waiting):
    """Return {key: why} for the sessions that cannot be saved because of another name of their project, or not now."""
    found = {}
    with contextlib.suppress(RuntimeError, ValueError, OSError):
        snapshot = store.load()
        for item in waiting:
            # A folder that cannot be read says nothing about the other sessions.
            try:
                if not item["excluded"] and (why := hook.other_name_out(item, snapshot)):
                    found[item["key"]] = why
            except (RuntimeError, ValueError, OSError) as error:
                folder = getattr(error, "folder", None)
                found[item["key"]] = (f"It cannot be decided now whether another name of this project is excluded, because this folder cannot be read: {hook.short(folder)}. "
                                      "To save this, let this program read it and reload the page." if folder else
                                      "It cannot be decided now whether another name of this project is excluded, so this cannot be saved yet. Reload the page later, or discard it.")
    return found


def hook_state(client, event="end"):
    """Return whether the settings of a client hold the hook for this event: on, off, unknown, or None when nobody uses the client here.

    Nothing else of these files leaves here, because they can hold keys.
    """
    file = hook.capture_file(client)
    try:
        # Without its folder nobody uses this client here. OpenCode and Copilot get a file one folder deeper.
        if not file.parents[client in ("opencode", "copilot")].is_dir():
            return None
        text = file.read_text("utf-8")
        # The file of OpenCode is a program.
        if client != "opencode" and text.strip() and not isinstance(json.loads(text), dict):
            return "unknown"
    except FileNotFoundError:
        return "off"
    except (OSError, ValueError, RecursionError):
        return "unknown"
    return "on" if hook.capture_on(client, event) else "off"


def capturing():
    """Return hook_state of the hook that captures for each client that can have it and is used here."""
    return {name: found for client, name in hook.CLIENTS.items() if client not in hook.RECALL_ONLY and (found := hook_state(client))}


def recall_preview(data):
    """Return the exact text that automatic recall would send. Nothing is sent, changed or logged."""
    client = known(data["client"], tuple(hook.CLIENTS))
    return dict(hook.preview(client, os.path.expanduser(data["folder"].strip())), on=hook_state(client, "start") or "off")


def captures(data=None):
    """Return what waits for review and what the hooks leave out, or why hooks.json cannot be used.

    What other names of a project leave out is asked for apart (data: names), because it waits for GitHub.
    """
    try:
        settings, waiting, names = excluded.raw_settings(), hook.waiting(), (data or {}).get("names")
        return dict(waiting=waiting, exclude=settings.get("exclude", []), review=settings.get("review", False), problem="", limit=excluded.search_limit(), capturing=capturing(),
                    notice=excluded.shared_note(), hidden=hidden_by_folders(settings.get("exclude", [])) if names else [],
                    refused=refused_names(waiting) if names and waiting and settings.get("exclude") else {})
    except RuntimeError as error:
        return dict(waiting=[], exclude=[], review=False, problem=str(error))


def configure(data):
    """Change hooks.json. Excluding a project also discards what waits from it."""
    if captures()["problem"]:
        raise ValueError(captures()["problem"])
    try:
        excluded.configure(**{k: v for k, v in data.items() if k in ("exclude", "include", "review")})
    except excluded.Waits as error:
        raise ValueError(str(error)) from None
    except RuntimeError:
        raise ValueError("Enter a project name, or the full path of a folder that starts with / or ~.") from None
    if data.get("exclude"):
        hook.discard_excluded()
    return captures()


def settle_capture(data):
    accepted = data.get("accepted") is True
    row = hook.settle(data["key"], data.get("text"), seen=data.get("seen"), accepted=accepted)
    if not accepted:
        return captures()
    return dict(captures(), accepted=row and dict(id=row["id"], revision=row["revision"], held=brain.digests.is_held(row)))


def edit(data):
    """Save the whole edit form in one commit, so one undo reverses it."""
    text, project = brain.clean(data["text"], data["project"])
    fields = dict(text=text, project=project, tags=brain.clean_tags(data["tags"]),
                  status=known(data["status"], STATUSES),
                  task=known(data["task"], (None, *brain.TASKS)))


    def change(snapshot):
        row = brain.pick(snapshot, data["id"])
        seen(row, data["expected"])
        # The form shows a time that can be read, so an empty one was removed. Any other stays.
        removed = data.get("due_time") == "" and tasks.is_clock(row.get("due_time"))
        fields["due_time"] = row.get("due_time") if row.get("due") and not removed else None
        fields.update(tasks.due_of(due_text(data, row), row, "Due date"))
        fields["due"] = tasks.unmoved(row, fields["due"], fields)
        if any(r["id"] != row["id"] and (r["text"], r["project"]) == (text, project)
               and not brain.digests.is_digest(r) for r in brain.live(snapshot)):
            raise ValueError("This memory already exists.")
        if all(row.get(k) == v for k, v in fields.items()):
            return brain.view(row), {}
        if fields["task"] == "done":
            brain.refuse_repeating(row)
        row = store.revise(row, "update", **fields)
        return lambda rows: brain.view(rows[row["id"]]), {row["id"]: row}
    return store.mutate(change, "Update memory")


def accept(data):
    return brain.edit(data["id"], "status", "Set memory status", lambda row: seen(row, data["expected"]), status="active")


def set_project(data):
    """Preview or make a change to a project. undo lists the notes that it wrote, for undo_changes. None changes nothing."""
    archived = None if data["archived"] is None else data["archived"] is True
    found, undo = organize.setting_project(data["project"], data["description"], data["aliases"], archived,
                                           data.get("apply") is True, data.get("create") is True)
    return dict(found, undo=undo)


def finished(action):
    """Run a change of several commits. When it stops halfway, the page must show how far it came."""
    try:
        return action()
    except RuntimeError as error:
        if " stopped after " not in str(error):
            raise
        raise ValueError(str(error)) from error


def export(data):
    """Return the file of cli.py export. The folder is only for this user and is gone afterwards."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "notes.json")
        made = portability.export_notes(path)
        return dict(name=f"second-brain-{brain.today()}.json", text=path.read_text("utf-8"), count=made["count"], refused=made["refused"])


# What each import wrote, for its progress and its undo. The file itself is not kept.
RUNS = {}
IMPORT_SHOWN = 20


def run_of(data):
    if data["run"] not in RUNS:
        raise ValueError("This import is no longer known here. Choose the file again.")
    return RUNS[data["run"]]


def import_file(data):
    """Compare a backup with the library, or import it with apply. Both are cli.py import.

    run: names this import. The page sends the file again with it to import what it saw, or to go on after a stop.
    added: how many notes this run wrote, for take_back_import.
    leave_out: prerequisites in a circle that are not imported, as ID:TARGET with commas between them.
    """
    key = data.get("run") or secrets.token_hex(16)
    run = run_of(data) if data.get("run") else dict(wrote=set(), receipts=set(), written=0, total=0)
    before, apply = len(run["wrote"]), "apply" in data
    known = lambda stopped: whole_projects.keep(dict(key=key, kind="import", at=store.now(), stopped=stopped, receipts=sorted(run["receipts"]), count=len(run["wrote"])))
    try:
        if apply:
            run["receipts"] |= portability.receipts_of(data["file"])
            known(True)
        found = storage.import_notes(data["file"], apply, wrote=run["wrote"], run=key,
                                         leave_out=data["leave_out"].split(",") if data.get("leave_out") else (),
                                         progress=lambda written, total: run.update(written=written, total=total))
        if apply:
            known(False) if run["wrote"] else whole_projects.dropped(key)
    except (RuntimeError, ValueError) as error:
        if apply:
            known(True) if run["wrote"] or isinstance(error, store.Unconfirmed) else whole_projects.dropped(key)
        if isinstance(error, ValueError):
            raise
        if len(run["wrote"]) == before:
            raise
        return dict(stopped=str(error), added=len(run["wrote"]))
    finally:
        run.update(written=0, total=0)
    RUNS[key] = run
    kinds = ("new", "identical", "conflicting", "refused")
    return dict({k: found[k][:IMPORT_SHOWN] for k in kinds}, counts={k: len(found[k]) for k in kinds}, held=len(found.get("held", [])), removed_links=found["removed_links"],
                remapped_links=len(found.get("remapped_links", [])), completed_notes=len(found.get("completed_notes", [])),
                circular_links=found.get("circular_links", [])[:IMPORT_SHOWN], circular=len(found.get("dependency_cycles", [])), some_unavailable="some_unavailable" in found, circle_kept="circle_kept" in found,
                added=len(run["wrote"]), run=key)


def import_progress(data):
    run = run_of(data)
    return dict(written=run["written"], total=run["total"])


def take_back_import(data):
    run = run_of(data)
    found = finished(lambda: whole_projects.import_back(data["run"], run["receipts"]))
    if "stopped" in found:
        return found
    run["wrote"].clear()
    return dict(removed=found["removed"], kept=len(found["kept"]))



def settle_kept(data):
    """List the notes that could not be sent, after sending or discarding one of them if the user pressed that."""
    done = dict(send=outbox.send, discard=outbox.discard)[known(data["how"], ("send", "discard"))](data["id"]) if data.get("how") else None
    return dict(waiting=outbox.waiting(), done=done)


ACTIONS = dict(
    load=load,
    ask=ask, newest=newest,
    model=lambda d: brain.model_state(),
    # Without a network. The browser asks before it keeps a draft, so that it never holds a secret.
    check=lambda d: brain.guard.check(d["text"], d["project"], *d["tags"]) or {},
    detail=lambda d: detail(d["id"]),
    graph=graph,
    path=path,
    path_ends=path_ends,
    save=by_hand(save),
    receipt=lambda d: receipt(d["id"]),
    settle_held=settle_held,
    edit=by_hand(edit),
    append=by_hand(lambda d: brain.appended(d["id"], d["text"], on=weekly.local_day(written(d)))),
    landed=landed,
    move=as_seen(lambda d: brain.move_task(d["id"], known(d["state"], brain.TASKS))),
    settle=as_seen(lambda d: brain.resolve(d["id"], known(d["how"], ("done", "snooze")), d.get("until", ""))),
    finish=as_seen(lambda d: tasks.finish_occurrence(d["id"], d["occurrence"], "done")),
    accept=accept,
    captures=captures,
    set_due=lambda d: brain.update(d["id"], when=d["due"], expected_revision=d["revision"],
                                   when_kind=known(d.get("kind"), (None, "due", "event"))),
    week=lambda d: weekly.week(store.load(), d["project"]),
    keep_pattern=lambda d: weekly.keep_pattern(d["project"], d["start"], d["end"], [{k: s[k] for k in ("id", "revision")} for s in d["sources"]]),
    configure_hooks=configure,
    settle_capture=settle_capture,
    outbox=settle_kept,
    proposals=lambda d: proposals.page(),
    review_proposals=lambda d: proposals.switch(d["on"] is True) and proposals.page(),
    propose_again=lambda d: dict(proposals.again(d["number"], proposals.named(d.get("commit"))), **proposals.page()),
    annotate=by_hand(annotate),
    keep=lambda d: brain.keep(d["id"], d["expected"]["revision"]),
    # It is no edit, so the page offers no undo.
    manual_only=lambda d: dict(brain.set_manual_only(d["id"], d["on"] is True, d["seen"]), changed=False),
    delete=lambda d: confirmed_delete(d, brain.delete_memory),
    forget=as_seen(lambda d: confirmed_delete(d, brain.forget)),
    purge=lambda d: trash.purge([brain.Source(id=d["id"], revision=d["revision"])], True),
    retention=lambda d: trash.retention(d["days"], d.get("apply") is True),
    settings=lambda d: preferences.listed(),
    recall_preview=recall_preview,
    set_setting=lambda d: preferences.change(d["name"], d.get("value"), d.get("apply") is True, d.get("reset") is True, d["seen"]),
    undo=undo,
    resolve=by_hand(resolve),
    review=by_hand(lambda d: decisions.review(d["id"], d["days"], d["notes"], d["since"])),
    reopen=lambda d: decisions.reopen(d["id"]),
    instructions=lambda d: decisions.preview_instructions(d["project"], d["prompt"], d["text"], d["triggers"]),
    link=lambda d: brain.link(d["id"], d["target"], known(d["type"], get_args(brain.LINKS))),
    bulk=lambda d: organize.bulk_edit(d["ids"], d["add"], d["remove"], d["project"], d.get("apply") is True),
    tags=lambda d: organize.list_tags(),
    rename_tag=rename_tag,
    set_project=set_project,
    move_project=lambda d: finished(lambda: whole_projects.rename(d["source"], d["target"], d.get("apply") is True, d.get("target_exists"))),
    export=export,
    clip=lambda d: webpage.save_page(d["page"], d["project"], d.get("apply") is True, str(d["origin"])),
    most_recalled=lambda d: brain.most_recalled(project=d["project"]),
    take_back_import=take_back_import, import_progress=import_progress,
    undo_bulk=lambda d: organize.undo_bulk(d["group"], True),
    ai_changes=lambda d: ai_changes(store.load(), d["project"]),
    large_changes=lambda d: whole_projects.large_changes(d["project"]),
    take_back=lambda d: whole_projects.take_back(d["key"], d.get("apply") is True),
    statistics=lambda d: overview.statistics(store.load(), d["project"], d["period"]),
    library_map=lambda d: overview.library_map(store.load(), d["project"]),
    undo_changes=lambda d: overview.undo_changes(d["items"], d.get("apply") is True),
    core_capsule=lambda d: whole_projects.core(),
    project_summary=lambda d: whole_projects.shown(d["project"]),
    write_digest=lambda d: whole_projects.write_digest(d["project"]),
    restore_project=lambda d: whole_projects.restore(d["items"]),
    empty_project=lambda d: whole_projects.empty(d["project"], d.get("apply") is True, d.get("seen")),
    delete_project=lambda d: whole_projects.delete(d["project"], d["target"], d.get("apply") is True, d.get("seen")),
    undelete_project=lambda d: whole_projects.undelete(d["undo"]),
    dismiss_links=lambda d: proposed_links.dismiss(d["keys"], d.get("back") is True),
    accept_links=lambda d: accept_links(d["pairs"]),
    unlink=lambda d: brain.unlink(d["id"], d["target"], d["type"]),
    push=lambda d: push.page(d["endpoint"]), push_key=lambda d: push.key(), push_test=lambda d: push.test(d["endpoint"]),
    push_on=lambda d: push.on(d["subscription"], d["key"]), push_off=lambda d: push.off(d["endpoint"], d.get("everywhere") is True),
)


def missing(data):
    """Say where a note went when an action cannot find it, usually because another tab removed it."""
    snapshot = store.load()
    rows = [snapshot.entries.get(data.get(name)) for name in ("id", "target")]
    if any(r and r.get("deleted_at") for r in rows):
        return dict(error="This memory is in the trash. Restore it from the Trash view to change it.", kind="trashed")
    return dict(error="This memory no longer exists.", kind="gone")


def access_problem():
    """Name the cause of a failed GitHub call where this computer can tell."""
    if not shutil.which("gh"):
        return "install"
    # The token is only tested for presence. No timeout, because gh may be refreshing it.
    user = os.environ.get("BRAIN_GH_USER")
    try:
        found = subprocess.run([store.program("gh"), "auth", "token", "--hostname", "github.com", *(["--user", user] if user else [])],
                               capture_output=True)
    except FileNotFoundError:
        return "install"
    return "github" if found.returncode == 0 else "signin"


def stranger(request):
    """Return the refusal for a request that did not come from this page, or None."""
    if (request.headers.get("origin") != f"http://{ADDRESS}"
            or request.headers.get("content-type") != "application/json"):
        return JSONResponse({}, 403)
    if not secrets.compare_digest(request.headers.get("x-brain-token", "").encode(), TOKEN.encode()):
        return JSONResponse(dict(error="This link is missing or old.", kind="token"), 401)


async def api(request):
    if refused := stranger(request):
        return refused
    sent = []
    # The thread has a copy of the context, but the same list.
    store.SENT.set(sent)
    try:
        body, backup = bytearray(), request.url.path == "/import"
        async for chunk in request.stream():
            body += chunk
            if not backup and len(body) > BODY_LIMIT:
                return JSONResponse(dict(error="This is too large to send (over 2 MB). Shorten the text.",
                                         kind="too_large"), 413)
        # A backup of any size stays in memory for this request only, so that no copy of the notes is left on the disk.
        data = dict(request.query_params, file=bytes(body)) if backup else json.loads(body)
        # A tab that still shows one repository must not write into the one a restarted server uses.
        if data.get("repo") not in (None, os.environ.get("BRAIN_REPO")):
            return JSONResponse(dict(error="The dashboard now uses another repository.", kind="repo"), 409)
        return JSONResponse(await run_in_threadpool(import_file if backup else perform, data))
    except Exception as error:
        if type(error) is ValueError and str(error) == "Memory not found.":
            try:
                return JSONResponse(await run_in_threadpool(missing, data), 410)
            except Exception:
                pass
        answer, status = await run_in_threadpool(failure, error)
        if answer["kind"] == "unknown" and not sent:
            answer["kind"] = "failed"
        return JSONResponse(answer, status)


def failure(error):
    """Describe a failed action as (body, HTTP status) without details that were not written for users."""
    if isinstance(error, store.Conflict):
        return dict(error=str(error), kind="conflict"), 409
    # Only a change ends like this, and trying it again could add the same text twice. A read that got no answer is an ordinary connection problem.
    if isinstance(error, store.Unconfirmed) and "may or may not" in str(error):
        return dict(error=str(error), kind="unconfirmed"), 502
    if isinstance(error, store.NotFound):
        return dict(error=str(error), kind="invalid"), 400
    # Subclasses such as JSONDecodeError carry details that were not written for the page.
    if type(error) is ValueError:
        return dict(error=str(error), kind="invalid", **(dict(offer=error.offer) if hasattr(error, "offer") else {})), 400
    # Both say that nothing was sent or changed, so the page can offer to keep the text and send it later.
    if type(error) is RuntimeError or isinstance(error, (store.Offline, store.Unconfirmed, limits.RateLimited)):
        return dict(error=str(error), kind=access_problem()), 502
    return dict(error="Something went wrong. Try again.", kind="unknown"), 500


app = Starlette(routes=[Route("/", index), Route("/clip", index), Route("/push.js", index), Route("/api", api, methods=["POST"]), Route("/import", api, methods=["POST"])])


async def protect(request, call_next):
    if request.headers.get("host") != ADDRESS:
        return JSONResponse({}, 403)
    nonce = request.state.nonce = secrets.token_urlsafe(16)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        f"default-src 'none'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; connect-src 'self'; "
        # Without this line script-src refuses every worker. It allows one file, by its whole address.
        f"worker-src http://{ADDRESS}/push.js; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'none'; require-trusted-types-for 'script'"
    )
    return response


app.add_middleware(BaseHTTPMiddleware, dispatch=protect)

if __name__ == "__main__":
    # The link is printed and not opened, because a browser command line is visible to other accounts.
    # The token sits in the fragment, which the browser never sends and the server never logs.
    print(f"Open http://{ADDRESS}/#token={TOKEN}", flush=True)
    phone.start()
    trash.start()
    proposed_links.start()
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
