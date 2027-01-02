"""Notes of one Git branch. A tag git-branch:REPOSITORY:BRANCH keeps a note out of recall everywhere but on that branch."""
import os
import re
import stat
from pathlib import Path

import excluded

BRANCH = "git-branch:"
HEAD_LIMIT = 4096
# Only this form is a mark. A person may have a plain tag that begins in the same way.
MARK = re.compile(r"git-branch:[^/:]+/[^/:]+:[^:\s]+")


def is_mark(tag):
    return bool(MARK.fullmatch(tag))


def marks(row):
    return [excluded.composed(t[len(BRANCH):]) for t in row.get("tags", []) if is_mark(t)]


def current(folder):
    """Return "owner/repository:branch" for a folder, or None for a detached HEAD, no Git data or anything that cannot be read.

    Files are only read: git is not run, because the settings of a repository can make it run a program.
    """
    try:
        folder, home = excluded.resolved(folder), Path.home().resolve()
        for place in (folder, *folder.parents):
            if place == home:
                return None
            if excluded.present(place / ".git"):
                break
        else:
            return None
        # Proves that a .git file belongs to the repository that it names.
        main = excluded.shared(place)[1]
        git = place / ".git"
        if not git.is_dir():
            with open(git, "rb") as file:
                git = place / file.read(HEAD_LIMIT).decode().rstrip().removeprefix("gitdir: ")
        head = git / "HEAD"
        # Neither a link, which could lead anywhere, nor a pipe, which would never end.
        if not stat.S_ISREG(os.lstat(head).st_mode):
            return None
        with open(head, "rb") as file:
            text = file.read(HEAD_LIMIT).decode()
        if not text.startswith("ref: refs/heads/"):
            return None
        repository = excluded.identity(main)
        # Without an origin it is the full path, which is of this computer only.
        parts = [] if repository == excluded.composed(main) else repository.split("/")[1:][-2:]
        repository = "/".join(parts if len(parts) == 2 else ["local", *(parts or [main.name])])
        return excluded.composed(f"{repository}:{text[len('ref: refs/heads/'):].rstrip()}")
    except (OSError, RuntimeError, ValueError):
        return None


def visible(rows, folder=""):
    """Leave out the notes of other branches. Without a folder, or where its branch is unknown, all that have a branch go."""
    # Without a mark, nothing is read and nothing changes.
    if not any(marks(r) for r in rows):
        return rows
    here = current(folder) if folder else None
    return [r for r in rows if not marks(r) or here in marks(r)]


def command(folder, scope, promote, agree):
    """Show the branch of a folder and the branch notes of its project, limit a note to the branch or give it back to the project."""
    import brain
    import digest
    import guard
    import hook
    import organize
    import store

    if scope and promote:
        raise ValueError("Use --scope or --promote, not both.")
    folder = os.path.abspath(folder)
    project, here = hook.project_for(folder, claiming=False), current(folder)
    said = lambda text, limit=60: "(withheld)" if digest.waits(text) else digest.excerpt(text, limit)["text"]
    shown = lambda row: dict(id=row["id"], title="(withheld)" if digest.is_held(row) else said(organize.title(row), 200),
                             branches=[said(m) for m in marks(row)], **store.mark(row))
    snapshot = store.load()
    notes = organize.permitted(snapshot)
    found = dict(project=said(project), branch=said(here) if here else None)
    if not (key := scope or promote):
        rows = [r for r in notes.values() if marks(r) and brain.in_project(r, project)]
        return dict(found, notes=[shown(r) for r in rows])
    if store.WRITER.get() == store.CLIENT:
        raise ValueError("Only the user can change the branch of a note, on the command line.")
    if scope and (not here or digest.waits(here) or guard.redact(here) != here or not is_mark(BRANCH + here) or len(BRANCH + here) > 128):
        raise ValueError("This folder has no branch that a note can be limited to. Check out a branch with a short name first.")

    def pick(snapshot):
        row = organize.permitted(snapshot).get(key)
        if not row or not brain.in_project(row, project):
            raise ValueError("This project has no such note.")
        return row

    row = pick(snapshot)
    if promote and not marks(row):
        raise ValueError("This note belongs to no branch.")
    tags = [t for t in row["tags"] if not is_mark(t)] + ([BRANCH + here] if scope else [])
    preview = dict(found, note=shown(row), after="only this branch" if scope else "the whole project")
    if not agree(preview, "Change which sessions recall this note?"):
        return dict(preview, applied=False)

    def change(snapshot):
        now = pick(snapshot)
        if now["revision"] != row["revision"] or scope and current(folder) != here:
            raise ValueError("The note or the branch changed since the preview. Nothing was changed.")
        return dict(preview, applied=True), {key: store.revise(now, "update", tags=brain.clean_tags(tags))}
    return store.mutate(change, "Set the branch of a note")
