"""Notes about the versions that a project declares. It reads manifests and lock files only when asked, runs nothing and keeps nothing."""
import json
import os
import re
import stat
import time
import tomllib
from pathlib import Path

import excluded

# A note says its version with the tag version:NAME@NUMBER. version:none stops the suggestion of a note.
TAG = "version:"
FILES = ("package.json", "package-lock.json", "pyproject.toml", "uv.lock")
SKIPPED = {"node_modules", "venv", "dist", "build", "vendor", "__pycache__"}
SIZE_LIMIT, FOLDERS, DEPTH, SECONDS = 2_000_000, 2_000, 4, 2
NAME = re.compile(r"[@A-Za-z0-9][A-Za-z0-9._/-]{0,99}")
REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*\(?([^;)]*)")


def read(file):
    """Parse one file, or fail: one that cannot be read is no file without packages."""
    # A link could lead out of the project, and a pipe would never end.
    info = os.lstat(file)
    if not stat.S_ISREG(info.st_mode) or info.st_size > SIZE_LIMIT:
        raise ValueError(f"{file.name} is a link or too large, so nothing is suggested.")
    try:
        text = file.read_text("utf-8")
        data = (tomllib.loads if file.suffix in (".toml", ".lock") else json.loads)(text)
        if not isinstance(data, dict):
            raise ValueError
    except (OSError, ValueError, RecursionError):
        raise ValueError(f"{file.name} cannot be read, so nothing is suggested.") from None
    return data


def folders(root):
    """Yield (folder, names of the supported files) below the selected folder, without links, other repositories and left-out folders."""
    end, count = time.monotonic() + SECONDS, 0
    for here, inside, files in os.walk(root, followlinks=False):
        count += 1
        if count > FOLDERS or time.monotonic() > end:
            raise ValueError("This folder is too large to search in time. Give the folder of one module.")
        here = Path(here)
        deep = len(here.relative_to(root).parts) >= DEPTH
        inside[:] = [] if deep else sorted(d for d in inside if not d.startswith(".") and d not in SKIPPED
                                           and not (here / d).is_symlink() and not excluded.present(here / d / ".git"))
        if (found := [f for f in FILES if f in files]) and not excluded.leaves_out([str(here)]):
            yield here, found


def normal(name):
    # Python names are equal without regard to case and to - _ and .
    return re.sub(r"[-_.]+", "-", name).lower()


def declared(root):
    """Return [dict(name, module, declared, declared_in, locked, locked_in)] for the packages that the manifests name."""
    found = {here: {f: read(here / f) for f in names} for here, names in folders(root)}
    out = []
    try:
        for here, files in found.items():
            for manifest, lockfile in (("package.json", "package-lock.json"), ("pyproject.toml", "uv.lock")):
                if manifest not in files:
                    continue
                data = files[manifest]
                if manifest == "package.json":
                    wanted = [(n, v) for key in ("dependencies", "devDependencies", "peerDependencies") for n, v in data.get(key, {}).items()]
                else:
                    project = data.get("project", {})
                    lines = [*project.get("dependencies", []), *(d for g in project.get("optional-dependencies", {}).values() for d in g)]
                    wanted = [(m[1], m[2].strip()) for d in lines if (m := REQUIREMENT.match(d))]
                # A workspace has one lock file above its modules.
                lock = next((p for p in (here, *here.parents) if p.is_relative_to(root) and lockfile in found.get(p, {})), None)
                for name, version in wanted:
                    if not (NAME.fullmatch(name) and isinstance(version, str)):
                        continue
                    locked = None
                    if lock and lockfile == "package-lock.json":
                        packages = found[lock][lockfile].get("packages", {})
                        inner = here.relative_to(lock).as_posix()
                        entry = packages.get(f"{inner}/node_modules/{name}") or packages.get(f"node_modules/{name}") or {}
                        locked = entry.get("version")
                    elif lock:
                        versions = {p.get("version") for p in found[lock][lockfile].get("package", []) if normal(p.get("name", "")) == normal(name)}
                        # Several locked versions differ by platform, so none of them is the one.
                        locked = versions.pop() if len(versions) == 1 else None
                    out.append(dict(name=name, module=here.relative_to(root).as_posix(), declared=version,
                                    declared_in=(here / manifest).relative_to(root).as_posix(),
                                    locked=locked if isinstance(locked, str) else None,
                                    locked_in=(lock / lockfile).relative_to(root).as_posix() if locked else None))
    except (AttributeError, TypeError):
        raise ValueError("A manifest or lock file does not have the usual form, so nothing is suggested.") from None
    return out


