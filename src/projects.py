"""What the page does with a whole project: show its summary, write a digest from its notes, empty it into the trash, and delete it
while its notes move to another one."""
import contextlib
import hashlib
import json
import logging
import os
import re
import secrets
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import brain
import decisions
import digest
import feed
import excluded
import hook
import organize
import overview
import portability
import sources
import store
import sync
import trash

DAYS = 30


def exact(snapshot, project):
    """Return the name if it still is a project of its own. The user saw this name, so what took its place is another project."""
    name = store.composed(project)
    if (now := brain.named_project(snapshot, name)) != name:
        raise ValueError(f"{name} is no longer a project of its own. The name now stands for {now}. Nothing was changed.")
    if not any(name in brain.projects_of(r) for r in snapshot.entries.values()):
        raise ValueError(f"There is no project {name} any more. Nothing was changed.")
    return name


def shown(project):
    """Return the summary notes of a project, as AI clients get them, and its newest digest that may be read."""
    snapshot = store.load()
    name = exact(snapshot, project)
    capsule = brain.get_prompt_capsule("project", name)
    found = digest.saved(snapshot, name, "", limit=None)
    newest = next((d for d in found if "text" in d), None)
    # The newest one has no text only when a source is in the trash or missing. The page says that it is left out.
    # An older one that is left out is not named: nothing shown here stands for it, and it is the newest once this one is gone.
    left_out = {k: found[0][k] for k in ("id", "revision", "start", "end", "confirmed")} if found and "text" not in found[0] else None
    if newest:
        # As it is stored, because the user confirms exactly this text here.
        newest["text"] = snapshot.entries[newest["id"]]["text"]
    return dict(project=name, summary={k: v for k, v in capsule.items() if k in ("text", "omitted", "from_others")}, digest=newest, left_out=left_out)


def core():
    """Return the slots of the core capsule with the notes behind them, and the notes with its tag that it leaves out, with the reason."""
    snapshot = store.load()
    found, slots = brain.capsule(snapshot, "core")
    note = lambda row: dict(id=row["id"], **brain.glimpse(row))
    return dict(slots=[dict(slot=s, notes=[note(r) for r in slots.get(s, [])], used=s not in found["omitted"], too_long=s in found["too_long"])
                       for s in brain.CAPSULE_SLOTS["core"]],
                left_out=[dict(note(snapshot.entries[e["id"]]), reason=e["reason"]) for e in found["invalid_entries"]])


def write_digest(project):
    """Save the first lines of the notes of the last days as a proposal that the user confirms. No model writes a text here."""
    snapshot = store.load()
    name, end = exact(snapshot, project), date.fromisoformat(brain.today()) + timedelta(days=1)
    start = (end - timedelta(days=DAYS)).isoformat()
    # As in the patterns of the week, text by other people stays out.
    rows = sorted((r for r in digest.eligible(snapshot, name, "", start, end.isoformat()) if not store.from_others(r)), key=digest.changed_on, reverse=True)
    if not rows:
        raise ValueError(f"This project has no notes of your own from the last {DAYS} days.")
    used = rows[:digest.MAX_SOURCES]
    lines = [f"- {digest.excerpt(organize.title(r), 120)['text']}" for r in used]
    head = f"First lines of {f'the newest {len(used)} of ' if len(rows) > len(used) else ''}{len(rows)} notes in {name}, {start} to {brain.today()}. A list, not a written summary."
    return brain.save_digest(name, head + "\n\n" + "\n".join(lines), start, end.isoformat(), [brain.Source(id=r["id"], revision=r["revision"]) for r in used])


def empty(project, apply=False, seen=None):
    """Move the notes of a project to the trash, also those that wait for review. Read-only without apply.

    seen: what the preview returned, which stands for the notes the user agreed to. With others by now, the answer is a
    new preview. unconfirmed in the result counts notes in undo of which nobody knows whether they were moved.
    The note with the description of the project stays, and so do standing instructions and notes of other projects that
    were added to this one. restore takes the undo of the result.
    """
    trash.user_only()
    first = store.load()
    if first.format == 1:
        raise ValueError(f"The original format has no trash. {store.MIGRATE_HINT}")
    name = exact(first, project)

    def chosen(snapshot):
        rows = {k: r for k, r in snapshot.entries.items() if r["project"] == name and not r.get("deleted_at") and brain.PROFILE not in r["tags"]}
        # The history does not hold an approval, so no undo brings one back.
        standing = [k for k, r in rows.items() if store.in_force(r)]
        rows = {k: r for k, r in rows.items() if k not in standing}
        found = organize.dependents(snapshot, rows)
        mark = found.pop("seen")
        # With dependents, of the revisions of both, so that a change of either asks again. Without, of the chosen notes.
        return rows, len(standing), found, mark if found["count"] else hashlib.sha256(" ".join(sorted(rows)).encode()).hexdigest()

    rows, standing, found, mark = chosen(first)
    report = dict(project=name, count=len(rows), held=sum(map(digest.is_held, rows.values())), standing=standing, applied=False,
                  dependents=found, seen=mark)
    if not apply or seen != mark:
        return report
    stamp, left, back, planned = store.now(), list(rows), [], []

    asked = []

    def change(snapshot):
        # Only the first commit asks: the later ones find fewer notes by design.
        now = None if back else chosen(snapshot)
        # Without dependents, a note that changed only stays behind, as below.
        if now and now[3] != mark and (found["count"] or now[2]["count"]):
            asked[:] = [True]
            return [], {}
        # Only what the user was asked about. One that somebody changed or moved in the meantime stays.
        changed = {}
        for key in left:
            row = snapshot.entries.get(key)
            if row and row["revision"] == rows[key]["revision"]:
                row = store.revise(row, "forget", deleted_at=stamp)
                row["updated_at"] = row["history"][-1]["at"] = stamp
                changed[key] = row
        batch = portability.first_batch(changed, store.FILES_PER_COMMIT)
        planned[:] = [dict(id=k, revision=r["revision"], to=rows[k]["revision"]) for k, r in batch.items()]
        return list(planned), batch

    while left:
        try:
            moved = store.mutate(change, "Move memory to trash")
        except (ValueError, RuntimeError) as error:
            moved = []
            if isinstance(error, store.Unconfirmed):
                try:
                    now = store.load().entries
                except (ValueError, RuntimeError):
                    return dict(report, applied=True, count=len(back), undo=back + planned, unconfirmed=len(planned), stopped=str(error))
                moved = [p for p in planned if any(h["at"] == stamp for h in now.get(p["id"], {}).get("history", ()))]
            if not moved:
                if not back:
                    raise
                return dict(report, applied=True, count=len(back), undo=back, stopped=str(error))
        if asked:
            return empty(project)
        if not moved:
            break
        back += moved
        gone = {m["id"] for m in moved}
        left = [k for k in left if k not in gone]
    return dict(report, applied=bool(back), count=len(back), undo=back)


