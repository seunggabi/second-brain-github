"""A claim on a task that ends by itself, so that two AI clients do not do the same work."""
import contextlib
import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

import pydantic

import brain
import store

# A tag, so every version keeps it. It holds the end, a fingerprint of the key and the name of the client.
PREFIX = "claim:"
CLAIM = re.compile(PREFIX + r"(\d{8}T\d{6}Z):([a-z]{16}):([\w .()-]{1,60})")
STAMP = "%Y%m%dT%H%M%SZ"
MOST = 240
# What a claim protects. Tags and links stay open to everyone, because they do not change the work.
WORK = ("task", "text", "status", "deleted_at", "due", "due_time", "repeat")


def now():
    return datetime.now(timezone.utc)


def fingerprint(key):
    # Letters only, as guard could take digits for a card number.
    number = int(hashlib.sha256(key.encode()).hexdigest(), 16)
    return "".join(chr(97 + number // 26 ** i % 26) for i in range(16))


def of(row):
    """Return (end, fingerprint, client) of the claim on a note, also of one that has ended, or None."""
    for tag in row.get("tags") or ():
        if found := CLAIM.fullmatch(tag):
            with contextlib.suppress(ValueError):
                return datetime.strptime(found[1], STAMP).replace(tzinfo=timezone.utc), found[2], found[3]
    return None


def live(row):
    """Return the claim if it has not ended. One that a file made longer than a claim can be counts as none."""
    found = of(row)
    return found if found and now() < found[0] <= now() + timedelta(minutes=MOST + 10) else None


def shown(row):
    """Return the claim as a reader sees it, without the fingerprint."""
    found = of(row)
    return dict(client=found[2], until=found[0].isoformat(), ended=not live(row)) if found else None


def without(tags):
    # A tag of the user can begin with the same word.
    return [t for t in tags if not CLAIM.fullmatch(t)]


def refuse(row, before):
    """Refuse a change by an AI client to claimed work that did not come through claim_task."""
    if live(before) and (of(row) != of(before) or any(row.get(k) != before.get(k) for k in WORK)):
        raise ValueError("An AI client holds this task for now, see claim in get. Only claim_task with the key of that claim "
                         "can change it until the claim ends. The user can change it at any time.")


@brain.server.tool()
def claim_task(id: str, action: Literal["claim", "renew", "progress", "done", "release", "take_over"], key: str = "",
               expected_revision: int = 0, minutes: Annotated[int, pydantic.Field(ge=1, le=MOST)] = 60,
               state: Literal["todo", "in_progress", "in_review", "blocked"] = "in_progress", note: str = "") -> dict:
    """Hold an open task while you work on it, so that no other AI client does the same work.

    key: 16 to 200 random characters that you make up once for this session. Pass the same key each time and show it to
    nobody. expected_revision: the revision that you read, for claim, take_over, progress and done.
    claim: hold the task for some minutes. It ends by itself. claimed false: do not work on it, claim says who has it.
    The same call again changes nothing. take_over: claim a task whose claim by another client has ended.
    renew: hold it for that many minutes from now. progress: set state, and add note to the text. done: finish the task,
    with a last note. release: give it back. Until then other AI clients cannot change what the task says or its state.
    """
    user = store.WRITER.get() == store.USER
    if not 16 <= len(key) <= 200 and not (user and action == "release"):
        raise ValueError("Pass a key of 16 to 200 random characters, the same one for the whole session.")
    if note.strip() and action not in ("progress", "done"):
        raise ValueError("note is only for progress and done.")
    import proposals

    mark, client = fingerprint(key), "command line" if user else proposals.client_name() or "AI client"

    def change(snapshot):
        if snapshot.format == 1:
            raise ValueError(f"The original format has no tasks. {store.MIGRATE_HINT}")
        row = brain.pick(snapshot, id)
        held, mine = live(row), bool(of(row)) and of(row)[1] == mark
        fresh = row["revision"] == expected_revision
        text = f"{row['text']}\n\n[{brain.today()}] {note.strip()}" if note.strip() else row["text"]

        def answer(row, changed, **more):
            return dict(id=id, changed=changed, claimed=bool(live(row)) and of(row)[1] == mark, revision=row["revision"],
                        state=row.get("task"), **(dict(claim=claim) if (claim := shown(row)) else {}), **more)

        def write(name, hold=False, **fields):
            tags = without(row["tags"])
            if hold:
                tags.append(f"{PREFIX}{now() + timedelta(minutes=minutes):{STAMP}}:{mark}:{client}")
                if len(tags) > 64:
                    raise ValueError("Use at most 64 tags of 128 characters each.")
            new = store.revise(row, name, **dict(dict(tags=tags), **fields))
            brain.refuse_duplicate(snapshot, {}, row, new)
            return answer(new, True), {id: new}

        # The first try arrived and only its answer was lost.
        again = (row["revision"] == expected_revision + 1 and row["history"] and row["history"][-1]["action"] == "task"
                 and (not note.strip() or row["text"].endswith(f"] {note.strip()}")))
        if action == "release":
            if not held:
                return answer(row, False), {}
            if not mine and not user:
                raise ValueError("You do not hold this task, so you cannot release it.")
            return write("unclaim")
        if action == "done" and again and row.get("task") == "done":
            return answer(row, False), {}
        if not row.get("task") or row["task"] == "done" or row["status"] == "deprecated" or brain.digests.is_digest(row):
            raise ValueError("This is not an open task.")
        if action in ("claim", "take_over"):
            if held:
                return answer(row, False), {}
            if of(row) and not mine and action == "claim":
                return answer(row, False, next="This claim has ended. Look at what was done, then use take_over."), {}
            if not fresh:
                return answer(row, False, next="This task changed since you read it. Read it again with get."), {}
            return write("claim", hold=True)
        if not held or not mine:
            raise ValueError("You do not hold this task any more. Stop working on it, read it again and claim it first.")
        if action == "renew":
            return write("claim", hold=True)
        if action == "progress" and again and row["task"] == state:
            return answer(row, False), {}
        if not fresh:
            raise ValueError("This task changed elsewhere. Read it again with get before you go on.")
        if action == "done":
            brain.refuse_repeating(row)
            return write("task", task="done", text=text)
        if row["task"] == state and not note.strip():
            return answer(row, False), {}
        return write("task", tags=row["tags"], task=state, text=text)
    return store.mutate(change, "Claim task", owns=(PREFIX,))
