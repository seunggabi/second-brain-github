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


def found(snapshot, root, mark):
    """Return the notes that draw on this revision, the nearest first. A circle ends where it meets a note again."""
    # Not brain.live: a digest leaves recall when its source is corrected, and that one has to be found.
    children = drawn(r for r in brain.stored(snapshot) if r["project"] == root["project"])
    version = next((v for v in (root, *(h["before"] for h in root["history"])) if digest.fingerprint(v) == mark["about"]), None)
    false = sentences(version["text"]) if version else set()
    if digest.fingerprint(root) != mark["about"]:
        false -= sentences(root["text"])
    out, seen, queue = [], {root["id"]}, deque([(root, {mark["about"]}, [dict(id=root["id"], revision=mark["revision"])])])
    while queue:
        parent, bad, chain = queue.popleft()
        for row, cited in children[parent["id"]]:
            if row["id"] in seen or bad and cited and not bad & cited:
                continue
            seen.add(row["id"])
            state, steps = decision(row, root, mark), [*chain, dict(id=row["id"], revision=row["revision"])]
            text = brain.shown(snapshot, row)["text"]
            if row["status"] != "deprecated":
                said = " ".join(text.split())
                out.append(dict(id=row["id"], revision=row["revision"], state=state or "open", chain=steps, copied=any(s in said for s in false),
                                cites_revision="known" if cited else "unknown", **digest.excerpt(text, 300), **brain.hidden_mark(snapshot, row), **store.mark(row)))
            if state == "dismissed":
                continue
            # What was written from the corrected text does not hold the error. Before that, every version may.
            older = {digest.fingerprint(h["before"]) for h in row["history"]} - {digest.fingerprint(row)}
            queue.append((row, older if state == "corrected" else None, steps))
    return out


def marked(snapshot, id, revision=0):
    root = brain.pick(snapshot, id)
    marks = [m for m in evidence.marks(root) if m["kind"] == "wrong" and m["source"] == id and revision in (0, m["revision"])]
    if not marks:
        raise ValueError("No such revision of this memory is marked as wrong.")
    return root, marks[-1]


def trace(id, revision=0):
    """List what draws on a wrong revision. related: linked in another way, which says nothing about the claim, so not followed."""
    snapshot = store.load()
    root, mark = marked(snapshot, id, revision)
    rows, listed = found(snapshot, root, mark), {}
    for one, other, kind in [(root, e["target"], e["type"]) for e in root["links"]] + [
            (root, r["id"], e["type"]) for r in digest.kept(snapshot) for e in r["links"] if e["target"] == id]:
        if kind != "drawn_from" and evidence.visible(snapshot, one, other):
            listed[other] = dict(id=other, type=kind)
    drawing = {r["id"] for r in rows}
    return dict(id=id, wrong_revision=mark["revision"], open=[r for r in rows if r["state"] == "open"], settled=[r for r in rows if r["state"] != "open"],
                related=[v for k, v in listed.items() if k not in drawing],
                note="Only notes of this project that are in use are followed, not those in the trash or held for review.")


def settle(id, how, source, revision, expected_revision, text=""):
    """Write what the person decided about one note of the list. Only correct changes its text, to the text that they gave."""
    kind, text = DECISIONS[how], text.strip()
    if (how == "correct") != bool(text):
        raise ValueError("Give the corrected text with correct, and with nothing else.")

    def change(snapshot):
        before = evidence.expected(snapshot, id, expected_revision)
        root, mark = marked(snapshot, source, revision)
        if id not in {r["id"] for r in found(snapshot, root, mark)}:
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