def back_already(items):
    """Return (the undo of the items that came back before, the items that did not). One that never went away is in neither."""
    now, back, left = store.load().entries, [], []
    for item in items:
        row = now.get(item["id"]) or dict(revision=0, history=[])
        if any(h["action"] == "undo" and h["before"]["revision"] == item["revision"] for h in row["history"]):
            back.append(dict(id=item["id"], revision=item["revision"] + 1, to=item["revision"]))
        elif row["revision"] != item["to"]:
            left.append(item)
    return back, left


def restore(items):
    """Take an emptied project back with overview.undo_changes, in as many commits as it takes.

    When it stops on the way, stopped says why, and left holds what restore takes to go on.
    """
    size, done, came = store.FILES_PER_COMMIT, dict(applied=True, count=0, kept=[], undo=[]), []
    try:
        # A try that nobody confirmed can have brought some back.
        came, items = back_already(items)
        while items:
            part = items[:size]
            try:
                made = overview.undo_changes(part, True, most=len(part))
            except ValueError:
                # The history that an undo adds makes a file larger, so a full commit may not hold as many.
                if len(part) == 1:
                    raise
                size = len(part) // 2
                continue
            done = dict(done, count=done["count"] + made["count"], kept=[*done["kept"], *made["kept"]], undo=[*done["undo"], *made["undo"]])
            items = items[size:]
    except (ValueError, RuntimeError) as error:
        if isinstance(error, store.Unconfirmed):
            with contextlib.suppress(ValueError, RuntimeError):
                more, items = back_already(items)
                came += more
        if items:
            done.update(left=items, stopped=str(error))
    return dict(done, count=done["count"] + len(came), undo=[*came, *done["undo"]])


# ---- delete a project and keep its notes ----

def states(module, folder):
    """Return {name: state} of the feeds or the synced services of this repository. One that cannot be read counts as none."""
    found, copy = {}, store.cache_path(store.repository())
    for path in sorted((copy.parent / folder).glob(f"{copy.stem}--*.json")):
        name = path.stem.removeprefix(f"{copy.stem}--")
        with contextlib.suppress(ValueError, OSError):
            if state := getattr(module, "load" if module is feed else "status")(name):
                found[name] = state
    return found


def named_in(name, target):
    """Return the settings of this computer that name a project, as {kind: values}, and the feeds that only read the target."""
    same = lambda other: excluded.folded(other) == excluded.folded(name)
    found, feeds = {}, states(feed, "feed")
    # Settings that cannot be read are no reason to say that none names the project.
    try:
        found["excluded"] = [name] if excluded.name_excluded(name) else []
        found["folders"] = [folder for folder, project in excluded.settings()[2].items() if same(project)]
        found["rules"] = [f"{provider}:{project}" for provider, project in sources.rules() or () if same(project)]
    except (RuntimeError, OSError, ValueError):
        found["unreadable"] = ["hooks.json, sources.json"]
    found["feeds"] = [n for n, state in feeds.items() if name in state["projects"]]
    found["services"] = [n for n, state in states(sync, "sync").items() if same(state["project"])]
    return ({k: v for k, v in found.items() if v}, [n for n, state in feeds.items() if target in state["projects"] and name not in state["projects"]])


def with_tags(row, change):
    """Return a note with other tags. A restore from the trash reads the state before it went there, so that one gets them too."""
    if not row.get("deleted_at") or not row["history"]:
        return dict(row, tags=change(row["tags"]))
    last = row["history"][-1]
    before = dict(last["before"], tags=change(last["before"]["tags"]))
    return dict(row, tags=change(row["tags"]), history=[*row["history"][:-1], dict(last, before=before)])


def leaving(snapshot, name, target):
    """Return ({note ID: note} of all that changes, in the order to save it, the IDs of the notes that move, those of notes of other
    projects that were in this one too, the notes that describe it)."""
    own = {k: r for k, r in snapshot.entries.items() if r["project"] == name}
    about = {k: r for k, r in own.items() if brain.PROFILE in r["tags"]}
    changed = brain.carried(snapshot, name, target, stays=about)
    for key in changed.keys() & own:
        # Another name of the project must not lead to the target.
        changed[key] = with_tags(changed[key], lambda tags: [t for t in tags if not t.startswith(brain.ALIAS)])
    return changed, changed.keys() & own.keys(), {k for k in changed.keys() - own if brain.in_project(snapshot.entries[k], name)}, about


