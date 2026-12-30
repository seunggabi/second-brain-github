"""Import Markdown files from a local Obsidian vault as notes."""
import hashlib
import json
import os
import posixpath
import re
import stat
import tempfile
import unicodedata
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path

import brain
import guard
import portability
import store

PREFIX = "obsidian/"
# CRLF line ends and a byte order mark make a file larger than the text it holds.
FILE_LIMIT = store.NOTE_LIMIT * 2 + 3
CHANGED = ("A changed file differs from its note: one of them was edited, or another vault with the same "
           "folder name has this path. Nothing is overwritten.")


def nfc(text):
    # macOS may return decomposed file names, which would change the ID of the same note.
    return unicodedata.normalize("NFC", text)


def secret_name(path):
    # Part by part, because a slash before a token hides it from the guard.
    return any(guard.find(part) for part in [path, *path.split("/")])


def shown(path):
    """A file name can hold a secret, or bytes that cannot be printed."""
    return "[file name withheld]" if secret_name(path) else path.encode("utf-8", "replace").decode()


def relative(vault, path):
    return nfc(Path(path).relative_to(vault).as_posix())


def stored_name(path):
    """Spell the last part as the disk does. macOS also finds Note.md when asked for note.md."""
    try:
        names = os.listdir(path.parent) if os.path.lexists(path) else []
    except OSError:
        return path
    if path.name in names:
        return path
    wanted = nfc(path.name).casefold()
    return next((path.parent / n for n in names if nfc(n).casefold() == wanted), path)


def unquoted(value):
    """Drop a YAML comment, then the quotes and the leading # of one tag."""
    value = value.strip()
    if not value.startswith(("'", '"')):
        value = re.sub(r"(^|\s)#.*$", "", value)
    return value.strip().strip("\"'").strip().lstrip("#").strip()


def front_tags(text):
    """Read tags from the front matter without a YAML parser. The note keeps the whole file."""
    block = re.match(r"---[ \t]*\n(.*?)^---[ \t]*$", text, re.DOTALL | re.MULTILINE)
    values, listing = [], False
    for line in block[1].splitlines() if block else []:
        key = re.match(r"tags?[ \t]*:(.*)", line, re.IGNORECASE)
        item = re.match(r"[ \t]*-[ \t]+(.*)", line)
        if key:
            value = key[1].strip()
            inline = re.match(r"\[(.*)\][ \t]*(#.*)?$", value)
            if inline:
                value = inline[1]
            elif not value.startswith(("'", '"')):
                value = re.sub(r"(^|\s)#(\s.*)?$", "", value)
            listing = not inline and not value.strip()
            values += value.split(",")
        elif listing and item:
            values.append(item[1])
        elif line.strip() and not line.lstrip().startswith("#"):
            listing = False
    return brain.clean_tags([unquoted(v) for v in values])


def scan(vault):
    """List every name in the vault without opening a file, and the folders that cannot be listed."""
    names, hidden = set(), []
    for root, folders, files in os.walk(vault, onerror=lambda e: hidden.append(relative(vault, e.filename))):
        names.update(relative(vault, Path(root, n)) for n in folders + files)
    return names, hidden


def exclude_patterns(vault, exclude, names):
    """A pattern that matches nothing is most likely a typo that would import what it should keep out."""
    folded, patterns = [n.casefold() for n in names], []
    for given in exclude or []:
        pattern = nfc(given).strip().replace("\\", "/")
        if os.path.isabs(pattern) and Path(pattern).is_relative_to(vault):
            pattern = relative(vault, pattern)
        pattern = posixpath.normpath(pattern).strip("/").casefold()
        if not any(matches(name, [pattern]) for name in folded):
            raise ValueError(f"--exclude {shown(given)} matches nothing in the vault. Nothing was imported.")
        patterns.append(pattern)
    return patterns


def matches(name, patterns):
    # Literally too, because a folder may be called [Private].
    return any(name == pattern or fnmatchcase(name, pattern) for pattern in patterns)


def find_files(vault, paths, patterns):
    """Return the Markdown files under the chosen paths by relative name, and what was left out."""
    files, skipped, refused = {}, [], []

    def wanted(path):
        parts = path.relative_to(vault).parts
        names = [nfc("/".join(parts[:i])) for i in range(1, len(parts) + 1)]
        if any(part.startswith(".") for part in parts):
            return False
        if any(os.path.islink(vault.joinpath(*parts[:i])) for i in range(1, len(parts) + 1)):
            reason = "symbolic link"
        elif any(matches(name.casefold(), patterns) for name in names):
            reason = "excluded"
        else:
            return True
        skipped.append(dict(path=shown(names[-1]), reason=reason))
        return False

    def add(path):
        if path.suffix.lower() == ".md":
            files[relative(vault, path)] = path

    def fail(error):
        refused.append(dict(path=shown(relative(vault, error.filename)), reason="cannot be read"))

    for chosen in paths or ["."]:
        path = Path(os.path.normpath(vault / chosen))
        if not path.is_relative_to(vault):
            raise ValueError("Chosen paths must be inside the vault.")
        real = vault
        for part in path.relative_to(vault).parts:
            real = stored_name(real / part)
        if real != vault and not wanted(real):
            continue
        if not os.path.lexists(real):
            raise ValueError("A chosen path does not exist in the vault.")
        if not os.path.isdir(real):
            add(real)
            continue
        for root, folders, names in os.walk(real, onerror=fail):
            folders[:] = sorted(f for f in folders if wanted(Path(root, f)))
            for name in sorted(names):
                if wanted(Path(root, name)):
                    add(Path(root, name))
    return files, skipped, refused


