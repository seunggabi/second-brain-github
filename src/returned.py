"""Which revision of which note this program handed to which AI client. Off until the user turns it on.

It is a second part of the file that counts recalls, and holds only the day, the client, the way, note IDs, revisions and
estimated sizes: no text, no query and no project name. Whether a provider got a note, nobody here can know.
"""
import contextlib
import json
import re
import secrets
from collections import Counter
from datetime import date, timedelta

import activity
import profiles
import store

OPTIONS = ("show", "record", "keep_days", "note", "client", "price", "cite", "quote", "problem", "correction", "apply", "way", "rate", "session")
WAYS = dict(hook="session hook output", mcp="MCP result", http="HTTP answer")
DAYS, KEEP, SIZE = (1, 90), 14, 300_000
ID = re.compile(r"[0-9a-f]{32}")
# An empty answer of these still was a recall.
SEARCHES = ("recall", "search_memories")
NOTE = "This is what was handed to the client, by the name it gave itself. Whether its provider received it is unknown."

RATINGS = ("useful", "irrelevant", "missing")
# With fewer ratings one more answer moves the share by over ten points.
ENOUGH = 10
PROBLEMS = dict(
    inaccurate="The note stays as it is, because the quotation is what is wrong. Tell the AI client to read it again.",
    outdated="Nothing was changed. Add --correction with the right text to see a draft for your review.",
    wrong_match="The note stays as it is. To move it down for the same question: vote ID irrelevant --query QUESTION.")


def options(sub):
    group = sub.add_argument_group("record of returned notes", "Which revision went to which AI client. Off by default, without any text or query.")
    group.add_argument("--record", choices=("on", "off", "clear"), help="start the record, stop and delete it, or empty it")
    group.add_argument("--keep_days", type=int, help=f"delete rows after {DAYS[0]} to {DAYS[1]} days, {KEEP} unless you choose")
    group.add_argument("--show", choices=("history", "usage", "outcomes"), help="history: each note that was returned, newest first. usage: estimated tokens by client, note and day. outcomes: your ratings by client and project")
    group.add_argument("--note", help="only this note ID")
    group.add_argument("--client", help="only this client, or unknown")
    group.add_argument("--way", choices=tuple(WAYS), help="only " + ", ".join(f"{k}: {v}" for k, v in WAYS.items()))
    group.add_argument("--rate", choices=(*RATINGS, "none"), help="say whether the answer of --session helped. none takes the rating back, without --session all of them")
    group.add_argument("--session", help="a session of history")
    group.add_argument("--price", type=float, help="with usage: your price for a million input tokens, for an estimated cost")
    group.add_argument("--cite", metavar="ID:REVISION", help="with --quote: the note and revision that the AI client quoted, as history shows them")
    group.add_argument("--quote", help="the words that the AI client said are in that note. They are not saved")
    group.add_argument("--problem", choices=tuple(PROBLEMS), help="what is wrong: the quotation, the note itself, or the choice of the note")
    group.add_argument("--correction", help="with --problem outdated: the text of a draft beside the note, which itself stays as it is")
    group.add_argument("--apply", action="store_const", const=True, help="save the draft. Without it you only see it")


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
    # since: from which day on no row was dropped. A record of an earlier version has none.
    since = found.get("since")
    covered = dict(since=max(since, (date.fromisoformat(first) - timedelta(days=1)).isoformat())) if isinstance(since, str) else {}
    return dict(days=days, rows=[r for r in rows if valid(r) and r["day"] >= first] if isinstance(rows, list) else [], **covered)