def exposed(snapshot, name, target, changed):
    """Return (why a move is refused, the notes that stop it), or None. Hooks and searches that name no project must not find more than before."""
    hidden = organize.left_out(snapshot) | organize.excluded({target})
    closed = {p for p, item in brain.about_projects(snapshot).items() if item["archived"]}
    pairs = [(k, *(set(brain.projects_of(r)) for r in (snapshot.entries[k], row))) for k, row in changed.items()]
    if keys := [k for k, before, after in pairs if hidden & before and not hidden & after]:
        return (f"The session hooks leave out notes of {name} on this computer, and they would no longer do so. "
                "Choose a project that they leave out too, or change what they leave out first."), keys
    if keys := [k for k, before, after in pairs if closed >= before and not closed >= after]:
        return (f"{name} is archived and {target} is not, so AI clients would find these notes without naming the project. "
                "Choose an archived project, or take this one out of the archive first."), keys
    # An instruction of default can come up in other projects too, and nobody approved it for those.
    if target == "default" and (keys := [k for k, r in changed.items() if snapshot.entries[k]["project"] == name and r.get("approved") and not r.get("deleted_at")]):
        return (f"{name} has standing instructions in use, which could then come up in other projects. Choose another project than default, "
                "or stop each one first with: cli.py set_standing_instruction ID stop"), keys


def steps(change, message, undo):
    """Run change(snapshot) -> (whether it went on, changed notes) in as many commits as it takes. Return why it stopped, or None.

    undo: the record in which change notes what it moves.
    """
    try:
        more = True
        while more:
            with store.checked(lambda *_, first=deepcopy(undo): taking_out(undo, first)):
                more = store.mutate(change, message, owns=brain.MOVED)
    except (ValueError, RuntimeError) as error:
        return error


def delete(project, target="default", apply=False, seen=None):
    """Delete a project and move its notes to another one, also those in the trash or held for review. Read-only without apply.

    seen: what the preview returned, which stands for the notes and the target the user agreed to. With others by now, the
    answer is a new preview. The description goes to the trash last, so that until then the project stays archived and a
    run after a stop finds it. undo in the result is for undelete. It also covers a commit that nobody confirmed.
    """
    trash.user_only()
    first = store.load()
    if first.format == 1:
        raise ValueError(f"The original format has no trash. {store.MIGRATE_HINT}")
    name, target = exact(first, project), store.composed(target.strip()) or "default"
    if target != "default":
        target = exact(first, target)
    if target == name:
        raise ValueError("Choose another project for the notes.")
    changed, moved, others, about = leaving(first, name, target)
    described = {k: r for k, r in about.items() if not r.get("deleted_at")}
    if not moved and not described and not others:
        raise ValueError(f"There is no project {name} any more. Nothing was changed.")
    live = [r for k, r in first.entries.items() if k in moved and not r.get("deleted_at")]
    starts = {organize.title(r) for r in brain.live(first) if r["project"] == target}
    slots = lambda p: {s for s, rows in brain.capsule(first, "project", p)[1].items() if rows}
    settings, readers = named_in(name, target)
    report = dict(project=name, target=target, applied=False, count=len(live), in_trash=len(moved) - len(live), held=sum(map(digest.is_held, live)),
                  standing=sum(bool(r.get("approved")) for r in live), added=len(others), about=brain.project_view(brain.about_projects(first).get(name)),
                  same_titles=sum(organize.title(r) in starts for r in live if not digest.is_held(r)), same_slots=sorted(slots(name) & slots(target)),
                  target_archived=bool(brain.about_projects(first).get(target, {}).get("archived")), linked=sum(any(e["target"] in described for e in r["links"]) for r in brain.live(first)), settings=settings, readers=readers, damaged=len(first.skipped),
                  seen=hashlib.sha256(" ".join([target, *sorted(moved), *sorted(described), *sorted(others)]).encode()).hexdigest())
    undo = begun("delete", name, target, first)
    # What an earlier run that stopped has moved already.
    earlier, sizes = set(undo["notes"]), lambda: [len(undo[k]) for k in ("notes", "added", "marks", "about")]
    start = sizes()

    def change(snapshot):
        changed, _, _, about = leaving(snapshot, name, target)
        if found := exposed(snapshot, name, target, changed):
            raise ValueError(found[0])
        if not changed:
            stamp = store.now()
            changed = {k: store.revise(r, "forget", deleted_at=stamp) for k, r in about.items() if not r.get("deleted_at")}
            if changed:
                # Not added to the list, because this runs again when another computer was faster.
                undo["about"] = [dict(id=k, revision=r["revision"], to=r["revision"] - 1) for k, r in changed.items()]
        else:
            changed = portability.first_batch(changed, store.FILES_PER_COMMIT)
            note(undo, snapshot, changed)
        keep(undo)
        return bool(changed), changed

    try:
        # First, because it also says when the settings cannot be read.
        limit = brain.lost_exclusion(name, target)
        if "exclusion" in limit:
            raise ValueError(limit["exclusion"])
        if found := exposed(first, name, target, changed):
            report["blocking"] = [dict(id=k, title=organize.title(digest.masked(first.entries[k])), **store.mark(first.entries[k])) for k in found[1]]
            raise ValueError(found[0])
        store.prepared(first, changed, owns=brain.MOVED)
    except ValueError as error:
        if apply:
            raise
        return dict(report, refused=str(error))
    report.update(limit)
    if not apply or seen != report["seen"]:
        return report
    error = steps(change, "Move project", undo)
    if error and sizes() == start:
        raise error
    undo["stopped"] = bool(error)
    keep(undo)
    if error:
        unsent(undo)
    # The run ends only when the project is empty, so a note that was saved into it meanwhile moved too. One that another computer
    # moved away is in neither. The undo also names notes of a commit that was refused, so the notes themselves tell.
    now = {}
    with contextlib.suppress(ValueError, RuntimeError):
        now = store.load().entries
    late = undo["notes"].keys() - moved - earlier
    return dict(report, applied=True, undo=undo, late=sum(k in now and now[k]["project"] == target for k in late),
                elsewhere=dict(Counter(sorted(now[k]["project"] for k in {*moved, *described} if k in now and now[k]["project"] not in (name, target)))),
                **(dict(stopped=str(error)) if error else {}))


