"""Look after the files that this computer keeps: check the local copy, show and clear its space, test a backup."""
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
