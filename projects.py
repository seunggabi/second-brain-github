"""What the page does with a whole project: show its summary, write a digest from its notes, and empty it into the trash."""
from datetime import date, timedelta

import brain
import digest
import organize
import overview
import portability
import store
import trash

DAYS = 30


def shown(project):
    """Return the summary notes of a project, as AI clients get them, and its newest digest that may be read."""
    snapshot = store.load()
    name = brain.named_project(snapshot, project)
    capsule = brain.get_prompt_capsule("project", name)
    newest = next((d for d in digest.saved(snapshot, name, "") if "text" in d), None)
    if newest:
        # As it is stored, because the user confirms exactly this text here.
        newest["text"] = snapshot.entries[newest["id"]]["text"]
    return dict(project=name, summary={k: v for k, v in capsule.items() if k in ("text", "omitted", "from_others")}, digest=newest)


def write_digest(project):
    """Save the first lines of the notes of the last days as a proposal that the user confirms. No model writes a text here."""
    snapshot = store.load()
    name, end = brain.named_project(snapshot, project), date.fromisoformat(brain.today()) + timedelta(days=1)
    start = (end - timedelta(days=DAYS)).isoformat()
    # As in the patterns of the week, text by other people stays out.
    rows = sorted((r for r in digest.eligible(snapshot, name, "", start, end.isoformat()) if not store.from_others(r)), key=digest.changed_on, reverse=True)
    if not rows:
        raise ValueError(f"This project has no notes of your own from the last {DAYS} days.")
    used = rows[:digest.MAX_SOURCES]
    lines = [f"- {digest.excerpt(organize.title(r), 120)['text']}" for r in used]
    head = f"What {name} is about, {start} to {brain.today()}" + (f" (the newest {len(used)} of {len(rows)} notes)" if len(rows) > len(used) else "")
    return brain.save_digest(name, head + "\n\n" + "\n".join(lines), start, end.isoformat(), [brain.Source(id=r["id"], revision=r["revision"]) for r in used])


def empty(project, apply=False, seen=None):
    """Move the notes of a project to the trash, also those that wait for review. Read-only without apply.

    seen: how many notes the user agreed to. The note with the description of the project stays, and so do standing
    instructions and notes of other projects that were added to this one. restore takes the undo of the result.
    """
    trash.user_only()
    first = store.load()
    if first.format == 1:
        raise ValueError(f"The original format has no trash. {store.MIGRATE_HINT}")
    name = brain.named_project(first, project)
    rows = {k: r for k, r in first.entries.items() if r["project"] == name and not r.get("deleted_at") and brain.PROFILE not in r["tags"]}
    # The history does not hold an approval, so no undo brings one back.
    standing = [k for k, r in rows.items() if store.in_force(r)]
    rows = {k: r for k, r in rows.items() if k not in standing}
    report = dict(project=name, count=len(rows), held=sum(map(digest.is_held, rows.values())), standing=len(standing), applied=False)
    if not apply:
        return report
    if seen != len(rows):
        raise ValueError("The number of notes changed since you were asked. Nothing was moved.")
    stamp, left, back = store.now(), list(rows), []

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
        return [dict(id=k, revision=r["revision"], to=rows[k]["revision"]) for k, r in batch.items()], batch

    while left:
        try:
            moved = store.mutate(change, "Move memory to trash")
        except (ValueError, RuntimeError) as error:
            if not back:
                raise
            return dict(report, applied=True, count=len(back), undo=back, stopped=str(error))
        if not moved:
            break
        back += moved
        gone = {m["id"] for m in moved}
        left = [k for k in left if k not in gone]
    return dict(report, applied=bool(back), count=len(back), undo=back)


def restore(items):
    """Take an emptied project back with overview.undo_changes, in as many commits as it takes."""
    size, done = store.FILES_PER_COMMIT, dict(applied=True, count=0, kept=[], undo=[])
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
    return done