def begun(kind, name, target, snapshot, key=""):
    """Return an empty record of a change that brings the notes of one project into another, for undelete and take_back.

    It goes on with the record of the same change when that one stopped halfway, so that one undo takes both runs back.
    """
    for old in records():
        # After the first half of a rename the new name exists, so the second half looks like a merge.
        same = old["key"] == key if key else old["kind"] in MOVES and (old["kind"] == "delete") == (kind == "delete") and old["stopped"]
        if same and (old["project"], old["target"]) == (name, target):
            return old
    widened = False
    # Settings that cannot be read stop the change itself, with the reason.
    with contextlib.suppress(RuntimeError, OSError, ValueError):
        widened = excluded.name_excluded(target) and not excluded.name_excluded(name)
    return dict(key=key or secrets.token_hex(16), kind=kind, at=store.now(), stopped=True, project=name, target=target, notes={}, added={}, marks=[], about=[],
                archived=bool(brain.about_projects(snapshot).get(name, {}).get("archived")), widened=widened)


def note(undo, snapshot, changed):
    """Add to a record what the next commit moves. It may run again for the same notes, when another computer was faster."""
    name, target, undo["last"] = undo["project"], undo["target"], list(changed)
    for key, row in changed.items():
        if not (old := snapshot.entries.get(key)):
            continue
        if old.get("source") != row.get("source"):
            undo["marks"].append([key, old["source"], row["source"]])
        moved, trashed = old["project"] == name and row["project"] == target, row.get("deleted_at")
        if moved or old["project"] == row["project"] and set(old["tags"]) != set(row["tags"]):
            # The history says the rest, but that of a note in the trash does not show a move, and loses the one before when that is undone.
            undo["notes" if moved else "added"][key] = dict(
                dict(tags=[t for t in old["tags"] if t not in row["tags"]], drop=[t for t in row["tags"] if t not in old["tags"]]) if trashed or not moved else {},
                revision=old["revision"], **({} if trashed else dict(at=row["history"][-1]["at"])))
        elif trashed and (item := undo["notes"].get(key) or undo["added"].get(key)):
            # In the trash only the revision tells what the change made of the note, and new marks are one more.
            item["revision"] = old["revision"]


def taking_out(undo, first):
    """Return what puts a record back as it was first, when a commit lost against another computer, which can have made the same change."""
    def refused():
        undo.clear()
        undo.update(deepcopy(first), last=[])
        keep(undo)
    return refused


# How many living notes tell whether a commit arrived. One is enough, but each can be deleted for good or lose its oldest versions.
WITNESSES = 20


def arrived(item, rows):
    """Say whether the commit that moved a note is known to have arrived. A commit arrives as a whole."""
    return "seen" not in item or any(h["action"] == "move" and (h["before"].get("revision"), h["at"]) == (revision, at)
                                     for key, revision, at in item["seen"] if key in rows for h in rows[key]["history"])


def judged(undo, rows):
    """Take the question of arrived out of a record where the answer is yes, and return whether it did so.

    The first commit of an undo can push the move out of the history of a witness, and the next one would then find none.
    """
    sure = [i for part in ("notes", "added") for i in undo[part].values() if "seen" in i and arrived(i, rows)]
    for item in sure:
        del item["seen"]
    return bool(sure)


def unsent(undo):
    """Take out of a record what a commit that failed did not change, or its undo would take the same change by another computer back.

    With GitHub out of reach here too, nobody knows whether the last commit arrived. The history of a note in the trash will not tell, so such
    a note gets the living notes of the same commit, whose history will: see arrived.
    """
    try:
        rows, name = store.load().entries, undo["project"]
    except (ValueError, RuntimeError):
        rows, copy = {}, store.read_cache(store.repository())
        # The copy on this computer has each commit that was confirmed. A damaged one shows none.
        with contextlib.suppress(ValueError):
            rows = copy and store.parse(copy["repo"], "", copy["head"], {path: text for path, (_, text) in copy["blobs"].items()}).entries or {}
        last = {k: i for part in ("notes", "added") for k, i in undo[part].items() if k in undo.get("last", ())}
        seen = [[k, i["revision"], i["at"]] for k, i in last.items() if "at" in i][:WITNESSES]
        for key, item in last.items():
            if "at" not in item and not (key in rows and rows[key]["revision"] > item["revision"]):
                item["seen"] = seen
        keep(undo)
    else:
        for part in ("notes", "added"):
            undo[part] = {k: i for k, i in undo[part].items() if not (k in rows and rows[k]["revision"] == i["revision"] and brain.in_project(rows[k], name))}
        undo["marks"] = [m for m in undo["marks"] if m[0] not in rows or rows[m[0]].get("source") != m[1]]
        undo["about"] = [i for i in undo["about"] if i["id"] not in rows or rows[i["id"]]["revision"] != i["to"]]
        keep(undo)


AGAIN, UNKNOWN, GONE = "It moved again since then.", "Its history no longer shows this change.", "It is gone."
CHANGED = "It changed since then."
OTHERS = "Other notes are in its project, so its description stays."
UNSURE = "Nobody knows whether this change moved it or another one did."
DESCRIBED = "Its old project has another description now."