def save(path, data, record):
    """The caller holds the lock. None ends the record."""
    while record and len(json.dumps(record["rows"])) > SIZE:
        record["rows"] = record["rows"][max(1, len(record["rows"]) // 2):]
        # The day of the oldest row that stays can have lost rows.
        record["since"] = record["rows"][0]["day"] if record["rows"] else store.today()
    # A record of an earlier version is covered from today on.
    if record:
        record.setdefault("since", store.today())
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
            since = now.get("since") if record != "clear" else None
            now = dict(days=keep_days or now["days"], rows=[] if record == "clear" else now["rows"], since=since or store.today())
            now = state(dict(returned=now))
        save(path, data, now)
    return dict(recording=bool(now), **(dict(keep_days=now["days"]) if now else {}))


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
    # The queue holds only notes that wait for the user, and says so once for all of them.
    if store.WRITER.get() != store.CLIENT or name == "review_held":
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
        projects = lambda e: set(brain.projects_of(dict(e, tags=e.get("tags", [])))) if "project" in e else set()
        hidden = organize.excluded({p for e, _ in every for p in projects(e)})
        # A revision of 0 stands for an answer that named none.
        notes = [[e["id"], e.get("revision") or 0, tokens] for e, tokens in every
                 if not hidden & projects(e) and "hidden_from_recall" not in e]
        if notes or not every and name in SEARCHES:
            way = "http"
            with contextlib.suppress(LookupError, ValueError):
                way = brain.server.get_context().request_context and "mcp"
            add(way, proposals.client_name(), notes)


# ---- reading ----

def named(row):
    import hook

    return (hook.CLIENTS.get(row["client"], row["client"]) if row["way"] == "hook" else row["client"]) or "unknown"


def visible(snapshot, rows, project="", note="", client="", way=""):
    """Return [(row, its name, [(note, revision, tokens)])], only with notes that the user may see now.

    An answer with nothing else in it is left out whole, so that not even a number tells of it.
    """
    import brain
    import organize

    allowed, out = organize.permitted(snapshot), []
    for row in rows:
        notes = [(allowed[k], revision, tokens) for k, revision, tokens in row["notes"] if k in allowed
                 and brain.in_project(allowed[k], project) and note in ("", k)]
        if (notes or not row["notes"] and not project and not note) and way in ("", row["way"]) and client.casefold() in ("", named(row).casefold(), row["client"].casefold()):
            out.append((row, named(row), notes))
    return out


def history(rows, limit):
    import organize

    found = []
    for row, client, notes in reversed(rows):
        about = dict(day=row["day"], client=client, way=WAYS[row["way"]], session=row["session"], **(dict(rating=row["rating"]) if row.get("rating") in RATINGS else {}))
        found += [dict(about, id=n["id"], revision=revision or None, **(dict(cite=f"{n['id']}:{revision}") if revision else {}), title=organize.title(n), project=n["project"], tokens=tokens, **store.mark(n))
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
                method="Estimated by counting pieces of words in each note as it was returned, with its tags and dates, rather too many. No client tells its exact count.",
                note="This is context that was returned, not what a provider billed. A client can send it again, shorten it or leave it out.")


def rate(rating, session=None):
    """Keep what the user says about one answer. Nothing else ever counts as a rating."""
    if not session and rating != "none":
        raise ValueError("Give the --session that you rate, as recalled --show history lists it.")
    path, snapshot = store.recalls_path(), store.load()
    with store.locked(path):
        data = activity.stored(path)
        if (record := state(data)) is None:
            raise ValueError("The record of returned notes is off. Turn it on with recalled --record on.")
        chosen = [row for row, _, _ in visible(snapshot, record["rows"]) if row["session"] == session] if session else record["rows"]
        if session and not chosen:
            raise ValueError("There is no such session in the record.")
        for row in chosen:
            row.pop("rating", None)
            if rating != "none":
                row["rating"] = rating
        save(path, data, record)
    return dict(session=session, rating=rating) if session else dict(rating="none", note="All ratings were taken back.")


def outcomes(rows):
    """Count the user's ratings by client, and by client and project. An answer with notes of two projects counts in both."""
    def figures(found):
        given = Counter(row["rating"] for row in found if row.get("rating") in RATINGS)
        rated = sum(given.values())
        return dict(sessions=len(found), rated=rated, unrated=len(found) - rated, coverage=round(rated / len(found), 3) if found else None,
                    **{k: given[k] for k in RATINGS}, useful_of_rated=round(given["useful"] / rated, 3) if rated else None, too_few=rated < ENOUGH)
    clients, groups = {}, {}
    for row, client, notes in rows:
        clients.setdefault(client, []).append(row)
        # An answer without a note belongs to no project.
        for project in {note["project"] for note, _, _ in notes} or {None}:
            groups.setdefault((client, project), []).append(row)
    table = [dict(client=k, **figures(v)) for k, v in sorted(clients.items())]
    enough = [c["client"] for c in table if not c["too_few"]]
    return dict(clients=table, projects=[dict(client=c, project=p, **figures(v)) for (c, p), v in sorted(groups.items(), key=lambda g: (g[0][0], g[0][1] or ""))],
                comparison=f"Enough ratings to compare: {', '.join(enough)}." if len(enough) > 1 else
                f"Too few ratings to compare clients. At least two need {ENOUGH} rated sessions each.",
                note="Only your own ratings count. How often a note was returned says nothing about whether it helped. Compare clients with the "
                     "same --project and --way.")


def matched(quote, text):
    """Say how a quotation stands in a text, with the nearest sentence when it is not there."""
    import difflib

    import brain

    flat = lambda value: " ".join(value.split())
    if quote in text:
        return dict(quotation="word for word")
    if brain.fold(flat(quote)) in brain.fold(flat(text)):
        return dict(quotation="only case or spacing differs")
    parts = [flat(p) for p in re.split(r"(?<=[.!?。])\s+|\n", text) if p.strip()]
    near = difflib.get_close_matches(flat(quote), parts, 1, 0.4)
    return dict(quotation="not in this text", **(dict(nearest=near[0]) if near else {}))


def compare(snapshot, cite, quote, problem=None, correction=None, apply=False):
    """Compare a quotation with the cited revision and with the note as it is now. Only a correction with apply writes, a new draft."""
    import brain
    import organize

    if not quote.strip() or len(quote) > 10_000:
        raise ValueError("Enter the quotation, with at most 10,000 characters.")
    if (correction is not None or apply) and (problem != "outdated" or not (correction or "").strip()):
        raise ValueError("Use --correction with --problem outdated, and --apply only with both.")
    key, _, revision = cite.partition(":")
    allowed = organize.permitted(snapshot)
    if not re.fullmatch("[1-9][0-9]{0,8}", revision):
        raise ValueError("Cite a note as ID:REVISION, as recalled --show history lists it.")
    if key not in allowed:
        raise ValueError("This note cannot be shown now. It may be in the trash, deleted, held for review or left out.")
    note, revision = allowed[key], int(revision)
    cited = brain.get(key, revision)["text"] if revision != note["revision"] else note["text"]
    wanted = brain.fold(" ".join(quote.split()))
    others = [r for r in allowed.values() if r["id"] != key and wanted in brain.fold(" ".join(r["text"].split()))]
    record = state(activity.stored(store.recalls_path())) or dict(rows=[])
    went = [dict(day=row["day"], client=named(row), way=WAYS[row["way"]], session=row["session"])
            for row in reversed(record["rows"]) if any(n[:2] == [key, revision] for n in row["notes"])]
    out = dict(cite=cite, title=organize.title(note), project=note["project"], **store.mark(note),
               cited=dict(revision=revision, text=cited, **matched(quote, cited)),
               now=dict(revision=note["revision"], text=note["text"], **matched(quote, note["text"])),
               also_in=[dict(id=r["id"], revision=r["revision"], title=organize.title(r), project=r["project"], **store.mark(r)) for r in others[:5]],
               returned_to=went[:5],
               note="The quotation is what you entered. " + (NOTE if went else "The record does not show that this revision was returned to an AI client."))
    if problem:
        out["next"] = PROBLEMS[problem].replace("ID", key)
    if correction is not None:
        out.update(correct(snapshot, note, correction.strip(), apply))
    return out


def correct(snapshot, note, text, apply):
    """Show or save a draft that links to the note. The user decides on it with set_status or with an edit of the note."""
    import brain

    if snapshot.format == 1:
        raise ValueError(f"The original format has no drafts. {store.MIGRATE_HINT}")
    if note.get("manual_only"):
        raise ValueError("This note is kept out of automatic recall, and a draft beside it would not be. Edit the note itself.")

    def check(now, rows):
        if now.entries.get(note["id"], {}).get("revision") != note["revision"]:
            raise store.Conflict("This memory changed elsewhere.")
        # Saving a text that exists already would change that note.
        if any(k in now.entries for k in rows):
            raise ValueError("A memory with this text exists already. Nothing was changed.")
    draft = dict(text=text, project=note["project"], status="draft", links=[dict(target=note["id"], type="relates_to")])
    if not apply:
        return dict(draft=draft, applied=False, next="Nothing was saved. Add --apply to save this draft. The note itself stays as it is.")
    with store.checked(check):
        made = brain._save(**draft)
    if not made["created"]:
        raise ValueError("A memory with this text exists already. Nothing was changed.")
    return dict(draft=dict(draft, id=made["id"]), applied=True,
                next=f"The draft is saved and the note stays as it is. After your review confirm the draft with set_status {made['id']} active, "
                     f"and replace the note with link {made['id']} {note['id']} --type supersedes.")


def command(given, limit, project):
    import brain

    given = {k: v for k, v in given.items() if v is not None}
    if given.keys() & {"record", "keep_days"}:
        if given.keys() - {"record", "keep_days"}:
            raise ValueError("Use --record and --keep_days alone.")
        return switch(**given)
    quoting = ("cite", "quote", "problem", "correction", "apply")
    if any(k in given for k in quoting):
        if not {"cite", "quote"} <= given.keys() <= set(quoting):
            raise ValueError("Give --cite and --quote together, and only --problem, --correction and --apply with them.")
        return compare(store.load(), **given)
    if given.keys() & {"rate", "session"}:
        if "rate" not in given or given.keys() - {"rate", "session"}:
            raise ValueError("Use --rate with --session, and nothing else with them.")
        return rate(given["rate"], given.get("session"))
    if not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100.")
    record = state(activity.stored(store.recalls_path()))
    if record is None:
        return dict(recording=False, note="The record of returned notes is off. Turn it on with recalled --record on.")
    snapshot = store.load()
    rows = visible(snapshot, record["rows"], brain.named_project(snapshot, project), *(given.get(k, "") for k in ("note", "client", "way")))
    if "price" in given and given.get("show") != "usage":
        raise ValueError("Use --price with --show usage.")
    shown = given.get("show")
    found = usage(rows, limit, given.get("price")) if shown == "usage" else outcomes(rows) if shown == "outcomes" else history(rows, limit)
    return dict(recording=True, keep_days=record["days"], **found)
