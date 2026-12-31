"""What the page does with a whole project: show its summary, write a digest from its notes, empty it into the trash, and delete it
while its notes move to another one."""
import contextlib
import hashlib
import json
import logging
import re
import secrets
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import brain
import digest
import feed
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
    newest = next((d for d in digest.saved(snapshot, name, "") if "text" in d), None)
    if newest:
        # As it is stored, because the user confirms exactly this text here.
        newest["text"] = snapshot.entries[newest["id"]]["text"]
    return dict(project=name, summary={k: v for k, v in capsule.items() if k in ("text", "omitted", "from_others")}, digest=newest)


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
    rows = {k: r for k, r in first.entries.items() if r["project"] == name and not r.get("deleted_at") and brain.PROFILE not in r["tags"]}
    # The history does not hold an approval, so no undo brings one back.
    standing = [k for k, r in rows.items() if store.in_force(r)]
    rows = {k: r for k, r in rows.items() if k not in standing}
    report = dict(project=name, count=len(rows), held=sum(map(digest.is_held, rows.values())), standing=len(standing), applied=False,
                  seen=hashlib.sha256(" ".join(sorted(rows)).encode()).hexdigest())
    if not apply or seen != report["seen"]:
        return report
    stamp, left, back, planned = store.now(), list(rows), [], []

    def change(snapshot):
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
    same = lambda other: hook.folded(other) == hook.folded(name)
    found, feeds = {}, states(feed, "feed")
    # Settings that cannot be read are no reason to say that none names the project.
    try:
        found["excluded"] = [name] if hook.name_excluded(name) else []
        found["folders"] = [folder for folder, project in hook.settings()[2].items() if same(project)]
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


def steps(change, message):
    """Run change(snapshot) -> (whether it went on, changed notes) in as many commits as it takes. Return why it stopped, or None."""
    try:
        while store.mutate(change, message, owns=brain.MOVED):
            pass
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
    undo = begun("delete", name, target, bool(report["about"].get("archived")))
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
    error = steps(change, "Move project")
    if error and sizes() == start:
        raise error
    undo["stopped"] = bool(error)
    keep(undo)
    # The run ends only when the project is empty, so a note that was saved into it meanwhile moved too. One that another computer
    # moved away is in neither. The undo also names notes of a commit that was refused, so the notes themselves tell.
    now = {}
    with contextlib.suppress(ValueError, RuntimeError):
        now = store.load().entries
    late = undo["notes"].keys() - moved - earlier
    return dict(report, applied=True, undo=undo, late=sum(k in now and now[k]["project"] == target for k in late),
                elsewhere=dict(Counter(now[k]["project"] for k in {*moved, *described} if k in now and now[k]["project"] not in (name, target))),
                **(dict(stopped=str(error)) if error else {}))


def begun(kind, name, target, archived=False):
    """Return an empty record of a change that brings the notes of one project into another, for undelete and take_back.

    It goes on with the record of the same change when that one stopped halfway, so that one undo takes both runs back.
    """
    for old in records():
        # After the first half of a rename the new name exists, so the second half looks like a merge.
        if (old["kind"] == "delete") == (kind == "delete") and old["kind"] != "import" and old.get("stopped") and (old["project"], old["target"]) == (name, target):
            return old
    widened = False
    # Settings that cannot be read stop the change itself, with the reason.
    with contextlib.suppress(RuntimeError, OSError, ValueError):
        widened = hook.name_excluded(target) and not hook.name_excluded(name)
    return dict(key=secrets.token_hex(16), kind=kind, at=store.now(), stopped=True, project=name, target=target, notes={}, added={}, marks=[], about=[], archived=archived, widened=widened)


def note(undo, snapshot, changed):
    """Add to a record what the next commit moves. It may run again for the same notes, when another computer was faster."""
    name, target = undo["project"], undo["target"]
    for key, row in changed.items():
        if not (old := snapshot.entries.get(key)):
            continue
        if old.get("source") != row.get("source"):
            undo["marks"].append([key, old["source"], row["source"]])
        if old["project"] == name and row["project"] == target:
            undo["notes"][key] = dict(tags=[t for t in old["tags"] if t not in row["tags"]], drop=[t for t in row["tags"] if t not in old["tags"]], revision=old["revision"])
        elif brain.in_project(old, name) and not brain.in_project(row, name):
            undo["added"][key] = dict(joined=brain.in_project(row, target) and not brain.in_project(old, target), revision=old["revision"])
        elif row.get("deleted_at") and (item := undo["notes"].get(key)):
            # In the trash only the revision tells what the change made of the note, and new marks are one more.
            item["revision"] = old["revision"]


