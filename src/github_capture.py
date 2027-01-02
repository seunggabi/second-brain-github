"""Save a chosen GitHub issue or pull request as a note, with its address and the revision that was read."""
import itertools
import re

import brain
import digest
import guard
import store
import sync

LIMIT = 100
# Comments in one note, and pages read in one run. 500 comments in a row can lie on six pages.
MOST, PAGES = 500, 6
FIELDS = ("title", "body", "comments", "labels", "state")
DEFAULT_FIELDS = "title,state,body"
# The lines that end a copy. The user may quote other threads below it.
END = r"\nSource: https://github\.com/[\w.-]+/[\w.-]+/(?:issues|pull)/\d+\nRevision: \S+"
CHANGED_HERE = ("The copied part of note {} was changed here, or its end cannot be found, so an update could remove your own text. "
                "Nothing is written. Go back to the version with the copy with undo, update it, and add your text again with "
                "append. Or edit the note yourself with the text of the preview.")
NOTICE = "Others wrote this text. Automatic recall will leave the note out, and search will mark it."


def ranges(spec):
    """Read "101-150,last:20" as pairs of comment numbers. A negative first number counts from the end."""
    pairs = []
    for part in spec.split(",") if spec else ():
        found = re.fullmatch(r"\s*(?:last:(\d{1,9})|(\d{1,9})(?:-(\d{1,9}))?)\s*", part, re.ASCII)
        latest, first, last = found.groups() if found else (None, "0", None)
        first, last = (-int(latest), -1) if latest else (int(first), int(last or first))
        if not (0 < -first <= MOST if latest else 0 < first <= last < first + MOST):
            raise ValueError(f"Choose comments by number, such as 101-150 or last:20, at most {MOST} in one note.")
        pairs.append((first, last))
    return pairs


def numbers(pairs, total):
    """Return the chosen comment numbers of a thread with this many comments, in the order of the thread."""
    chosen = set()
    for first, last in pairs:
        first, last = (max(total + first, 0) + 1, total) if first < 0 else (first, min(last, total))
        chosen.update(range(first, last + 1))
    if len(chosen) > MOST:
        raise ValueError(f"Choose at most {MOST} comments for one note.")
    if not chosen and total:
        raise ValueError(f"This thread has {total} comments. Choose numbers up to {total}.")
    return sorted(chosen)


def spans(chosen):
    runs = (list(run) for _, run in itertools.groupby(enumerate(chosen), lambda pair: pair[1] - pair[0]))
    return ", ".join(f"{run[0][1]}-{run[-1][1]}" if len(run) > 1 else str(run[0][1]) for run in runs)


