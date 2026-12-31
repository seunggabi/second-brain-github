"""The Overview of the dashboard: what AI tools changed, with one undo for a group, and numbers about the library.

Everything is worked out from one snapshot and the local log of writes. Nothing new is stored.
"""
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import activity
import brain
import digest
import organize
import portability
import store

# The dashboard and the command line are the user's own hands.
AI_TOOLS = dict(brain="AI client", hook="Session hook", http_api="Program over HTTP")
DAYS, GROUPS, NOTES = 30, 20, 100
# Writes of one program belong together until it is quiet for this long.
PAUSE = timedelta(minutes=30)
# A change gets its time before the commit, and the log gets its row after it.
COMMIT = timedelta(minutes=1)
SAME = ("text", "project", "tags", "status", "links", "due", "task", "repeat", "source", "valid_from", "valid_until",
        "snoozed_until", "deleted_at")


def may_show(snapshot):
    """Return the check for notes that these lists may name. Those in the trash pass, because an AI tool may have put them there."""
    left_out = organize.left_out(snapshot)
    return lambda row: not (digest.is_held(row) or digest.hidden_reason(snapshot, row)
                            or left_out & set(brain.projects_of(row)))


def in_view(snapshot, rows, project):
    """Return the notes of one project, or without a project those of all that are not archived."""
    return [r for r in rows if brain.in_project(r, project)] if project else brain.unarchived(snapshot, rows)


# ---- what AI tools changed ----

def written(row):
    """Return the end of the second for a row of an earlier version, which cut the time off there."""
    at = datetime.fromisoformat(row["at"])
    return at if "." in row["at"] else at + timedelta(seconds=1)


def log_of_writes():
    """Return the writes that went through. A damaged row is left out."""
    found = []
    for row in activity.read(store.activity_path()):
        try:
            if row["result"] == "ok" and written(row).tzinfo:
                found.append(row)
        except ValueError:
            pass
    return found


def matched(note, rows):
    """Return {position in rows: positions of the changes it wrote}. -1 stands for the creation of the note.

    The log does not say which revision it wrote. When two changes fit one row, neither is taken, so that an undo never
    reverses the change of someone else.
    """
    events = [(-1, "created", note["created_at"])] + [(i, h["action"], h["at"]) for i, h in enumerate(note["history"])]
    try:
        events, taken, found = [(i, kind, datetime.fromisoformat(at).astimezone()) for i, kind, at in events], set(), {}
    except (ValueError, OverflowError):  # Edited by hand. Without a readable time nobody can say who wrote what.
        return {}
    for place, row in rows:
        end = written(row)
        near = [(i, kind) for i, kind, at in events if i not in taken and end - COMMIT <= at <= end]
        # A link sets the status of its target in the same commit.
        own = [i for i, kind in near if kind not in brain.DERIVED] or [i for i, _ in near][:1]
        if len(own) == 1:
            found[place] = [i for i, kind in near if i == own[0] or kind in brain.DERIVED and i > own[0]]
        taken |= {i for i, _ in near}
    return found


def programs(note):
    """Return {position in the history: program} for changes made on this computer. -1 stands for the creation."""
    log = [(place, row) for place, row in enumerate(log_of_writes()) if note["id"] in row["ids"]]
    names, actors = dict(AI_TOOLS, dashboard="Dashboard", cli="Command line"), dict(log)
    return {i: names[actors[place]["actor"]] for place, found in matched(note, log).items() for i in found
            if actors[place]["actor"] in names}


def state(note, changes):
    """Say how a note stands after these changes: (revision to return to, why it cannot, when it cannot)."""
    if not changes:
        return None, "Something else changed it at about the same time."
    first, history = min(changes), note["history"]
    before = history[first]["before"] if first >= 0 else None
    if before and all(note.get(k) == before.get(k) for k in SAME) or not before and note.get("deleted_at"):
        return None, "It is already as it was before."
    if set(changes) != set(range(first, len(history))):
        return None, "It changed again since then."
    return before["revision"] if before else 0, None


