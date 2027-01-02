"""Look after the files that this computer keeps: check the local copy, show and clear its space, test a backup."""
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import time
from pathlib import Path

import brain
import local_copy
import memo
import operations
import outbox
import portability
import rerank
import store

# ---- the local copy ----


def check_cache(repair=False):
    """Compare the local copy of the notes with GitHub. repair reads only what is missing or damaged again."""
    repo = store.repository()
    head = store.repository_info(repo)["defaultBranchRef"]["target"]["oid"]
    cached = store.read_cache(repo)
    if not cached or not cached["head"]:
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
    # The file of vectors is not compared: a damaged one is made again by the next search.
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
            return local_copy.holds_text(file.read(100))
    except OSError:
        return False


def disk_use(clear=False, apply=False):
    """Show the space that this program uses, and clear the copies that it can make again.

    Only the copy of the current repository, its stored answers and half-written copies are ever cleared.
    """
    import hook
    from huggingface_hub import constants

    if apply and not clear:
        raise ValueError("--apply needs --clear.")
    copy = store.cache_path(store.repository())
    root = copy.parent
    copies = {p.stem.replace("__", "/", 1): size_of(p) for p in sorted(root.glob("*__*.json"))}
    report = dict(folder=str(root), note_copies=copies, vectors=sum(size_of(p) for p in root.glob("*__*.vectors")),
                  browser="Drafts, unsaved changes, saved searches and templates of the dashboard are in your browser. "
                          "They cannot be measured from here.",
                  import_undo_files=size_of(root / "obsidian"), pending_captures=size_of(hook.home() / "hooks"), unsent_notes=size_of(outbox.path()),
                  second_model=size_of(rerank.folder()),
                  search_model=size_of(Path(constants.HF_HUB_CACHE, f"models--{brain.MODEL.replace('/', '--')}")))
    if not clear:
        return report
    if root.is_symlink():
        raise ValueError("The cache folder is a link. Nothing was cleared.")
    spare = operations.spare()
    if spare.parent.is_symlink():
        raise ValueError("The folder of the spare records is a link. Nothing was cleared.")
    chosen = [p for p in root.iterdir() if leftover(p)] if root.is_dir() else []
    if copy.exists() or copy.is_symlink():
        if copy.is_symlink() or not copy.is_file():
            raise ValueError("The local copy is a link or not a file. Nothing was cleared.")
        # It may be the last copy of a deleted repository, so GitHub has to answer for it first.
        store.repository_info(store.repository())
        chosen.append(copy)
    # The answers of repeated requests hold text of the same notes, and vectors are made from it. They can be made again, so
    # they go also without a copy here, as after a run that could not delete everything.
    chosen += [p for p in [operations.path(), *memo.files(store.repository())] if p.is_file() and not p.is_symlink()]
    # It holds no text of a note, so it goes also without a copy here.
    if spare.is_file() and not spare.is_symlink():
        chosen.append(spare)
    sizes, refused = {p: size_of(p) for p in chosen}, []
    for path in chosen if apply else ():
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            del sizes[path]
            refused.append(dict(file=str(path), reason=error.strerror))
    # The spare file has the name of the one in the cache folder.
    return dict(report, cleared=[str(p) if p == spare else p.name for p in sizes], bytes=sum(sizes.values()),
                **(dict(refused=refused) if refused else {}),
                status="some files could not be cleared, see refused" if refused else
                "cleared, the next read makes a new copy" if apply else
                "preview, nothing was cleared. Pass --apply to clear")


# ---- restore drill ----

NO_SPACE = "There is not enough free space for this drill. Nothing was written."
# The exit codes of restic since 0.17, and what older versions say. Its own text can hold the address of a server with
# a password in it, so it is never repeated.
RESTIC = ((10, b"unable to open config file", "restic found no repository. Check RESTIC_REPOSITORY."),
          (12, b"wrong password", "The key of this restic repository is wrong."),
          (None, b"an empty password", "restic has no key. Set it in restic's own settings, such as RESTIC_PASSWORD_FILE."),
          (None, b"resolving password failed", "restic could not read its key. Check RESTIC_PASSWORD_FILE or _COMMAND."),
          (None, b"please specify repository", "restic has no repository. Set RESTIC_REPOSITORY."),
          (None, b"no space left", "There was not enough free space for this drill."),
          (None, b"no matching id found", "This snapshot was not found."),
          (None, b"no snapshot found", "This snapshot was not found."))


def restic(*arguments, output=subprocess.PIPE):
    # restic finds its repository and key by itself. It has no use for the access to GitHub.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BRAIN_", "GH_", "GITHUB_"))}
    try:
        # Without a lock nothing is written to the repository. Without input it cannot wait for a typed password.
        result = subprocess.run([store.program("restic"), "--no-lock", "--quiet", *arguments], stdin=subprocess.DEVNULL, stdout=output,
                                stderr=subprocess.PIPE, env=env)
    except FileNotFoundError:
        raise ValueError("restic is not installed. Install it, or run the drill on an export file.") from None
    if result.returncode:
        said = result.stderr.lower()
        raise RuntimeError(next((text for code, words, text in RESTIC if result.returncode == code or words in said),
                                "restic could not restore this file. The snapshot may be damaged. Run: restic check"))
    return result.stdout


