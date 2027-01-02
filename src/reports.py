"""Reports about one project that only read. None changes a note, and none is a tool of an AI client."""
import re
from datetime import datetime, time

import brain
import digest
import limits
import organize
import store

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
    at = at.astimezone().strftime("%Y-%m-%dT%H:%M:%S%z").replace("+", "%2B")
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


def then(row):
    """Show the text that a note had, with its marks. Text that reads like orders stays out."""
    return dict(project=row["project"], status=row["status"],
                text=digest.NOT_SHOWN if digest.waits(row["text"]) else row["text"][:500], **store.mark(row))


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
        pair = [None if row is None else store.compose_projects({row["id"]: row})[row["id"]] for row in pair]
        rows.append((paths[path], pair, broken))
    # A project that a note was in then may be left out now.
    closed = organize.excluded({p for _, pair, _ in rows for r in pair if r for p in brain.projects_of(r)}, snapshot)
    for key, pair, _ in rows:
        if any(r and (digest.is_held(r) or digest.is_digest(r) or closed & set(brain.projects_of(r))) for r in pair):
            continue
        old, new = (None if r is None or r.get("deleted_at") else r for r in pair)
        here = brain.in_project(notes[key], name)
        member = [bool(r) and (here or bool(names & set(brain.projects_of(r)))) for r in (old, new)]
        if not any(member):
            continue
        if not old:
            result["added"].append(dict(id=key, after=then(new)))
        elif not new:
            result["removed"].append(dict(id=key, before=then(old)))
        else:
            # A rename of the project moves no note.
            moved = old["project"] != new["project"] and not {old["project"], new["project"]} <= names
            if moved or old["text"] != new["text"] or old["status"] != new["status"]:
                result["moved" if moved else "edited"].append(dict(id=key, before=then(old), after=then(new)))
    why = [*(["Too many notes differ, so only a part was read."] if cut else []),
           *(["Some old note files could not be read."] if broken else [])]
    return dict(result, complete=not why, why=" ".join(why))


def run(kind, project="", first="", second=""):
    return compare(project, first, second)
