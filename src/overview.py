"""The Overview of the dashboard: what AI tools changed, with one undo for a group, and numbers about the library.

Everything is worked out from one snapshot, whose notes hold their history, and the local log of writes. Nothing new is stored.
"""
import re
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
AI_TOOLS = {k: activity.NAMES[k] for k in activity.AI_PROGRAMS}
DAYS, GROUPS, NOTES = 30, 20, 100
# Writes of one program belong together until it is quiet for this long.
PAUSE = timedelta(minutes=30)
# A change gets its time before the commit, and the log gets its row after it.
COMMIT = timedelta(minutes=1)
SAME = ("text", "project", "tags", "status", "links", "due", "due_time", "task", "repeat", "source", "valid_from", "valid_until",
        "snoozed_until", "deleted_at")


def may_show(snapshot):
    """Return the check for notes that these lists may name. Those in the trash pass, because an AI tool may have put them there."""
    left_out = organize.left_out(snapshot)
    return lambda row: not (digest.is_held(row) or digest.hidden_reason(snapshot, row)
                            or left_out & set(brain.projects_of(row)) or organize.quotes_hidden(snapshot, row, left_out))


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
        # A link sets the status of its target in the same commit, and a new note can get its date there.
        own = [i for i, kind in near if kind not in brain.BESIDE] or [i for i, _ in near][:1]
        if len(own) == 1:
            found[place] = [i for i, kind in near if i == own[0] or kind in brain.BESIDE and i > own[0]]
        taken |= {i for i, _ in near}
    return found


def programs(note):
    """Return {position in the history: program} for changes made on this computer. -1 stands for the creation."""
    log = [(place, row) for place, row in enumerate(log_of_writes()) if note["id"] in row["ids"]]
    names, actors = activity.NAMES, dict(log)
    return {i: names[actors[place]["actor"]] for place, found in matched(note, log).items() for i in found
            if actors[place]["actor"] in names}


def later(note):
    return "It was moved to the trash since then." if note.get("deleted_at") else "It changed again since then."


def state(note, changes):
    """Say how a note stands after these changes: (revision to return to, why it cannot, when it cannot)."""
    if not changes:
        return None, "Something else changed it at about the same time."
    first, history = min(changes), note["history"]
    before = history[first]["before"] if first >= 0 else None
    if before and all(note.get(k) == before.get(k) for k in SAME) or not before and note.get("deleted_at"):
        return None, "It is already as it was before."
    if set(changes) != set(range(first, len(history))):
        return None, later(note)
    return before["revision"] if before else 0, None


# Only the session hooks set the tag and this source together. Nothing else in a new note says for certain who saved it.
CAPTURED = re.compile(r"(claude|codex|cursor|devin|opencode)-session:[0-9a-z]+")


def captured(row):
    return "auto-capture" in row["tags"] and bool(CAPTURED.fullmatch(str(row.get("source") or "")))


def signed(snapshot, since):
    """Return (time, program, client, note ID, [position]) for each change that a note itself says an AI tool made. -1 is its creation."""
    # A clock that is wrong, or a file edited by hand, must not push the newest changes out of the list.
    until, found = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(), []
    for row in snapshot.entries.values():
        made = [(-1, dict(at=row["created_at"], by="hook"))] if captured(row) else []
        # Every entry, and not updated_at: a move leaves that as it was, and a time can be set back on the branch of a proposal.
        for i, h in (*made, *enumerate(row["history"])):
            if isinstance(h.get("by"), str) and h["by"] in AI_TOOLS and since <= h["at"] <= until and store.is_signature(h):
                try:
                    if written(h).tzinfo:
                        found.append((h, h["by"], h.get("client"), row["id"], [i]))
                except ValueError:
                    pass
    return found


