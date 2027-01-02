"""Import Markdown files from a local Obsidian vault as notes."""
import hashlib
import json
import os
import posixpath
import re
import shlex
import stat
import tempfile
import unicodedata
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path

import brain
import digest
import guard
import limits
import organize
import portability
import store
import sync
import vault as vaults

PREFIX, NOTION = "obsidian/", "notion/"
# CRLF line ends and a byte order mark make a file larger than the text it holds.
FILE_LIMIT = store.NOTE_LIMIT * 2 + 3
CHANGED = ("A changed file differs from its note: one of them was edited, or another vault with the same "
           "folder name has this path. Nothing is overwritten.")


# Notion ends each file name with the ID of the page, which stays when the page gets another name.
PAGE = re.compile(r"(?:^|[ /])([0-9a-f]{32})\.md$")
PAGE_LINK = re.compile(r"https://(?:www\.)?notion\.so/(?:[^\s()<>]{0,300}[-/])?([0-9a-f]{32})\b")
# The fields of a page stand between its title and the first empty line.
PAGE_TAGS = re.compile(r"# .*\n\n(?:[^\n:]+:[^\n]*\n)*?(?:tags?|태그): ?([^\n]+)", re.IGNORECASE)


def nfc(text):
    # macOS may return decomposed file names, which would change the ID of the same note.
    return unicodedata.normalize("NFC", text)


def secret_name(path):
    # Part by part, because a slash before a token hides it from the guard.
    # The ID of a Notion folder, a slash and a word of seven letters look like an AWS key.
    return any(guard.find(part) for part in [re.sub(r" [0-9a-f]{32}/", "/", path), *path.split("/")])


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
            if value.startswith("[") and "]" not in value:
                listing = False
                continue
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


def front_matter(text):
    """Return the other field names of the front matter and what is wrong with it, for the preview."""
    if not re.match(r"---[ \t]*\n[\w-]+[ \t]*:", text):
        return [], None
    block = re.match(r"---[ \t]*\n(.*?)^---[ \t]*$", text, re.DOTALL | re.MULTILINE)
    if not block:
        return [], "the front matter is not closed, so its tags are not read"
    keys = re.findall(r"^([\w-]+)[ \t]*:", block[1], re.MULTILINE)
    broken = re.search(r"^tags?[ \t]*:[ \t]*\[[^\]\n]*$", block[1], re.IGNORECASE | re.MULTILINE)
    return ([k for k in keys if k.lower() not in ("tag", "tags")],
            "the list of tags is not closed on its line, so it is not read" if broken else None)


def wiki_links(name, text, known):
    """Say which file of `known`, by its folded name without .md, each [[link]] means."""
    found, folder = [], posixpath.dirname(name)
    for target in dict.fromkeys(m.strip() for m in organize.WIKI_LINK.findall(organize.CODE.sub("", text))):
        path = nfc(target).replace("\\", "/")
        relative_path = path.startswith(("./", "../"))
        path = posixpath.normpath(posixpath.join(folder, path) if relative_path else path)
        if path.startswith("/") or path.split("/")[0] == ".." or re.match(r"[A-Za-z]:", path):
            found.append(dict(name=target, files=[], reason="outside the vault"))
            continue
        path = path.casefold().removesuffix(".md")
        paths = [known[path]] if path in known else [] if relative_path else [
            f for key, f in known.items() if key.endswith("/" + path)]
        found.append(dict(name=target, files=paths[:5], **(
            {} if len(paths) == 1 else dict(reason="several files have this name" if paths else "not in this import"))))
    return found


def folder_projects(vault, given, importable):
    """Read FOLDER=PROJECT. A folder that is not there is most likely a typo."""
    found = {}
    for item in given or []:
        folder, _, project = item.rpartition("=")
        folder, project = posixpath.normpath(nfc(folder).strip()).casefold(), nfc(project.strip())
        if not project or not any(name.casefold().startswith(folder + "/") for name in importable):
            raise ValueError(f"--map {shown(item)} must be FOLDER=PROJECT with a folder of the vault that holds Markdown "
                             "files. Nothing was imported.")
        if found.setdefault(folder, project) != project:
            raise ValueError("--map names a folder twice. Nothing was imported.")
    return found


