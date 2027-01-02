"""How many bytes each project takes in the data repository, what a save or an import adds, and limits that the user may set.

The bytes are those of the note files as they are written. What Git keeps of earlier commits is not in them.
"""
import brain
import choices
import digest
import organize
import portability
import profiles
import store

# 0 is no limit, which is how every project starts.
RANGES = dict(warn=(0, 10**12), most=(0, 10**12))
PARTS = ("notes", "history", "trash")
ABOUT = ("The bytes of the note files. A note in several projects counts in full in each of them, so the projects can add up to more "
         "than the repository holds. Earlier commits in Git are not counted. Held notes and excluded projects are left out.")


def path():
    return profiles.home() / "storage.json"


def chosen():
    return {**dict.fromkeys(RANGES, 0), **choices.read(path, RANGES)}


def parts(row):
    """Return the bytes of a note by part. The history of a note in the trash belongs to the trash."""
    whole = len(store.dump(row).encode())
    if row.get("deleted_at"):
        return dict(trash=whole)
    now = len(store.dump(dict(row, history=[])).encode())
    return dict(notes=now, history=whole - now)


def sizes(entries, projects=None):
    """Return {project: {part: bytes}}. Held notes are left out, because a size would tell that they are there."""
    found = {}
    for row in entries.values():
        names = [p for p in brain.projects_of(row) if projects is None or p in projects]
        if not names or digest.is_held(row):
            continue
        for name in names:
            place = found.setdefault(name, dict.fromkeys(PARTS, 0))
            for part, size in parts(row).items():
                place[part] += size
    return found


def adds(before, row, project):
    """Tell whether a change puts more into a project. Cleaning up and taking something back never count as that."""
    if not row or project not in brain.projects_of(row):
        return False
    if not before:
        return True
    if before.get("deleted_at") or row.get("deleted_at") or (row["history"] or [{}])[-1].get("action") == "undo":
        return False
    return project not in brain.projects_of(before) or parts(row)["notes"] > parts(before)["notes"]


def over(snapshot, rows):
    """Return the projects that these changes would bring above the limit."""
    most = chosen()["most"]
    if not most:
        return []
    grown = {p for k, r in rows.items() if r for p in brain.projects_of(r) if adds(snapshot.entries.get(k), r, p)}
    after = {k: r for k, r in {**snapshot.entries, **rows}.items() if r}
    return sorted(p for p, size in sizes(after, grown).items() if sum(size.values()) > most) if grown else []


def check(snapshot, rows):
    """Stop a commit that brings a project above the limit. Every commit of notes comes through here, and again after a conflict."""
    if over(snapshot, rows):
        raise ValueError("A project would hold more bytes than the limit that you set. Nothing was written. Delete notes for good, or "
                         "change the limit with cli.py disk --projects --most.")


def preview(snapshot, rows):
    """Return what each project that these rows touch holds now and would hold."""
    limit, hidden = chosen(), organize.left_out(snapshot)
    touched = {p for r in rows.values() for p in brain.projects_of(r)} - set(hidden)
    now, after = sizes(snapshot.entries, touched), sizes({**snapshot.entries, **rows}, touched)
    refused = over(snapshot, rows)
    found = []
    for name in sorted(after):
        item = dict(project=name, now=now.get(name, dict.fromkeys(PARTS, 0)), after=after[name])
        total = sum(after[name].values())
        if name in refused:
            item["refused"] = f"more than the limit of {limit['most']} bytes"
        elif limit["warn"] and total > limit["warn"]:
            item["warning"] = f"more than {limit['warn']} bytes"
        found.append(item)
    return found


def show(text="", project="default", warn=None, most=None):
    """Show the bytes of every project, or what saving a text would add. Writes only the two limits."""
    for name, value in dict(warn=warn, most=most).items():
        if value is not None:
            low, high = RANGES[name]
            if not low <= value <= high:
                raise ValueError(f"Give {low} to {high} bytes. 0 is no limit.")
            choices.write(path, RANGES, name, value)
    snapshot = store.load()
    if text.strip():
        row = store.new_entry(*brain.clean(text, project))
        return dict(projects=preview(snapshot, {row["id"]: row}), limits=chosen(), about=ABOUT, status="preview, nothing was written")
    hidden = organize.left_out(snapshot)
    return dict(projects=[dict(project=k, now=v) for k, v in sorted(sizes(snapshot.entries).items()) if k not in hidden], limits=chosen(), about=ABOUT)


def import_notes(path, apply=False, **given):
    """Import a backup, and look at the limits for the whole file before the first commit."""
    if apply and not chosen()["most"]:
        return portability.import_notes(path, apply, **given)
    found = portability.import_notes(path, leave_out=given.get("leave_out", ()))
    notes, snapshot = portability.read(path)[0], store.load()
    rows = {(key := item.get("new_id", item["id"])): dict(notes[item["id"]], id=key) for kind in ("new", "conflicting") for item in found[kind]}
    if not apply:
        return dict(found, storage=preview(snapshot, rows))
    if refused := over(snapshot, rows):
        fits = sorted({p for r in rows.values() for p in brain.projects_of(r)} - set(refused) - set(organize.left_out(snapshot)))
        raise ValueError("The import would bring a project above the limit that you set. Nothing was imported. The preview names it. "
                         f"These projects would fit: {', '.join(fits) or 'none'}")
    return portability.import_notes(path, apply, **given)