def verdict(wanted, item):
    """Say whether a note for version `wanted` fits one declaration: "fits", "differs", or "unknown" for a range that allows more."""
    number = item["locked"]
    if not number:
        # Only an exact version, or the part of ^ and ~ that cannot change, is known without a lock file.
        spec = item["declared"].strip()
        if exact := re.fullmatch(r"(?:==|=)?\s*v?(\d+(?:\.\d+)*)", spec):
            number = exact[1]
        elif loose := re.fullmatch(r"(\^|~=?)\s*(\d+)(\.\d+)?(\.\d+)?", spec):
            fixed = loose[2] + (loose[3] or "" if loose[1] == "~" else "")
            if wanted != fixed and wanted.startswith(fixed + "."):
                return "unknown"
            number = fixed
        else:
            return "unknown"
        if wanted.startswith(number + "."):
            return "unknown"
    return "fits" if number == wanted or number.startswith(wanted + ".") else "differs"


def command(folder):
    """Return the packages that a note of the project is about, with their evidence, and what fits each note."""
    import brain
    import digest
    import hook
    import organize
    import store

    folder = os.path.abspath(folder)
    if not os.path.isdir(folder):
        raise ValueError(hook.NO_FOLDER)
    if excluded.leaves_out([folder]):
        raise ValueError(hook.LEFT_OUT)
    project = hook.project_for(folder, claiming=False)
    snapshot = store.load()
    notes = [r for r in organize.permitted(snapshot).values() if brain.in_project(r, project)
             and brain.is_current(r, brain.today()) and not digest.is_held(r) and TAG + "none" not in r["tags"]]
    found = declared(Path(folder).resolve())
    def said(text, limit=60):
        # The user name and password of a URL go first, then the secrets, and only then is it cut.
        text = re.sub(r"(?<=://)[^\s/]*@", "", text)
        return "(withheld)" if digest.waits(text) else digest.excerpt(text, limit)["text"]

    out = []
    for row in notes:
        tagged = dict(t[len(TAG):].rsplit("@", 1) for t in row["tags"] if t.startswith(TAG) and "@" in t[len(TAG) + 1:])
        for name in sorted({i["name"] for i in found}):
            mentioned = re.search(rf"(?<![\w@/.-]){re.escape(name)}(?![\w/-])", row["text"], re.IGNORECASE)
            if not (wanted := tagged.get(name)) and (tagged or not mentioned):
                continue
            evidence = [dict({k: v and said(v) for k, v in i.items() if k != "name"},
                             **(dict(verdict=verdict(wanted, i)) if wanted else {})) for i in found if i["name"] == name]
            entry = dict(id=row["id"], title=said(organize.title(row), 200), package=said(name), note_version=wanted and said(wanted),
                         modules=evidence, **store.mark(row))
            if not wanted:
                entry["suggestion"] = f"This note names the package but no version. Tag it {TAG}{said(name)}@NUMBER, or {TAG}none."
            elif other := [e["module"] for e in evidence if e["verdict"] != "fits"]:
                entry["warning"] = f"For version {said(wanted)}. It differs or cannot be told in: {', '.join(map(said, other))}."
            out.append(entry)
    return dict(project=said(project), packages_read=len(found), notes=out)
