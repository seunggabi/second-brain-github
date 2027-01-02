"""Links that the program proposes: what the user accepts, and what a setting lets it link by itself."""
import json
import re
import sys
import threading

import brain
import digest
import hook
import limits
import memo
import organize
import store

# The history of a note names a link that began as a proposal. No client can choose these actions.
ACCEPTED, AUTOMATIC = "link_proposed", "link_auto"
CONFIDENCE = re.compile(r"Confidence (\d{1,3})% by (meaning|words)")
MOST = 50
LOWEST = round(digest.SIMILAR * 100)
GONE = "It is not proposed any more."


def found(snapshot, project, limit=None, only=None):
    """Return the pairs of digest.suggest with a confidence in percent, by meaning when the model is there. Never starts a download."""
    pairs, by = None, "meaning"
    if brain.model_state() == "ready":
        try:
            pairs = digest.suggest(snapshot, project, limit, lambda texts: memo.embed(brain.embedding_model(), "", texts, brain.embed)[1], only=only)[0]
        except Exception:
            # As in weekly.proposed: a damaged model must not take the page down.
            pass
    if pairs is None:
        pairs, by = digest.suggest(snapshot, project, limit, only=only)[0], "words"
    return [dict(p, confidence=min(100, round(p["score"] * 100)), by=by) for p in pairs]


def origin(change):
    """Return what the history says about a link that began as a proposal, or {}."""
    if not change or change["action"] not in (ACCEPTED, AUTOMATIC):
        return {}
    said = CONFIDENCE.fullmatch(store.why(change))
    return dict(proposed="automatic" if change["action"] == AUTOMATIC else "accepted", **(dict(confidence=int(said[1]), by=said[2]) if said else {}))


def free(snapshot):
    """Return the IDs of the notes that the program may link by itself. Slow in a large library, so not once per pair."""
    return {r["id"] for r in brain.unarchived(snapshot, organize.permitted(snapshot).values()) if not store.from_others(r)}


def may_link(snapshot, pair, lowest, allowed, refused):
    """Tell whether the program may link this pair by itself. allowed: from free. refused: from dismissed."""
    import weekly

    ids = [pair[side]["id"] for side in ("source", "target")]
    # A link that was there and was taken away stays away.
    before = any(e["target"] == other for key, other in (ids, ids[::-1]) for h in snapshot.entries[key]["history"] for e in h["before"]["links"])
    return pair["by"] == "meaning" and pair["confidence"] >= lowest and not before and allowed.issuperset(ids) and weekly.key(*ids) not in refused


def accept(pairs, apply=False, lowest=None):
    """Link proposed pairs of (source, target) in one commit. Read-only without apply.

    A pair that is not proposed any more is refused and does not stop the others. lowest: only for links without the
    user, the lowest confidence.
    """
    pairs = list(dict.fromkeys(pairs))
    if not 1 <= len(pairs) <= MOST:
        raise ValueError(f"Choose 1 to {MOST} pairs.")
    action = ACCEPTED if lowest is None else AUTOMATIC

    def change(snapshot):
        if snapshot.format == 1:
            raise ValueError(f"The original format has no history, so this could not be undone. {store.MIGRATE_HINT}")
        # The time in the history marks the group, as in organize.bulk.
        stamp, changed, linked, refused = store.now(), {}, [], []
        projects = {snapshot.entries[source]["project"] for source, _ in pairs if source in snapshot.entries}
        only = {frozenset(pair) for pair in pairs}
        now = {frozenset((p["source"]["id"], p["target"]["id"])): p for name in projects for p in found(snapshot, name, only=only)}
        allowed, given = (free(snapshot), dismissed()) if lowest is not None else (set(), set())
        for source, target in pairs:
            # Taken out, so that the same pair the other way round is not linked twice.
            pair = now.pop(frozenset((source, target)), None)
            if not pair or lowest is not None and not may_link(snapshot, pair, lowest, allowed, given):
                refused.append(dict(source=source, target=target, why=GONE))
                continue
            row = changed.get(source, snapshot.entries[source])
            changed_at = row.get("updated_at")
            row = store.revise(row, action, links=[*row["links"], dict(target=target, type="relates_to")])
            row["updated_at"] = row["history"][-1]["at"] = stamp
            if lowest is not None:
                # Nobody looked at the note, so it stays as old as it was for review_stale. brain.link makes it new, and so does accepting.
                row = {k: v for k, v in dict(row, updated_at=changed_at).items() if v is not None}
            row["history"][-1]["reason"] = f"Confidence {pair['confidence']}% by {pair['by']}"
            changed[source] = row
            about = lambda key: dict(id=key, title=organize.title(snapshot.entries[key]), **store.mark(snapshot.entries[key]))
            linked.append(dict(source=about(source), target=about(target), project=row["project"], confidence=pair["confidence"], by=pair["by"]))
        return dict(applied=apply and bool(linked), linked=linked, refused=refused, **(dict(group=stamp) if apply and linked else {})), changed

    return store.mutate(change, "Link proposed memories") if apply else change(store.load())[0]


# ---- links without a question ----

def path():
    return hook.home() / "links.json"


def settings():
    """Return the settings of this file. One that cannot be used links nothing."""
    try:
        found = json.loads(path().read_text("utf-8"))
        value, keys = found["automatic"], found.get("dismissed", [])
        if type(value) is int and (value == 0 or LOWEST <= value <= 100) and isinstance(keys, list) and all(isinstance(k, str) for k in keys):
            return dict(automatic=value, dismissed=keys)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    return dict(automatic=0, dismissed=[])


def change_settings(change):
    with store.locked(path()):
        hook.replace(path(), json.dumps(change(settings())) + "\n")


def lowest():
    """Return the confidence from which the program links by itself, or 0."""
    return settings()["automatic"]


def set_lowest(value):
    change_settings(lambda now: dict(now, automatic=value))


def dismissed():
    """Return the pairs that the user dismissed, as weekly.key names them."""
    return set(settings()["dismissed"])


def dismiss(keys, back=False):
    """Remember that the user does not want these pairs, or forget it again with back."""
    if not isinstance(keys, list) or not all(isinstance(k, str) and re.fullmatch("[0-9a-f]{24}", k) for k in keys):
        raise ValueError("Unknown choice.")
    change_settings(lambda now: dict(now, dismissed=sorted(set(now["dismissed"]) - set(keys) if back else {*now["dismissed"], *keys})))
    return dict(dismissed=len(dismissed()))


def automatic():
    """Link the surest pairs of each project, at most MOST in one commit."""
    if not (chosen := lowest()):
        return None
    snapshot = store.load()
    if snapshot.format == 1:
        return None
    projects = {r["project"] for r in brain.unarchived(snapshot, organize.permitted(snapshot).values())}
    allowed, refused = free(snapshot), dismissed()
    pairs = [p for name in sorted(projects) for p in found(snapshot, name, 10 * MOST) if may_link(snapshot, p, chosen, allowed, refused)]
    pairs = sorted(pairs, key=lambda p: -p["confidence"])[:MOST]
    return accept([(p["source"]["id"], p["target"]["id"]) for p in pairs], True, chosen) if pairs else None


def start():
    """Link in the background when the dashboard starts, if the user turned it on."""
    if lowest():
        thread = threading.Thread(target=quietly, daemon=True)
        thread.start()
        return thread


def quietly():
    try:
        with limits.background():
            automatic()
    except limits.Deferred as error:
        print(error, file=sys.stderr)
    except Exception as error:
        print(f"No notes were linked at this start ({type(error).__name__}).", file=sys.stderr)
