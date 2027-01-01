"""Check migration and concurrent writes on a real private test repository.

Usage: GH_TOKEN=... uv run python scripts/live_check.py OWNER/REPO

It runs only on an empty repository, one that holds only its own notes, or one with the marker file.
It writes synthetic notes, rolls the repository back to the original format and migrates it again.
Rollback drops tags, links and the trash from the current files, so never run it on a repository with real notes.
The repository must be private and have "test" as a word in its name. Exit code 1 means a check failed.
"""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY = "a4a8263^"
SWITCH = "Switch memories to format 2"
MARKER = "live-check.md"
MARKER_TEXT = "This repository is for scripts/live_check.py. Its notes may be changed or lost.\n"
# The projects this script writes to.
OWN_PROJECT = re.compile(r"live-\d+(-v1|-big)?")

if len(sys.argv) < 2 or not re.fullmatch(r"[\w-]+/[\w.-]+", sys.argv[1], re.ASCII):
    sys.exit(__doc__)
REPO = sys.argv[1]
if "GH_TOKEN" not in os.environ:
    sys.exit("Set GH_TOKEN. The script uses a temporary HOME, so gh cannot read its own login.")
# Kept in a name so that it is removed when the process ends.
TEMPORARY = tempfile.TemporaryDirectory(prefix="live-check-")
HOME = TEMPORARY.name
os.environ.update(HOME=HOME, BRAIN_CACHE_DIR=f"{HOME}/cache", BRAIN_REPO=REPO)
for name in ("BRAIN_GH_USER", "GH_CONFIG_DIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "HF_HOME"):
    os.environ.pop(name, None)
sys.path.insert(0, str(ROOT / "src"))

import brain  # noqa: E402
import portability  # noqa: E402
import store  # noqa: E402

results, conflicts = [], 0


def commit(snapshot, changes, message, real=store.commit):
    global conflicts
    try:
        return real(snapshot, changes, message)
    except store.Conflict:
        conflicts += 1
        raise


store.commit = commit


def guard():
    """Stop unless the target is exactly the named private test repository and the rate limit has room."""
    info = store.api(f"repos/{REPO}")
    if info["full_name"] != REPO or info["private"] is not True:
        sys.exit(f"Refused: {REPO} is not a private repository of exactly this name. Nothing was written.")
    if "test" not in re.split(r"[-_.]", REPO.split("/")[1]):
        sys.exit("Refused: use a disposable repository with 'test' as a word in its name. Nothing was written.")
    for bucket in store.api("rate_limit")["resources"].values():
        if bucket["limit"] >= 1000 and bucket["remaining"] < 300:
            wait = max(0, bucket["reset"] - time.time()) + 5
            print(f"Waiting {wait:.0f} s for the rate limit.", flush=True)
            time.sleep(wait)


def claim():
    """Stop before the first write unless every note here may be lost. An empty repository gets the marker."""
    try:
        snapshot = store.load()
        store.require_complete(snapshot)
        if snapshot.format == 1 and len(json.loads(snapshot.files[store.INDEX])) != len(snapshot.entries):
            raise ValueError("memories.json holds duplicate IDs.")
        sha = tree()[1].get(MARKER)
        marked = sha and store.fetch_blobs(REPO, {sha: 0})[sha].strip() == MARKER_TEXT.strip()
        foreign = sum(not OWN_PROJECT.fullmatch(str(r.get("project"))) for r in snapshot.entries.values())
    except Exception as error:
        sys.exit(f"Refused: {REPO} could not be read ({error}). Nothing was written.")
    if marked:
        return
    if foreign:
        sys.exit(f"Refused: {REPO} holds {foreign} notes that this script did not write. Nothing was written. "
                 "See docs/live-check.md.")
    if not snapshot.entries:
        if other := [p for p in tree()[1] if p not in (store.INDEX, MARKER)
                     and not re.fullmatch(r"(README|LICENSE)(\.\w+)?|\.gitignore|\.gitattributes", p, re.I)]:
            sys.exit(f"Refused: {REPO} holds {len(other)} other files. Nothing was written. See docs/live-check.md.")
        if sha:
            sys.exit(f"Refused: {MARKER} exists with other content. Nothing was written.")
        store.commit(snapshot, {MARKER: MARKER_TEXT}, "Mark repository for the live check")


def check(item, name, passed, detail="", otherwise="FAIL"):
    status = "PASS" if passed else otherwise
    results.append(status)
    print(f"{status} [{item}] {name} {detail}", flush=True)


def refused(call):
    try:
        call()
    except (ValueError, RuntimeError) as error:
        return str(error)
    return ""


def core(rows):
    """The fields that both formats hold, by ID."""
    return {r["id"]: {k: r[k] for k in store.V1_FIELDS if k in r} for r in rows}


def checksum(rows):
    return hashlib.sha256(json.dumps(core(rows), sort_keys=True).encode()).hexdigest()[:16]


def kept(snapshot):
    return [r for r in snapshot.entries.values()
            if not r.get("deleted_at") and not brain.digests.hidden_reason(snapshot, r)]


def tree():
    head = store.repository_info(REPO)["defaultBranchRef"]["target"]["oid"]
    found = store.api(f"repos/{REPO}/git/trees/{head}?recursive=1")
    assert not found.get("truncated"), "tree listing truncated"
    return head, {f["path"]: f["sha"] for f in found["tree"] if f["type"] == "blob"}


def stored_rows():
    """Read memories.json past the client and its cache."""
    sha = tree()[1][store.INDEX]
    return json.loads(store.fetch_blobs(REPO, {sha: 0})[sha])


def legacy_client():
    """The client from before format 2, loaded from Git history."""
    source = subprocess.run(["git", "-C", str(ROOT), "show", f"{LEGACY}:brain.py"],
                            capture_output=True, check=True).stdout
    path = Path(HOME) / "legacy_brain.py"
    path.write_bytes(source)
    spec = importlib.util.spec_from_file_location("legacy_brain", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---- concurrent writers, each in its own process with its own cache ----

def writer(mode, tag, start, extra):
    guard()
    store.load()
    time.sleep(max(0, float(start) - time.time()))
    outcome = dict(ids=[], error="")
    try:
        if mode == "save":
            for i in range(3):
                outcome["ids"].append(brain.save_memory(f"Synthetic writer {tag} note {i}", extra)["id"])
        else:
            project = tag[:-2]
            brain.update_memory(extra, f"Synthetic edit by {tag}", project, f"Synthetic shared {project}", project)
    except (ValueError, RuntimeError) as error:
        outcome["error"] = str(error)
    print(json.dumps(dict(outcome, conflicts=conflicts)))


def race(mode, run, extra):
    start = time.time() + 6
    env = dict(os.environ)
    children = [subprocess.Popen(
        [sys.executable, __file__, REPO, "--writer", mode, f"{run}-{side}", str(start), extra],
        env=env, stdout=subprocess.PIPE, text=True) for side in "ab"]
    return [json.loads(child.communicate(timeout=180)[0].splitlines()[-1]) for child in children]


def concurrent_saves(item, run):
    one, two = race("save", run, run)
    snapshot = store.load()
    ids = one["ids"] + two["ids"]
    errors = [e for e in (one["error"], two["error"]) if e]
    safe = len(set(ids)) == 6 and set(ids) <= set(snapshot.entries) and not errors
    saved = len(set(ids) & set(snapshot.entries))
    met = one["conflicts"] + two["conflicts"]
    # Without a conflict the writers never overlapped, so nothing about concurrency was shown.
    check(item, "two writers, no lost notes", safe and met, "; ".join([f"{saved} saves, {met} conflicts retried", *errors]),
          "NOT EXERCISED" if safe else "FAIL")


# ---- phases ----

def multi_file(run):
    item = "multi-file CRUD"
    a = brain.save_memory(f"Synthetic alpha {run}", run)["id"]
    b = brain.save_memory(f"Synthetic bravo {run}", run)["id"]
    before = store.load().entries[a]
    brain.update_memory(a, f"Synthetic alpha edited {run}", run, f"Synthetic alpha {run}", run)
    after = store.load().entries[a]
    check(item, "create, read, update keep ID and created_at",
          after["created_at"] == before["created_at"] and after["updated_at"] > before["created_at"]
          and brain.get(a)["text"] == f"Synthetic alpha edited {run}")
    brain.link(a, b)
    check(item, "link", store.load().entries[a]["links"] == [dict(target=b, type="relates_to")])
    check(item, "search", {r["id"] for r in brain.search_memories("synthetic", run)} == {a, b})
    brain.delete_memory(b)
    check(item, "delete moves to trash", store.load().entries[b].get("deleted_at")
          and {r["id"] for r in brain.search_memories("synthetic", run)} == {a})

    item = "stale delete"
    head = tree()[0]
    check(item, "stale edit by expected text is refused", "changed elsewhere" in refused(
        lambda: brain.update_memory(a, "Synthetic stale", run, f"Synthetic alpha {run}", run)) and tree()[0] == head)
    check(item, "second delete of a deleted note writes nothing",
          brain.delete_memory(b) is False and tree()[0] == head)
    c = brain.save_memory(f"Synthetic charlie {run}", run)["id"]
    brain.update_memory(c, f"Synthetic charlie newer {run}", run, f"Synthetic charlie {run}", run)
    # The caller last read the old text. delete_memory has no argument to say so.
    deleted = brain.delete_memory(c)
    check(item, "delete based on an old read is refused (design plan step 3)", deleted is False,
          "delete_memory takes only an ID; the newer text is in the trash" if deleted else "",
          "KNOWN GAP")
    return a, b


def rollback_later(run, a, b):
    item = "rollback with later changes"
    snapshot = store.load()
    expected = kept(snapshot)
    trashed, before = len(snapshot.entries) - sum(not r.get("deleted_at") for r in snapshot.entries.values()), tree()
    report = store.rollback(apply=True)
    rows, (_, files) = stored_rows(), tree()
    check(item, "live notes, IDs, timestamps and checksum", core(rows) == core(expected),
          f"{len(rows)} notes, checksum {checksum(rows)}")
    check(item, "edit and delete made after cutover survive", core(rows)[a]["text"].startswith("Synthetic alpha edited")
          and b not in core(rows) and report["trashed_left_out"] == trashed, f"{trashed} trashed left out")
    new = [p for p in files if p.startswith("backup/") and p not in before[1]]
    saved = json.loads(store.fetch_blobs(REPO, {files[new[0]]: 0})[files[new[0]]]) if new else []
    saved = {r["id"]: r for r in saved}
    check(item, "backup keeps trash and links", new and b in saved and saved[a]["links"], ", ".join(new))
    check(item, "no note files left",
          not any(p.startswith("entries/") for p in files) and ("README.md" in files) == ("README.md" in before[1]))


def legacy_crud(run, old):
    item = "legacy CRUD"
    one = old.save_memory(f"Synthetic old one {run}", run)["id"]
    two = old.save_memory(f"Synthetic old two {run}", run)["id"]
    created = core(stored_rows())[one]["created_at"]
    old.update_memory(one, f"Synthetic old one edited {run}", run, f"Synthetic old one {run}", run)
    row = core(stored_rows())[one]
    check(item, "old client create, read, update", row["created_at"] == created and row.get("updated_at")
          and [r["id"] for r in old.search_memories("old one edited", run)] == [one])
    check(item, "old client delete", old.delete_memory(two) and two not in core(stored_rows()))
    three = brain.save_memory(f"Synthetic current three {run}", run)["id"]
    brain.update_memory(three, f"Synthetic current three edited {run}", run, f"Synthetic current three {run}", run)
    read = brain.get(three)["text"].startswith("Synthetic current three edited")
    check(item, "current client create, read, update, delete on format 1",
          read and brain.delete_memory(three) and three not in core(stored_rows()) and store.load().format == 1)
    concurrent_saves("concurrent writers (format 1)", f"{run}-v1")
    return one


def cutover(run, old, one):
    item = "interrupted cutover"
    rows, (head, files) = stored_rows(), tree()
    dry = store.migrate()
    check(item, "dry run writes nothing", dry["memories"] == len(rows) and tree()[0] == head)

    real = store.commit

    def stop_at_switch(snapshot, changes, message):
        if message == SWITCH:
            raise store.Unconfirmed("interrupted on purpose")
        return real(snapshot, changes, message)

    store.commit = stop_at_switch
    stopped = refused(lambda: store.migrate(apply=True))
    store.commit = real
    head, partial = tree()
    copies = sum(p.startswith("entries/") for p in partial)
    check(item, "stopped before the switch, format 1 still in charge",
          "on purpose" in stopped and partial[store.INDEX] == files[store.INDEX] and store.load().format == 1
          and copies == len(rows), f"{copies} copies present")

    # A legacy client keeps working on the half-migrated repository.
    old.update_memory(one, f"Synthetic old one after stop {run}", run, f"Synthetic old one edited {run}", run)
    gone = old.save_memory(f"Synthetic old gone {run}", run)["id"]
    old.delete_memory(gone)
    victim = next(r for r in stored_rows() if r["id"] != one and r["project"] == run)["id"]
    old.delete_memory(victim)
    added = old.save_memory(f"Synthetic old added {run}", run)["id"]
    held = old.load()

    rows, (_, files) = stored_rows(), tree()
    store.migrate(apply=True)
    snapshot, (_, after) = store.load(), tree()
    same = core(snapshot.entries.values()) == core(rows)
    check("IDs, timestamps, links, checksums", "IDs, created_at, updated_at, text and project unchanged", same,
          f"{len(rows)} notes, {checksum(rows)} -> {checksum(snapshot.entries.values())}")
    check("IDs, timestamps, links, checksums", "no links invented by migration",
          not any(r["links"] for r in snapshot.entries.values()))
    check(item, "resume picks up later legacy edit, add and delete",
          snapshot.format == 2 and added in snapshot.entries and victim not in snapshot.entries
          and store.entry_path(victim) not in after and "after stop" in snapshot.entries[one]["text"])
    new = [p for p in after if p.startswith("backup/") and p not in files]
    check(item, "backup is byte-identical to memories.json before the switch",
          len(new) == 1 and after[new[0]] == files[store.INDEX], ", ".join(new))

    item = "legacy client after cutover"
    head = tree()[0]
    path, branch, sha, records = held
    check(item, "write prepared before the cutover is refused",
          refused(lambda: old.write(path, branch, sha, records)))
    calls = [lambda: old.search_memories(), lambda: old.save_memory(f"Synthetic late {run}", run),
             lambda: old.update_memory(one, "Synthetic late", run, "x", run), lambda: old.delete_memory(one)]
    errors = {refused(call) for call in calls}
    check(item, "read, create, update, delete refused, head unchanged",
          "" not in errors and tree()[0] == head, "; ".join(sorted(errors)))


def large(run):
    item = "over 950 KB"
    filler = "synthetic filler words without meaning " * 250
    stamp = "2026-01-01T00:00:00+00:00"
    notes = []
    for i in range(100):
        text = f"Synthetic large note {run} {chr(97 + i // 26)}{chr(97 + i % 26)} {filler}".strip()
        key = hashlib.sha256(text.encode()).hexdigest()[:32]
        notes.append(dict(id=key, project=f"{run}-big", text=text, tags=[], status="active", links=[],
                          history=[], revision=1, created_at=stamp))
    source = Path(HOME) / "large.json"
    source.write_text(json.dumps(dict(
        format=portability.KIND, version=portability.VERSION, count=len(notes),
        sha256=hashlib.sha256(portability.canonical(notes)).hexdigest(), notes=notes)))
    started = time.time()
    report = portability.import_notes(source, apply=True)
    took = time.time() - started
    os.environ["BRAIN_CACHE_DIR"] = f"{HOME}/cold"
    started = time.time()
    snapshot = store.load()
    cold = time.time() - started
    size = len(store.dump([{k: r[k] for k in store.V1_FIELDS if k in r} for r in kept(snapshot)]).encode())
    wanted = {n["id"]: n for n in notes}
    check(item, "import and cold read return every note unchanged",
          size > store.V1_LIMIT and set(wanted) <= set(snapshot.entries) and not snapshot.skipped
          and core(snapshot.entries[k] for k in wanted) == core(wanted.values()),
          f"{size} bytes in format 1 terms, {len(snapshot.entries)} entries, import {took:.0f} s, "
          f"cold read {cold:.0f} s; {report.get('summary', '')}")
    edited, removed = notes[0], notes[1]
    brain.update_memory(edited["id"], f"Synthetic large edited {run}", edited["project"], edited["text"],
                        edited["project"])
    brain.delete_memory(removed["id"])
    rows = store.load().entries
    check(item, "update and delete",
          "edited" in rows[edited["id"]]["text"] and rows[removed["id"]].get("deleted_at"))
    exported = portability.export_notes(Path(HOME) / "export.json")
    check(item, "export", exported["count"] == len(rows) and not exported["refused"], f"{exported['count']} notes")
    head = tree()[0]
    errors = [refused(store.rollback), refused(lambda: store.rollback(apply=True))]
    check(item, "rollback refused, nothing written", all("950 KB" in e for e in errors) and tree()[0] == head)
    portability.rollback_import(source, apply=True)
    brain.delete_memory(edited["id"])
    check(item, "after clean-up rollback fits again", store.rollback()["status"] == "dry run")


def main():
    try:
        guard()
        start = tree()[0]
    except Exception as error:
        sys.exit(f"Refused: {REPO} could not be read ({error}). Nothing was written.")
    run = f"live-{int(time.time()) % 100000}"
    began = time.time()
    old = legacy_client()
    claim()
    snapshot = store.load()
    print(f"run {run} on {REPO}, start {start}, format {snapshot.format}, {len(snapshot.entries)} entries")
    if snapshot.format == 1:
        store.migrate(apply=True)
    ids = multi_file(run)
    guard()
    concurrent_saves("concurrent writers (format 2)", run)
    key = brain.save_memory(f"Synthetic shared {run}", run)["id"]
    one, two = race("edit", run, key)
    errors = [e for e in (one["error"], two["error"]) if e]
    check("concurrent writers (format 2)", "two edits of one note: one wins, one is told",
          len(errors) == 1 and "changed elsewhere" in errors[0] and store.load().entries[key]["revision"] == 2)
    guard()
    rollback_later(run, *ids)
    guard()
    one = legacy_crud(run, old)
    guard()
    cutover(run, old, one)
    guard()
    large(run)
    end = tree()[0]
    commits = store.api(f"repos/{REPO}/compare/{start}...{end}")["total_commits"]
    counts = ", ".join(f"{results.count(s)} {s}" for s in ("PASS", "FAIL", "KNOWN GAP", "NOT EXERCISED"))
    print(f"\n{counts}, {commits} commits, "
          f"{time.time() - began:.0f} s, end {end}, format {store.load().format}")
    sys.exit(1 if "FAIL" in results else 0)


if __name__ == "__main__":
    if sys.argv[2:3] == ["--writer"]:
        writer(*sys.argv[3:])
    else:
        main()
