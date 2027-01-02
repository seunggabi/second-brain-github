"""Suggest a change to a note, or to what it names, from a source. Nothing here writes, and no model is asked."""
import base64
import difflib
import re
import shlex
from datetime import date
from urllib.parse import quote

import brain
import digest
import guard
import limits
import organize
import store

# One line of a note for each path that it relies on, and the last commit that was reviewed.
WATCHES = re.compile(r"(?m)^Watches: ([\w-]+/[\w.-]+)@([0-9a-f]{7,40}) (\S.*?)[ \t]*$")
# GitHub names at most this many files of a comparison.
FILES = 300


# One line for the Markdown section that a note feeds: the reviewed commit and the revision of the note that it matches.
DOCUMENTS = re.compile(r"(?m)^Documents: ([\w-]+/[\w.-]+)@([0-9a-f]{7,40}) r(\d{1,6}) ([^#\n]+)#(.*?\S)[ \t]*$")


# The lines of a note that records a failure. "Tried" is what did not help, "Fixed" what did.
FIELD = re.compile(r"(?m)^(Symptom|Action|Versions|Tried|Fixed|Prevent): (.*?\S)[ \t]*$")
# A symptom is the same when this part of its words is in the new report.
SAME = 0.6


THREADS = """query($owner:String!,$name:String!,$number:Int!){repository(owner:$owner,name:$name){pullRequest(number:$number){
reviewThreads(first:100){pageInfo{hasNextPage} nodes{isOutdated path comments(first:1){nodes{body url}}}}}}}"""
# Words that turn a request around. "don't" is read as "don" and "t".
NOT = re.compile(r"(?i)\b(not|no|never|avoid|don|doesn|remove|stop)\b")


def safe(value, limit=200):
    """Others wrote it: secrets are masked, and what reads like orders is not shown."""
    return digest.NOT_SHOWN if digest.waits(value) else digest.excerpt(value, limit)["text"]


def pull(repo, head, path):
    """Return the last commit that touched a path, and the merged pull request that brought it."""
    found = store.api(f"repos/{repo}/commits?sha={head}&path={quote(path)}&per_page=1")
    if not found:
        return {}
    commit = found[0]["sha"]
    merged = next((p for p in store.api(f"repos/{repo}/commits/{commit}/pulls") if p.get("merged_at")), None)
    return dict(commit=commit, **(dict(pull_request=merged["number"], title=safe(merged["title"])) if merged else {}))


def compared(repo, base):
    """Return the head of the default branch, and what happened to each file since the reviewed commit."""
    branch = store.api(f"repos/{repo}")["default_branch"]
    head = store.api(f"repos/{repo}/commits/{quote(branch)}")["sha"]
    found = store.api(f"repos/{repo}/compare/{base}...{head}")
    if found["status"] not in ("ahead", "identical"):
        raise RuntimeError("The reviewed commit is not part of the default branch any more.")
    files = found.get("files") or []
    if len(files) >= FILES:
        raise RuntimeError("GitHub does not name all the files that changed since then.")
    return head, {f.get("previous_filename") or f["filename"]: f for f in files}


def correction(row, text):
    """Return the command that accepts a new text, unless the text cannot be shown as it is."""
    if digest.waits(text, row) or guard.redact(text) != text:
        return dict(next=f"The text of this note cannot be shown here. Look at note {row['id']} and edit it yourself.")
    return dict(proposed=text, next=f"cli.py update {row['id']} --content {shlex.quote(text)} --expected_revision {row['revision']}")


def noted(project):
    """Return the notes, the name of the project, and its notes that may be shown and that others did not write."""
    snapshot = store.load()
    name = brain.known_project(snapshot, project)
    if not name:
        raise ValueError("Name the project.")
    # A thread or an archive that others wrote must not choose which repository is read.
    return name, [row for row in organize.permitted(snapshot).values()
                  if name in brain.projects_of(row) and not digest.is_held(row) and not store.from_others(row)]