def changes(snapshot, project=""):
    """Return the writes of AI tools from this computer in groups, newest first, with what an undo would need."""
    since = (datetime.now(timezone.utc) - timedelta(days=DAYS)).isoformat()
    # Every program takes its own changes out, so that none of them is taken for one of an AI tool.
    log = list(enumerate(log_of_writes()))
    named = [snapshot.entries[k] for k in {k for _, row in log for k in row["ids"]} if k in snapshot.entries]
    notes = {r["id"]: r for r in in_view(snapshot, filter(may_show(snapshot), named), project)}
    by_note = {}
    for place, row in log:
        for key in row["ids"]:
            if key in notes:
                by_note.setdefault(key, []).append((place, row))
    found = {key: matched(notes[key], rows) for key, rows in by_note.items()}
    groups, open_ones = [], {}
    for place, row in log:
        if row["actor"] not in AI_TOOLS or row["at"] < since:
            continue
        group = open_ones.get(row["actor"])
        if not group or written(row) - written(group["last"]) > PAUSE:
            group = open_ones[row["actor"]] = dict(tool=AI_TOOLS[row["actor"]], first=row, last=row, notes={}, other=set())
            groups.append(group)
        group["last"] = row
        for key in row["ids"]:
            if key in notes:
                group["notes"].setdefault(key, []).append(found[key].get(place, []))
            else:
                group["other"].add(key)
    out = []
    for group in reversed(groups):
        rows = []
        for key, parts in group["notes"].items():
            note, own = notes[key], [i for part in parts for i in part]
            to, why = state(note, own if all(parts) else [])
            kinds = dict.fromkeys("created" if i < 0 else note["history"][i]["action"] for i in own)
            rows.append(dict(id=key, title=organize.title(note), project=note["project"], kinds=list(kinds), revision=note["revision"],
                             **store.mark(note), **(dict(trashed=True) if note.get("deleted_at") else {}),
                             **(dict(kept=why) if why else dict(to=to))))
        if rows:
            out.append(dict(tool=group["tool"], start=group["first"]["at"], end=group["last"]["at"],
                            notes=rows[:NOTES], omitted=max(0, len(rows) - NOTES), not_shown=len(group["other"])))
    return dict(days=DAYS, groups=out[:GROUPS], more=max(0, len(out) - GROUPS))


def undo_changes(items, apply=False):
    """Return several notes to earlier revisions in one commit. Read-only without apply.

    items: dicts with id, revision (the one that was seen) and to (the one to return to, 0 for "it did not exist"). A
    note that has another revision by now is kept. undo in the result takes this change back in the same way.
    """
    items = [dict(id=i["id"], revision=i["revision"], to=i["to"]) for i in items]
    if not 1 <= len({i["id"] for i in items}) == len(items) <= NOTES or any(type(i[k]) is not int for i in items for k in ("revision", "to")):
        raise ValueError(f"Choose 1 to {NOTES} memories, each once.")

    def change(snapshot):
        if snapshot.format == 1:
            raise ValueError(f"The original format has no history, so this could not be undone. {store.MIGRATE_HINT}")
        now, changed, notes, kept, back, stamp = snapshot, {}, [], [], [], store.now()
        for item in items:
            key, before = item["id"], snapshot.entries.get(item["id"])
            if not before:
                kept.append(dict(id=key, title="", why="It no longer exists."))
                continue
            try:
                if before["revision"] != item["revision"]:
                    raise ValueError("It changed again since then.")
                if item["to"]:
                    new = brain.undoing(key, item["to"])(now)[1]
                else:
                    new = {key: store.revise(brain.pick(now, key), "undo", deleted_at=stamp)}
                # Checked one by one, so that one note that cannot go back does not stop the others.
                store.prepared(now, new, **brain.UNDO)
            except ValueError as error:
                kept.append(dict(id=key, title=brain.digests.HELD_TEXT if brain.digests.is_held(before) else organize.title(before), why=str(error),
                                 **store.mark(before)))
                continue
            changed.update(new)
            now = replace(now, entries={**now.entries, **new})
            notes.append(dict(id=key, title=organize.title(new[key]), project=new[key]["project"],
                              result="trash" if new[key].get("deleted_at") else "restored" if before.get("deleted_at") else "earlier", **store.mark(new[key])))
            back.append(dict(id=key, to=before["revision"]))
        if len(portability.first_batch(changed, store.FILES_PER_COMMIT)) < len(changed):
            raise ValueError("These are too many notes for one commit. Undo them one at a time.")
        # A link can change a note again after its own turn.
        back = [dict(b, revision=changed[b["id"]]["revision"]) for b in back]
        return dict(applied=apply, count=len(notes), notes=notes, kept=kept, undo=back), changed
    return store.mutate(change, "Undo a group of changes", **brain.UNDO) if apply else change(store.load())[0]


# ---- statistics ----