def scan(vault):
    """List every name in the vault without opening a file, and the folders that cannot be listed.

    importable holds only the Markdown files an import could read, and their folders.
    """
    names, importable, unreadable = set(), set(), []

    def fail(error):
        unreadable.append(relative(vault, error.filename))

    for root, folders, files in os.walk(vault, onerror=fail):
        names.update(relative(vault, Path(root, n)) for n in folders + files)
        for path in (Path(root, n) for n in files):
            parts = path.relative_to(vault).parts
            if (path.suffix.lower() == ".md" and not any(p.startswith(".") for p in parts)
                    and not os.path.islink(path)):
                importable.update(nfc("/".join(parts[:i])) for i in range(1, len(parts) + 1))
    # What an unreadable folder holds is unknown, so excluding it is not a mistake.
    importable.update(f for f in unreadable if f != ".")
    return names, importable, unreadable


def exclude_patterns(vault, exclude, names):
    """A pattern that matches nothing is most likely a typo that would import what it should keep out."""
    patterns = []
    for given in exclude or []:
        pattern = nfc(given).strip().replace("\\", "/")
        if os.path.isabs(pattern) and Path(pattern).is_relative_to(vault):
            pattern = relative(vault, pattern)
        pattern = posixpath.normpath(pattern).strip("/").casefold()
        if not any(matches(name.casefold(), [pattern]) for name in names):
            raise ValueError(f"--exclude {shown(given)} matches nothing that could be imported. Nothing was imported.")
        patterns.append(pattern)
    return patterns