def changes(project):
    """List the notes of a project whose watched files changed since the commit that they name."""
    name, rows = noted(project)
    items, unread, heads = [], [], {}
    for row in rows:
        # A file that the note itself feeds is no source of it, or each would change the other for ever.
        fed = {(found[0], found[3]) for found in DOCUMENTS.findall(row["text"])}
        watched, paths, text = WATCHES.findall(row["text"]), [], row["text"]
        for repo, base, path in watched:
            try:
                if (repo, base) not in heads:
                    heads[repo, base] = compared(repo, base)
                head, files = heads[repo, base]
                if (repo, path) in fed or not (file := files.get(path)):
                    continue
                how = file["status"]
                found = pull(repo, head, path)
            except (store.Offline, store.Conflict, limits.RateLimited):
                raise
            except (RuntimeError, store.NotFound) as error:
                # Not "no change": nobody knows.
                unread.append(dict(id=row["id"], repository=repo, path=safe(path), problem=safe(str(error))))
                continue
            line = re.compile(rf"(?m)^Watches: {re.escape(repo)}@{base} {re.escape(path)}[ \t]*$\n?")
            if how == "removed":
                text = line.sub("", text)
            elif how == "renamed":
                new = file["filename"]
                text = line.sub(lambda m: m[0].replace(base, head).replace(path, new), text)
                text = re.sub(rf"(?<![\w./-]){re.escape(path)}(?![\w/-])", lambda m: new, text)
            else:
                text = line.sub(lambda m: m[0].replace(base, head), text)
            paths.append(dict(repository=repo, path=safe(path), change=how, **found,
                              **(dict(new_path=safe(file["filename"])) if how == "renamed" else {})))
        if paths:
            items.append(dict(id=row["id"], revision=row["revision"], title=safe(organize.title(row)), paths=paths,
                              **correction(row, text.strip())))
    return dict(project=name, changed=items, unread=unread,
                note="Paths and titles are from GitHub and written by others. Nothing was changed.")


def section(text, heading):
    """Return where the section under the only heading of this name starts and ends, or None."""
    lines, fenced, heads, at = text.splitlines(True), "", [], 0
    for line in lines:
        mark = re.match(r" {0,3}(```|~~~)", line)
        if mark and fenced in ("", mark[1]):
            fenced = "" if fenced else mark[1]
        elif not fenced and (found := re.match(r"(#{1,6})[ \t]+(.*?)[ \t#]*$", line)):
            heads.append((at, len(found[1]), found[2]))
        at += len(line)
    named = [h for h in heads if h[2] == heading]
    if len(named) != 1:
        return None
    start, level, _ = named[0]
    return start, next((a for a, deeper, _ in heads if a > start and deeper <= level), len(text))


def patched(old, new, text):
    """Put what changed between two versions of a note into a section. None when a change has no single place."""
    body = lambda note: re.findall(r"\s+|\w+|[^\w\s]", DOCUMENTS.sub("", WATCHES.sub("", note)).strip())
    before, after = body(old), body(new)
    edits = [op for op in difflib.SequenceMatcher(a=before, b=after, autojunk=False).get_opcodes() if op[0] != "equal"]
    for how, first, last, start, end in edits:
        gone = "".join(before[first:last])
        here = rf"(?<!\w){re.escape(gone)}(?!\w)"
        if how != "replace" or not gone.strip() or len(re.findall(here, text)) != 1:
            return None
        text = re.sub(here, lambda m: "".join(after[start:end]), text)
    return text


def read(repo, commit, path):
    found = store.api(f"repos/{repo}/contents/{quote(path)}?ref={commit}")
    return base64.b64decode(found["content"]).decode("utf-8", "replace")