# The order never changes, so that a colour always means the same source.
SOURCES = ("Saved directly", "Session capture", "Imported", "Summaries and other sources")
PERIODS = dict(days=30, weeks=12, months=12)
TOP = 5


def source_of(row):
    """Return the position in SOURCES."""
    source = str(row.get("source") or "")
    if "auto-capture" in row["tags"]:
        return 1
    if source.startswith(("obsidian/", "chat:", "github-thread:", "sync:")):
        return 2
    return 3 if source else 0


def bins(period, on):
    """Return the first days of the last days, weeks or months, and the day after the last one."""
    last, count = date.fromisoformat(on), PERIODS[period]
    if period == "months":
        months = [last.year * 12 + last.month - 1 - n for n in range(count - 1, -2, -1)]
        return [date(m // 12, m % 12 + 1, 1).isoformat() for m in months]
    step = 7 if period == "weeks" else 1
    start = last - timedelta(days=last.weekday() if period == "weeks" else 0)
    return [(start - timedelta(days=step * n)).isoformat() for n in range(count - 1, -2, -1)]


def statistics(snapshot, project="", period="days"):
    """Count notes by the day they were made and by source, and links by type. Only notes that recall may find count."""
    if period not in PERIODS:
        raise ValueError("Unknown choice.")
    notes = {r["id"]: r for r in in_view(snapshot, organize.permitted(snapshot).values(), project)}
    starts = bins(period, brain.today())
    counts, before = [[0] * len(SOURCES) for _ in starts[1:]], 0
    for row in notes.values():
        made = datetime.fromisoformat(row["created_at"]).astimezone().date().isoformat()
        if made < starts[0]:
            before += 1
        elif made < starts[-1]:
            counts[sum(made >= s for s in starts) - 1][source_of(row)] += 1
    links = [(r["id"], e["target"], e["type"]) for r in notes.values() for e in r["links"] if e["target"] in notes and e["target"] != r["id"]]
    ends = Counter(end for source, target, _ in links for end in (source, target))
    return dict(total=len(notes), before=before, sources=SOURCES, bins=[dict(start=s, counts=c) for s, c in zip(starts, counts)],
                projects=len({p for r in notes.values() for p in brain.projects_of(r)}), open_tasks=sum(bool(r.get("task")) and r["task"] != "done" for r in notes.values()),
                links=dict(Counter(kind for _, _, kind in links).most_common()), unlinked=len(notes) - len(ends),
                most_linked=[dict(id=k, project=notes[k]["project"], links=n, **brain.glimpse(notes[k]))
                             for k, n in sorted(ends.items(), key=lambda pair: (-pair[1], pair[0]))[:TOP]])


# ---- map ----

MAP_NOTES, ALONE = 150, 100


def library_map(snapshot, project=""):
    """Return the linked notes in groups that hang together, largest first, and the notes without a link."""
    notes = {r["id"]: r for r in in_view(snapshot, organize.permitted(snapshot).values(), project)}
    links = sorted({(r["id"], e["target"], e["type"]) for r in notes.values() for e in r["links"] if e["target"] in notes and e["target"] != r["id"]})
    beside = {}
    for source, target, _ in links:
        beside.setdefault(source, set()).add(target)
        beside.setdefault(target, set()).add(source)
    seen, groups = set(), []
    for start in beside:
        if start in seen:
            continue
        # The most linked notes come first, so a limit cuts at the edge of a group and not through its middle.
        group, edge = [], [start]
        seen.add(start)
        while edge:
            group += edge
            edge = [k for k in dict.fromkeys(t for key in edge for t in sorted(beside[key])) if k not in seen]
            seen.update(edge)
        groups.append(sorted(group, key=lambda k: (-len(beside[k]), k)))
    groups.sort(key=lambda g: (-len(g), g))
    shown, room = [], MAP_NOTES
    for group in groups:
        if room > 1:
            shown.append(group[:room])
            room -= len(shown[-1])
    kept = {k for group in shown for k in group}
    alone = [r for k, r in notes.items() if k not in beside]
    about = lambda row: dict(id=row["id"], project=row["project"], **brain.glimpse(row))
    return dict(groups=[[dict(about(notes[k]), links=len(beside[k])) for k in group] for group in shown],
                links=[dict(source=s, target=t, type=kind) for s, t, kind in links if s in kept and t in kept],
                linked=len(beside), alone=[about(r) for r in alone[:ALONE]], alone_total=len(alone))
