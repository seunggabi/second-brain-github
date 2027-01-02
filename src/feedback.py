"""Useful and irrelevant votes on search results, kept on this computer without any note or query text."""
import hashlib
import json
import os
import secrets

import brain
import profiles
import store

VOTES = ("useful", "irrelevant")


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
    raise ValueError(f"{path()} is damaged. Nothing was changed. Run votes --reset to start again.")


def fingerprint(salt, query):
    # Salted, so that a guessed query cannot be looked up in an exported file.
    return hashlib.sha256(f"{salt}\n{' '.join(brain.fold(query).split())}".encode()).hexdigest()[:16]


def vote(id, verdict, query):
    if not query.strip():
        raise ValueError("Enter the query that showed the result.")
    brain.pick(store.load(), id)
    with store.locked(path()):
        data = read() or dict(salt=secrets.token_hex(16), votes=[])
        query = fingerprint(data["salt"], query)
        data["votes"] = [v for v in data["votes"] if (v["query"], v["id"]) != (query, id)]
        data["votes"].append(dict(at=store.now(), query=query, id=id, vote=verdict))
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
    mine = {v["id"]: v["vote"] for v in data["votes"] if v["query"] == fingerprint(data["salt"], query)}
    # From the local copy and by words only, so that the same votes and copy always give the same order.
    if profiles.team():
        # Who is no member any more sees nothing of it, and only GitHub knows.
        store.repository_info(store.repository())
    copy = store.read_cache(store.repository())
    if not copy or not copy["head"]:
        raise ValueError("There is no local copy of your notes yet. Run a search first.")
    snapshot = store.parse(store.repository(), "main", copy["head"],
                           {path: text for path, (_, text) in copy["blobs"].items()})
    rows = [r for r in brain.live(snapshot) if r["status"] != "deprecated"]
    now = [r["id"] for r in brain.search(rows, query, "", "keyword")[0][:20]]
    tuned = sorted(now, key=lambda i: dict(useful=0, irrelevant=2).get(mine.get(i), 1))
    return dict(votes_for_this_query=len(mine), local_copy=copy["head"], now=now, with_votes=tuned,
                note="Search does not use votes. This compares a word search of the local copy.")