def changes(snapshot, project="", waiting=(), everywhere=False):
    """Return the writes of AI tools in groups, newest first, with what an undo would need.

    waiting: IDs of held notes that only the page of the user may name. Without them, held notes are only counted.
    everywhere: also those that the history of the notes names, whichever computer they came from. Without it, only the log
    of this computer counts. A new note has no history yet, so only the log knows who made it, except for a captured session.
    """
    since = (datetime.now(timezone.utc) - timedelta(days=DAYS)).isoformat()
    # Every program takes its own changes out, so that none of them is taken for one of an AI tool.
    log = list(enumerate(log_of_writes()))
    told = signed(snapshot, since) if everywhere else []
    named = [snapshot.entries[k] for k in {*(k for _, row in log for k in row["ids"]), *(e[3] for e in told)} if k in snapshot.entries]
    notes = {r["id"]: r for r in in_view(snapshot, filter(may_show(snapshot), named), project)}
    by_note, sure = {}, {}
    for place, row in log:
        for key in row["ids"]:
            if key in notes:
                by_note.setdefault(key, []).append((place, row))
    for at, actor, _, key, (position,) in told:
        sure.setdefault(key, {})[position] = (actor, written(at))
    found = {key: matched(notes[key], rows) for key, rows in by_note.items()}
    events = [*told]
    for place, row in log:
        if row["actor"] not in AI_TOOLS or row["at"] < since:
            continue
        for key in row["ids"]:
            own, known, end = found.get(key, {}).get(place, []), sure.get(key, {}), written(row)
            left = [i for i in own if i not in known]
            # What the history says is not taken from the log again, also when the log alone could not tell which change it was.
            if left or not own and not any(actor == row["actor"] and end - COMMIT <= at <= end for actor, at in known.values()):
                events.append((row, row["actor"], row.get("client"), key, left))
    events.sort(key=lambda e: written(e[0]))
    groups, open_ones = [], {}
    for row, actor, client, key, own in events:
        group = open_ones.get(actor)
        if not group or written(row) - written(group["last"]) > PAUSE:
            group = open_ones[actor] = dict(tool=AI_TOOLS[actor], first=row, last=row, notes={}, other=set(), clients={})
            groups.append(group)
        group["last"] = row
        if client:
            group["clients"][client] = True
        if key in notes:
            group["notes"].setdefault(key, []).append(own)
        else:
            group["other"].add(key)
    groups.sort(key=lambda g: written(g["first"]))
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
        held = [k for k in waiting if k in group["other"]]
        if rows or held:
            out.append(dict(tool=group["tool"], clients=list(group["clients"]), waiting=held, start=group["first"]["at"], end=group["last"]["at"],
                            notes=rows[:NOTES], omitted=max(0, len(rows) - NOTES), not_shown=len(group["other"]) - len(held)))
    return dict(days=DAYS, groups=out[:GROUPS], more=max(0, len(out) - GROUPS))


LATEST = "latest"
NOT_AI = "The user made this change, so only the user can take it back as a group, in the dashboard or on the command line."


