"""Run searches twice on one read of your notes, to see what a setting, another model or a proposal would change.

It writes no setting, vote, count or vector, and it keeps no query. Reading the notes refreshes the local copy, as every search does.
"""
import dataclasses
import time
from pathlib import Path
from types import SimpleNamespace

import brain
import compare
import dates
import excluded
import feedback
import hook
import preferences
import proposals
import rerank
import search_text
import store

LIMIT = 10
TRIABLE = ("search_least_meaning", "search_least_letters", "rank_by_votes")


def active():
    """Return (model, None), or (None, why only words are compared). Never starts a download."""
    state = brain.model_state()
    if state == "ready":
        try:
            return brain.embedding_model(), None
        except Exception:
            state = "failed"
    return None, f"The search model is {state}, so only words were matched. Meaning results are not available."


def trial(model):
    """Return (model, compute) for rank. Without a rule, memo.py reads and writes no file of vectors."""
    import numpy as np

    copy = SimpleNamespace(encode=model.encode, tokenizer=model.tokenizer)

    def compute(texts):
        vectors = np.asarray(copy.encode([brain.prepare(brain.fold(t), copy.tokenizer) for t in texts]), dtype=float)
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
    return copy, compute


def found(snapshot, query, side):
    """Return the notes that recall would give for this query, and the mode. side: (model, least values, vote data)."""
    model, least, votes = side
    # As in brain.recall, which also counts what it returns and so cannot be called here.
    on = brain.today()
    rows = brain.unarchived(snapshot, [r for r in brain.live(snapshot) if brain.is_current(r, on)])
    brain.settle_ties(rows)
    period = dates.asked(query, on)
    tokens = brain.OTHER_MODEL.set(model), brain.TRIED.set(least)
    try:
        if model is None:
            ranked, used = brain.rank(rows, query, "", "keyword", phrases=True, explain=True), "keyword"
        # search_days would start a download of a missing model.
        elif period and brain.model_state() == "ready":
            ranked, used, _ = brain.search_days(rows, query, "", period, LIMIT, explain=True)
        else:
            ranked, used = brain.rank(rows, query, "", "hybrid", True, explain=True), "hybrid"
            ranked, _ = rerank.ranked(query, ranked)
    finally:
        brain.OTHER_MODEL.reset(tokens[0])
        brain.TRIED.reset(tokens[1])
    top = ranked[:LIMIT]
    return (feedback.arrange(votes, query, top) if votes and not period else top), used


def run(snapshot, queries, side):
    """Return [(rows, mode, milliseconds)]. The first search is not timed, because it reads every note once."""
    found(snapshot, queries[0], side)
    out = []
    for query in queries:
        start = time.perf_counter()
        rows, used = found(snapshot, query, side)
        out.append((rows, used, round((time.perf_counter() - start) * 1000, 1)))
    return out


def differences(query, now, then):
    """Compare two answers of run for one query."""
    old, new = ([r["id"] for r in side[0]] for side in (now, then))
    rows = {r["id"]: r for r in [*now[0], *then[0]]}
    why = [{r["id"]: r.get("why") for r in side[0]} for side in (now, then)]
    place = lambda ids, key: ids.index(key) + 1 if key in ids else None
    return dict(query=query, mode=[now[1], then[1]], milliseconds=[now[2], then[2]],
                added=[k for k in new if k not in old], lost=[k for k in old if k not in new],
                moved=[k for k in new if k in old and old.index(k) != new.index(k)],
                results=[dict(id=k, text=" ".join(rows[k]["text"].split())[:80], rank=[place(old, k), place(new, k)],
                              why=[why[0].get(k), why[1].get(k)], **store.mark(rows[k])) for k in dict.fromkeys([*new, *old])])


def paired(snapshots, queries, sides):
    if not queries or not all(q.strip() for q in queries):
        raise ValueError("Enter a query.")
    both = [run(snapshot, queries, side) for snapshot, side in zip(snapshots, sides)]
    return [differences(query, *pair) for query, *pair in zip(queries, *both)]