def matches(name, patterns):
    """A pattern without a slash names a file or folder at any depth. Callers pass every parent folder too."""
    for pattern in patterns:
        tried = name if "/" in pattern else name.rsplit("/", 1)[-1]
        # Each **/ on its own stands for no folder or for some, so try every combination. Repeats add nothing.
        pattern = re.sub(r"(?<![^/])(\*\*/){2,}", "**/", pattern)
        first, *rest = re.split(r"(?<![^/])\*\*/", pattern)
        forms = [first]
        for part in rest:
            forms = [form + gap + part for form in forms for gap in ("**/", "")]
        # Literally too, because a folder may be called [Private].
        if any(tried == form or fnmatchcase(tried, form) for form in forms):
            return True
    return False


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
    folder = os.open(vault, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            inner = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
            os.close(folder)
            folder = inner
        # O_NONBLOCK keeps a pipe with a .md name from waiting for a writer.
        return os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    finally:
        os.close(folder)


def page_tags(text):
    """Return the tags of a Notion page without those that make this program do something. Others may have set them."""
    found = PAGE_TAGS.match(text)
    return [t for t in brain.clean_tags(found[1].split(",") if found else []) if not digest.RESERVED.match(digest.fold(t))]


def build(vault, path, key, source, project, notion=False):
    descriptor = open_inside(vault, path.relative_to(vault).parts)
    try:
        file = os.fdopen(descriptor, encoding="utf-8-sig")
    except BaseException:
        os.close(descriptor)
        raise
    with file:
        found = os.fstat(file.fileno())
        if not stat.S_ISREG(found.st_mode):
            raise ValueError("not a regular file")
        if found.st_size > FILE_LIMIT:
            raise ValueError("too large")
        text = file.read(FILE_LIMIT).strip()
    if not text:
        raise ValueError("empty")
    # A page that others wrote must not name the note or the project that it goes to.
    if not notion and (exported := vaults.read(text)):
        if not exported["text"]:
            raise ValueError("empty")
        return {**store.new_entry(exported["text"], exported["project"]), **exported,
                "project": store.composed(exported["project"])}
    changed = datetime.fromtimestamp(found.st_mtime, timezone.utc).isoformat()
    return dict(store.new_entry(text, project), id=key, created_at=changed, source=source,
                **(dict(tags=page_tags(text), from_others=True, source_checksum=sync.checksum(text)) if notion else dict(tags=front_tags(text))))


def recorded(record):
    """Return False only when the repository surely holds no note from this import."""
    try:
        return portability.read_receipt(store.load(), record) is not None
    except Exception:
        # A commit may have landed before the connection was lost, so keep the file that rollback needs.
        return True


@limits.bulk
def import_vault(vault, paths=None, project="default", exclude=None, apply=False, progress=None, folders=None,
                 notion=False, refused_before=(), include_deleted=False, revised=None):
    """Preview the notes a vault would add. Write them only when apply is set.

    Files that already have a note are never rewritten, so an import cannot undo edits.
    A file whose note was deleted for good is only named, unless include_deleted is set.
    A file that was both renamed and edited looks new.
    notion: the folder is an unpacked export of Notion. refused_before: what unpacking it refused.
    revised: a dict that gets {ID: (name in the report, text, source)} of each file whose note has another text.
    """
    if os.open not in os.supports_dir_fd:
        raise ValueError("Obsidian import needs macOS or Linux.")
    vault, project = stored_name(Path(vault).resolve()), nfc(project.strip())
    if not vault.is_dir():
        raise ValueError("The vault folder was not found.")
    if not project:
        raise ValueError("Enter a project.")
    present, importable, unreadable = scan(vault)
    files, skipped, refused = find_files(vault, paths, exclude_patterns(vault, exclude, importable))
    refused = [*refused_before, *refused]
    pages = {m[1]: name for name in files if (m := PAGE.search(name))} if notion else {}
    mapped = folder_projects(vault, folders, importable)
    snapshot = store.load()
    entries = snapshot.entries

    def project_of(name):
        inside = [f for f in mapped if name.casefold().startswith(f + "/")]
        return mapped[max(inside, key=len)] if inside else project

    def page_of(name):
        page = PAGE.search(name)
        return page[1] if page else name

    def page_key(project, name):
        return hashlib.sha256("\0".join(("notion", project, page_of(name))).encode("utf-8", "surrogateescape")).hexdigest()[:32]

    # Also those in the trash, so that a page does not come back. neighbours: the projects that notes of a project were in before.
    pages_in, neighbours = {}, {}
    for key, row in entries.items() if notion else ():
        if row.get("source", "").startswith(NOTION):
            pages_in.setdefault((row["project"], row["source"]), []).append(key)
        if len(been := {s["project"] for s in portability.states(row)}) > 1:
            neighbours.setdefault(row["project"], set()).update(been)

    def note_id(name):
        project = project_of(name)
        if notion:
            key, moved = page_key(project, name), pages_in.get((project, NOTION + page_of(name)), ())
            # The ID of a note holds the project where the page was first saved, and the note can have been moved here since.
            return moved[0] if key not in entries and len(moved) == 1 else key
        # Earlier imports hashed a decomposed project name as it was given.
        key, old = (hashlib.sha256("\0".join(("obsidian", nfc(vault.name), form, name)).encode(
            "utf-8", "surrogateescape")).hexdigest()[:32] for form in (project, unicodedata.normalize("NFD", project)))
        return old if old in entries and key not in entries else key

    # Matching earlier versions too keeps a renamed file from coming back after its note was edited.
    texts = {(s["project"], s["text"]) for row in entries.values() for s in portability.states(row)}
    notes, names, links, known_notes, unchanged, changed, queued, waiting, twins, paths = [], {}, {}, {}, [], [], {}, set(), [], {}

    def listed(name):
        # Others chose the names of the pages, and an AI can read the report.
        # A file in a vault keeps its name, so that the user can find it. hold_back looks at the names themselves.
        return digest.NOT_SHOWN if notion and (name in waiting or digest.waits(name)) else name

    for name, path in files.items():
        key, target = note_id(name), project_of(name)
        try:
            if secret_name(name):
                raise ValueError("the file name looks like a secret")
            name.encode()
            source = NOTION + page_of(name) if notion else PREFIX + name
            note = build(vault, path, key, source, target, notion)
            if notion and digest.waits(note["text"], entries.get(key)):
                waiting.add(name)
            if notion:
                near = [pages[p] for p in dict.fromkeys(PAGE_LINK.findall(note["text"])) if p in pages]
                note["links"] = [dict(target=note_id(n), type="relates_to") for n in near if n != name and project_of(n) == target]
            # A file that an export wrote names its own note, so it is not imported as another one.
            exported, key, target = note["id"] != key, note["id"], note["project"]
            links[key], note["links"], paths[key] = note["links"], [], name
            # refusal() limits the source to 200 characters but only says "too large".
            reason = "path too long" if len(note.get("source", "")) > 200 else portability.refusal(note)
        except UnicodeError:
            reason = "the file or its name is not UTF-8"
        except OSError:
            reason = "cannot be read"
        except ValueError as error:
            reason = str(error)
        if reason:
            refused.append(dict(path=shown(name), reason=reason))
        elif key in names:
            skipped.append(dict(path=shown(name), reason="same note as another file"))
        elif notion and key not in entries and len(pages_in.get((target, source), ())) > 1:
            skipped.append(dict(path=shown(name), reason="several notes of this project are this page, so all of them were left alone"))
        elif key in entries:
            if exported:
                names[key], known_notes[key] = name, note
            else:
                (unchanged if entries[key]["text"] == note["text"] else changed).append(name)
                if revised is not None and entries[key]["text"] != note["text"]:
                    revised[key] = listed(name), note["text"], source
        elif (target, note["text"]) in texts:
            unchanged.append(name)
        elif (target, note["text"]) in queued:
            twins.append((name, key, (target, note["text"])))
        else:
            queued[target, note["text"]] = key
            names[key] = name
            notes.append(note)
    for key, note in known_notes.items():
        def pairs(found):
            return {(e["type"], e["target"]) for e in found}

        row, given = entries[key], pairs(links[key])
        # The file cannot name notes outside the export, so a link to one of them is no difference.
        kept = pairs(e for e in row["links"] if e["target"] in links)
        same = given <= pairs(row["links"]) and kept <= given and all(
            (row.get(k) or None) == (note.get(k) or None) for k in ("text", *vaults.FIELDS) if k != "created_at")
        (unchanged if same else changed).append(names[key])
    asked = {note["id"]: (note["project"], names[note["id"]]) for note in notes} | {key: (pair[0], name) for name, key, pair in twins}
    # A note that was moved here and then deleted for good had the ID of its first project.
    first = {page_key(other, name): key for key, (into, name) in asked.items() for other in {"default", *neighbours.get(into, ())}} if notion else {}
    lost = set() if include_deleted else store.gone(snapshot, [*asked, *first])
    lost |= {first[key] for key in lost if key in first}
    # Files with one text are one note here. A purge of any of their IDs is a purge of that text.
    erased = {pair for pair, key in queued.items() if key in lost} | {pair for _, key, pair in twins if key in lost}
    deleted = [names.pop(note["id"]) for note in notes if note["id"] in lost]
    # The purged text is not kept, so a file with the text that such a note has now is left out too, and said so.
    unsure = "same text as a file whose note was deleted for good (--include-deleted saves it)"
    skipped += [dict(path=shown(names.pop(note["id"])), reason=unsure) for note in notes
                if note["id"] not in lost and (note["project"], note["text"]) in erased]
    notes = [note for note in notes if note["id"] not in lost and (note["project"], note["text"]) not in erased]
    for name, key, pair in twins:
        if key in lost:
            deleted.append(name)
        else:
            skipped.append(dict(path=shown(name), reason=unsure if pair in erased else "same text as another file"))
    for note in notes:
        # Only notes of the same import can be named, as in an export file.
        # Pages of Notion keep their IDs, so there the notes of an earlier import can be named too, if they are still in the project.
        # A link to a page that was left out stays, as one does after a purge, and works when the page is saved again.
        note["links"] = [e for e in links[note["id"]] if e["target"] in names or notion and e["target"] in lost
                         or notion and (row := entries.get(e["target"])) and not row.get("deleted_at") and brain.in_project(row, note["project"])]
    # Only listed: a deleted file never removes its note. The ID shows that the note came from this vault.
    missing = sorted(
        shown(name) for key, row in entries.items()
        if not row.get("deleted_at") and row.get("source", "").startswith(PREFIX)
        and (name := row["source"].removeprefix(PREFIX)) not in present and note_id(name) == key
        and not any(folder == "." or name.startswith(folder + "/") for folder in unreadable))
    # Refused notes never reach the disk. The rest go through the same checks and batches as any import.
    with tempfile.TemporaryDirectory() as folder:
        export, undo = Path(folder, "vault.json"), None
        if apply and notes:
            # rollback finds its record by the imported file, so that file has to stay.
            record = portability.receipt_path({note["id"]: note for note in notes})
            export = store.cache_path(store.repository()).parent / "obsidian" / Path(record).name
            export.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            undo = f"cli.py rollback {shlex.quote(str(export))}"
        with os.fdopen(os.open(export, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
            json.dump(dict(format=portability.KIND, version=portability.VERSION, count=len(notes),
                           sha256=hashlib.sha256(portability.canonical(notes)).hexdigest(), notes=notes), file)
        try:
            # An existing ID, or the same text in this project, was imported from here or elsewhere.
            result = portability.import_notes(export, apply, progress, copy_conflicts=False, provider="import" if notion else "obsidian",
                                              keep=lost if notion else (), there=[k for k in paths if k in entries])
        except Exception as error:
            # An unconfirmed write may still arrive, so its rollback file has to stay.
            if undo and not isinstance(error, store.Unconfirmed) and not recorded(record):
                export.unlink()
            elif undo and isinstance(error, RuntimeError):
                error.args = (f"{error} To undo what was added: {undo}",)
            raise
    waiting.update(names[key] for key in result.get("held", ()))
    refused += [dict(path=names[r["id"]], reason=r["reason"]) for r in result["refused"]]
    new = [names[r["id"]] for r in result["new"]]
    details, by_id = [], {note["id"]: note for note in notes}
    # Files that were left out are not named. Built once, because every note looks its links up here.
    known = {f[:-3].casefold(): f for f in files if not secret_name(f)}
    for note in (by_id[r["id"]] for r in result["new"]):
        fields, problem = front_matter(note["text"])
        if listed(names[note["id"]]) != names[note["id"]]:
            details.append(dict(path=digest.NOT_SHOWN, project=note["project"]))
            continue
        details.append(dict(path=names[note["id"]], project=note["project"], tags=note["tags"], other_fields=fields,
                            links=[dict(link, files=[*map(listed, link["files"])]) for link in wiki_links(names[note["id"]], note["text"], known)],
                            **(dict(problem=problem) if problem else {}),
                            **(dict(status=note["status"]) if note["status"] != "active" else {})))
    unchanged += [names[r["id"]] for r in result["identical"]]
    changed += [names[r["id"]] for r in result["conflicting"]]
    summary = (f"{len(new)} new, {len(unchanged)} unchanged, {len(changed)} changed and left alone, "
               f"{len(missing)} no longer in the vault, {len(refused)} refused, {len(skipped)} skipped")
    if deleted:
        summary += f", {len(deleted)} deleted for good before and left out (--include-deleted saves them)"
    new, unchanged, changed = ([*map(listed, found)] for found in (new, unchanged, changed))
    refused, skipped = ([dict(item, path=listed(item["path"])) for item in found] for found in (refused, skipped))
    report = dict(new=new, details=details, unchanged=unchanged, changed=changed, missing=missing, refused=refused,
                  skipped=skipped, summary=summary, imported=result["imported"], status=result["status"])
    if deleted:
        report["deleted_before"] = [*map(listed, deleted)]
    if result.get("dependency_cycles"):
        report["dependency_cycles"] = [listed(names[key]) for key in result["dependency_cycles"]]
    if result.get("remapped_links"):
        # The note of the other device has no file here, so the report names only the file that should be there.
        report["links_left_out"] = [dict(path=listed(paths[r["id"]]), to=listed(paths[r["target"]]) if r["target"] in paths else digest.NOT_SHOWN) for r in result["remapped_links"]]
    report.update({k: result[k] for k in ("some_unavailable", "circle_kept") if k in result})
    if result.get("held"):
        report["held"] = [listed(names[key]) for key in result["held"]]
    if undo and result["imported"]:
        report["rollback"] = undo
    # In one place, so that no field is forgotten.
    return digest.hold_back(dict(report, changed_reason=CHANGED) if changed else report)
