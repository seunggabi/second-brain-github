"""Useful and irrelevant votes on search results, kept on this computer without any note or query text."""
import hashlib
import json
import secrets

import brain
import store

VOTES = ("useful", "irrelevant")


def path():
    return store.cache_path(store.repository()).with_suffix(".votes.json")


def read():
    try:
        data = json.loads(path().read_text("utf-8"))
        return data if isinstance(data["votes"], list) and isinstance(data["salt"], str) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def fingerprint(salt, query):
    # Salted, so that a guessed query cannot be looked up in an exported file.
    return hashlib.sha256(f"{salt}\n{' '.join(brain.fold(query).split())}".encode()).hexdigest()[:16]


def vote(id, verdict, query):
    if not query.strip():
        raise ValueError("Enter the query that showed the result.")
    brain.pick(store.load(), id)
    data = read() or dict(salt=secrets.token_hex(16), votes=[])
    query = fingerprint(data["salt"], query)
    data["votes"] = [v for v in data["votes"] if (v["query"], v["id"]) != (query, id)]
    data["votes"].append(dict(at=store.now(), query=query, id=id, vote=verdict))
    path().parent.mkdir(parents=True, exist_ok=True)
    path().write_text(json.dumps(data), "utf-8")
    return data["votes"][-1]


def votes(reset=False):
    """List the votes without the salt, so that the output can be shared."""
    if reset:
        path().unlink(missing_ok=True)
    return (read() or dict(votes=[]))["votes"]


def preview(query):
    """Show the order of recall now and the order with the votes for this query. Changes nothing."""
    data = read() or dict(salt="", votes=[])
    mine = {v["id"]: v["vote"] for v in data["votes"] if v["query"] == fingerprint(data["salt"], query)}
    now = [r["id"] for r in brain.recall(query, topK=20)["results"]]
    tuned = sorted(now, key=lambda i: dict(useful=0, irrelevant=2).get(mine.get(i), 1))
    return dict(votes_for_this_query=len(mine), now=now, with_votes=tuned,
                note="Recall does not use votes. This only shows what would change.")
