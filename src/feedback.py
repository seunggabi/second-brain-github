"""Useful and irrelevant votes on search results, kept on this computer without any note or query text."""
import contextvars
import hashlib
import json
import os
import secrets

import brain
import profiles
import store

VOTES = ("useful", "irrelevant")
# A vote counts as this many places. With opposite votes around, no result ends more than 6 places from where it was.
PLACES = 3.5
# Set for one command, to see the order without the votes.
PLAIN = contextvars.ContextVar("plain", default=False)


def path():
    return store.cache_path(store.repository()).with_suffix(".votes.json")


def read():
    """Return the saved votes, or None when there are none. A damaged file is never overwritten without a word."""
    try:
        data = json.loads(path().read_text("utf-8"))
        if isinstance(data["salt"], str) and all(
                isinstance(v[k], str) for v in data["votes"] for k in ("query", "id", "vote")):
            return data
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError, RecursionError):
        pass
    raise ValueError(f"{path()} is damaged. Nothing was changed. Run votes --reset --yes to start again.")


def fingerprint(salt, query):
    # Salted, so that a guessed query cannot be looked up in an exported file.
    return hashlib.sha256(f"{salt}\n{' '.join(brain.fold(query).split())}".encode()).hexdigest()[:16]


def account(salt):
    # Salted like a query, so that an exported file does not name the account.
    # shortcut: without BRAIN_GH_USER all accounts of gh share one mark and only profiles separate them; ask gh when that matters.
    return fingerprint(salt, os.environ.get("BRAIN_GH_USER", ""))


def settings_file():
    return profiles.home() / "ranking.json"


def enabled():
    """Tell whether the votes change the order of searches. Off until the user turns it on, and for a damaged file."""
    try:
        return json.loads(settings_file().read_text("utf-8"))["votes"] is True
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return False


def enable(value):
    import hook

    hook.replace(settings_file(), json.dumps(dict(votes=value)) + "\n")


def mine(data, query):
    """Return {note ID: verdict} of this account for this query."""
    wanted = fingerprint(data["salt"], query), account(data["salt"])
    return {v["id"]: v["vote"] for v in data["votes"] if (v["query"], v.get("account")) == wanted}


def arrange(data, query, rows):
    """Return the same rows, those with a vote moved a few places. A note whose ID is the query stays first."""
    found = mine(data, query)
    head = 1 if brain.named(rows[:1], query) == 0 else 0
    shift = dict(useful=-PLACES, irrelevant=PLACES)
    rest = sorted(enumerate(rows[head:]), key=lambda pair: pair[0] + shift.get(found.get(pair[1]["id"]), 0))
    return rows[:head] + [row for _, row in rest]


def ranked(query, rows):
    """Order what a search is about to return. Pass it after the cut, so that a vote never brings in or removes a note."""
    if PLAIN.get() or not query.strip() or not enabled():
        return rows
    try:
        data = read()
        return arrange(data, query, rows) if data else rows
    except (ValueError, OSError):
        return rows


def vote(id, verdict, query):
    if not query.strip():
        raise ValueError("Enter the query that showed the result.")
    brain.pick(store.load(), id)
    with store.locked(path()):
        data = read() or dict(salt=secrets.token_hex(16), votes=[])
        query, who = fingerprint(data["salt"], query), account(data["salt"])
        data["votes"] = [v for v in data["votes"] if (v["query"], v["id"], v.get("account")) != (query, id, who)]
        data["votes"].append(dict(at=store.now(), query=query, id=id, vote=verdict, account=who))
        with open(os.open(path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
            os.chmod(path(), 0o600)
            file.write(json.dumps(data))
    return data["votes"][-1]


def votes(reset=False):
    """List the votes without the salt, so that the output can be shared."""
    if reset:
        with store.locked(path()):
            path().unlink(missing_ok=True)
    return (read() or dict(votes=[]))["votes"]


def preview(query):
    """Show the order of recall now and the order with the votes for this query. Changes nothing."""
    data = read() or dict(salt="", votes=[])
    # From the local copy and by words only, so that the same votes and copy always give the same order.
    if profiles.team():
        # Who is no member any more sees nothing of it, and only GitHub knows.
        store.repository_info(store.repository())
    copy = store.read_cache(store.repository())
    if not copy or not copy["head"]:
        raise ValueError("There is no local copy of your notes yet. Run a search first.")
    snapshot = store.parse(store.repository(), "main", copy["head"],
                           {path: text for path, (_, text) in copy["blobs"].items()})
    rows = brain.unarchived(snapshot, [r for r in brain.live(snapshot) if r["status"] != "deprecated"])
    found = brain.search(rows, query, "", "keyword")[0][:20]
    uses = "Search uses the votes." if enabled() else "Search does not use votes until the setting rank_by_votes is on."
    return dict(votes_for_this_query=len(mine(data, query)), local_copy=copy["head"], now=[r["id"] for r in found],
                with_votes=[r["id"] for r in arrange(data, query, found)],
                note=f"{uses} This compares a word search of the local copy.")