def brought(row, inside, revision):
    """Tell whether the change of the note at this revision is still the one that took it out, and only moves of whole projects followed."""
    steps = list(zip(row["history"], [*(h["before"] for h in row["history"][1:]), row]))
    moves = lambda pairs: [h for h, after in pairs if h["before"]["project"] != after["project"]]
    # The history of a note that was in the trash does not show the move, only that it was there right after it.
    if row.get("deleted_at") and row["revision"] == revision + 1:
        return True
    for at, (h, _) in enumerate(steps):
        if h["before"].get("deleted_at") and h["before"].get("revision") == revision + 1:
            return not moves(steps[at:])
    left = [at for at, (h, after) in enumerate(steps) if inside(h["before"]) and not inside(after)]
    return bool(left) and steps[left[-1]][0]["before"].get("revision") == revision and all(h["action"] == "move" for h in [steps[left[-1]][0], *moves(steps[left[-1]:])])


AGAIN, UNKNOWN, GONE = "It moved again since then.", "Its history no longer shows this change.", "It is gone."
CHANGED = "It changed since then."
DESCRIBED = "Its old project has another description now."


def returning(snapshot, undo):
    """Return ({note ID: note} of what goes back to the project it came from, {note ID: why it stays})."""
    name, target, changed, stays = undo["project"], undo["target"], {}, {}
    described = (brain.about_projects(snapshot).get(name) or {}).get("profile")
    own, member = (lambda r: r["project"] == name), (lambda r: brain.in_project(r, name))

    def home(row, item):
        """Return the note under its old project name, with the tags that the change took or gave put right."""
        state = lambda s: dict(store.renamed(s, name), tags=list(dict.fromkeys([*(t for t in s["tags"] if t not in item["drop"]), *item["tags"]])))
        out = state(row)
        # An instruction of default can come up everywhere, and what was approved since then was approved for the other project only.
        if name == "default" and row["revision"] != item["revision"] + 1:
            out.pop("approved", None)
        if row.get("deleted_at"):
            past = [*row["history"][:-1], dict(row["history"][-1], before=state(row["history"][-1]["before"]))] if row["history"] else []
            return dict(out, revision=row["revision"] + 1, history=past)
        return dict(out, **{k: v for k, v in store.revise(row, "move").items() if k in ("revision", "history")})

    for key, item in undo["notes"].items():
        if not (row := snapshot.entries.get(key)):
            stays[key] = GONE
        elif row["project"] == target and brought(row, own, item["revision"]):
            if brain.PROFILE in (*row["tags"], *item["tags"]) and described not in (None, key):
                stays[key] = DESCRIBED
            else:
                changed[key] = home(row, item)
        elif row["project"] != name:
            stays[key] = AGAIN if row["project"] != target or any(h["before"]["project"] == name for h in row["history"]) else UNKNOWN
    for key, item in undo["added"].items():
        if (row := snapshot.entries.get(key)) and not member(row):
            if brought(row, member, item["revision"]) and (not item["joined"] or brain.in_project(row, target)):
                drop = [t for t in row["tags"] if item["joined"] and store.composed(t) == brain.MEMBER + target]
                changed[key] = with_tags(brain.stepped(row) if row.get("deleted_at") else store.revise(row, "move"),
                                         lambda tags, drop=drop: list(dict.fromkeys([*(t for t in tags if t not in drop), brain.MEMBER + name])))
            else:
                stays[key] = AGAIN
    return changed, stays