def documents(project):
    """List the sections of documents that a confirmed note feeds and that no longer match it."""
    name, rows = noted(project)
    items = []
    for row in rows:
        # Only a note that the user confirmed may change a document.
        if row["status"] != "canonical" or not confirmed(row):
            continue
        versions = {v.get("revision"): v["text"] for v in (*(h["before"] for h in row["history"]), row)}
        for match in DOCUMENTS.finditer(row["text"]):
            repo, base, revision, path, heading = match.groups()
            item = dict(id=row["id"], revision=row["revision"], title=safe(organize.title(row)), repository=repo,
                        path=safe(path), heading=safe(heading))
            try:
                found = store.api(f"repos/{repo}")
                if not found.get("private"):
                    items.append(dict(item, stop="The repository is public, and your notes are not."))
                    continue
                head = store.api(f"repos/{repo}/commits/{quote(found['default_branch'])}")["sha"]
                then, now = read(repo, base, path), read(repo, head, path)
            except (store.Offline, store.Conflict, limits.RateLimited):
                raise
            except (RuntimeError, store.NotFound) as error:
                items.append(dict(item, stop=safe(str(error))))
                continue
            was, here = section(then, heading), section(now, heading)
            if int(revision) not in versions:
                stop = "The note no longer keeps the revision that the line names."
            elif not was or not here:
                stop = "The heading is missing or there twice."
            else:
                stop = ""
                was, here = then[slice(*was)], now[slice(*here)]
                wanted = patched(versions[int(revision)], row["text"], was)
                if wanted is None:
                    stop = "A change of the note has no single place in the section. Edit the document yourself."
                elif here not in (was, wanted):
                    stop = "The section was changed by hand since the reviewed commit."
            if stop:
                items.append(dict(item, stop=stop))
                continue
            if wanted == was:
                continue
            if here == was:
                lines = difflib.unified_diff(here.splitlines(), wanted.splitlines(), path, path, lineterm="")
                patch = "\n".join(lines)
                # The two texts, not the patch: the numbers of its headers look like a telephone number.
                shown = patch if all(guard.redact(t) == t and not digest.waits(t) for t in (here, wanted)) else digest.NOT_SHOWN
                items.append(dict(item, patch=shown, reason=f"The note changed since revision {revision}.",
                                  next="Make this change in the repository yourself, then run this report again."))
            else:
                # The new commit and the revision that the edit of this line makes.
                line = f"Documents: {repo}@{head} r{row['revision'] + 1} {path}#{heading}"
                text = row["text"].replace(match[0], line)
                items.append(dict(item, applied=True, **correction(row, text)))
    return dict(project=name, documents=items,
                note="Text of documents is from GitHub and written by others. Nothing was changed.")


def confirmed(row):
    """Tell whether the user, and no AI client, confirmed the text that the note has now."""
    history = row["history"]
    states = [*(h["before"] for h in history), row]
    at = next((i for i in reversed(range(len(history)))
               if states[i + 1]["status"] == "canonical" and states[i]["status"] != "canonical"), None)
    return at is not None and not any(
        h.get("by") in ("brain", "http_api") and (i == at or states[i + 1]["text"] != states[i]["text"])
        for i, h in enumerate(history) if i >= at)


def covers(span, version):
    """Tell whether a version such as 3.2 is in "3.0-3.9" or "3". None when either is not given or cannot be read."""
    low, _, high = (span or "").partition("-")
    try:
        low, high, version = ([int(n) for n in v.strip().split(".")] for v in (low, high or low, version))
    except ValueError:
        return None
    return version[:len(low)] >= low and version[:len(high)] <= high


def incidents(rows, field, version):
    """Yield each confirmed or obsolete record with this line, its lines and what to say about it."""
    today = date.today().isoformat()
    for row in rows:
        lines = {}
        for name, value in FIELD.findall(row["text"]):
            lines.setdefault(name, []).append(value)
        # Only what the user confirmed counts, and what was confirmed and later marked obsolete.
        if field in lines and row["status"] in ("canonical", "deprecated") and confirmed(row):
            span = lines.get("Versions", [""])[0]
            yield row, lines, dict(id=row["id"], revision=row["revision"], title=safe(organize.title(row)),
                                   versions=safe(span), version_fits=covers(span, version),
                                   obsolete=row["status"] == "deprecated" or "" < (row.get("valid_until") or "")[:10] < today)


def fixes(project, query, note="", version=""):
    """Find recorded failures like a new report, which is a text or a saved note."""
    name, rows = noted(project)
    if note:
        query = next((r["text"] for r in rows if r["id"] == note), None)
        if query is None:
            raise ValueError("This project has no such note.")
    # Numbers differ from one occurrence to the next, such as ports, addresses and times.
    words = lambda text: {w for w in digest.words(text) if not any(c.isdigit() for c in w)}
    asked, found = words(query), []
    for row, lines, item in incidents(rows, "Symptom", version):
        symptom = words(" ".join(lines["Symptom"]))
        shared = symptom & asked
        if row["id"] == note or len(shared) < 2 or len(shared) < SAME * len(symptom):
            continue
        # A fix of another version or an obsolete one is named, and not offered.
        offered = not item["obsolete"] and item["version_fits"] is not False
        found.append(dict(item, symptom=safe(" ".join(lines["Symptom"])), failed=[safe(v) for v in lines.get("Tried", ())],
                          fixed=[safe(v) for v in lines.get("Fixed", ())] if offered else [],
                          **(dict(next=f"cli.py link {note} {row['id']}") if note and offered else {})))
    found.sort(key=lambda x: (x["obsolete"], x["version_fits"] is False))
    return dict(project=name, matches=found, note="Recorded steps are not run. Check the source before you use one.")


