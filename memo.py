"""Note embeddings kept in this process only, so that a search computes only the new or changed ones."""
import hashlib
import threading

_lock = threading.Lock()
_vectors = {}
_model = None


def key(text):
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest()


def embed(model, query, texts, compute):
    """Return the query vector and one row per text. compute turns a list of texts into rows of vectors."""
    global _model
    import numpy as np

    keys = [key(t) for t in texts]
    with _lock:
        # Vectors of one model say nothing about another. A new model revision always loads as a new object.
        if _model is not model:
            _vectors.clear()
            _model = model
        found = {k: _vectors[k] for k in keys if k in _vectors}
    missing = {k: t for k, t in zip(keys, texts) if k not in found}
    # Not under the lock: a long first search must not hold up the reads that call keep.
    computed = compute([query, *missing.values()])
    # A copy per row lets a dropped entry free its memory instead of pinning the whole batch.
    new = {k: row.copy() for k, row in zip(missing, computed[1:])}
    with _lock:
        if _model is model:
            _vectors.update(new)
    found.update(new)
    return computed[0], np.stack([found[k] for k in keys])


def keep(rows):
    """Drop the vectors of text that no note outside the trash holds any more."""
    if not _vectors:
        return
    wanted = {key(r["text"]) for r in rows if not r.get("deleted_at")}
    with _lock:
        for stale in [k for k in _vectors if k not in wanted]:
            del _vectors[stale]
