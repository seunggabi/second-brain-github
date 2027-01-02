"""Import the pages of an export that Notion made (Markdown and CSV) as notes. Reads the ZIP offline.

The pages are unpacked to a private folder that is deleted again, and obsidian.py imports that folder.
"""
import csv
import io
import os
import re
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

import obsidian
import store

CHANGED = "A page and its note differ, because one of them was edited. Nothing is overwritten."
# All files together, the text of all pages, and the parts that Notion splits a large export into.
FILES, TEXT_LIMIT, PART_LIMIT = 50_000, 500_000_000, 4_000_000_000
OUTSIDE = "a link, or a path outside the export"
# Links between pages, also in cells of a table: a path that ends with the ID of the page.
LINK = re.compile(r"\((?!https?:)[^()\s]*?([0-9a-f]{32})(?:_all)?\.(?:md|csv)(?:#[^()\s]*)?\)")
TOP = re.compile(r"^Export-[0-9a-f-]{36}/")


class Limit(ValueError):
    """The export as a whole is too large. Any other error only leaves out one file."""


def safe(name):
    path = PurePosixPath(name)
    return not (path.is_absolute() or ".." in path.parts or "\\" in name or "\0" in name or re.match(r"[A-Za-z]:", name))


def members(archive):
    """Yield (name, open) for the files of a ZIP. open is None for a name that leads outside or a link."""
    # Folders are not files, but a ZIP can hold any number of them.
    if len(archive.infolist()) > FILES:
        raise Limit(f"The export holds more than {FILES:,} files.")
    for info in archive.infolist():
        if not info.is_dir():
            good = safe(info.orig_filename) and safe(info.filename) and not stat.S_ISLNK(info.external_attr >> 16)
            yield info.filename, (lambda info=info: archive.open(info)) if good else None


def in_folder(folder):
    """The same for a folder, because some browsers unpack a download."""
    for root, folders, names in os.walk(folder):
        folders.sort()
        for path in (Path(root, n) for n in sorted(names)):
            yield path.relative_to(folder).as_posix(), None if path.is_symlink() or not path.is_file() else lambda path=path: open(path, "rb")


def grid(rows):
    """Return the lines of a Markdown table. The first row is its head."""
    lines = ["| " + " | ".join(re.sub(r"(?<!\\)(\\*)\|", r"\1\1\\|", " ".join(cell.split())) for cell in row) + " |" for row in rows]
    return [lines[0], "|" + " --- |" * len(rows[0]), *lines[1:]]


def table(data, title):
    """Return the CSV of a database as a Markdown table."""
    rows = [row for row in csv.reader(io.StringIO(data)) if row]
    return "\n".join([f"# {title}", "", *grid(rows)]) if rows else ""


class Unpacked:
    """What was written to the folder, what was refused, and how many other files there are."""

    def __init__(self, folder):
        self.folder, self.refused, self.others, self.files, self.text, self.parts = Path(folder), [], 0, 0, 0, 0

    def refuse(self, name, reason):
        self.refused.append(dict(path=obsidian.shown(name), reason=reason))

    def page(self, name, opened):
        kind = Path(name).suffix.lower()
        with opened() as file:
            # The size that a ZIP states can be wrong, so only what is read counts.
            data = file.read(obsidian.FILE_LIMIT + 1)
        self.text += len(data)
        if self.text > TEXT_LIMIT:
            raise Limit("The export holds more than 500 MB of text.")
        if len(data) > obsidian.FILE_LIMIT:
            return self.refuse(name, "too large")
        text = data.decode("utf-8-sig")
        target = TOP.sub("", name)
        if kind == ".csv":
            target = re.sub(r"(?:_all)?\.csv$", ".md", target, flags=re.IGNORECASE)
            text = table(text, re.sub(r" ?[0-9a-f]{32}$", "", Path(target).stem) or "Table")
        # Again, because without its first folder a name can start with a slash.
        path = self.folder / target
        if not safe(target) or not path.resolve().is_relative_to(self.folder.resolve()):
            return self.refuse(name, OUTSIDE)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "x", encoding="utf-8") as file:
            file.write(LINK.sub(r"(https://www.notion.so/\1)", text))

    def add(self, found, nested=True):
        found = list(found)
        self.files += len(found)
        if self.files > FILES:
            raise Limit(f"The export holds more than {FILES:,} files.")
        names = {name for name, _ in found}
        for name, opened in found:
            kind = Path(name).suffix.lower()
            try:
                if not opened:
                    self.refuse(name, OUTSIDE)
                # What macOS and other programs add. The import would leave hidden files out without a word.
                elif any(part.startswith((".", "__MACOSX")) for part in PurePosixPath(name).parts):
                    self.others += 1
                elif kind == ".zip" and nested:
                    self.part(opened)
                # Notion writes the open view of a database, and with _all every row of it.
                elif kind == ".csv" and f"{name[:-4]}_all{name[-4:]}" in names:
                    pass
                elif kind in (".md", ".csv"):
                    self.page(name, opened)
                else:
                    self.others += 1
            except UnicodeError:
                self.refuse(name, "the file or its name is not UTF-8")
            except FileExistsError:
                self.refuse(name, "another file has the same name")
            except csv.Error:
                self.refuse(name, "the table cannot be read")
            except Limit:
                raise
            # A broken file fails in many ways, by its form of compression and the version of Python.
            except Exception:
                self.refuse(name, "cannot be read")

    def part(self, opened):
        with opened() as file, tempfile.TemporaryFile() as copy:
            while data := file.read(1_000_000):
                self.parts += len(data)
                if self.parts > PART_LIMIT:
                    raise Limit("The parts of the export are larger than 4 GB.")
                copy.write(data)
            with zipfile.ZipFile(copy) as archive:
                self.add(members(archive), nested=False)


def import_export(export, paths=None, project="default", exclude=None, apply=False, progress=None, folders=None,
                  include_deleted=False):
    """Preview the pages of an export as notes, or save the new ones with apply. A page is known by its ID in Notion."""
    export = Path(export)
    if not export.exists():
        raise ValueError("The export was not found.")
    with tempfile.TemporaryDirectory() as folder:
        found = Unpacked(folder)
        if export.is_dir():
            found.add(in_folder(export))
        else:
            try:
                with zipfile.ZipFile(export) as archive:
                    found.add(members(archive))
            except Limit:
                raise
            except Exception:
                raise ValueError("This is not a ZIP file that can be read. Export from Notion as Markdown & CSV.") from None
        if not os.listdir(folder) and not found.refused:
            raise ValueError("The export holds no Markdown or CSV file. Export from Notion as Markdown & CSV.")
        report = obsidian.import_vault(folder, paths, project, exclude, apply, progress, folders, notion=True, refused_before=found.refused,
                                       include_deleted=include_deleted)
    if "changed_reason" in report:
        report["changed_reason"] = CHANGED
    # Notion exports the pages that were chosen, so a page that is not there says nothing.
    report.pop("missing")
    return dict(report, summary=re.sub(r"\d+ no longer in the vault, ", "", report["summary"]), other_files_left_out=found.others, note=store.FROM_OTHERS)