def open_inside(vault, parts):
    """Open one part at a time without following links, so nothing swapped in after the scan is read."""
    folder = os.open(vault, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            inner = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
            os.close(folder)
            folder = inner
        # O_NONBLOCK keeps a pipe with a .md name from waiting for a writer.
        return os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    finally:
        os.close(folder)


def build(vault, path, key, source, project):
    with os.fdopen(open_inside(vault, path.relative_to(vault).parts), encoding="utf-8-sig") as file:
        found = os.fstat(file.fileno())
        if not stat.S_ISREG(found.st_mode):
            raise ValueError("not a regular file")
        if found.st_size > FILE_LIMIT:
            raise ValueError("too large")
        text = file.read(FILE_LIMIT).strip()
    if not text:
        raise ValueError("empty")
    changed = datetime.fromtimestamp(found.st_mtime, timezone.utc).isoformat()
    return dict(store.new_entry(text, project), id=key, created_at=changed, tags=front_tags(text), source=source)


def import_vault(vault, paths=None, project="default", exclude=None, apply=False):
    """Preview the notes a vault would add. Write them only when apply is set.

    Files that already have a note are never rewritten, so an import cannot undo edits.
    A file that was both renamed and edited looks new.
    """
    if os.open not in os.supports_dir_fd:
        raise ValueError("Obsidian import needs macOS or Linux.")
    vault, project = stored_name(Path(vault).resolve()), project.strip()
    if not vault.is_dir():
        raise ValueError("The vault folder was not found.")
    if not project:
        raise ValueError("Enter a project.")
    present, hidden = scan(vault)
    files, skipped, refused = find_files(vault, paths, exclude_patterns(vault, exclude, present))
    entries = store.load().entries

    def note_id(name):
        parts = "\0".join(("obsidian", nfc(vault.name), project, name))
        return hashlib.sha256(parts.encode("utf-8", "surrogateescape")).hexdigest()[:32]

    # Matching earlier versions too keeps a renamed file from coming back after its note was edited.
    texts = {(s["project"], s["text"]) for row in entries.values() for s in portability.states(row)}
    notes, names, unchanged, changed, queued = [], {}, [], [], set()
    for name, path in files.items():
        key = note_id(name)
        try:
            if secret_name(name):
                raise ValueError("the file name looks like a secret")
            name.encode()
            note = build(vault, path, key, PREFIX + name, project)
            # refusal() limits the source to 200 characters but only says "too large".
            reason = "path too long" if len(note["source"]) > 200 else portability.refusal(note)
        except UnicodeError:
            reason = "the file or its name is not UTF-8"
        except OSError:
            reason = "cannot be read"
        except ValueError as error:
            reason = str(error)
        if reason:
            refused.append(dict(path=shown(name), reason=reason))
        elif key in entries:
            (unchanged if entries[key]["text"] == note["text"] else changed).append(name)
        elif (project, note["text"]) in texts:
            unchanged.append(name)
        elif note["text"] in queued:
            skipped.append(dict(path=shown(name), reason="same text as another file"))
        else:
            queued.add(note["text"])
            names[key] = name
            notes.append(note)
    # Only listed: a deleted file never removes its note. The ID shows that the note came from this vault.
    missing = sorted(
        shown(name) for key, row in entries.items()
        if not row.get("deleted_at") and row.get("source", "").startswith(PREFIX)
        and (name := row["source"].removeprefix(PREFIX)) not in present and note_id(name) == key
        and not any(folder == "." or name.startswith(folder + "/") for folder in hidden))
    # Refused notes never reach the disk. The rest go through the same checks and batches as any import.
    with tempfile.TemporaryDirectory() as folder:
        export = Path(folder, "vault.json")
        export.write_text(json.dumps(dict(
            format=portability.KIND, version=portability.VERSION, count=len(notes),
            sha256=hashlib.sha256(portability.canonical(notes)).hexdigest(), notes=notes)), "utf-8")
        result = portability.import_notes(export, apply)
    refused += [dict(path=names[r["id"]], reason=r["reason"]) for r in result["refused"]]
    new = [names[r["id"]] for r in result["new"]]
    unchanged += [names[r["id"]] for r in result["identical"]]
    changed += [names[r["id"]] for r in result["conflicting"]]
    summary = (f"{len(new)} new, {len(unchanged)} unchanged, {len(changed)} changed and left alone, "
               f"{len(missing)} no longer in the vault, {len(refused)} refused, {len(skipped)} skipped")
    report = dict(new=new, unchanged=unchanged, changed=changed, missing=missing, refused=refused,
                  skipped=skipped, summary=summary, imported=result["imported"], status=result["status"])
    return dict(report, changed_reason=CHANGED) if changed else report