def undo_group(group, apply=False, reason=""):
    """Take back a group of changes: LATEST, or those with this time in the history. Notes that cannot go back are kept."""
    snapshot, items, kept, hidden = store.load(), [], [], 0
    if snapshot.format == 1:
        raise ValueError(f"The original format has no history, so this could not be undone. {store.MIGRATE_HINT}")
    if group == LATEST:
        if not (groups := changes(snapshot)["groups"]):
            raise ValueError(f"No AI client changed a memory on this computer in the last {DAYS} days.")
        hidden = groups[0]["not_shown"] + groups[0]["omitted"]
        found = [(snapshot.entries[n["id"]], n.get("to"), n.get("kept")) for n in groups[0]["notes"]]
    else:
        # bulk and undo_changes give all their changes the same time.
        places = {k: own for k, r in snapshot.entries.items() if (own := [i for i, h in enumerate(r["history"]) if h["at"] == group])}
        if not places:
            raise ValueError("There is no such group of changes.")
        allowed = may_show(snapshot)
        shown = {k: own for k, own in places.items() if allowed(snapshot.entries[k])}
        hidden = len(places) - len(shown)
        found = [(snapshot.entries[k], *state(snapshot.entries[k], own)) for k, own in shown.items()]
    for note, to, why in found:
        own = [h for h in note["history"] if h["before"]["revision"] >= (to or 0)]
        if not why and store.only_for_user(own):
            why = NOT_AI
        about = dict(id=note["id"], title=organize.title(note), **store.mark(note), **(
            dict(by=by) if own and (by := store.signer(own[-1])) else {}))
        if why:
            kept.append(dict(about, why=why))
        else:
            items.append(dict(id=note["id"], revision=note["revision"], to=to))
            about.pop("title")
    made = dict(applied=False, count=0, notes=[], kept=[])
    if items:
        made = undo_changes(items, apply, reason, store.FILES_PER_COMMIT)
        names = {n["id"]: store.signer(n["history"][-1]) for n, _, _ in found if n["history"]}
        made["notes"] = [dict(n, **(dict(by=by) if (by := names.get(n["id"])) else {})) for n in made["notes"]]
        made.pop("undo")
    kept = [*made["kept"], *kept]
    if not made["count"] and not items:
        raise ValueError("Nothing can be taken back. " + (" ".join(dict.fromkeys(k["why"] for k in kept)) or "These memories may not be shown."))
    return dict(made, applied=made["applied"] and bool(made["count"]), kept=kept, not_shown=hidden)


def undo_changes(items, apply=False, reason="", most=NOTES):
    """Return several notes to earlier revisions in one commit. Read-only without apply.

    items: dicts with id, revision (the one that was seen) and to (the one to return to, 0 for "it did not exist"). A
    note that has another revision by now is kept. undo in the result takes this change back in the same way.
    """
    items = [dict(id=i["id"], revision=i["revision"], to=i["to"]) for i in items]
    if not 1 <= len({i["id"] for i in items}) == len(items) <= most or any(type(i[k]) is not int for i in items for k in ("revision", "to")):
        raise ValueError(f"Choose 1 to {most} memories, each once.")

    def change(snapshot):
        if snapshot.format == 1:
            raise ValueError(f"The original format has no history, so this could not be undone. {store.MIGRATE_HINT}")
        named = lambda row: dict(title=organize.title(brain.digests.masked(row)), **store.mark(row))
        now, changed, notes, kept, back, stamp = snapshot, {}, [], [], [], store.now()
        for item in items:
            key, before = item["id"], snapshot.entries.get(item["id"])
            if not before:
                kept.append(dict(id=key, title="", why="It no longer exists."))
                continue
            try:
                if before["revision"] != item["revision"]:
                    raise ValueError(later(before))
                if item["to"]:
                    new = brain.undoing(key, item["to"])(now)[1]
                else:
                    new = {key: store.revise(brain.pick(now, key), "undo", deleted_at=stamp)}
                # Checked one by one, so that one note that cannot go back does not stop the others.
                store.prepared(now, new, **brain.UNDO)
            except ValueError as error:
                kept.append(dict(named(before), id=key, why=str(error)))
                continue
            changed.update(new)
            now = replace(now, entries={**now.entries, **new})
            notes.append(dict(named(new[key]), id=key, project=brain.digests.masked(new[key])["project"],
                              result="trash" if new[key].get("deleted_at") else "restored" if before.get("deleted_at") else "earlier"))
            back.append(dict(id=key, to=before["revision"]))
        if len(portability.first_batch(changed, store.FILES_PER_COMMIT)) < len(changed):
            raise ValueError("These are too many notes for one commit. Undo them one at a time.")
        # One time for all of them, by which undo_group finds the group.
        for key, row in changed.items():
            new = row["revision"] - snapshot.entries[key]["revision"]
            changed[key] = dict(row, updated_at=stamp, history=[*row["history"][:-new], *(dict(h, at=stamp) for h in row["history"][-new:])])
        # A link can change a note again after its own turn.
        back = [dict(b, revision=changed[b["id"]]["revision"]) for b in back]
        return dict(applied=apply, count=len(notes), notes=notes, kept=kept, undo=back, **(dict(group=stamp) if apply and changed else {})), changed
    return store.mutate(change, "Undo a group of changes", reason, **brain.UNDO) if apply else change(store.load())[0]