def undelete(undo):
    """Take a deleted, renamed or merged project back. When it stops on the way, stopped says why, and the same call goes on.

    A note keeps what was changed in it since then. One that went to a third project, or for good, stays where it is, and so
    does one whose history does not show that a move brought it from that project.
    """
    trash.user_only()
    name, target, tags = undo["project"], undo["target"], undo["notes"].keys()
    if (not all(isinstance(t, str) for t in (name, target, *(t for n in undo["notes"].values() for t in (*n["tags"], *n["drop"])), *(t for m in undo["marks"] for t in m)))
            or not name or name == target or any(len(m) != 3 for m in undo["marks"])):
        raise ValueError("Unknown choice.")
    # First, so that an archived project is archived again before its notes are back.
    now = store.load().entries
    if about := [i for i in undo["about"] if now.get(i["id"], {}).get("deleted_at")]:
        overview.undo_changes(about, True)
    snapshot = store.load()
    if undo["archived"] and not brain.about_projects(snapshot).get(name, {}).get("archived"):
        raise ValueError(f"{name} was archived, and its description did not come back from the trash, so its notes stay where they are.")

    def change(snapshot):
        changed, _ = returning(snapshot, undo)
        # The marks come last. Before that, a digest could be up to date with only some of its sources back.
        for key, old, new in () if changed else reversed(undo["marks"]):
            row = snapshot.entries.get(key)
            if row and row.get("source") == new and digest.MARK.fullmatch(old) and any(h["action"] == "forget" or h["before"].get("source") == old for h in row["history"]):
                changed[key] = brain.with_marks(brain.stepped(row), old)
        # The description first, so that an archived project is archived before its notes are back.
        changed = dict(sorted(changed.items(), key=lambda pair: brain.PROFILE not in pair[1]["tags"]))
        changed = portability.first_batch(changed, store.FILES_PER_COMMIT)
        return bool(changed), changed
    error = steps(change, "Move project")
    if isinstance(error, ValueError):
        raise error
    if error:
        return dict(count=0, kept=0, stopped=str(error))
    after = store.load().entries
    home = [k for k in tags if k in after and after[k]["project"] == name]
    lost = [i["id"] for i in undo["about"] if after.get(i["id"], dict(deleted_at=True)).get("deleted_at")]
    # What another run brought back already is not counted again.
    count = sum(snapshot.entries[k]["project"] != name for k in home)
    if home and undo.get("key"):
        dropped(undo["key"])
    return dict(count=count, kept=len(tags) - len(home) + len(lost))


# ---- take a large change back after a restart ----

RECORDS, RECORD_DAYS, SHOWN = 20, 30, 20
NOT_KEPT = "This change is no longer kept here, or it was taken back already."


def record_path(key):
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
        raise ValueError("Unknown choice.")
    copy = store.cache_path(store.repository())
    return copy.parent / "undo" / f"{copy.stem}--{key}.json"


def records():
    """Return what the page changed in many notes at once on this computer, newest first. One that cannot be read counts as none."""
    copy, found = store.cache_path(store.repository()), []
    oldest = (datetime.now(timezone.utc) - timedelta(days=RECORD_DAYS)).isoformat()
    for path in (copy.parent / "undo").glob(f"{copy.stem}--*.json"):
        with contextlib.suppress(ValueError, OSError, KeyError, TypeError, RecursionError):
            record = json.loads(path.read_text("utf-8"))
            whole = {"receipts", "wrote"} if record["kind"] == "import" else {"project", "target", "notes", "added", "marks", "about", "archived", "widened"}
            if record["repository"] == store.repository() and record["at"] >= oldest and record_path(record["key"]) == path and whole <= record.keys():
                found.append(record)
    return sorted(found, key=lambda r: r["at"], reverse=True)[:RECORDS]


def keep(record):
    """Save a record before its commit. It holds IDs, revisions, project names and tags, but no text of a note.

    A computer that cannot write it still makes the change, which can then be taken back only until the page is loaded again.
    """
    record["repository"] = store.repository()
    try:
        path = record_path(record["key"])
        fresh = not path.exists()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        hook.replace(path, json.dumps(record, ensure_ascii=False))
        if fresh:
            for old in {p for p in path.parent.glob(f"{path.name[:-37]}*.json")} - {record_path(r["key"]) for r in records()}:
                old.unlink(missing_ok=True)
    except OSError as error:
        logging.getLogger(__name__).warning("The undo of this change could not be saved: %s", error.strerror)


def dropped(key):
    with contextlib.suppress(OSError):
        record_path(key).unlink(missing_ok=True)