def restic_drill(snapshot, path, folder):
    """Restore one export file from a restic snapshot into a new or empty folder, then run the drill on it there."""
    began, folder = time.monotonic(), Path(folder)
    if not re.fullmatch(r"latest|[0-9a-f]{4,64}", snapshot):
        raise ValueError("Name a snapshot by its ID, or use latest.")
    if not path.startswith("/"):
        raise ValueError("Give the full path of the export file as it is in the snapshot.")
    check_folder(folder)
    sizes = []
    for line in restic("ls", "--json", snapshot, path).splitlines():
        with contextlib.suppress(ValueError, AttributeError):
            row = json.loads(line)
            if row.get("path") == path and row.get("type") == "file":
                sizes.append(int(row.get("size", 0)))
    if not sizes:
        raise ValueError("This snapshot holds no such file.")
    # The file and the notes in it take about the same space.
    if shutil.disk_usage(folder if folder.exists() else folder.parent).free < sizes[0] * 2:
        raise ValueError(NO_SPACE)
    made = not folder.exists()
    folder.mkdir(mode=0o700, exist_ok=True)
    backup = folder / "backup.json"
    with stoppable():
        try:
            with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
                restic("dump", snapshot, path, output=file)
            report = restore_drill(backup, folder / "notes")
        except BaseException:
            finish()
            # Half a backup proves nothing, and it is not encrypted.
            backup.unlink(missing_ok=True)
            if made:
                with contextlib.suppress(OSError):
                    folder.rmdir()
            raise
    return dict(report, snapshot=snapshot, seconds=round(time.monotonic() - began, 2))


STOPS = [getattr(signal, n) for n in ("SIGTERM", "SIGHUP") if hasattr(signal, n)]


def finish():
    """Let nothing stop the clean-up that follows. A closed terminal first ends the input, and its signal comes while files are removed."""
    # Only the main thread can do this.
    with contextlib.suppress(ValueError):
        for number in (*STOPS, signal.SIGINT):
            signal.signal(number, signal.SIG_IGN)


def stop(number, _):
    """End as an exception, so that the clean-up runs and restic is stopped too."""
    finish()
    raise SystemExit(128 + number)


@contextlib.contextmanager
def stoppable():
    """Let a request to end, or a closed terminal, run the clean-up of what is inside."""
    stopped = {s: signal.getsignal(s) for s in (*STOPS, signal.SIGINT)}
    try:
        for number in STOPS:
            signal.signal(number, stop)
    except ValueError:
        # Only the main thread can do this.
        stopped = {}
    try:
        yield
    finally:
        for number, handler in stopped.items():
            signal.signal(number, handler)


def check_folder(folder):
    if folder.is_symlink() or folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise ValueError("Choose a new or empty folder.")
    if not folder.exists() and not folder.parent.is_dir():
        raise ValueError(f"The folder {folder.parent} does not exist.")


def restore_drill(backup, folder):
    """Restore an export file into a new or empty folder and read it back. It asks GitHub for nothing."""
    began, folder = time.monotonic(), Path(folder)
    notes, refused = portability.read(backup)
    check_folder(folder)
    files = {store.entry_path(key): store.dump(row) for key, row in notes.items()}
    files[store.INDEX] = store.dump(dict(format=2))
    needed, parent = sum(len(text.encode()) for text in files.values()), folder if folder.exists() else folder.parent
    # Small files take more room than their bytes, so ask for a block of 4 KB on top of each.
    if shutil.disk_usage(parent).free < needed + 4096 * len(files):
        raise ValueError(NO_SPACE)
    made, written = not folder.exists(), []
    try:
        folder.mkdir(mode=0o700, exist_ok=True)
        for name, text in files.items():
            path = folder / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            number = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            written.append(path)
            with os.fdopen(number, "w", encoding="utf-8", newline="") as file:
                file.write(text)
        found = {}
        for name in files:
            with (folder / name).open(encoding="utf-8", newline="") as file:
                found[name] = file.read()
    except BaseException as error:
        # Only what this run wrote. A folder with anything else in it stays.
        with contextlib.suppress(OSError):
            for path in written:
                path.unlink(missing_ok=True)
            for place in [*sorted({p.parent for p in written} - {folder}), folder / "entries", *([folder] if made else [])]:
                if place.exists():
                    place.rmdir()
        if not isinstance(error, OSError):
            raise
        raise RuntimeError(f"The drill stopped: {error.strerror}. The files it had written were deleted.") from None
    restored = store.parse("drill/drill", "", "", found)
    sums = [hashlib.sha256(portability.canonical(rows)).hexdigest()
            for rows in (notes.values(), restored.entries.values())]
    # Such a note is whole in the file and came back from it. Only an import leaves it out.
    filtered = {k: r for k, r in refused.items() if k in notes and r.startswith(portability.FILTERED)}
    refused = {k: r for k, r in refused.items() if k not in filtered}
    passed = sums[0] == sums[1] and not refused and not restored.skipped
    return dict(status="passed" if passed else "failed", folder=str(folder), notes_in_backup=len(notes.keys() | refused.keys()),
                notes_restored=len(restored.entries), in_trash=sum(bool(r.get("deleted_at")) for r in notes.values()),
                sha256=sums[0], restored_sha256=sums[1], bytes=needed, seconds=round(time.monotonic() - began, 2),
                refused=[portability.about_refused(k, r, notes.get(k)) for k, r in refused.items()],
                **(dict(import_would_refuse=dict(count=len(filtered), notes=[portability.about_refused(k, r, notes[k]) for k, r in filtered.items()],
                                                 reason="The secret filter refuses them. The backup file is not damaged.")) if filtered else {}))