def way_back(row, item, name, target, own):
    """Return (its project before the change of the record, the tags that it lost, those that it got). None: it is back. Or why it stays."""
    sign = lambda s: (s["project"], brain.in_project(s, name), brain.in_project(s, target))
    states = [*(h["before"] for h in row["history"]), row]
    turns = [at for at, (one, two) in enumerate(zip(states, states[1:])) if sign(one) != sign(two)]
    # The time tells this move from the same one made by another computer.
    at = next((at for at in turns if row["history"][at]["action"] == "move" and states[at].get("revision") == item["revision"] and row["history"][at]["at"] == item.get("at")), None)
    # A move of a note in the trash also changes the state before it, which then can show the name of a later move.
    if at is not None and ((states[at]["project"], states[at + 1]["project"]) == (name, target) if own else {*item.get("drop", ())} <= {*states[at + 1]["tags"]}):
        before, after = states[at], states[at + 1]
        # Moves of the whole project on to another name and back are fine. Back in the old project and out again is another change.
        if sign(row) == sign(after) and sign(before) not in map(sign, states[at + 1:]) and all(row["history"][n]["action"] == "move" for n in turns if n > at):
            # Of a note that was only added to the project, the change moved no more than tags.
            return name if own else row["project"], [t for t in before["tags"] if t not in after["tags"]], [t for t in after["tags"] if t not in before["tags"]]
        if own or sign(row) == sign(before):
            return None if sign(row) == sign(before) else AGAIN
    if row["project"] == name if own else "tags" in item and {*item["tags"]} <= {*row["tags"]} and not {*item["drop"]} & {*row["tags"]}:
        return None
    # Without the time of this move, it was the same one by another computer.
    if not own and "tags" in item and {*item["drop"]} <= {*row["tags"]} and ("at" not in item or any(h["at"] == item["at"] for h in row["history"])):
        # shortcut: moves of a note in the trash leave no trace, so there the tags alone tell that the later ones were taken back.
        before = sign(dict(row, tags=[*(t for t in row["tags"] if t not in item["drop"]), *item["tags"]]))
        later = [n for n, s in enumerate(states) if s.get("revision", 0) > item["revision"]]
        if before not in [sign(states[n]) for n in later] and all(row["history"][n]["action"] == "move" for n in turns if n + 1 in later):
            return row["project"], item["tags"], item["drop"]
    if own and "tags" in item and row["project"] == target:
        there = next((at for at, s in enumerate(states) if s.get("deleted_at") and s.get("revision") == item["revision"] + 1), None)
        if there is not None and not [n for n in turns if n >= there]:
            return name, item["tags"], item["drop"]
    return AGAIN if row["project"] != target or any(s["project"] == name for s in states) else UNKNOWN


def returning(snapshot, undo):
    """Return ({note ID: note} of what goes back to the project it came from, {note ID: why it stays})."""
    name, target, changed, stays = undo["project"], undo["target"], {}, {}
    described = (brain.about_projects(snapshot).get(name) or {}).get("profile")
    for own in (True, False):
        for key, item in undo["notes" if own else "added"].items():
            if not (row := snapshot.entries.get(key)):
                stays[key] = GONE
                continue
            found = way_back(row, item, name, target, own)
            if isinstance(found, str):
                stays[key] = found
            elif found and not arrived(item, snapshot.entries):
                stays[key] = UNSURE
            # One that has its place and its tags again is back, whatever its history says, or the undo would never end.
            elif found and (found[0] != row["project"] or {*found[1]} - {*row["tags"]} or {*found[2]} & {*row["tags"]}):
                back = put_back(row, item, *found)
                if own and brain.PROFILE in back["tags"] and described and described["id"] != key:
                    stays[key] = DESCRIBED
                else:
                    changed[key] = back
    return changed, stays


def put_back(row, item, project, more, drop):
    """Return a note as it is now, under this project name and with the tags that a move took or gave put right."""
    state = lambda s: dict(store.renamed(s, project), tags=list(dict.fromkeys([*(t for t in s["tags"] if t not in drop), *more])))
    out = state(row)
    # An instruction of default can come up everywhere, and what was approved since then was approved for the other project only.
    if project == "default" != row["project"]:
        try:
            decisions.refuse_common(project, out["tags"])
            fits = row["revision"] == item["revision"] + 1
        except ValueError:
            fits = False
        if not fits:
            out.pop("approved", None)
    if row.get("deleted_at"):
        past = [*row["history"][:-1], dict(row["history"][-1], before=state(row["history"][-1]["before"]))] if row["history"] else []
        return dict(out, revision=row["revision"] + 1, history=past)
    return dict(out, **{k: v for k, v in store.revise(row, "move").items() if k in ("revision", "history")})


def permitted(snapshot, undo, changed):
    """Refuse an undo that would show notes to hooks or searches that the change had kept them from. Return how many notes leave an archived project."""
    name, target, ids = undo["project"], undo["target"], {i["id"] for i in undo["about"]}
    # Taken into a project that the hooks leave out, the notes came from one that they did not, so back there is no new place.
    if not undo["widened"] and (why := brain.lost_exclusion(target, name).get("exclusion")):
        raise ValueError(why)
    back = {k: {f: v for f, v in r.items() if f != "deleted_at"} for k in ids if (r := snapshot.entries.get(k)) and r.get("deleted_at")}
    now, then = (brain.about_projects(s) for s in (snapshot, replace(snapshot, entries={**snapshot.entries, **back, **changed})))
    about = then.get(name) or dict(profile=None, archived=False)
    # Its own description, back without the mark, was taken out of the archive by the user since then.
    if undo["archived"] and not (about["profile"] and (about["archived"] or about["profile"]["id"] in {*undo["notes"], *ids})):
        raise ValueError(f"{name} was archived, and its description did not come back, so its notes stay where they are.")
    # Each note where it is and where it goes, and not only the two names of the change.
    hidden = (organize.left_out(snapshot) | organize.excluded({name, target})) - ({target} if undo["widened"] else set())
    if any(hidden & {*brain.projects_of(snapshot.entries[k])} and not hidden & {*brain.projects_of(r)} for k, r in changed.items()):
        raise ValueError("The session hooks leave out some of these notes on this computer, and they would no longer do so.")
    return leaving_archive(snapshot, replace(snapshot, entries={**snapshot.entries, **back, **changed}))