# ---- statistics ----

# The order never changes, so that a colour always means the same source.
SOURCES = ("Saved directly", "Session capture", "Imported", "Summaries and other sources")
PERIODS = dict(days=30, weeks=12, months=12)
TOP, TOP_TAGS = 5, 10
# So many notes with one tag in one project are worth a digest.
MANY = 10


def source_of(row):
    """Return the position in SOURCES."""
    source = str(row.get("source") or "")
    if "auto-capture" in row["tags"]:
        return 1
    if source.startswith(("obsidian/", "notion/", "chat:", "github-thread:", "sync:")):
        return 2
    return 3 if source else 0


# What brings notes in, by how the source of its notes begins.
CONNECTED = {"chat:": "Chat archive", "github-thread:": "GitHub threads", "obsidian/": "Obsidian", "notion/": "Notion", "phone:": "Phone", "web:": "Saved web pages",
             "sync:ics:": "Calendar file", "sync:mail-file:": "Mail file"}


def connected(rows):
    """Return where notes came from, the most first, with their number and the day of the newest one."""
    found = {}
    for row in rows:
        source = str(row.get("source") or "")
        name = "Session capture" if source_of(row) == 1 else next((n for start, n in CONNECTED.items() if source.startswith(start)), "")
        if name:
            found.setdefault(name, []).append(digest.local_day(row["created_at"]))
    return sorted((dict(name=n, memories=len(days), last=max(days)) for n, days in found.items()), key=lambda c: (-c["memories"], c["name"]))


