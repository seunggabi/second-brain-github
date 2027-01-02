"""Note embeddings, so that a search computes only the new or changed ones.

They are kept in this process and in a private file beside the local copy of the notes. The file can always be deleted.
"""
import contextlib
import hashlib
import json
import os
import threading
import time

# A stopped run loses at most this many texts, about a second of work.
BATCH = 1000
# A file that no program used for so long is one of a version that is gone.
UNUSED_DAYS = 30

_lock = threading.Lock()
_vectors = {}
_model = None


def key(text):
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest()


def file(rule):
    """Return the repository and the file of vectors for this account and rule, or None for a process without a repository.

    Each rule has its own file, because two installations with other package versions can share this folder.
    """
    import local_copy
    import store

    if not local_copy.on():
        return None
    try:
        repo = store.repository()
    except ValueError:
        return None
    account, made_with = (hashlib.sha256(text.encode()).hexdigest()[:8] for text in (os.environ.get("BRAIN_GH_USER", "").casefold(), rule))
    return repo, store.cache_path(repo).with_suffix(f".{account}-{made_with}.vectors")


def files(repo):
    """Return the files of vectors of every account and rule that reads this repository here, also those of earlier versions."""
    import store

    copy = store.cache_path(repo)
    return [path for code in ("????????", "????????-????????") for path in copy.parent.glob(f"{copy.stem}.{code}.vectors")]


@contextlib.contextmanager
def alone(repo):
    """Let one program at a time read and rewrite the files of a repository. In a folder that cannot be written nothing is saved anyway."""
    import profiles
    import store

    with contextlib.ExitStack() as held:
        # The lock is that of no other file here, because a program can hold one of those while it searches.
        # After an uninstall it would make the folder again.
        if not profiles.removed():
            with contextlib.suppress(OSError):
                held.enter_context(store.locked(store.cache_path(repo).with_suffix(".vectors.all")))
        yield


def read(place, only_keys=False):
    """Return (rule, {key: vector as bytes}) from the file, or ("", {}) if it is missing, damaged or of another repository."""
    try:
        with open(place[1], "rb") as saved:
            head = json.loads(saved.readline(1000))
            count, width = head["count"], head["width"]
            keys = saved.read(32 * count)
            rows = b"" if only_keys else saved.read()
        if head["repo"] == place[0] and len(keys) == 32 * count and (
                only_keys or len(rows) == count * width and head.pop("sum") == checksum(head, keys + rows)):
            return head["rule"], {keys[32 * i:32 * i + 32]: rows[width * i:width * i + width] for i in range(count)}
    except Exception:
        pass  # Whatever is wrong with the file, its vectors can be computed again.
    return "", {}


def checksum(head, body):
    """Also over the head, so that a wrong size or rule there counts as damage."""
    return hashlib.sha256(json.dumps(head).encode() + body).hexdigest()


def write(place, rule, rows):
    import store

    body, width = b"".join([*rows, *rows.values()]), len(next(iter(rows.values())))
    # care.leftover knows a half-written file by how it begins.
    head = dict(vectors=1, repo=place[0], rule=rule, count=len(rows), width=width)
    store.write_file(place[1], json.dumps(dict(head, sum=checksum(head, body))).encode() + b"\n" + body)
    if not file(rule):
        # The user turned the local copy off while this was written.
        place[1].unlink(missing_ok=True)


def embed(model, query, texts, compute):
    """Return the query vector and one row per text. compute turns a list of texts into rows of vectors.

    Only a model with a rule, which names everything that a vector depends on, uses the file.
    """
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
    rule = getattr(model, "rule", None)
    place = file(rule) if missing and isinstance(rule, str) else None

    def add(new):
        with _lock:
            if _model is model:
                _vectors.update(new)
        found.update(new)

    def stored():
        # Until the file of this rule is there, the one of an earlier version can hold the same vectors.
        for path in (place[1], place[1].with_name(place[1].name.rsplit("-", 1)[0] + ".vectors")):
            made_with, saved = read((place[0], path))
            # Vectors of another length cannot be compared, whatever the file says about itself.
            if made_with == rule and all(len(row) == 4 * len(wanted) for row in saved.values()):
                return saved
        return {}

    wanted = None
    if place:
        wanted = compute([query])[0]
        saved = stored()
        # In use, although nothing may be written.
        with contextlib.suppress(OSError):
            os.utime(place[1])
        add({k: np.frombuffer(saved[k], np.float32) for k in missing if k in saved})
        missing = {k: t for k, t in missing.items() if k not in found}
    left = list(missing)
    while left or wanted is None:
        batch, left = left[:BATCH], left[BATCH:]
        # Not under the lock: a long first search must not hold up the reads that call keep.
        computed = compute([*([query] if wanted is None else []), *(missing[k] for k in batch)])
        if wanted is None:
            wanted, computed = computed[0], computed[1:]
        new = {k: row.copy() for k, row in zip(batch, computed)}
        add(new)
        if place and new:
            # Read again, because another program may have added some.
            with alone(place[0]):
                write(place, rule, {**stored(), **{k: row.astype(np.float32).tobytes() for k, row in new.items()}})
                drop_unused(place[0])
    return wanted, np.stack([found[k] for k in keys])


def drop_unused(repo):
    """Delete the files that no program used for a long time, so that updates do not leave one after the other."""
    for path in files(repo):
        # An earlier version does not note that it uses its file, which has no rule in its name.
        if "-" not in path.suffixes[-2]:
            continue
        with contextlib.suppress(OSError):
            if time.time() - path.stat().st_mtime > UNUSED_DAYS * 86_400:
                path.unlink()


def keep(rows):
    """Drop the vectors of text that no searched note holds any more, here and in the file. Held notes are not searched."""
    from digest import is_held
    from search_text import parts

    place = file("")
    places = [(place[0], path) for path in files(place[0])] if place else []
    if not _vectors and not places:
        return
    # Whole texts too: the weekly review compares notes, not parts.
    wanted = {key(t) for r in rows if not r.get("deleted_at") and not is_held(r) for t in {r["text"], *parts(r["text"])}}
    with _lock:
        for stale in [k for k in _vectors if k not in wanted]:
            del _vectors[stale]
    # All accounts and rules: one that is no longer used would keep the vectors of deleted text.
    def clean(place):
        rule, saved = read(place, only_keys=True)
        return rule and saved.keys() <= wanted

    if all(map(clean, places)):
        return
    with alone(place[0]):
        for place in places:
            if clean(place):
                continue
            rule, saved = read(place)
            left = {k: row for k, row in saved.items() if k in wanted}
            with contextlib.suppress(OSError):
                if left:
                    used = place[1].stat()
                    write(place, rule, left)
                    # Taking out text is no use of the vectors.
                    os.utime(place[1], (used.st_atime, used.st_mtime))
                else:
                    # Also a damaged file: nobody else would clean it up, and the next search makes a new one.
                    place[1].unlink()