def switched_off(first, then, undo):
    """Return the standing instructions that are in use in the first {note ID: note} and not in the second, or that the change of the record switched off."""
    return [k for k, r in then.items() if k in first and (store.in_force(first[k]) or k in undo.get("off", ())) and not r.get("deleted_at") and not store.in_force(r)]


def leaving_archive(first, then):
    """Return how many notes only archived projects hold in the first library, and not in the second."""
    was, will = ({p for p, item in brain.about_projects(s).items() if item["archived"]} for s in (first, then))
    return sum(k in then.entries and not then.entries[k].get("deleted_at") and not r.get("deleted_at") and was.issuperset(brain.projects_of(r))
               and not will.issuperset(brain.projects_of(then.entries[k])) for k, r in first.entries.items())


def undelete(undo):
    """Take a deleted, renamed or merged project back. When it stops on the way, stopped says why, and the same call goes on.

    A note keeps what was changed in it since then. One that went to a third project, or for good, stays where it is, and so
    does one whose history does not show that a move brought it from that project. undo in the result names the record that
    takes this undo back. undo: a record. Of one that the page sends, only its key counts if this computer has the record.
    """
    trash.user_only()
    if known := one(undo.get("key")):
        undo = known
    else:
        rows = store.load().entries
        undo = dict(undo, widened=False, archived=bool(undo["archived"]) or any(i["id"] not in rows for i in undo["about"]))
    name, target, tags = undo["project"], undo["target"], undo["notes"].keys()
    if (not all(isinstance(t, str) for t in (name, target, *(t for n in [*undo["notes"].values(), *undo["added"].values()] for k in ("tags", "drop") for t in n.get(k, ())), *(t for m in undo["marks"] for t in m)))
            or not name or name == target or any(len(m) != 3 for m in undo["marks"])):
        raise ValueError("Unknown choice.")
    snapshot = store.load()
    if judged(undo, snapshot.entries) and known:
        keep(undo)
    changed, _ = returning(snapshot, undo)
    opens, off = permitted(snapshot, undo, changed), switched_off(snapshot.entries, changed, undo)
    back = begun("back", target, name, snapshot, opposite(undo.get("key") or secrets.token_hex(16)))
    # Of the other project only what goes back now counts, and that is archived by its description alone.
    if back["archived"] and not one(back["key"]):
        back["archived"] = (brain.about_projects(snapshot)[target]["profile"] or {}).get("id") in tags

    def described(items):
        if items:
            back["about"] = [*back["about"], *overview.undo_changes(items, True)["undo"]]
            keep(back)
    in_trash = lambda item: bool(snapshot.entries.get(item["id"], {}).get("deleted_at"))
    # First, so that an archived project is archived again before its notes are back.
    described([i for i in undo["about"] if in_trash(i)])

    def change(snapshot):
        changed, _ = returning(snapshot, undo)
        permitted(snapshot, undo, changed)
        # The marks come last. Before that, a digest could be up to date with only some of its sources back.
        # Without a note that went back they belong to the same move by another computer.
        for key, old, new in () if changed or not (back["notes"] or back["added"]) else reversed(undo["marks"]):
            row = snapshot.entries.get(key)
            if row and row.get("source") == new and digest.MARK.fullmatch(old) and any(h["action"] == "forget" or h["before"].get("source") == old for h in row["history"]):
                changed[key] = brain.with_marks(brain.stepped(row), old)
        # The description first, for the same reason.
        changed = dict(sorted(changed.items(), key=lambda pair: (brain.PROFILE not in pair[1]["tags"], not brain.names_project(pair[1]))))
        total, changed = len(changed), portability.first_batch(changed, store.FILES_PER_COMMIT)
        # What was added under the other name since then stays there, so nothing else would end the move.
        changed = brain.opened(changed) if len(changed) < total else {**changed, **brain.ended(snapshot, changed, without=target)}
        if changed:
            note(back, snapshot, changed)
            # Taking this undo back does not switch them on again, and has to say so.
            back["off"] = sorted({*back.get("off", ()), *switched_off(snapshot.entries, changed, undo)})
            keep(back)
        return bool(changed), changed
    error = steps(change, "Move project", back)
    if isinstance(error, ValueError):
        raise error
    if error:
        unsent(back)
        with contextlib.suppress(ValueError, RuntimeError):
            # The description and the last notes can be in two commits, so until the undo goes on more can be found.
            then = store.load()
            opens, off = leaving_archive(snapshot, then), switched_off(snapshot.entries, {k: then.entries[k] for k in changed if k in then.entries}, undo)
        return dict(count=0, kept=0, stopped=str(error), **(dict(opens=opens) if opens else {}), **(dict(switched_off=len(off)) if off else {}))
    # When this takes an undo back, the description goes to the trash again, and last as in delete.
    # With notes of somebody else still there it stays, or they would leave the archive with it.
    rows, ids = store.load().entries, {i["id"] for i in undo["about"]}
    if not any(r["project"] == target for k, r in rows.items() if k not in ids):
        described([i for i in undo["about"] if not in_trash(i) and rows.get(i["id"], {}).get("revision") == i["revision"]])
    after = store.load().entries
    home = [k for k in tags if k in after and after[k]["project"] == name]
    lost = back_already(undo["about"])[1]
    unsure = sum(k in undo["added"] and why == UNSURE for k, why in returning(store.load(), undo)[1].items())
    # What another run brought back already is not counted again.
    count = sum(snapshot.entries[k]["project"] != name for k in home if k in snapshot.entries)
    if undo.get("key") and (home or undo["about"] and not lost):
        dropped(undo["key"])
    if saved := any(back[k] for k in ("notes", "added", "about")):
        back["stopped"] = False
        keep(back)
    return dict(count=count, kept=len(tags) - len(home) + len(lost) + unsure, **(dict(undo=back["key"]) if saved and one(back["key"]) else {}), **(dict(opens=opens) if opens else {}), **(dict(switched_off=len(off)) if off else {}))


