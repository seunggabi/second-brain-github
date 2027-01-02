"""Write notes as a folder of Markdown files, and read such files back."""
import hashlib
import json
import os
import posixpath
import re
import unicodedata
from pathlib import Path
from urllib.parse import quote

import guard
import organize
import store
from search_text import fold

MANIFEST = "export.json"
# As JSON values, which YAML reads too. history, approved and the trash have no place in a file that people edit.
FIELDS = ("id", "project", "tags", "status", "created_at", "source", "task", "due", "due_time", "repeat", "valid_from",
          "valid_until", "snoozed_until", "from_others", "manual_only", "source_checksum")
LISTS = ("tags", "links")
FOOTER = "<!-- second-brain links -->"
RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$)( *\..*)?$", re.IGNORECASE)


def portable(text, taken, folder=""):
    """Return a file name that every system and Obsidian accept, and that differs from the others in more than case."""
    name = "".join(" " if unicodedata.category(c)[0] == "C" or c in '<>:"/\\|?*[]#^' else c
                   for c in unicodedata.normalize("NFC", text))
    # Most systems allow 255 bytes for a name.
    name = " ".join(name.split())[:80].encode()[:180].decode(errors="ignore").strip(" .")
    if RESERVED.match(name):
        name = f"_{name}"
    # The import refuses a path that looks like a secret.
    if not name or guard.find(name) or guard.find(f"{folder}/{name}.md"):
        name = "note"
    found, number = name, 1
    while fold(found) in taken:
        number += 1
        found = f"{name} {number}"
    taken.add(fold(found))
    return found


def write(row, path, paths, titles):
    """Return the file of a note, and what it cannot hold."""
    fields = {k: row[k] for k in FIELDS if row.get(k) not in (None, [])}
    if "repeat" in fields:
        # Editors rewrite nested values, but leave a text alone.
        fields["repeat"] = json.dumps(fields["repeat"], ensure_ascii=False)
    links = [e for e in row["links"] if e["target"] in paths]
    if links:
        fields["links"] = [f"{e['type']} {e['target']}" for e in links]
    lines = ["---", "second_brain: 1", *(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fields.items()), "---", ""]
    text = "\n".join(lines) + "\n" + row["text"] + "\n"
    if links:
        text += f"\n{FOOTER}\n\n"
        for link in links:
            title = re.sub(r"([\\\[\]<>`*_])", r"\\\1", titles[link["target"]])
            address = quote(posixpath.relpath(paths[link["target"]], posixpath.dirname(path)))
            text += f"- {link['type']}: [{title}]({address})\n"
    lost = [reason for reason, applies in (
        ("earlier versions", row["history"]), ("the approval of a standing instruction", "approved" in row),
        ("where it was shared", "shared" in row),
        ("links to notes that are not in this export", len(links) < len(row["links"])),
        ("line ends other than a line feed", "\r" in row["text"]),
        ("space around the text", row["text"].strip() != row["text"]),
        ("fields that this version does not know", set(row) - {*FIELDS, "text", "links", "history", "approved", "shared",
                                                               "revision", "updated_at"})) if applies]
    return text, lost


def export_vault(folder):
    """Write every current note to a new or empty folder. Nothing that exists is changed."""
    folder = Path(folder)
    snapshot = store.load()
    store.require_complete(snapshot)
    rows = sorted(organize.permitted(snapshot).values(), key=lambda r: (r["created_at"], r["id"]))
    # A link could lead the files somewhere else than the name says.
    if folder.is_symlink() or folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise ValueError("Choose a new or empty folder.")
    if not folder.exists() and not folder.parent.is_dir():
        raise ValueError(f"The folder {folder.parent} does not exist.")
    folders, taken, paths = {}, {"": {fold(MANIFEST)}}, {}
    titles = {r["id"]: organize.title(r).lstrip("# ") or "note" for r in rows}
    for row in rows:
        project = row["project"]
        if project not in folders:
            folders[project] = portable(project, taken[""])
        inside = folders[project]
        name = portable(titles[row["id"]], taken.setdefault(inside, set()), inside)
        paths[row["id"]] = f"{inside}/{name}.md"
    folder.mkdir(mode=0o700, exist_ok=True)
    for name in folders.values():
        (folder / name).mkdir(mode=0o700)
    files = []

    def create(path, text):
        # O_EXCL: a file that appears in the meantime is not replaced.
        with os.fdopen(os.open(folder / path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8",
                       newline="") as file:
            file.write(text)

    for row in rows:
        path = paths[row["id"]]
        text, lost = write(row, path, paths, titles)
        create(path, text)
        files.append(dict(id=row["id"], path=path, sha256=hashlib.sha256(text.encode()).hexdigest(), lost=lost))
    # Written last, so a folder without it is an export that did not finish.
    create(MANIFEST, store.dump(dict(format="second-brain-github-vault", version=1, count=len(files), files=files)))
    return dict(folder=str(folder), count=len(files), with_losses=sum(bool(f["lost"]) for f in files),
                manifest=str(folder / MANIFEST))


def value(text):
    text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        return text[1:-1].replace("''", "'") if re.fullmatch(r"'.*'", text) else text


def read(text):
    """Return the fields of a note from an exported file, or None for any other file.

    An editor may have written the front matter again, so simple YAML without quotes and lists over lines count too.
    """
    block = re.match(r"---[ \t]*\n(.*?\n)---[ \t]*(?:\n|$)", text, re.DOTALL)
    if not block or not re.search(r"^second_brain:[ \t]*1[ \t]*$", block[1], re.MULTILINE):
        return None
    found, name = {}, None
    for line in block[1].split("\n"):
        if item := re.match(r"[ \t]*-[ \t]+(.*)", line):
            if name in LISTS and isinstance(found[name], list):
                found[name].append(value(item[1]))
        elif field := re.match(r"(\w+):(.*)", line):
            name = field[1]
            found[name] = value(field[2]) if field[2].strip() else [] if name in LISTS else None
    fields = {k: found[k] for k in FIELDS if found.get(k) is not None}
    # A project called 2026 loses its quotes in some editors.
    fields = {k: v if k in LISTS or isinstance(v, str) else json.dumps(v) for k, v in fields.items()}
    # Kept as it was read: only the boolean true passes the import checks.
    fields |= {k: found[k] for k in ("from_others", "manual_only") if k in fields}
    if not re.fullmatch(r"[0-9a-f]{32}", fields.get("id", "")) or not fields.get("project") or any(
            not isinstance(found.get(k, []), list) or not all(isinstance(v, (str, int)) for v in found.get(k, [])) for k in LISTS):
        raise ValueError("the front matter of this exported note is damaged")
    if "repeat" in fields:
        fields["repeat"] = value(fields["repeat"])
    body, links = text[block.end():], [str(e).split() for e in found.get("links", [])]
    if FOOTER in body and links:
        body = body[:body.rindex(FOOTER)]
    return dict(fields, tags=[str(t) for t in found.get("tags", [])], text=body.strip(),
                links=[dict(type=e[0], target=e[1]) for e in links if len(e) == 2])
