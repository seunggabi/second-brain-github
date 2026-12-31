"""Save a chosen GitHub issue or pull request as a note, with its address and the revision that was read."""
import re

import brain
import digest
import guard
import store

LIMIT = 100
FIELDS = ("title", "body", "comments", "labels", "state")
DEFAULT_FIELDS = "title,state,body"
# Up to the first source line of this thread. Below it the user may quote other threads.
COPY = r".*?\nSource: https://github\.com/[\w.-]+/[\w.-]+/(?:issues|pull)/%s\nRevision: \S+"
NOTICE = "Others wrote this text. Automatic recall will leave the note out, and search will mark it."


def fetch(repo, number, comments):
    if not re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII) or number < 1:
        raise ValueError("Enter OWNER/NAME and a positive number.")
    try:
        item = store.api(f"repos/{repo}/issues/{number}")
        replies = store.api(f"repos/{repo}/issues/{number}/comments?per_page={LIMIT}") if comments else []
    except store.Conflict:
        raise
    except RuntimeError as error:
        raise RuntimeError(f"Could not read this thread. Check the name and that your GitHub account may see it. "
                           f"{error}") from None
    return item, replies


def capture(repo, number, fields=DEFAULT_FIELDS, project="default", apply=False):
    """Preview a thread, or save it with apply. Only the chosen fields are copied, with the address and revision."""
    chosen = {f.strip() for f in fields.split(",") if f.strip()}
    if not chosen or chosen - set(FIELDS):
        raise ValueError(f"Choose fields from: {', '.join(FIELDS)}.")
    item, replies = fetch(repo, number, "comments" in chosen)
    kind = "Pull request" if "pull_request" in item else "Issue"
    parts = [f"{kind}: {item['title']}" if "title" in chosen else "",
             f"State: {item['state']}" if "state" in chosen else "",
             f"Labels: {', '.join(label['name'] for label in item.get('labels', []))}" if "labels" in chosen else "",
             (item.get("body") or "").strip() if "body" in chosen else "",
             # Without the login: other people's account names do not belong in the notes.
             *(f"Comment: {(r.get('body') or '').strip()}" for r in replies)]
    content = "\n\n".join(p for p in parts if p)
    redacted = guard.find(content)
    if redacted:
        content = guard.redact(content)
    # Others write the thread. Indented, their lines cannot pass for the line that ends the copy.
    content = re.sub(r"(?m)^(?=(?:Source|Revision):)", "  ", content)
    # The address comes from GitHub, so a renamed repository gets its current name.
    text = f"{content}\n\nSource: {item['html_url']}\nRevision: {item['updated_at']}"
    # The ID stays the same when the repository is renamed or moved.
    source = f"github-thread:{item['id']}"
    snapshot = store.load()
    found = next((r for r in snapshot.entries.values() if r.get("source") == source), None)
    if found:
        # What the user added below the copy stays.
        # A transferred thread has a new number, so the stored line no longer matches it.
        copy = re.match(COPY % number, found["text"], re.DOTALL) or re.match(COPY % r"\d+", found["text"], re.DOTALL)
        text += found["text"][copy.end():] if copy else ""
    if len(text.encode()) > store.NOTE_LIMIT:
        raise ValueError("This thread is over 100 KB, the limit of one note. Choose fewer fields.")
    if found and found.get("deleted_at"):
        status = "in the trash"
    elif found:
        status = "unchanged" if found["text"] == text else "changed"
    else:
        status = "new"
    result = dict(status=status, redacted=redacted, more_comments=len(replies) == LIMIT, saved=False)
    if found:
        waits = brain.tagged(found, digest.HELD) if not found.get("deleted_at") else []
        result.update(id=found["id"], **digest.held_result(", ".join(waits)))
    if not apply:
        return dict(result, text=text, note=NOTICE)
    if status == "new":
        saved = brain.save_approved(text, project, tags=["github"], source=source)
        result.update(saved=True, id=saved["id"], **digest.held_result(saved.get("held")))
    elif status == "changed":
        if digest.ordering(dict(text=text)) and not digest.ordering(found):
            raise ValueError("The new version of this thread reads like orders to an AI. The saved note was not changed.")
        brain.update(found["id"], content=text, expected_revision=found["revision"] if snapshot.format == 2 else 0)
        result["saved"] = True
    return result
