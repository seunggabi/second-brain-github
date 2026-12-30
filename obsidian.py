"""Import Markdown files from a local Obsidian vault as notes."""
import hashlib
import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime, timezone
from fnmatch import fnmatch
from pathlib import Path

import brain
import guard
import portability
import store

PREFIX = "obsidian/"


def nfc(text):
    # macOS may return decomposed file names, which would change the ID of the same note.
    return unicodedata.normalize("NFC", text)


def shown(path):
    """A file name can hold a secret too."""
    return "[file name withheld]" if guard.find(path) else path


def front_tags(text):
    """Read tags from the front matter without a YAML parser. The note keeps the whole file."""
    block = re.match(r"---[ \t]*\n(.*?)^---[ \t]*$", text, re.DOTALL | re.MULTILINE)
    values, listing = [], False
    for line in block[1].splitlines() if block else []:
        key = re.match(r"tags?[ \t]*:(.*)", line, re.IGNORECASE)
        item = re.match(r"[ \t]*-[ \t]+(.*)", line)
        if key:
            value = re.sub(r"(^|\s)#(\s.*)?$", "", key[1].strip())
            listing = not value
            values += value.strip("[]").split(",")
        elif listing and item:
            values.append(item[1])
        elif line.strip():
            listing = False
    return brain.clean_tags([v.strip().strip("\"'").strip() for v in values])


def find_files(vault, paths, exclude):
    """Return the Markdown files under the chosen paths by relative name, and what was left out."""
    patterns = [nfc(p).strip("/").casefold() for p in exclude or []]
    files, skipped = {}, []

    def wanted(path):
        parts = path.relative_to(vault).parts
        names = [nfc("/".join(parts[:i])).casefold() for i in range(1, len(parts) + 1)]
        if any(part.startswith(".") for part in parts):
            return False
        if any(vault.joinpath(*parts[:i]).is_symlink() for i in range(1, len(parts) + 1)):
            reason = "symbolic link"
        elif any(fnmatch(name, pattern) for name in names for pattern in patterns):
            reason = "excluded"
        else:
            return True
        skipped.append(dict(path=shown(nfc("/".join(parts))), reason=reason))
        return False

    def add(path):
        if path.suffix.lower() == ".md" and path.is_file():
            files[nfc(path.relative_to(vault).as_posix())] = path

    def fail(error):
        raise error

    for chosen in paths or ["."]:
        path = Path(os.path.normpath(vault / chosen))
        if not path.is_relative_to(vault):
            raise ValueError("Chosen paths must be inside the vault.")
        if path != vault and not wanted(path):
            continue
        if not path.exists():
            raise ValueError("A chosen path does not exist in the vault.")
        if not path.is_dir():
            add(path)
            continue
        for root, folders, names in os.walk(path, onerror=fail):
            folders[:] = sorted(f for f in folders if wanted(Path(root, f)))
            for name in sorted(names):
                if wanted(Path(root, name)):
                    add(Path(root, name))
    return files, skipped


def build(path, key, source, project):
    with path.open(encoding="utf-8-sig") as file:
        text = file.read().strip()
    if not text:
        raise ValueError("empty")
    changed = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
    return dict(store.new_entry(text, project), id=key, created_at=changed, tags=front_tags(text), source=source)


def import_vault(vault, paths=None, project="default", exclude=None, apply=False):
    """Preview the notes a vault would add. Write them only when apply is set.

    Files that already have a note are never rewritten, so an import cannot undo edits.
    A file that was both renamed and edited looks new.
    """
    vault, project = Path(vault).resolve(), project.strip()
    if not vault.is_dir():
        raise ValueError("The vault folder was not found.")
    if not project:
        raise ValueError("Enter a project.")
    files, skipped = find_files(vault, paths, exclude)
    entries = store.load().entries
    # Matching earlier versions too keeps a renamed file from coming back after its note was edited.
    texts = {(s["project"], s["text"]) for row in entries.values() for s in portability.states(row)}
    notes, names, unchanged, changed, refused, queued = [], {}, [], [], [], set()
    for name, path in files.items():
        key = hashlib.sha256("\0".join(("obsidian", nfc(vault.name), project, name)).encode()).hexdigest()[:32]
        try:
            note = build(path, key, PREFIX + name, project)
            # refusal() limits the source to 200 characters but only says "too large".
            reason = "path too long" if len(note["source"]) > 200 else portability.refusal(note)
        except UnicodeError:
            reason = "not UTF-8 text"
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
               f"{len(refused)} refused, {len(skipped)} skipped")
    return dict(new=new, unchanged=unchanged, changed=changed, refused=refused, skipped=skipped, summary=summary,
                imported=result["imported"], status=result["status"])
