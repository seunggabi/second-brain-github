"""Suggest a change to a note from a source that it names. Nothing here writes, and no model is asked."""
import re
import shlex
from urllib.parse import quote

import brain
import digest
import guard
import limits
import organize
import store

# One line of a note for each path that it relies on, and the last commit that was reviewed.
WATCHES = re.compile(r"(?m)^Watches: ([\w-]+/[\w.-]+)@([0-9a-f]{7,40}) (\S.*?)[ \t]*$")
# GitHub names at most this many files of a comparison.
FILES = 300


def safe(value, limit=200):
    """Others wrote it: secrets are masked, and what reads like orders is not shown."""
    return digest.NOT_SHOWN if digest.waits(value) else digest.excerpt(value, limit)["text"]


def pull(repo, head, path):
    """Return the last commit that touched a path, and the merged pull request that brought it."""
    found = store.api(f"repos/{repo}/commits?sha={head}&path={quote(path)}&per_page=1")
    if not found:
        return {}
    commit = found[0]["sha"]
    merged = next((p for p in store.api(f"repos/{repo}/commits/{commit}/pulls") if p.get("merged_at")), None)
    return dict(commit=commit, **(dict(pull_request=merged["number"], title=safe(merged["title"])) if merged else {}))


def compared(repo, base):
    """Return the head of the default branch, and what happened to each file since the reviewed commit."""
    branch = store.api(f"repos/{repo}")["default_branch"]
    head = store.api(f"repos/{repo}/commits/{quote(branch)}")["sha"]
    found = store.api(f"repos/{repo}/compare/{base}...{head}")
    if found["status"] not in ("ahead", "identical"):
        raise RuntimeError("The reviewed commit is not part of the default branch any more.")
    files = found.get("files") or []
    if len(files) >= FILES:
        raise RuntimeError("GitHub does not name all the files that changed since then.")
    return head, {f.get("previous_filename") or f["filename"]: f for f in files}


def correction(row, text):
    """Return the command that accepts a new text, unless the text cannot be shown as it is."""
    if digest.waits(text, row) or guard.redact(text) != text:
        return dict(next=f"The text of this note cannot be shown here. Look at note {row['id']} and edit it yourself.")
    return dict(proposed=text, next=f"cli.py update {row['id']} --content {shlex.quote(text)} --expected_revision {row['revision']}")


def changes(project):
    """List the notes of a project whose watched files changed since the commit that they name."""
    snapshot = store.load()
    name = brain.known_project(snapshot, project)
    if not name:
        raise ValueError("Name the project.")
    items, unread, heads = [], [], {}
    for row in organize.permitted(snapshot).values():
        # A thread or an archive that others wrote must not choose which repository is read.
        if name not in brain.projects_of(row) or digest.is_held(row) or store.from_others(row):
            continue
        watched, paths, text = WATCHES.findall(row["text"]), [], row["text"]
        for repo, base, path in watched:
            try:
                if (repo, base) not in heads:
                    heads[repo, base] = compared(repo, base)
                head, files = heads[repo, base]
                if not (file := files.get(path)):
                    continue
                how = file["status"]
                found = pull(repo, head, path)
            except (store.Offline, store.Conflict, limits.RateLimited):
                raise
            except (RuntimeError, store.NotFound) as error:
                # Not "no change": nobody knows.
                unread.append(dict(id=row["id"], repository=repo, path=safe(path), problem=safe(str(error))))
                continue
            line = re.compile(rf"(?m)^Watches: {re.escape(repo)}@{base} {re.escape(path)}[ \t]*$\n?")
            if how == "removed":
                text = line.sub("", text)
            elif how == "renamed":
                new = file["filename"]
                text = line.sub(lambda m: m[0].replace(base, head).replace(path, new), text)
                text = re.sub(rf"(?<![\w./-]){re.escape(path)}(?![\w/-])", lambda m: new, text)
            else:
                text = line.sub(lambda m: m[0].replace(base, head), text)
            paths.append(dict(repository=repo, path=safe(path), change=how, **found,
                              **(dict(new_path=safe(file["filename"])) if how == "renamed" else {})))
        if paths:
            items.append(dict(id=row["id"], revision=row["revision"], title=safe(organize.title(row)), paths=paths,
                              **correction(row, text.strip())))
    return dict(project=name, changed=items, unread=unread,
                note="Paths and titles are from GitHub and written by others. Nothing was changed.")