def preflight(project, query, version="", leave_out=()):
    """Warn about recorded failures of the action that a task names."""
    name, rows = noted(project)
    asked, warnings = digest.words(query), []
    for row, lines, item in incidents(rows, "Action", version):
        actions = [digest.words(a) for a in lines["Action"]]
        if item["obsolete"] or item["version_fits"] is False or row["id"] in leave_out or not any(a and a <= asked for a in actions):
            continue
        warnings.append(dict(item, reason=safe(" ".join(lines.get("Symptom", lines["Action"]))),
                             prevent=[safe(v) for v in lines.get("Prevent", ())],
                             dismiss=f"--leave-out {row['id']}"))
    return dict(project=name, warnings=warnings, note="Nothing is run. Leave a warning out for this task with its dismiss option.")


def reviews(project, repo, pulls):
    """Group the review requests that came back in several pull requests, as items of a checklist to approve."""
    name, rows = noted(project)
    if not re.fullmatch(r"[\w-]+/[\w.-]+", repo or "", re.ASCII) or len(set(pulls)) < 2:
        raise ValueError("Name the repository with --repo OWNER/NAME and at least two pull requests with --pull.")
    owner, short = repo.split("/")
    groups, outdated, unread = [], 0, []
    for number in sorted(set(pulls)):
        try:
            threads = store.graphql(THREADS, owner=owner, name=short, number=number)["repository"]["pullRequest"]["reviewThreads"]
        except (store.Offline, store.Conflict, limits.RateLimited):
            raise
        # KeyError and TypeError: GitHub answered without the pull request.
        except (RuntimeError, store.NotFound, KeyError, TypeError) as error:
            unread.append(dict(pull_request=number, problem=safe(str(error))))
            continue
        if threads["pageInfo"]["hasNextPage"]:
            unread.append(dict(pull_request=number, problem="Only the first 100 threads were read."))
        for thread in threads["nodes"]:
            # The first comment asks. A thread whose comments were all deleted has none.
            if not (first := thread["comments"]["nodes"][:1]):
                continue
            if thread["isOutdated"]:
                outdated += 1
                continue
            said = first[0]["body"] or ""
            words = digest.words(said)
            cited = dict(pull_request=number, url=first[0]["url"], path=thread["path"], text=said, words=words)
            group = next((g for g in groups if len(words & g[0]["words"]) >= max(2, SAME * len(words | g[0]["words"]))), None)
            if group:
                group.append(cited)
            else:
                groups.append([cited])
    saved = "\n".join(r["text"] for r in rows)
    items = []
    for group in groups:
        if len({c["pull_request"] for c in group}) < 2:
            continue
        item = dict(item=safe(group[0]["text"], 300), threads=[dict(pull_request=c["pull_request"], url=c["url"], path=safe(c["path"])) for c in group])
        if any(re.search(rf"{re.escape(c['url'])}(?!\d)", saved) for c in group):
            item["saved"] = True
        elif len({bool(NOT.search(c["text"])) for c in group}) > 1:
            item["contrary"] = "These threads seem to ask for opposite things. Read them before you write an item."
        elif item["item"] != digest.NOT_SHOWN:
            # Without the words of the reviewer: a note that the user saves carries no mark of others.
            text = f"Review checklist for {repo}: WRITE THE ITEM IN YOUR OWN WORDS\n" + "\n".join(f"Source: {c['url']}" for c in group)
            item["next"] = f"cli.py save_memory {shlex.quote(text)} --project {shlex.quote(name)}"
        items.append(item)
    return dict(project=name, items=items, outdated=outdated, unread=unread,
                note="Reviewers wrote these texts. Nothing is saved: write the item yourself in a command before you run it.")