def fetch(repo, number, comments, pairs=()):
    """Return the thread, the chosen comments with their numbers, and how many comments the thread has."""
    if not re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII) or number < 1:
        raise ValueError("Enter OWNER/NAME and a positive number.")
    try:
        item = store.api(f"repos/{repo}/issues/{number}")
        total, replies = item.get("comments", 0), {}
        if comments:
            # shortcut: a comment deleted between two pages moves the later ones up by one; compare IDs if that happens.
            chosen = numbers(pairs, total) if pairs else None
            path = f"repos/{repo}/issues/{number}/comments?per_page={LIMIT}"
            pages = sorted({(n - 1) // LIMIT + 1 for n in chosen}) if pairs else [1]
            if len(pages) > PAGES:
                raise ValueError(f"These comments are on {len(pages)} pages of {LIMIT}. One run reads at most {PAGES}.")
            for page in pages:
                rows = store.api(path if page == 1 else f"{path}&page={page}")
                replies.update(enumerate(rows, (page - 1) * LIMIT + 1))
            if pairs:
                replies = {n: replies[n] for n in chosen if n in replies}
    except store.Conflict:
        raise
    except RuntimeError as error:
        raise RuntimeError(f"Could not read this thread. Check the name and that your GitHub account may see it. "
                           f"{error}") from None
    return item, replies, max([total, *replies])


def border(row):
    """Return where the copied part of a note ends, or None when that part was edited or nobody can tell."""
    text = row["text"]
    # An edit in the browser makes "\n" of every "\r\n" that an earlier version copied.
    forms = lambda copy: (copy, copy.replace("\r\n", "\n"))
    if known := row.get("source_checksum"):
        versions = (text, *(h["before"]["text"] for h in reversed(row["history"])))
        copy = next((v[:m.end()] for v in versions for m in re.finditer(END, v) if sync.checksum(v[:m.end()]) == known), None)
        return next((len(c) for c in forms(copy) if text.startswith(c)), None) if copy else None
    # A note of an earlier version has no checksum. Only its first version is surely the copy alone, and a long history loses it.
    first = row["history"][0]["before"]["text"] if row["history"] else text
    whole = row.get("revision") == len(row["history"]) + 1 and re.search(END + r"\Z", first)
    return next((len(c) for c in forms(first) if text.startswith(c) and not text[len(c):][:1].strip()), None) if whole else None


def capture(repo, number, fields=DEFAULT_FIELDS, project="default", apply=False, comments=""):
    """Preview a thread, or save it with apply. Only the chosen fields are copied, with the address and revision."""
    chosen = {f.strip() for f in fields.split(",") if f.strip()}
    if not chosen or chosen - set(FIELDS):
        raise ValueError(f"Choose fields from: {', '.join(FIELDS)}.")
    pairs = ranges(comments)
    if pairs:
        chosen.add("comments")
    item, replies, total = fetch(repo, number, "comments" in chosen, pairs)
    kind = "Pull request" if "pull_request" in item else "Issue"
    parts = [f"{kind}: {item['title']}" if "title" in chosen else "",
             f"State: {item['state']}" if "state" in chosen else "",
             f"Labels: {', '.join(label['name'] for label in item.get('labels', []))}" if "labels" in chosen else "",
             (item.get("body") or "").strip() if "body" in chosen else "",
             # Without the login: other people's account names do not belong in the notes.
             *(f"Comment: {(r.get('body') or '').strip()}" for r in replies.values())]
    # GitHub sends CRLF, and an edit in a browser turns it into LF, which would look like a change of the copy.
    content = "\n\n".join(p for p in parts if p).replace("\r\n", "\n")
    redacted = guard.find(content)
    if redacted:
        content = guard.redact(content)
    # Others write the thread. Indented, their lines cannot pass for the line that ends the copy.
    content = re.sub(r"(?m)^(?=(?:Source|Revision):)", "  ", content)
    # The address comes from GitHub, so a renamed repository gets its current name.
    copy = f"{content}\n\nSource: {item['html_url']}\nRevision: {item['updated_at']}"
    # The ID stays the same when the repository is renamed or moved.
    source = f"github-thread:{item['id']}"
    # Saving strips the text, and the checksum must match what is stored.
    text = copy.strip()
    checksum = sync.checksum(text)
    snapshot = store.load()
    found = next((r for r in snapshot.entries.values() if r.get("source") == source), None)
    end = border(found) if found else None
    if end:
        # What the user added below the copy stays.
        text += found["text"][end:]
    if len(text.encode()) > store.NOTE_LIMIT:
        raise ValueError("This thread is over 100 KB, the limit of one note. Choose fewer fields or, with --comments, fewer comments.")
    if found and found.get("deleted_at"):
        status = "in the trash"
    elif found and not end:
        status = "changed here"
    elif found:
        status = "unchanged" if found["text"] == text else "changed"
    else:
        status = "new"
    left_out = "comments" in chosen and total > len(replies)
    result = dict(status=status, redacted=redacted, more_comments=left_out, saved=False)
    if left_out:
        result["left_out"] = (f"This copy has {len(replies)} of the {total} comments"
                              f"{f' (numbers {spans(replies)})' if replies else ''}. Choose others with --comments, "
                              f"such as last:20, at most {MOST} in one note.")
    if found:
        waits = brain.tagged(found, digest.HELD) if not found.get("deleted_at") else []
        result.update(id=found["id"], **digest.held_result(", ".join(waits)))
    if status == "changed here":
        result["next"] = CHANGED_HERE.format(found["id"])
    if not apply:
        return dict(result, text=text, note=NOTICE)
    if status == "new":
        saved = brain.save_approved(text, project, tags=["github"], source=source, source_checksum=checksum)
        result.update(saved=True, id=saved["id"], **digest.held_result(saved.get("held")))
    elif status == "changed":
        held = brain.update_approved(found["id"], text, found["revision"] if snapshot.format == 2 else 0, source_checksum=checksum)
        result.update(saved=True, **digest.held_result(held))
    return result
