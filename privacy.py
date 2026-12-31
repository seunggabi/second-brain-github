"""Look for secrets and personal identifiers in a data repository. Reads only, and never returns a value."""
import json
import re

import guard
import store

# Identifiers that are fine to save on purpose, so guard does not refuse them, but worth a look.
EXTRA = {"email address": re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
         "phone number": re.compile(r"(?<![A-Za-z0-9_-])(?:(?:\+\d{1,3}[ -]?)?0?\d{2}[ -]\d{3,4}[ -]\d{4}|\+\d{9,15}|01[016789]\d{7,8})(?![A-Za-z0-9_-])")}
# Keys and file names that the program itself writes. Anything else could be a title or a name.
KEYS = ("id", "project", "text", "tags", "source", "history", "before", "links", "target", "task", "action", "by", "client", "reason")
NAMES = re.compile(r"README\.md|memories\.json|entries/[0-9a-f]{2}/[0-9a-f]{32}\.json"
                   r"|backup/memories-[\w-]+\.json")
SIZE_LIMIT, SHOWN = 2_000_000, 200
GUIDANCE = ("Change or revoke an exposed secret first: removing the text does not make it safe again. "
            "Then edit or delete the note.",
            "Git history keeps every earlier version, also of deleted notes and files, and clones keep it too. "
            "This scan reads the current files only. To erase history, follow GitHub's guide on removing "
            "sensitive data from a repository.")


def kinds(text):
    # The text as it is counts too: NFKC writes some signs as letters, which can hide the end of a number.
    found = (text, guard.seen(text), guard.seen(text, " "))
    return guard.find(text) + [name for name, pattern in EXTRA.items() if any(pattern.search(v) for v in found)]


def leaves(node, where=""):
    """Yield (place, string) for every string in parsed JSON."""
    if isinstance(node, str):
        yield where, node
    elif isinstance(node, dict):
        for key, value in node.items():
            if key not in KEYS:
                yield f"{where}.*".lstrip("."), str(key)
            yield from leaves(value, f"{where}.{key if key in KEYS else '*'}".lstrip("."))
    elif isinstance(node, list):
        for number, value in enumerate(node):
            yield from leaves(value, f"{where}[{number}]")


def findings(text):
    try:
        data = json.loads(text)
        found = [(where, kinds(value)) for where, value in leaves(data)]
    except (ValueError, RecursionError):
        found = [(f"line {number}", kinds(line)) for number, line in enumerate(text.splitlines(), 1)]
    # Some kinds span lines or need the label next to the value, so the whole file is checked too.
    seen = {kind for _, names in found for kind in names}
    rest = [kind for kind in kinds(text) if kind not in seen]
    return [(where, names) for where, names in [*found, ("elsewhere in the file", rest)] if names]


def scan():
    repo = store.repository()
    info = store.repository_info(repo)
    tree = store.api(f"repos/{repo}/git/trees/{info['defaultBranchRef']['target']['oid']}?recursive=1")
    if tree.get("truncated"):
        raise ValueError("The repository has too many files to scan.")
    files = sorted((f for f in tree["tree"] if f["type"] == "blob"), key=lambda f: f["path"])
    small = [f for f in files if f.get("size", 0) <= SIZE_LIMIT]
    texts = store.fetch_blobs(repo, {f["sha"]: f.get("size", 0) for f in small})
    found = []
    for item in small:
        path = item["path"]
        # The blob ID finds the file with `git ls-tree -r HEAD` without printing its name.
        name = path if NAMES.fullmatch(path) else f"another file, blob {item['sha']}"
        found += [dict(file=name, place=place, kinds=names) for place, names in findings(texts[item["sha"]])]
        if names := kinds(path):
            found.append(dict(file=name, place="the file name", kinds=names))
    return dict(files_read=len(small), files_too_large=len(files) - len(small), findings_total=len(found),
                findings=found[:SHOWN], guidance=list(GUIDANCE))
