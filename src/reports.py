"""Reports about one project that only read, and the command of collect.py. None is a tool of an AI client."""
import hashlib
import json
import re
from collections import Counter
from dataclasses import replace
from datetime import datetime, time, timezone

import activity
import brain
import decisions
import digest
import limits
import organize
import overview
import store
import suggest

# One comparison reads at most this many old files, 250 in each request.
OLD_FILES = 500
SHA = re.compile("[0-9a-f]{7,40}")
NOTE_FILE = re.compile(r"entries/.*\.json")


def scope(snapshot, project):
    """Return (the name, the notes that may be named now). Held, trashed, hidden and excluded ones are not among them."""
    name = brain.known_project(snapshot, project)
    return name, organize.permitted(snapshot)


def commit_of(snapshot, asked):
    """Return the full ID of a commit of the notes branch, named by its ID or by a time. None when there is none."""
    if SHA.fullmatch(asked):
        # GitHub also serves commits of forks by ID, so only an ancestor of the branch counts.
        found = store.api(f"repos/{snapshot.repo}/compare/{asked}...{snapshot.head}?per_page=1")
        return found["base_commit"]["sha"] if found["status"] in ("ahead", "identical") else None
    try:
        at = datetime.fromisoformat(asked.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Write a commit ID, a date like 2026-01-31 or a time like 2026-01-31T12:00:00.") from None
    if len(asked) == 10:
        at = datetime.combine(at.date(), time(23, 59, 59))
    at = at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    found = store.api(f"repos/{snapshot.repo}/commits?sha={snapshot.head}&until={at}&per_page=1")
    return found[0]["sha"] if found else None


def tree_of(snapshot, commit, paths):
    """Return {path: (hash, size)} of the wanted note files at a commit, or None when it cannot be compared."""
    tree = store.api(f"repos/{snapshot.repo}/git/trees/{commit}?recursive=1")
    if tree.get("truncated"):
        return None
    files = {f["path"]: (f["sha"], f.get("size", 0)) for f in tree["tree"] if f["type"] == "blob"}
    if store.INDEX in files and not any(map(NOTE_FILE.fullmatch, files)):
        sha, size = files[store.INDEX]
        # The original format kept all notes in one list.
        if store.fetch_blobs(snapshot.repo, {sha: size})[sha].lstrip().startswith("["):
            return None
    return {path: files[path] for path in paths if path in files}


def safe(value, limit):
    """Cut a text of an old version, with secrets masked. One that reads like orders is not shown."""
    return dict(text=digest.NOT_SHOWN) if digest.waits(value) else digest.excerpt(value, limit)


def then(row, now):
    """Show the text that a note had, with the marks of then and now. Text that reads like orders stays out, and a secret that was removed since is masked."""
    return dict(project=safe(row["project"], 200)["text"], status=row["status"], **safe(row["text"], 500),
                **{**store.mark(now), **store.mark(row)})


def compare(project, first, second):
    """List the notes of a project that were added, edited, moved or removed between two commits."""
    snapshot = store.load()
    name, notes = scope(snapshot, project)
    if not name:
        raise ValueError("Name the project.")
    about = brain.about_projects(snapshot).get(name, {})
    names = {name, *about.get("aliases", ()), *about.get("earlier", ())}
    # A digest can quote a source that is gone by now, so old digests are not shown.
    paths = {store.entry_path(k): k for k, r in notes.items() if not digest.is_digest(r)}
    result = dict(project=name, first="", second="", complete=False, why="", added=[], edited=[], moved=[], removed=[],
                  note="Only notes that may be shown now are compared. Digests are left out, and so are changes of tags or links alone.")
    try:
        ids = [commit_of(snapshot, x) for x in (first, second)]
        if snapshot.format == 1 or not all(ids):
            return dict(result, why="The history for one of the two is not available, so nothing was compared.")
        trees = [tree_of(snapshot, c, paths) for c in ids]
        if None in trees:
            return dict(result, why="One of the two commits has an old format or too many files, so nothing was compared.")
        differ = sorted(p for p in paths if trees[0].get(p, [""])[0] != trees[1].get(p, [""])[0])
        wanted, cut = [], False
        for path in differ:
            new = {t[path][0]: t[path][1] for t in trees if path in t}
            if sum(len(x) for _, x in wanted) + len(new) > OLD_FILES:
                cut = True
                break
            wanted.append((path, new))
        texts = store.fetch_blobs(snapshot.repo, {sha: size for _, new in wanted for sha, size in new.items()})
    except (store.Offline, limits.RateLimited):
        raise
    except (RuntimeError, ValueError, KeyError, TypeError) as error:
        if "Write a commit ID" in str(error):
            raise
        return dict(result, why="GitHub sent no history for one of the two, so nothing was compared.")
    result.update(first=ids[0], second=ids[1])
    rows, broken = [], False
    for path, _ in wanted:
        pair = [store.note_in(path, texts[t[path][0]]) if path in t else None for t in trees]
        broken = broken or any(path in t and row is None for t, row in zip(trees, pair))
        if any(path in t and row is None for t, row in zip(trees, pair)):
            # A file that cannot be read must not make its note look added or removed.
            continue
        pair = [None if row is None else store.compose_projects({row["id"]: row})[row["id"]] for row in pair]
        rows.append((paths[path], pair))
    # A project that a note was in then may be left out now.
    closed = organize.excluded({p for _, pair in rows for r in pair if r for p in brain.projects_of(r)}, snapshot)
    for key, pair in rows:
        if any(r and (digest.is_held(r) or digest.is_digest(r) or closed & set(brain.projects_of(r))) for r in pair):
            continue
        old, new = (None if r is None or r.get("deleted_at") else r for r in pair)
        here = brain.in_project(notes[key], name)
        member = [bool(r) and (here or bool(names & set(brain.projects_of(r)))) for r in (old, new)]
        if not any(member):
            continue
        if not old:
            result["added"].append(dict(id=key, after=then(new, notes[key])))
        elif not new:
            result["removed"].append(dict(id=key, before=then(old, notes[key])))
        else:
            # A rename of the project moves no note.
            moved = old["project"] != new["project"] and not {old["project"], new["project"]} <= names
            if moved or old["text"] != new["text"] or old["status"] != new["status"]:
                result["moved" if moved else "edited"].append(dict(id=key, before=then(old, notes[key]), after=then(new, notes[key])))
    why = [*(["Too many notes differ, so only a part was read."] if cut else []),
           *(["Some old note files could not be read."] if broken else [])]
    return dict(result, complete=not why, why=" ".join(why))


# ---- quality ----

CHECKS = ("stale", "possible_duplicate", "broken_link")
KEPT_DAYS, LISTED = 90, 50


def projects_in(snapshot, name, notes):
    """Return the named project, or without a name all that are not archived, each with its notes."""
    rows = overview.in_view(snapshot, notes.values(), name)
    closed = {p for p, item in brain.about_projects(snapshot).items() if item["archived"]}
    names = [name] if name else sorted({p for r in rows for p in brain.projects_of(r)} - closed)
    return {p: [r for r in rows if brain.in_project(r, p)] for p in names}


def findings(snapshot, rows, notes, on):
    """Return {note ID: the reasons to review it}. One note is listed once, whatever the number of reasons."""
    rows = [r for r in rows if r["status"] != "deprecated" and not digest.is_proposal(r)]
    found = {}
    for row, reasons in digest.stale(snapshot, "", on, among=rows):
        found.setdefault(row["id"], {})["stale"] = reasons
    # The finder of suggest_merges, by words, so that no model is needed.
    own = replace(snapshot, entries={r["id"]: r for r in rows})
    for name in {r["project"] for r in rows}:
        for pair in digest.suggest(own, name, LISTED * 10, lowest=(0.85, 0.6))[0]:
            one, two = pair["source"]["id"], pair["target"]["id"]
            for key, other in ((one, two), (two, one)):
                found.setdefault(key, {}).setdefault("possible_duplicate", []).append(other)
    for row in rows:
        if lost := [e["target"] for e in row["links"] if e["target"] not in notes]:
            found.setdefault(row["id"], {})["broken_link"] = lost
    return found


def history_file(repo):
    return store.cache_path(repo).with_suffix(".quality")


def counted(path):
    try:
        lines = path.read_text("utf-8").splitlines()
    except (OSError, UnicodeError):
        return []
    rows = []
    for line in lines:
        try:
            row = json.loads(line)
            rows.append(dict(day=str(row["day"]), project=str(row["project"]),
                             **{k: int(row[k]) for k in ("notes", "to_review", *CHECKS)}))
        except (ValueError, KeyError, TypeError):
            continue
    return rows


def quality(project=""):
    """List the notes to review and the counts of the days on which this report ran. Keeps counts only, no text."""
    snapshot = store.load()
    name, notes = scope(snapshot, project)
    on, path = brain.today(), history_file(snapshot.repo)
    today, items = [], {}
    past, about = counted(path), brain.about_projects(snapshot)
    # A project that was left out since an earlier run loses its counts, also under the names that it had before.
    closed = organize.excluded({name, *about, *(r["project"] for r in past)} - {""}, snapshot)
    closed |= {other for p in closed for key in ("aliases", "earlier") for other in about.get(p, {}).get(key, ())}
    for p, rows in projects_in(snapshot, name, notes).items():
        if p in closed:
            continue
        found = findings(snapshot, rows, notes, on)
        today.append(dict(day=on, project=p, notes=sum(r["status"] != "deprecated" for r in rows), to_review=len(found),
                          **{c: sum(c in reasons for reasons in found.values()) for c in CHECKS}))
        for key, reasons in found.items():
            items[key] = dict(id=key, revision=notes[key]["revision"], project=notes[key]["project"],
                              title=organize.title(notes[key]), reasons=reasons, **store.mark(notes[key]))
    names = {r["project"] for r in today}
    past = [r for r in past if r["project"] not in closed and (r["day"], r["project"]) not in {(on, p) for p in names}]
    days = sorted({r["day"] for r in past} | {on})[-KEPT_DAYS:]
    rows = [r for r in past + today if r["day"] in days]
    with store.locked(path):
        activity.replace(path, rows)
    denominator = len({r["id"] for own in projects_in(snapshot, name, notes).values() for r in own if r["status"] != "deprecated"})
    return dict(to_review=len(items), notes=denominator, trend={p: [r for r in rows if r["project"] == p] for p in sorted(names)},
                items=list(items.values())[:LISTED], omitted=max(0, len(items) - LISTED),
                actions=dict(stale="cli.py review_stale --project NAME, then keep, update or set_status",
                             possible_duplicate="read both with cli.py get ID, then cli.py forget ID",
                             broken_link="cli.py check_links --project NAME, then link or unlink"),
                note="Counts are kept on this computer for each day on which this report ran. A day without a row was not checked, "
                     "which is not zero findings. possible_duplicate is what suggest_merges finds by words, "
                     f"in the first {digest.SUGGEST_NOTES} notes of a project, without drafts.")


# ---- topics over time ----

MONTHS = re.compile(r"(\d{4}-(?:0[1-9]|1[0-2]))(?:\.\.(\d{4}-(?:0[1-9]|1[0-2])))?")
DEFINITIONS = dict(
    new="notes written in the period by you or an AI client",
    imported="notes made in the period that another source brought: an import, a captured session or text of other people. They are not counted as new",
    revised="notes whose text changed in the period",
    confirmed="notes that you kept as still true, or decisions that got an outcome, in the period",
    recalled="not known for a period: this computer counts recalls without their dates",
    volume="a number of notes says how much was written, not how well a subject is known")


def periods_of(asked):
    if not asked:
        year, month = map(int, brain.today()[:7].split("-"))
        asked = [f"{(year * 12 + month - 1 - n) // 12:04}-{(year * 12 + month - 1 - n) % 12 + 1:02}" for n in (2, 1, 0)]
    found = [MONTHS.fullmatch(p) for p in asked]
    if not all(found) or any(m[2] and m[2] < m[1] for m in found):
        raise ValueError("Write a period as 2026-01 or 2026-01..2026-03.")
    return [(m[0], m[1], m[2] or m[1]) for m in found]


def happened(row):
    """Return what happened to a note, as (month, what), from what its history still holds."""
    brought = store.from_others(row) or digest.origin(row)["origin"] != "not recorded"
    found = [(digest.local_day(row["created_at"])[:7], "imported" if brought else "new")]
    texts = [h["before"]["text"] for h in row["history"]] + [row["text"]]
    for number, change in enumerate(row["history"]):
        month = digest.local_day(change["at"])[:7]
        if texts[number] != texts[number + 1]:
            found.append((month, "revised"))
        if change["action"] in ("keep", "resolve"):
            found.append((month, "confirmed"))
    return found


def counts_of(rows, periods):
    events = {r["id"]: happened(r) for r in rows}
    return [dict(period=label, **{what: sum(any(w == what and first <= m <= last for m, w in events[r["id"]]) for r in rows)
                                  for what in ("new", "imported", "revised", "confirmed")}) for label, first, last in periods]


def open_questions(rows):
    return sum(r["status"] != "deprecated" and (bool(r.get("task")) and r["task"] != "done"
               or "decision" in r["tags"] and not decisions.decision(r)["outcome"]) for r in rows)


def topics(project="", periods=()):
    """Compare periods of months by project and tag. Reads only."""
    periods = periods_of(periods)
    snapshot = store.load()
    name, notes = scope(snapshot, project)
    recalls = activity.recalled(store.recalls_path())
    own = projects_in(snapshot, name, notes)

    def entry(project, tag, rows):
        return dict(project=project, tag=tag, notes=len(rows), periods=counts_of(rows, periods), open_questions_now=open_questions(rows),
                    notes_recalled_ever=None if recalls is None else sum(r["id"] in recalls for r in rows))

    every = list({r["id"]: r for rows in own.values() for r in rows}.values())
    rows = [entry(p, tag, [r for r in found if tag in r["tags"]]) for p, found in own.items()
            for tag in sorted({t for r in found for t in r["tags"] if overview.subject(t)})]
    gaps = []
    if recalls is None:
        gaps.append("Counting of recalls is off, so nothing is known about reuse.")
    else:
        gaps.append("Recalls have no dates, and it is not recorded when counting was off.")
    if every and (since := min(digest.local_day(r["created_at"])[:7] for r in every)) > min(p[1] for p in periods):
        gaps.append(f"The first note here is from {since}. Earlier months say nothing.")
    if any(r.get("revision", 1) - 1 > len(r["history"]) for r in every):
        gaps.append("Some notes no longer keep all their changes, so revised and confirmed can be too low.")
    return dict(total=entry("", "", every), projects=[entry(p, "", found) for p, found in own.items()], topics=rows,
                gaps=gaps, definitions=DEFINITIONS)


# ---- closeout before archiving ----

def closeout(project, seen=""):
    """Say what is still open in a project before it is archived. Reads only, and archives and moves nothing."""
    snapshot = store.load()
    name, notes = scope(snapshot, project)
    if not name:
        raise ValueError("Name the project.")
    rows = [r for r in notes.values() if brain.in_project(r, name) and r["status"] != "deprecated" and not digest.is_proposal(r)]
    mine = {r["id"] for r in rows}
    closed = {p for p, item in brain.about_projects(snapshot).items() if item["archived"]}
    cited = {}

    def cite(row, **more):
        cited[row["id"]] = row["revision"]
        return dict(id=row["id"], revision=row["revision"], project=row["project"], title=organize.title(row), **more, **store.mark(row))

    tasks = [r for r in rows if r.get("task")]
    chosen = [r for r in rows if "decision" in r["tags"]]
    is_open = lambda r: bool(r.get("task")) and r["task"] != "done"
    open_tasks = [cite(r, due=r.get("due") or "") for r in tasks if is_open(r) and r not in chosen]
    done = [cite(r) for r in tasks if not is_open(r) and r not in chosen]
    open_decisions = [cite(r) for r in chosen if not decisions.decision(r)["outcome"]]
    unclear = [cite(r, reasons=reasons) for r, reasons in digest.stale(snapshot, "", brain.today(), among=rows)]
    used = [cite(r, uses=sorted({e["target"] for e in r["links"] if e["target"] in mine}), open=is_open(r))
            for r in notes.values() if r["id"] not in mine and r["status"] != "deprecated" and not digest.is_proposal(r)
            and not closed.issuperset(brain.projects_of(r)) and any(e["target"] in mine for e in r["links"])]
    blockers = []
    for row in rows:
        for link in row["links"] if is_open(row) else ():
            other = notes.get(link["target"])
            if link["type"] == "depends_on" and link["target"] not in mine and (not other or is_open(other)):
                # Whether a note that may not be shown exists is not said.
                blockers.append(dict(task=cite(row), waits_for=cite(other) if other else "unavailable"))
    mark = hashlib.sha256(" ".join(sorted(f"{k}:{v}" for k, v in cited.items())).encode()).hexdigest()[:16]
    # The summary is one text, so it cannot carry the mark of one line.
    named = lambda item: "text of another person" if "from_others" in item else item["title"]
    lines = [f"Closeout of {name}, {brain.today()}", f"Done: {len(done)} tasks, {len(chosen) - len(open_decisions)} decisions.",
             *(f"Open task: {named(t)} ({t['id']})" for t in open_tasks),
             *(f"Open decision: {named(t)} ({t['id']})" for t in open_decisions), "Lessons to keep: "]
    return dict(project=name, open_tasks=open_tasks, done_tasks=done, open_decisions=open_decisions, unclear=unclear,
                used_by_active_projects=used, waiting_outside=blockers, summary="\n".join(lines), seen=mark,
                **(dict(changed_since_seen=seen != mark) if seen else {}),
                next=["Edit the summary and keep it with cli.py save_memory TEXT --project NAME.",
                      "To keep a follow-up in ordinary search after archiving, move that one note with cli.py update ID --project NAME "
                      "--expected_revision N. Everyone who can recall that project then gets it.",
                      "Archive only when you want to: cli.py set_project NAME --archived true --apply. Notes and their history stay."])


# ---- the command ----

def run(kind, project="", first="", second="", period=(), seen="", sections=(), out="", apply=False, among=(), dismiss="", days=30, query="", note="", version="", leave_out=(), repo="", pull=(), on=False, off=False, task="", discard="", forget=False):
    # lessons has a --dismiss of its own.
    if any((on, off, task, discard, forget)) or dismiss and kind != "lessons":
        return suggest.choose(kind, project, on, off, dismiss, task, discard, forget)
    if kind == "guide":
        import collect

        return collect.guide(project, sections, out, apply, seen)
    if kind in ("lessons", "faq", "compact"):
        import collect

        if kind == "lessons":
            return collect.lessons(among, dismiss)
        return collect.faq(project, apply, seen) if kind == "faq" else collect.compact(project, days, apply, seen)
    if kind == "reviews":
        return suggest.reviews(project, repo, pull)
    if kind == "fixes":
        return suggest.fixes(project, query, note, version)
    if kind == "preflight":
        return suggest.preflight(project, query, version, leave_out)
    if kind == "compare":
        return compare(project, first, second)
    if kind == "changes":
        return suggest.changes(project)
    if kind == "documents":
        return suggest.documents(project)
    if kind == "quality":
        return quality(project)
    if kind == "topics":
        return topics(project, period)
    return closeout(project, seen)
