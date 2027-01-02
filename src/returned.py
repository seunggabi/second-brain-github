"""Which revision of which note this program handed to which AI client. Off until the user turns it on.

It is a second part of the file that counts recalls, and holds only the day, the client, the way, note IDs, revisions and
estimated sizes: no text, no query and no project name. Whether a provider got a note, nobody here can know.
"""
import contextlib
import json
import re
import secrets
from datetime import date, timedelta

import activity
import profiles
import store

OPTIONS = ("show", "record", "keep_days", "note", "client", "price")
WAYS = dict(hook="session hook output", mcp="MCP result", http="HTTP answer")
DAYS, KEEP, SIZE = (1, 90), 14, 300_000
ID = re.compile(r"[0-9a-f]{32}")
# An empty answer of these still was a recall.
SEARCHES = ("recall", "search_memories")
NOTE = "This is what was handed to the client, by the name it gave itself. Whether its provider received it is unknown."


def options(sub):
    group = sub.add_argument_group("record of returned notes", "Which revision went to which AI client. Off by default, without any text or query.")
    group.add_argument("--record", choices=("on", "off", "clear"), help="start the record, stop and delete it, or empty it")
    group.add_argument("--keep_days", type=int, help=f"delete rows after {DAYS[0]} to {DAYS[1]} days, {KEEP} unless you choose")
    group.add_argument("--show", choices=("history", "usage"), help="history: each note that was returned, newest first. usage: estimated tokens by client, note and day")
    group.add_argument("--note", help="only this note ID")
    group.add_argument("--client", help="only this client, or unknown")
    group.add_argument("--price", type=float, help="with usage: your price for a million input tokens, for an estimated cost")


# ---- the file ----

def valid(row):
    return (isinstance(row, dict) and row.get("way") in WAYS and all(isinstance(row.get(k), str) for k in ("day", "client", "session"))
            and isinstance(row.get("notes"), list) and all(
                isinstance(n, list) and len(n) == 3 and isinstance(n[0], str) and ID.fullmatch(n[0]) and type(n[1]) is type(n[2]) is int
                for n in row["notes"]))


def state(data):
    """Return dict(days, rows) without what is too old, or None when the record is off or damaged."""
    found = data.get("returned")
    if not isinstance(found, dict) or type(days := found.get("days")) is not int or not DAYS[0] <= days <= DAYS[1]:
        return None
    first = (date.fromisoformat(store.today()) - timedelta(days=days - 1)).isoformat()
    rows = found.get("rows")
    return dict(days=days, rows=[r for r in rows if valid(r) and r["day"] >= first] if isinstance(rows, list) else [])