# ---- take a large change back after a restart ----

RECORDS, RECORD_DAYS, SHOWN = 20, 30, 20
NOT_KEPT = "This change is no longer kept here, or it was taken back already."
# Of these a record says which project went into which. back is the undo of one.
MOVES = ("rename", "merge", "delete", "back")

# What each kind of record must hold: an import, the other changes of notes and the moves.
PARTS = {"import": dict(receipts=list), False: dict(items=list), True: dict(notes=dict, added=dict, marks=list, about=list)}


def opposite(key):
    """Return the key of the record of taking a change back, the same after a stop."""
    return hashlib.sha256(f"undo {key}".encode()).hexdigest()[:32]


def record_path(key):
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
        raise ValueError("Unknown choice.")
    copy = store.cache_path(store.repository())
    return copy.parent / "undo" / f"{copy.stem}--{key}.json"


def owner():
    return dict(version=1, repository=store.repository(), account=os.environ.get("BRAIN_GH_USER", "").casefold())


def sealed(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


def records():
    """Return what the page changed in many notes at once on this computer, newest first. A damaged or foreign file counts as none."""
    copy, found = store.cache_path(store.repository()), []
    oldest = (datetime.now(timezone.utc) - timedelta(days=RECORD_DAYS)).isoformat()
    for path in (copy.parent / "undo").glob(f"{copy.stem}--*.json"):
        with contextlib.suppress(ValueError, OSError, KeyError, TypeError, RecursionError):
            file = json.loads(path.read_text("utf-8"))
            record = file["record"]
            whole = all(isinstance(record[k], t) for k, t in PARTS[record["kind"] if record["kind"] == "import" else record["kind"] in MOVES].items())
            if whole and file["seal"] == sealed(record) and owner().items() <= record.items() and record["at"] >= oldest and record_path(record["key"]) == path:
                found.append(record)
    return sorted(found, key=lambda r: r["at"], reverse=True)[:RECORDS]


def one(key):
    return next((r for r in records() if r["key"] == key), None)


def keep(record):
    """Save a record before its commit. It only says where to look: what is written comes from the notes and their history.

    The history alone cannot name the notes of one change. A move gives each note its own time and no group, does not show
    in the history of a note in the trash, and is gone after as many changes as a note keeps versions. The record holds IDs,
    revisions, project names and the tags that a move changed, but no text. A computer that cannot write it still makes
    the change, which can then be taken back only until the page is loaded again.
    """
    record.update(owner())
    try:
        path = record_path(record["key"])
        fresh = not path.exists()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        hook.replace(path, json.dumps(dict(seal=sealed(record), record=record)))
        if fresh:
            # The name of another repository can begin like this one.
            for old in sorted((p for p in path.parent.glob(f"{path.name[:-37]}*.json") if len(p.name) == len(path.name)), key=lambda p: p.stat().st_mtime, reverse=True)[RECORDS:]:
                old.unlink(missing_ok=True)
    except OSError as error:
        logging.getLogger(__name__).warning("The undo of this change could not be saved: %s", error.strerror)


def dropped(key):
    with contextlib.suppress(OSError):
        record_path(key).unlink(missing_ok=True)


def rename(source, target, apply=False, seen=None):
    """Rename or merge a project as move_project does, and keep what taking it back needs. undo in the result names it.

    seen: target_exists of the preview. When it is another one now, nothing moves, because a rename is no merge.
    """
    if not apply:
        return brain.move_project(source, target)
    first, undo = store.load(), None
    name, into = (store.composed(p.strip()) for p in (source, target))
    # The original format has no history that could show what moved.
    if first.format == 2 and name and into and name != into:
        exists = any(into in brain.projects_of(r) for r in first.entries.values())
        taken = any(r["project"] == into for r in first.entries.values())
        undo = begun("merge" if exists else "rename", name, into, first)
        # One that stopped goes on, and its own notes are under the new name.
        # The record also names notes of a commit that never arrived, so the notes themselves tell.
        unmoved = not any(k in first.entries and brain.in_project(first.entries[k], into) for part in ("notes", "added") for k in undo[part])
        if unmoved:
            undo["kind"] = "merge" if exists else "rename"

    def before(snapshot, rows):
        nonlocal unmoved
        if unmoved and seen is not None and seen != any(into in brain.projects_of(r) for r in snapshot.entries.values()):
            raise ValueError(f"Since the preview, the project {into} was made or removed elsewhere. Nothing was moved. Preview the move again.")
        # The preview showed a new name. Under one that somebody took since then, the project would leave the archive.
        if not taken and any({brain.PROFILE, brain.ARCHIVED} <= {*snapshot.entries[k]["tags"]} and brain.ARCHIVED not in r["tags"] for k, r in rows.items()):
            raise ValueError(f"There is a project {into} already.")
        earlier = deepcopy(undo)
        note(undo, snapshot, rows)
        keep(undo)
        first_one, unmoved = unmoved, False

        def refused():
            nonlocal unmoved
            unmoved = first_one
            taking_out(undo, earlier)()
        return refused
    try:
        with store.checked(before if undo else None):
            made = brain.move_project(source, target, True)
    except (ValueError, RuntimeError):
        if undo and one(undo["key"]):
            unsent(undo)
        raise
    if not undo:
        return made
    undo["stopped"] = False
    keep(undo)
    return dict(made, **(dict(undo=undo["key"]) if one(undo["key"]) else {}))


def restored(items, entries):
    """Return (the notes that can still go to the version that a record names, {note ID: why it stays})."""
    going = [i for i in items if entries.get(i["id"], {}).get("revision") == i["revision"]]
    return going, {i["id"]: CHANGED if i["id"] in entries else GONE for i in items if i not in going}


def import_back(key, receipts):
    """Move what one import added to the trash, and keep what brings it back. Return what rollback_import does."""
    going, error = {n["id"] for n in portability.rollback_import(receipts, False, key)["remove"]}, None
    try:
        found = portability.rollback_import(receipts, True, key)
    except (ValueError, RuntimeError) as problem:
        error = problem
    finally:
        rows, items = {}, []
        with contextlib.suppress(ValueError, RuntimeError):
            rows = store.load().entries
        if items := [dict(id=k, revision=r["revision"], to=r["revision"] - 1) for k in going if (r := rows.get(k)) and r.get("deleted_at") and r["history"][-1]["action"] == "rollback"]:
            old = one(opposite(key))
            keep(dict(key=opposite(key), kind="unimport", at=store.now(), stopped=False, items=[*(old["items"] if old else []), *items]))
    if error:
        if not items:
            raise error
        return dict(stopped=str(error))
    if found["removed"]:
        dropped(key)
    return found


def large_changes(project=""):
    """Return dict(changes=what still has something to take back, newest first, not_shown=how many others there are).

    As in the other lists of the overview, a project that the hooks leave out is never named, and an archived one only when it is chosen.
    """
    trash.user_only()
    snapshot, kept = store.load(), records()
    rows, found, hidden = snapshot.entries, [], 0
    names = {r[k] for r in kept if r["kind"] in MOVES for k in ("project", "target")}
    left_out = organize.left_out(snapshot) | organize.excluded(names) if names else set()
    closed = {p for p, item in brain.about_projects(snapshot).items() if item["archived"]}
    for r in kept:
        if r["kind"] in MOVES:
            here = {r["project"], r["target"]}
            if not (any(k in rows and way_back(rows[k], item, r["project"], r["target"], own) for own in (True, False) for k, item in r["notes" if own else "added"].items())
                    or restored(r["about"], rows)[0]):
                continue
            if left_out & here or (project not in here if project else closed & here or r["archived"]):
                hidden += 1
                continue
        elif r["kind"] != "import" and not restored(r["items"], rows)[0]:
            continue
        found.append(dict({k: r[k] for k in ("key", "kind", "at", "project", "target", "stopped") if k in r}, count=r["count"] if r["kind"] == "import" else len(r["items" if "items" in r else "notes"])))
    return dict(changes=found, not_shown=hidden)


def take_back(key, apply=False):
    """Show what taking back one change of large_changes would do, or do it. What somebody changed since then stays, with the reason.

    undo in the result names the record with which take_back takes this back in turn.
    """
    trash.user_only()
    record_path(key)
    if not (record := one(key)):
        raise ValueError(NOT_KEPT)
    snapshot, more = store.load(), {}
    if record["kind"] == "import":
        found = (import_back(key, set(record["receipts"])) if apply else portability.rollback_import(set(record["receipts"]), False, key))
        if "stopped" in found:
            return dict(applied=True, stopped=found["stopped"])
        going, stays = [n["id"] for n in found["remove"]], {n["id"]: n["reason"] for n in found["kept"]}
    elif record["kind"] not in MOVES:
        items, stays = restored(record["items"], snapshot.entries)
        if record["kind"] == "reimport":
            used = portability.needed(snapshot, {i["id"]: i for i in items})
            items, stays = [i for i in items if i["id"] not in used], {**stays, **dict.fromkeys(sorted(used), portability.LINKED)}
        going = [i["id"] for i in items]
        if apply and items:
            done, back = restore(items), one(opposite(key)) or dict(items=[])
            stays |= {n["id"]: n["why"] for n in done["kept"]}
            going = [i["id"] for i in done["undo"]]
            if going:
                keep(dict(key=opposite(key), kind="reimport" if record["kind"] == "unimport" else "unimport", at=store.now(), stopped=False, items=[*back["items"], *done["undo"]]))
            if "stopped" in done:
                return dict(applied=True, stopped=done["stopped"])
            dropped(key)
    else:
        changed, stays = returning(snapshot, record)
        more = dict(opens=permitted(snapshot, record, changed), switched_off=len(switched_off(snapshot.entries, changed, record)))
        about = restored(record["about"], snapshot.entries)
        going = [*changed, *(i["id"] for i in about[0])]
        # As undelete does: with other notes in the project, its description does not go to the trash.
        ids = {i["id"] for i in record["about"]}
        used = any(r["project"] == record["target"] for k, r in snapshot.entries.items() if k not in ids and k not in changed)
        staying = {i["id"]: OTHERS for i in about[0] if used and not snapshot.entries[i["id"]].get("deleted_at")}
        # All notes can be back while the marks of a digest, which come last, are not.
        if apply and (going or (one(opposite(key)) or {}).get("stopped")):
            judged(record, snapshot.entries)
            done = undelete(record)
            if "stopped" in done:
                return dict(applied=True, stopped=done["stopped"], **{k: done[k] for k in ("opens", "switched_off") if k in done})
            snapshot = store.load()
            stays = returning(snapshot, record)[1]
            about = about[0], {i["id"]: CHANGED if i["id"] in snapshot.entries else GONE for i in back_already(record["about"])[1]}
        stays |= {**about[1], **staying}
        going = [k for k in going if k not in stays]
    # As in the other lists, a note that the hooks leave out or that waits for the user is only counted.
    may_show = overview.may_show(snapshot)
    named = lambda ids: [
        dict(id=k, title=portability.start_of(row, snapshot) if (row := snapshot.entries.get(k)) else "") for k in ids if k not in snapshot.entries or may_show(snapshot.entries[k])]
    return dict({k: record[k] for k in ("kind", "project", "target") if k in record}, applied=apply, count=len(going), notes=named(going)[:SHOWN],
                kept_count=len(stays), kept=[dict(n, why=stays[n["id"]]) for n in named(stays)[:SHOWN]], why=next(iter(stays.values()), ""), **more,
                **(dict(undo=opposite(key)) if apply and going and one(opposite(key)) else {}))
