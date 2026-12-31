"""Save a chosen GitHub issue or pull request as a note, with its address and the revision that was read."""
import re

import brain
import guard
import store

LIMIT = 100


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


def capture(repo, number, comments=False, project="default", apply=False):
    """Preview a thread, or save it with apply. Title, state and description are included, comments on request."""
    item, replies = fetch(repo, number, comments)
    kind = "Pull request" if "pull_request" in item else "Issue"
    parts = [f"{kind}: {item['title']}", f"State: {item['state']}", (item.get("body") or "").strip(),
             # Without the login: other people's account names do not belong in the notes.
             *(f"Comment: {(r.get('body') or '').strip()}" for r in replies)]
    content = "\n\n".join(p for p in parts if p)
    redacted = guard.find(content)
    if redacted:
        content = guard.redact(content)
    # The address comes from GitHub, so a renamed repository gets its current name.
    text = f"{content}\n\nSource: {item['html_url']}\nRevision: {item['updated_at']}"
    if len(text.encode()) > store.NOTE_LIMIT:
        raise ValueError("This thread is over 100 KB, the limit of one note. Leave out the comments.")
    # The ID stays the same when the repository is renamed or moved.
    source = f"github-thread:{item['id']}"
    snapshot = store.load()
    found = next((r for r in snapshot.entries.values() if r.get("source") == source), None)
    if found and found.get("deleted_at"):
        status = "in the trash"
    elif found:
        status = "unchanged" if found["text"] == text else "changed"
    else:
        status = "new"
    result = dict(status=status, redacted=redacted, more_comments=len(replies) == LIMIT, saved=False)
    if found:
        result["id"] = found["id"]
    if not apply:
        return dict(result, text=text)
    if status == "new":
        result.update(saved=True, id=brain.remember(text, project, tags=["github"], source=source)["id"])
    elif status == "changed":
        brain.update(found["id"], content=text, expected_revision=found["revision"] if snapshot.format == 2 else 0)
        result["saved"] = True
    return result
