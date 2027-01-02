"""Which notes draw on a revision that a person marked as wrong, over several steps. It lists them and judges none.

Only links that say so count: drawn_from, and the mark of a note that was checked against its source. A scan writes nothing,
so a second one shows the same. What the person decides is a mark on that note, which counts until the note changes.
"""
import re
from collections import defaultdict, deque

import brain
import digest
import evidence
import store

DECISIONS = dict(zip(("confirm", "correct", "dismiss"), evidence.DECIDED))
LEAST_COPIED = 12
# The most notes of each list, and the most steps of a way after its start.
MOST, STEPS = 50, 8


def wrong(id, revision, expected_revision):
    """Mark one revision of a note as wrong. The text, the status and every other note stay as they are."""
    def change(snapshot):
        row = evidence.expected(snapshot, id, expected_revision)
        row = store.revise(row, "evidence", tags=evidence.tagged(row, "wrong", id, revision, evidence.at(row, revision), brain.today()))
        return dict(id=id, wrong_revision=revision), {id: row}
    return store.mutate(change, "Mark a revision as wrong", owns=(evidence.PREFIX,))


def drawn(rows):
    """Return {source: [(note, letters of the cited text)]}. None for the letters: the link does not say which revision."""
    out = defaultdict(list)
    for row in rows:
        checked = {m["source"]: {m["about"]} for m in evidence.marks(row) if m["kind"] == "checked"}
        letters = digest.MARK.fullmatch(row["source"])[4] if digest.is_digest(row) else ""
        known = {letters[i:i + digest.MARK_CHARS] for i in range(0, len(letters), digest.MARK_CHARS)} or None
        for source, cited in {**dict.fromkeys(digest.drawn_from(row), known), **checked}.items():
            out[source].append((row, cited))
    return out


def decision(row, root, mark):
    """Return what the person decided about this note and this wrong revision, if the note is still the same."""
    own = digest.fingerprint(row)
    return next((m["kind"] for m in evidence.marks(row) if m["kind"] in DECISIONS.values() and m["source"] == root["id"]
                 and m["about"] == mark["about"] and m["own"] == own), None)


def sentences(text):
    return {s for part in re.split(r"(?<=[.!?])\s+|\n", text) if len(s := " ".join(part.split())) >= LEAST_COPIED}


def found(snapshot, root, mark, rows):
    """Return {id: (note, decision, cites a known revision, parent)} for what draws on it, the nearest first. rows: the notes that may be named.

    A circle ends where it meets a note again.
    """
    children = drawn(r for r in rows if r["project"] == root["project"])
    out, queue = {}, deque([(root, {mark["about"]})])
    while queue:
        parent, bad = queue.popleft()
        for row, cited in children[parent["id"]]:
            if row["id"] in out or row["id"] == root["id"] or bad and cited and not bad & cited:
                continue
            state = decision(row, root, mark)
            out[row["id"]] = row, state or "open", bool(cited), parent["id"]
            if state == "dismissed":
                continue
            # What was written from the corrected text does not hold the error. Before that, every version may.
            older = {digest.fingerprint(h["before"]) for h in row["history"]} - {digest.fingerprint(row)}
            queue.append((row, older if state == "corrected" else None))
    return out


def chained(snapshot, root, mark, drawing, key):
    """Return the steps from the wrong revision to a note. Of a long way only the start and the end."""
    steps = []
    while key != root["id"]:
        steps.append(dict(id=key, revision=drawing[key][0]["revision"]))
        key = drawing[key][3]
    left = len(steps) - STEPS
    return dict(chain=[dict(id=root["id"], revision=mark["revision"]), *reversed(steps[:STEPS])], **(dict(chain_left_out=left) if left > 0 else {}))


def marked(snapshot, id, revision=0):
    root = brain.pick(snapshot, id)
    marks = [m for m in evidence.marks(root) if m["kind"] == "wrong" and m["source"] == id and revision in (0, m["revision"])]
    if not marks:
        raise ValueError("No such revision of this memory is marked as wrong.")
    return root, marks[-1]


def trace(id, revision=0):
    """List what draws on a wrong revision. related: linked in another way, which says nothing about the claim, so not followed."""
    snapshot = store.load()
    # Not brain.live: a digest leaves recall when its source is corrected, and that one has to be found.
    rows = evidence.listed(snapshot)
    names = {r["id"]: r for r in rows if r["project"] == snapshot.entries.get(id, {}).get("project")}
    if id not in names:
        raise ValueError("Memory not found.")
    root, mark = marked(snapshot, id, revision)
    drawing = found(snapshot, root, mark, rows)
    version = next((v for v in (root, *(h["before"] for h in root["history"])) if digest.fingerprint(v) == mark["about"]), None)
    false = sentences(version["text"]) if version else set()
    if digest.fingerprint(root) != mark["about"]:
        false -= sentences(root["text"])

    def item(key):
        row, state, known, _ = drawing[key]
        text = brain.shown(snapshot, row)["text"]
        said = " ".join(text.split())
        return dict(id=key, revision=row["revision"], state=state, **chained(snapshot, root, mark, drawing, key), copied=any(s in said for s in false),
                    cites_revision="known" if known else "unknown", **digest.excerpt(text, 300), **brain.hidden_mark(snapshot, row), **store.mark(row))
    links = [*((e["target"], e["type"]) for e in root["links"]), *((r["id"], e["type"]) for r in names.values() for e in r["links"] if e["target"] == id)]
    lists = dict(open=[], settled=[], related=[dict(id=k, type=v) for k, v in {k: v for k, v in links if v != "drawn_from" and k in names and k not in drawing}.items()])
    for key, (row, state, *_) in drawing.items():
        # One that is replaced is only a step on the way.
        if row["status"] != "deprecated":
            lists["open" if state == "open" else "settled"].append(key)
    omitted = {k: len(v) - MOST for k, v in lists.items() if len(v) > MOST}
    return dict(id=id, wrong_revision=mark["revision"], open=[item(k) for k in lists["open"][:MOST]], settled=[item(k) for k in lists["settled"][:MOST]],
                related=lists["related"][:MOST], **(dict(omitted=omitted) if omitted else {}),
                note="Only notes of this project that are in use are followed, not those in the trash, held for review or left out.")


def settle(id, how, source, revision, expected_revision, text=""):
    """Write what the person decided about one note of the list. Only correct changes its text, to the text that they gave."""
    kind, text = DECISIONS[how], text.strip()
    if (how == "correct") != bool(text):
        raise ValueError("Give the corrected text with correct, and with nothing else.")

    def change(snapshot):
        before = evidence.expected(snapshot, id, expected_revision)
        root, mark = marked(snapshot, source, revision)
        if id not in found(snapshot, root, mark, evidence.listed(snapshot)):
            raise ValueError("This memory does not draw on that revision, or not any more. List them again.")
        if text and digest.is_digest(before):
            raise ValueError("A digest is not corrected here. Write a new digest instead.")
        row = dict(before, text=brain.clean(text, before["project"])[0]) if text else before
        about = evidence.at(root, mark["revision"])
        row = store.revise(before, "evidence", text=row["text"], tags=evidence.tagged(row, kind, source, mark["revision"], about, brain.today()))
        if text:
            brain.refuse_duplicate(snapshot, {id: row}, before, row)
        return dict(id=id, state=kind), {id: row}
    return store.mutate(change, "Review a derived memory", owns=(evidence.PREFIX,))