def bins(period, on):
    """Return the first days of the last days, weeks or months, and the day after the last one."""
    last, count = date.fromisoformat(on), PERIODS[period]
    if period == "months":
        months = [last.year * 12 + last.month - 1 - n for n in range(count - 1, -2, -1)]
        return [date(m // 12, m % 12 + 1, 1).isoformat() for m in months]
    step = 7 if period == "weeks" else 1
    start = last - timedelta(days=last.weekday() if period == "weeks" else 0)
    return [(start - timedelta(days=step * n)).isoformat() for n in range(count - 1, -2, -1)]


def subject(tag):
    """The tags of a connected source name the source and not a subject."""
    return not digest.RESERVED.match(organize.fold(tag)) and not tag.startswith("sync:")


def without_digest(snapshot, rows, project):
    """Return the tags with many notes and no digest, the most first. A digest is about the main project of its notes."""
    closed = set() if project else {name for name, item in brain.about_projects(snapshot).items() if item["archived"]}
    wanted = {store.composed(project)} if project else {r["project"] for r in rows} - closed
    counts = Counter((r["project"], t) for r in rows if r["project"] in wanted and r["status"] not in ("draft", "deprecated")
                     and not digest.is_digest(r) for t in r["tags"] if subject(t))
    # One that waits for a yes counts too.
    done = {(r["project"], t) for r in digest.kept(snapshot) if digest.is_digest(r) and r["status"] != "deprecated"
            and digest.MARK.fullmatch(r["source"])[1] for t in r["tags"]}
    return [dict(project=p, tag=t, memories=n) for (p, t), n in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
            if n >= MANY and (p, t) not in done][:TOP_TAGS]


def statistics(snapshot, project="", period="days"):
    """Count notes by the day they were made and by source, and links by type. Only notes that recall may find count."""
    if period not in PERIODS:
        raise ValueError("Unknown choice.")
    notes = {r["id"]: r for r in in_view(snapshot, organize.permitted(snapshot).values(), project)}
    starts = bins(period, brain.today())
    counts, before = [[0] * len(SOURCES) for _ in starts[1:]], 0
    for row in notes.values():
        made = digest.local_day(row["created_at"])
        if made < starts[0]:
            before += 1
        elif made < starts[-1]:
            counts[sum(made >= s for s in starts) - 1][source_of(row)] += 1
    links = [(r["id"], e["target"], e["type"]) for r in notes.values() for e in r["links"] if e["target"] in notes and e["target"] != r["id"]]
    ends = Counter(end for source, target, _ in links for end in (source, target))
    return dict(total=len(notes), before=before, sources=SOURCES, bins=[dict(start=s, counts=c) for s, c in zip(starts, counts)],
                projects=len({p for r in notes.values() for p in brain.projects_of(r)}), open_tasks=sum(bool(r.get("task")) and r["task"] != "done" for r in notes.values()),
                **brain.recall_figures(snapshot, notes.values(), activity.recalled(store.recalls_path())),
                without_digest=without_digest(snapshot, notes.values(), project),
                tags=[dict(tag=t, memories=n) for t, n in sorted(Counter(
                    t for r in notes.values() for t in r["tags"] if subject(t)
                ).items(), key=lambda pair: (-pair[1], pair[0]))[:TOP_TAGS]],
                connected=connected(notes.values()),
                links=dict(Counter(kind for _, _, kind in links).most_common()), unlinked=len(notes) - len(ends),
                most_linked=[dict(id=k, project=notes[k]["project"], links=n, **brain.glimpse(notes[k]))
                             for k, n in sorted(ends.items(), key=lambda pair: (-pair[1], pair[0]))[:TOP]])


# ---- map ----

# With 1,500, dragging the enlarged map took 0.4 s per frame in WebKit, and opening it took over two seconds on a slow
# computer. Only answers over HTTP, which draw nothing, may be larger.
MAP_NOTES, MAP_LIMIT, ALONE = 1000, 1500, 100


def around(start, beside, steps=None):
    """Return the notes that hang together with this one, nearest first."""
    group, edge, seen = [], [start], {start}
    while edge:
        group += edge
        if steps == 0:
            break
        steps = steps and steps - 1
        edge = [k for k in dict.fromkeys(t for key in edge for t in sorted(beside[key])) if k not in seen]
        seen.update(edge)
    return group


def library_map(snapshot, project="", seed="", limit=None):
    """Return the linked notes in groups that hang together, largest first, and the notes without a link.

    seed: the ID of a note. The answer is then that note and those up to two links away, nearest first, whatever their project.
    """
    notes = organize.permitted(snapshot).values()
    notes = {r["id"]: r for r in (notes if seed else in_view(snapshot, notes, project))}
    if seed and seed not in notes:
        raise ValueError("Memory not found.")
    links = sorted({(r["id"], e["target"], e["type"]) for r in notes.values() for e in r["links"] if e["target"] in notes and e["target"] != r["id"]})
    beside = {}
    for source, target, _ in links:
        beside.setdefault(source, set()).add(target)
        beside.setdefault(target, set()).add(source)
    if seed:
        groups = [around(seed, beside, 2)] if seed in beside else []
        notes = {k: notes[k] for k in (groups[0] if groups else [seed])}
    else:
        seen, groups = set(), []
        for start in beside:
            if start not in seen:
                group = around(start, beside)
                seen.update(group)
                # The most linked notes come first, so a limit cuts at the edge of a group and not through its middle.
                groups.append(sorted(group, key=lambda k: (-len(beside[k]), k)))
        groups.sort(key=lambda g: (-len(g), g))
    shown, room = [], min(limit or MAP_NOTES, MAP_LIMIT)
    for group in groups:
        if room > 1 or not shown:
            shown.append(group[:room])
            room -= len(shown[-1])
    kept = {k for group in shown for k in group}
    alone = [r for k, r in notes.items() if k not in beside]
    about = lambda row: dict(id=row["id"], project=row["project"], **brain.glimpse(row))
    return dict(groups=[[dict(about(notes[k]), links=len(beside[k])) for k in group] for group in shown],
                links=[dict(source=s, target=t, type=kind) for s, t, kind in links if s in kept and t in kept],
                linked=sum(map(len, groups)), alone=[about(r) for r in alone[:ALONE]], alone_total=len(alone))
