"""Save chosen threads of a ChatGPT or Claude export file as notes. Reads the file offline."""
import json
import zipfile
import zlib
from pathlib import Path

import brain
import digest
import guard
import limits
import store

NOTICE = ("Others wrote this text or part of it. Automatic recall will leave the note out, and search will mark it.")
FILE_LIMIT = 200 * 1024 * 1024
MEMBER = "conversations.json"
ROLES = dict(user="User", human="User", assistant="Assistant")


def load(path):
    """Return the text of the conversations file without unpacking anything to disk."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size > FILE_LIMIT:
        raise ValueError("Choose an export file of at most 200 MB.")
    if not zipfile.is_zipfile(path):
        return path.read_bytes()
    try:
        with zipfile.ZipFile(path) as archive:
            member = archive.getinfo(MEMBER)
            # A small archive can unpack to something huge.
            if member.file_size > FILE_LIMIT:
                raise ValueError("The conversations file in the archive is too large.")
            return archive.read(member)
    except (KeyError, zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error):
        raise ValueError(f"The archive has no readable {MEMBER}.") from None


def messages(thread):
    """Return (role, text) of the visible path of a thread, and how many other messages with content are on it.

    Those are hidden messages, tool calls, and what tools and the system wrote. Only their number leaves this function.
    """
    hidden = 0
    if "chat_messages" in thread:
        found = [(m.get("sender"), m.get("text")) for m in thread["chat_messages"]]
        # The text of an answer leaves out its tool calls and reasoning, which stand next to it.
        blocks = [b for m in thread["chat_messages"] for b in (m["content"] if isinstance(m.get("content"), list) else ())]
        hidden = (sum(role not in ROLES and bool(text) for role, text in found)
                  + sum(isinstance(b, dict) and b.get("type", "text") != "text" for b in blocks))
    else:
        nodes, key, found, seen = thread["mapping"], thread.get("current_node"), [], set()
        # Edited and regenerated messages are other branches, which the person did not keep.
        while key in nodes and key not in seen:
            seen.add(key)
            message = nodes[key].get("message") or {}
            content, role = message.get("content") or {}, (message.get("author") or {}).get("role")
            parts = content.get("parts") or []
            # Code for a tool and reasoning are in other fields than the words of the conversation.
            elsewhere = any(v for k, v in content.items() if k not in ("content_type", "language", "parts"))
            filled = any(parts) or elsewhere
            # Hidden messages and prompts sent to a tool were never part of the visible conversation.
            if (message.get("metadata") or {}).get("is_visually_hidden_from_conversation") \
                    or message.get("recipient") not in (None, "all"):
                parts = []
            # A message with only a picture is not hidden.
            hidden += filled and (role not in ROLES or elsewhere or not parts)
            found.append((role, "\n".join(p for p in parts if isinstance(p, str))))
            key = nodes[key].get("parent")
        found.reverse()
    return [(ROLES[role], text.strip()) for role, text in found
            if role in ROLES and isinstance(text, str) and text.strip()], hidden


def threads(path):
    try:
        data = json.loads(load(path))
        found = {}
        for item in data:
            key = str(item.get("conversation_id") or item.get("uuid") or item["id"])
            # A repeated thread keeps its longest copy.
            rows, hidden = messages(item)
            if key not in found or len(rows) > len(found[key]["messages"]):
                found[key] = dict(id=key, title=str(item.get("title") or item.get("name") or ""), messages=rows, hidden=hidden)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        if isinstance(error, ValueError) and type(error) is ValueError:
            raise
        raise ValueError("This is not a ChatGPT or Claude conversations export.") from None
    return found


@limits.bulk
def chats(path, thread="", omit=None, project="default", apply=False):
    """List the threads, or preview one and save it with apply."""
    found = threads(path)
    if not thread:
        return [dict(thread=t["id"], title=guard.redact(t["title"]), messages=len(t["messages"]))
                for t in found.values()]
    if thread not in found:
        raise ValueError("No thread has this ID.")
    rows = []
    for number, (role, text) in enumerate(found[thread]["messages"], 1):
        kinds = guard.find(text)
        left_out = "chosen" if number in (omit or []) else ", ".join(kinds)
        rows.append(dict(number=number, role=role, omitted=left_out, text="" if kinds else text))
    kept = [r for r in rows if not r["omitted"]]
    # Indented, so that text inside a message cannot look like a turn of the other role.
    note = "\n\n".join("{}: {}".format(r["role"], "\n  ".join(r["text"].splitlines())) for r in kept)
    if not apply:
        return dict(messages=rows, hidden=found[thread]["hidden"], bytes=len(note.encode()), saved=False, note=NOTICE)
    if not kept:
        raise ValueError("Every message is left out. Nothing was saved.")
    if len(note.encode()) > store.NOTE_LIMIT:
        raise ValueError("This is over 100 KB, the limit of one note. Leave out messages with --omit.")
    source = f"chat:{thread}"[:200]
    for row in store.load().entries.values():
        if row.get("source") == source:
            waits = brain.tagged(row, digest.HELD) if not row.get("deleted_at") else []
            return dict(saved=False, id=row["id"], reason="this thread was imported before", **digest.held_result(", ".join(waits)))
    result = brain.save_approved(note, project, tags=["imported-chat"], source=source)
    return dict(saved=result["created"], id=result["id"], omitted=len(rows) - len(kept), hidden=found[thread]["hidden"],
                **digest.held_result(result.get("held")))
