"""The guided first memory: save one note, then see that another client read it.

While the walkthrough is open, a read of that one note through MCP is recorded on this computer, with the name that the
client reports about itself. Finishing or skipping removes the record.
"""
import json
import os
import re

import store

READS = ("get", "recall", "search_memories", "list_recent", "history", "explore_memory")
KEEP = 20


def path():
    return store.cache_path(store.repository()).with_suffix(".walkthrough.json")


def state():
    try:
        data = json.loads(path().read_text("utf-8"))
        return data if isinstance(data["id"], str) and isinstance(data["reads"], list) else None
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def write(data):
    path().parent.mkdir(parents=True, exist_ok=True)
    with open(os.open(path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        os.chmod(path(), 0o600)
        file.write(json.dumps(data))


def record(client, tool, result):
    """Note that a client read the note of an open walkthrough. Never fails the read."""
    try:
        if tool not in READS or not path().exists():
            return
        with store.locked(path()):
            data = state()
            if data and data["id"] in str(result):
                name = re.sub(r"[^\w .()/-]", "", str(client))[:64] or "unnamed"
                data["reads"] = [*data["reads"], dict(reported_by_the_client=name, at=store.now())][-KEEP:]
                write(data)
    except (OSError, ValueError):
        pass


def walkthrough(text="", project="default", apply=False, finish=False, skip=False):
    """Show where the walkthrough stands, start it, or end it."""
    # brain imports this module. When brain.py runs as the server, a top-level import would load it a second time.
    import brain

    if finish or skip:
        with store.locked(path()):
            was_open = bool(state())
            path().unlink(missing_ok=True)
        return dict(step="finished" if finish else "skipped", record_removed=was_open)
    data = state()
    if not data:
        if not text.strip():
            return dict(step="not started", next="Run it again with --text and --project to choose your first note.")
        if not apply:
            return dict(step="not started", would_save=text.strip(), project=project,
                        next="Nothing was saved. Add --apply to save this note.")
        # The same text and project give the same note, so starting again after a skip makes no copy.
        key = brain._save(*brain.clean(text, project))["id"]
        with store.locked(path()):
            # Another start may have written the record meanwhile, with reads already counted.
            data = state() or dict(id=key, reads=[])
            write(data)
    row = store.load().entries.get(data["id"])
    if not row or row.get("deleted_at"):
        return dict(step="the note is gone", next="Run walkthrough --skip and start again.")
    out = dict(step="read by a client" if data["reads"] else "saved", id=data["id"], project=row["project"],
               reads=data["reads"])
    out["next"] = ("Run walkthrough --finish." if data["reads"] else
                   f"In your second client ask: recall what I saved in the project {row['project']}. "
                   "Then run walkthrough again.")
    if apply and text.strip() and text.strip() != row["text"]:
        out["next"] = f"Nothing was saved: a walkthrough is already open. {out['next']} To start over, run --skip first."
    return out
