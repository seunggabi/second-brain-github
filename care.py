"""Look after the files that this computer keeps: check the local copy, show and clear its space, test a backup."""
import os
import re
import stat
import time
from pathlib import Path

import brain
import store

# ---- the local copy ----


def check_cache(repair=False):
    """Compare the local copy of the notes with GitHub. repair reads only what is missing or damaged again."""
    repo = store.repository()
    head = store.repository_info(repo)["defaultBranchRef"]["target"]["oid"]
    cached = store.read_cache(repo)
    if not cached:
        return dict(status="no usable copy", next_step="The next read of your notes makes a new one.")
    # An older copy is not damaged. The next read brings it up to date, so it is compared with its own commit.
    tree = store.api(f"repos/{repo}/git/trees/{cached['head']}?recursive=1")
    if tree.get("truncated"):
        raise ValueError("The repository has too many files. Nothing was changed.")
    wanted = {f["path"]: f for f in tree["tree"] if f["type"] == "blob" and store.tracked(f["path"])}
    blobs = cached["blobs"]
    good = {p: b for p, b in blobs.items() if p in wanted and b[0] == wanted[p]["sha"] == store.blob_sha(b[1])}
    found = dict(missing=sorted(wanted.keys() - blobs.keys()), extra=sorted(blobs.keys() - wanted.keys()),
                 damaged=sorted((wanted.keys() & blobs.keys()) - good.keys()))
    broken = any(found.values())
    if broken and repair:
        bad = {p: f for p, f in wanted.items() if p not in good}
        texts = store.fetch_blobs(repo, {f["sha"]: f.get("size", 0) for f in bad.values()})
        store.write_cache(repo, cached["head"], {**good, **{p: [f["sha"], texts[f["sha"]]] for p, f in bad.items()}})
        written = store.read_cache(repo)
        if not written or written["blobs"].keys() != wanted.keys():
            raise RuntimeError("The local copy could not be written.")
    # Search reads this copy, and its vectors live only in memory, so there is no other index to compare.
    return dict(status="repaired" if broken and repair else "differs" if broken else "intact",
                files_on_github=len(wanted), files_here=len(blobs), behind=cached["head"] != head, **found)


# ---- space on this computer ----

def size_of(path):
    """Add up the files below a path without following links."""
    try:
        found = os.lstat(path)
        if stat.S_ISDIR(found.st_mode):
            return sum(size_of(entry.path) for entry in os.scandir(path))
        return found.st_size if stat.S_ISREG(found.st_mode) else 0
    except OSError:
        return 0


def leftover(path):
    """Say whether this is a half-written copy of notes that a stopped run left behind."""
    try:
        if not re.fullmatch(r"tmp[a-z0-9_]{8}", path.name) or not stat.S_ISREG(os.lstat(path).st_mode):
            return False
        # Another process may be writing a young one right now.
        if time.time() - os.lstat(path).st_mtime < 3600:
            return False
        with path.open("rb") as file:
            return file.read(23) == b'{"version": 1, "repo": '
    except OSError:
        return False


def disk_use(clear=False, apply=False):
    """Show the space that this program uses, and clear the copies that it can make again.

    Only the copy of the current repository and half-written copies are ever cleared.
    """
    import hook
    from huggingface_hub import constants

    if apply and not clear:
        raise ValueError("--apply needs --clear.")
    copy = store.cache_path(store.repository())
    root = copy.parent
    copies = {p.stem.replace("__", "/", 1): size_of(p) for p in sorted(root.glob("*__*.json"))}
    report = dict(folder=str(root), note_copies=copies, vectors=0,
                  import_undo_files=size_of(root / "obsidian"), pending_captures=size_of(hook.home() / "hooks"),
                  search_model=size_of(Path(constants.HF_HUB_CACHE, f"models--{brain.MODEL.replace('/', '--')}")))
    if not clear:
        return report
    if root.is_symlink():
        raise ValueError("The cache folder is a link. Nothing was cleared.")
    chosen = [p for p in root.iterdir() if leftover(p)] if root.is_dir() else []
    if copy.exists() or copy.is_symlink():
        if copy.is_symlink() or not copy.is_file():
            raise ValueError("The local copy is a link or not a file. Nothing was cleared.")
        # It may be the last copy of a deleted repository, so GitHub has to answer for it first.
        store.repository_info(store.repository())
        chosen.append(copy)
    freed = sum(map(size_of, chosen))
    if apply:
        for path in chosen:
            path.unlink(missing_ok=True)
    return dict(report, cleared=[p.name for p in chosen], bytes=freed,
                status="cleared, the next read makes a new copy" if apply else
                "preview, nothing was cleared. Pass --apply to clear")
