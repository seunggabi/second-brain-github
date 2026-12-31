"""What the page does with a whole project: show its summary, write a digest from its notes, empty it into the trash, and delete it
while its notes move to another one."""
import contextlib
import hashlib
from collections import Counter
from datetime import date, timedelta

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
    """Return ({note ID: note} of all that changes, in the order to save it, {ID of a note that moves: the tags that moving it back would
    leave out, and those that it would add}, the IDs of notes of other projects that were in this one too, the notes that describe it)."""
    own = {k: r for k, r in snapshot.entries.items() if r["project"] == name}
    about = {k: r for k, r in own.items() if brain.PROFILE in r["tags"]}
    changed, tags = brain.carried(snapshot, name, target, stays=about), {}
    for key in changed.keys() & own:
        # Another name of the project must not lead to the target.
        changed[key] = with_tags(changed[key], lambda tags: [t for t in tags if not t.startswith(brain.ALIAS)])
        had, back = own[key]["tags"], brain.moved(snapshot, changed[key], target, name)["tags"]
        tags[key] = [t for t in had if t not in back], [t for t in back if t not in had]
    return changed, tags, {k for k in changed.keys() - own if brain.in_project(snapshot.entries[k], name)}, about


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
    undo = dict(project=name, target=target, notes=[], added=[], marks=[], about=[], archived=bool(report["about"].get("archived")))

    def change(snapshot):
        changed, tags, others, about = leaving(snapshot, name, target)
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
            undo["notes"] += [dict(id=k, tags=tags[k][0], drop=tags[k][1]) for k in changed if k in tags]
            undo["added"] += [k for k in changed if k in others]
            undo["marks"] += [[k, old, r["source"]] for k, r in changed.items() if (old := snapshot.entries[k].get("source")) != r.get("source")]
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
    if error and not any(undo[k] for k in ("notes", "added", "marks", "about")):
        raise error
    # The run ends only when the project is empty, so a note that was saved into it meanwhile moved too. One that another computer
    # moved away is in neither. The undo also names notes of a commit that was refused, so the notes themselves tell.
    now = {}
    with contextlib.suppress(ValueError, RuntimeError):
        now = store.load().entries
    late = {n["id"] for n in undo["notes"]} - set(moved)
    return dict(report, applied=True, undo=undo, late=sum(k in now and now[k]["project"] == target for k in late),
                elsewhere=dict(Counter(now[k]["project"] for k in {*moved, *described} if k in now and now[k]["project"] not in (name, target))),
                **(dict(stopped=str(error)) if error else {}))


def undelete(undo):
    """Take a deleted project back. When it stops on the way, stopped says why, and the same call goes on.

    A note keeps what was changed in it since then. One that went to a third project, or for good, stays where it is, and so
    does one whose history does not show that a move brought it from the deleted project.
    """
    trash.user_only()
    name, target = undo["project"], undo["target"]
    tags, added = {n["id"]: (list(n["tags"]), list(n["drop"])) for n in undo["notes"]}, set(undo["added"])
    if (not all(isinstance(t, str) for t in (name, target, *added, *(t for given in tags.values() for more in given for t in more), *(t for m in undo["marks"] for t in m)))
            or not name or name == target or any(len(m) != 3 for m in undo["marks"])):
        raise ValueError("Unknown choice.")
    # First, so that an archived project is archived again before its notes are back.
    now = store.load().entries
    if about := [i for i in undo["about"] if now.get(i["id"], {}).get("deleted_at")]:
        overview.undo_changes(about, True)
    snapshot = store.load()
    if undo["archived"] and not brain.about_projects(snapshot).get(name, {}).get("archived"):
        raise ValueError(f"{name} was archived, and its description did not come back from the trash, so its notes stay where they are.")
    put = lambda more, drop=(): lambda tags: list(dict.fromkeys([*(t for t in tags if t not in drop), *more]))

    def came(row):
        # The history of a note that was in the trash during the delete shows no move, so one that ever was there counts.
        how = brain.arrived(row)
        return how and how["action"] == "move" and how["before"]["project"] == name or any(h["action"] == "forget" for h in row["history"])

    def left(row):
        return any(h["action"] == "forget" or h["action"] == "move" and brain.in_project(h["before"], name) for h in row["history"])

    def change(snapshot):
        changed = {}
        for key in tags:
            if (row := snapshot.entries.get(key)) and row["project"] == target and came(row):
                changed[key] = with_tags(brain.moved(snapshot, row, target, name), put(*tags[key]))
        for key in added & snapshot.entries.keys():
            if not brain.in_project(row := snapshot.entries[key], name) and left(row):
                changed[key] = with_tags(brain.stepped(row) if row.get("deleted_at") else store.revise(row, "move"), put([brain.MEMBER + name]))
        # The marks come last. Before that, a digest could be up to date with only some of its sources back.
        for key, old, new in () if changed else reversed(undo["marks"]):
            row = snapshot.entries.get(key)
            if row and row.get("source") == new and digest.MARK.fullmatch(old) and any(h["action"] == "forget" or h["before"].get("source") == old for h in row["history"]):
                changed[key] = brain.with_marks(brain.stepped(row), old)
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
    return dict(count=sum(snapshot.entries[k]["project"] != name for k in home), kept=len(tags) - len(home) + len(lost))