def save(path, data, record):
    """The caller holds the lock. None ends the record."""
    while record and len(json.dumps(record["rows"])) > SIZE:
        record["rows"] = record["rows"][max(1, len(record["rows"]) // 2):]
    rest = {k: v for k, v in data.items() if k != "returned"}
    activity.replace(path, [dict(rest, **(dict(returned=record) if record else {}))])


def switch(record=None, keep_days=None):
    if keep_days is not None and not DAYS[0] <= keep_days <= DAYS[1]:
        raise ValueError(f"keep_days must be {DAYS[0]} to {DAYS[1]}.")
    path = store.recalls_path()
    with store.locked(path):
        data = activity.stored(path)
        now = state(data)
        if record == "off":
            now = None
        elif not now and record != "on":
            raise ValueError("The record of returned notes is off. Turn it on with recalled --record on.")
        else:
            now = now or dict(days=KEEP, rows=[])
            now = dict(days=keep_days or now["days"], rows=[] if record == "clear" else now["rows"])
            now = state(dict(returned=now))
        save(path, data, now)
    return dict(recording=bool(now), **(dict(keep_days=now["days"], answers=len(now["rows"])) if now else {}))


# ---- writing ----

def add(way, client, notes):
    """Add one answer with its [[ID, revision, tokens]]. It never stops or delays an answer, so a row can be missing."""
    with contextlib.suppress(RuntimeError, OSError, ValueError):
        path = store.recalls_path()
        if profiles.removed() or state(activity.stored(path)) is None:
            return
        with store.locked(path, wait=False) as free:
            data = activity.stored(path) if free else {}
            if record := state(data):
                record["rows"].append(dict(day=store.today(), client=client, way=way, session=secrets.token_hex(4), notes=notes))
                save(path, data, record)


def entries(value, asked=""):
    """Return [(entry, tokens)] for each note whose text is in an answer. A note inside another one counts for itself."""
    if isinstance(value, list):
        return [e for v in value for e in entries(v, asked)]
    if not isinstance(value, dict):
        return []
    inner = {k: entries(v, asked) for k, v in value.items()}
    found = [e for part in inner.values() for e in part]
    # The versions in a history do not repeat the ID.
    key = value.get("id", asked if "revision" in value else "")
    if isinstance(key, str) and ID.fullmatch(key) and any(isinstance(value.get(k), str) for k in ("text", "snippet")):
        import hook

        own = {k: v for k, v in value.items() if not inner[k]}
        found.insert(0, (dict(value, id=key), hook.estimate(json.dumps(own, ensure_ascii=False))))
    return found


def answered(name, arguments, result):
    """Record the notes in the answer of a tool or an address to an AI client."""
    if store.WRITER.get() != store.CLIENT:
        return
    # The answer is ready and must not get lost, whatever shape it has.
    with contextlib.suppress(Exception):
        if state(activity.stored(store.recalls_path())) is None:
            return
        import brain
        import organize
        import proposals

        texts, data = result if isinstance(result, tuple) else (result, getattr(result, "structuredContent", None))
        every = entries([json.loads(t.text) for t in texts] if data is None else data, arguments.get("id", ""))
        hidden = organize.excluded({e["project"] for e, _ in every if "project" in e})
        # A revision of 0 stands for an answer that named none.
        notes = [[e["id"], e.get("revision") or 0, tokens] for e, tokens in every
                 if e.get("project") not in hidden and "hidden_from_recall" not in e]
        if notes or not every and name in SEARCHES:
            way = "http"
            with contextlib.suppress(LookupError, ValueError):
                way = brain.server.get_context().request_context and "mcp"
            add(way, proposals.client_name(), notes)


# ---- reading ----

def named(row):
    import hook

    return (hook.CLIENTS.get(row["client"], row["client"]) if row["way"] == "hook" else row["client"]) or "unknown"


def visible(snapshot, rows, project="", note="", client=""):
    """Return [(row, its name, [(note, revision, tokens)])], only with notes that the user may see now.

    An answer with nothing else in it is left out whole, so that not even a number tells of it.
    """
    import brain
    import organize

    allowed, out = organize.permitted(snapshot), []
    for row in rows:
        notes = [(allowed[k], revision, tokens) for k, revision, tokens in row["notes"] if k in allowed
                 and brain.in_project(allowed[k], project) and note in ("", k)]
        if (notes or not row["notes"] and not project and not note) and client.casefold() in ("", named(row).casefold(), row["client"].casefold()):
            out.append((row, named(row), notes))
    return out


def history(rows, limit):
    import organize

    found = []
    for row, client, notes in reversed(rows):
        about = dict(day=row["day"], client=client, way=WAYS[row["way"]], session=row["session"])
        found += [dict(about, id=n["id"], revision=revision or None, title=organize.title(n), project=n["project"], tokens=tokens, **store.mark(n))
                  for n, revision, tokens in notes] or [dict(about, found="nothing")]
    return dict(returned=found[:limit], more=max(0, len(found) - limit), note=NOTE)


def usage(rows, limit, price=None):
    """Add up the estimated tokens of the texts as they were returned, so after every cut and every mask."""
    import organize

    if price is not None and not 0 <= price < 1_000_000:
        raise ValueError("price must be 0 or more, for a million tokens.")
    cost = lambda tokens: dict(tokens=tokens, **({} if price is None else dict(estimated_cost=round(tokens * price / 1_000_000, 6))))
    clients, days, notes = {}, {}, {}
    for row, client, found in rows:
        size = sum(tokens for _, _, tokens in found)
        for group, key in ((clients, client), (days, (row["day"], client))):
            group.setdefault(key, []).append(size)
        for note, _, tokens in found:
            notes.setdefault((note["id"], client), (note, []))[1].append(tokens)
    large = sorted(notes.items(), key=lambda pair: (-sum(pair[1][1]), pair[0]))
    return dict(total=cost(sum(map(sum, clients.values()))),
                clients=[dict(client=k, answers=len(v), **cost(sum(v))) for k, v in sorted(clients.items(), key=lambda pair: -sum(pair[1]))],
                notes=[dict(id=key, title=organize.title(note), project=note["project"], client=client, times=len(sizes), largest=max(sizes),
                            **cost(sum(sizes)), **store.mark(note)) for (key, client), (note, sizes) in large[:limit]],
                more=max(0, len(large) - limit),
                days=[dict(day=day, client=client, answers=len(v), **cost(sum(v))) for (day, client), v in sorted(days.items())],
                method="Estimated from the returned text of each note by counting pieces of words, rather too many. No client tells its exact count.",
                note="This is context that was returned, not what a provider billed. A client can send it again, shorten it or leave it out.")


def command(given, limit, project):
    import brain

    given = {k: v for k, v in given.items() if v is not None}
    if given.keys() & {"record", "keep_days"}:
        if given.keys() - {"record", "keep_days"}:
            raise ValueError("Use --record and --keep_days alone.")
        return switch(**given)
    if not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100.")
    record = state(activity.stored(store.recalls_path()))
    if record is None:
        return dict(recording=False, note="The record of returned notes is off. Turn it on with recalled --record on.")
    snapshot = store.load()
    rows = visible(snapshot, record["rows"], brain.named_project(snapshot, project), given.get("note", ""), given.get("client", ""))
    if "price" in given and given.get("show") != "usage":
        raise ValueError("Use --price with --show usage.")
    found = usage(rows, limit, given.get("price")) if given.get("show") == "usage" else history(rows, limit)
    return dict(recording=True, keep_days=record["days"], **found)