def votes_if(on):
    return feedback.read() if on else None


def settings(queries, setting=None, value=None, first=None, second=None):
    """Compare the stored settings with one other value, or the model `active` with the one in a folder."""
    model, fallback = active()
    stored = search_text.needed()
    now = (model and trial(model), stored, votes_if(feedback.enabled()))
    note = {}
    if setting is not None or first is None:
        if setting not in TRIABLE or value is None:
            raise ValueError(f"--compare takes one of {', '.join(TRIABLE)} and a value.")
        entry = preferences.TABLE[setting]
        wanted = preferences.typed(entry, value)
        low, high = preferences.NUMBERS.get(setting, (None, None))
        if wanted is None or low is not None and not low <= wanted <= high:
            raise ValueError(f"{setting} takes {entry.range}. Nothing was changed.")
        old = entry.read()
        if setting == "rank_by_votes":
            then = (now[0], stored, votes_if(wanted))
        else:
            then = (now[0], {**stored, setting.removeprefix("search_least_"): wanted}, now[2])
        note = dict(setting=setting, values=[old, wanted], identical=old == wanted)
    else:
        if first != "active":
            raise ValueError("With --query the first model is `active`.")
        from tokenizers import Tokenizer

        try:
            other = compare.adapter(second)
            other.tokenizer = Tokenizer.from_file(str(Path(second) / "tokenizer.json"))
            sizes = [len(m.encode(["size"])[0]) if m else None for m in (model, other)]
        except Exception as error:
            if isinstance(error, ValueError) and "model folder" in str(error):
                raise
            raise ValueError(f"The model in {second} cannot be used ({type(error).__name__}). Nothing was changed.") from None
        then = (trial(other), stored, now[2])
        note = dict(models=["active", Path(second).name], dimensions=sizes, identical=False,
                    stored_vectors="unknown, the active model is not ready" if not model else "can be compared" if sizes[0] == sizes[1] else "cannot be compared, so a switch computes every note again")
    snapshot = store.load()
    return dict(**note, **(dict(fallback=fallback) if fallback else {}), queries=paired((snapshot, snapshot), queries, (now, then)),
                note="Nothing was changed, and no query, vote, count or vector was saved.")


def proposal(number, queries):
    """Show what recall and the session start would lose or gain if this proposal were merged. Nothing is merged."""
    if number is None:
        raise ValueError("Enter the number of the proposal.")
    snapshot = store.load()
    item = proposals.pull(snapshot.repo, number)
    changed, left = proposals.replayed(snapshot, proposals.rows(snapshot.repo, item))
    if left or not changed:
        raise ValueError(f"Proposal {number} is stale: the notes changed since it was made. Nothing was compared. Make it again with "
                         f"cli.py proposals again {number}.")
    after = dataclasses.replace(snapshot, entries={**snapshot.entries, **changed})
    model, fallback = active()
    side = (model and trial(model), search_text.needed(), votes_if(feedback.enabled()))
    budget = hook.budgets().get("claude")
    sessions = []
    rows = [r for key in changed for r in (snapshot.entries.get(key), changed[key]) if r]
    for project in sorted({p for r in rows for p in brain.projects_of(r)}):
        # As hook.preview: compose leaves it to its caller to skip a project that is left out itself.
        lines = [dict(text="", why=hook.LEFT_OUT) if excluded.leaves_out(names=[project]) else hook.compose(project, s, budget)
                 for s in (snapshot, after)]
        old, new = ([line for line in found["text"].split("\n") if line.startswith("- [")] for found in lines)
        sessions.append(dict(project=project, omitted=[line for line in old if line not in new],
                             added=[line for line in new if line not in old], nothing_because=[found["why"] for found in lines]))
    return dict(number=number, commit=item["headRefOid"], changed=list(changed), **(dict(fallback=fallback) if fallback else {}),
                queries=paired((snapshot, after), queries, (side, side)) if queries else [], sessions=sessions,
                note="Nothing was merged or saved. Session start is the text for Claude Code.")