def rename(source, target, apply=False):
    """Rename or merge a project as move_project does, and keep what taking it back needs. undo in the result names it."""
    if not apply:
        return brain.move_project(source, target)
    first, undo = store.load(), None
    name, into = (store.composed(p.strip()) for p in (source, target))
    if first.format == 2 and name and into and name != into:
        exists = any(into in brain.projects_of(r) for r in first.entries.values())
        undo = begun("merge" if exists else "rename", name, into)

    def before(snapshot, rows):
        note(undo, snapshot, rows)
        keep(undo)
    with store.checked(before if undo else None):
        made = brain.move_project(source, target, True)
    if not undo:
        return made
    undo["stopped"] = False
    keep(undo)
    return dict(made, **(dict(undo=undo["key"]) if record_path(undo["key"]).exists() else {}))


def importing(record, done):
    """Return what keeps the IDs that the next commit of an import adds. done: the set of those that it has written."""
    earlier = set(record["wrote"])

    def before(snapshot, rows):
        # Without those of a try that came too late, because another computer may have added the same notes.
        record["wrote"] = sorted(earlier | done | (rows.keys() - snapshot.entries.keys()))
        keep(record)
    return before


def wrote(record, all_records):
    """Return the notes that only this import added. A note that was deleted for good can come again with a later one."""
    later = {k for r in all_records if r["kind"] == "import" and r["at"] > record["at"] for k in r["wrote"]}
    return set(record["wrote"]) - later


def large_changes():
    """Return the changes of the page that still have something to take back, newest first."""
    trash.user_only()
    rows, found, kept = store.load().entries, [], records()
    for r in kept:
        if r["kind"] == "import":
            ids = wrote(r, kept)
            left = any(k in rows and not rows[k].get("deleted_at") for k in ids)
        else:
            ids = r["notes"]
            left = (any(k in rows and rows[k]["project"] != r["project"] for k in ids) or any(k in rows and not brain.in_project(rows[k], r["project"]) for k in r["added"])
                    or any(rows.get(i["id"], {}).get("deleted_at") for i in r["about"]))
        if left:
            found.append(dict({k: r[k] for k in ("key", "kind", "at", "project", "target") if k in r}, count=len(ids), stopped=bool(r.get("stopped"))))
    return found


def take_back(key, apply=False):
    """Show what taking back one change of large_changes would do, or do it. What somebody changed since then stays, with the reason."""
    trash.user_only()
    kept, path = records(), record_path(key)
    if not (record := next((r for r in kept if record_path(r["key"]) == path), None)):
        raise ValueError(NOT_KEPT)
    snapshot = store.load()
    titled = lambda key: dict(id=key, title=portability.start_of(digest.masked(snapshot.entries[key]), snapshot)) if key in snapshot.entries else dict(id=key, title="")
    if record["kind"] == "import":
        found = portability.rollback_import(set(record["receipts"]), apply, wrote(record, kept))
        going, stays = [n["id"] for n in found["remove"]], {n["id"]: n["reason"] for n in found["kept"]}
        if apply and going:
            dropped(key)
    else:
        name, target = record["project"], record["target"]
        # Taken into a project that the hooks leave out, the notes came from one that they did not, so back there is no new place.
        if not record["widened"] and (why := brain.lost_exclusion(target, name).get("exclusion")):
            raise ValueError(why)
        changed, stays = returning(snapshot, record)
        going = list(changed)
        # The description comes back from the trash, which is no move.
        going += [i["id"] for i in record["about"] if snapshot.entries.get(i["id"], {}).get("deleted_at")]
        if apply and going:
            done = undelete(record)
            if "stopped" in done:
                return dict(applied=True, stopped=done["stopped"])
            snapshot = store.load()
            stays = returning(snapshot, record)[1]
            going = [k for k in going if k not in stays]
        for item in record["about"]:
            row = snapshot.entries.get(item["id"])
            if not row or apply and row.get("deleted_at"):
                stays[item["id"]] = CHANGED if row else GONE
                going = [k for k in going if k != item["id"]]
    return dict({k: record[k] for k in ("kind", "project", "target") if k in record}, applied=apply, count=len(going), notes=[titled(k) for k in going[:SHOWN]],
                kept_count=len(stays), kept=[dict(titled(k), why=why) for k, why in [*stays.items()][:SHOWN]])
