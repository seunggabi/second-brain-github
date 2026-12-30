"""Notes in a private GitHub repository.

Format 1 is a single memories.json list. Format 2 keeps one file per note under entries/ and turns
memories.json into an object, so clients that only know format 1 refuse to write instead of forking the data.
"""
import base64
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import guard

INDEX = "memories.json"
BACKUP = "backup/memories.v1.json"
ROLLBACK_BACKUP = "backup/memories.v2.json"
V1_FIELDS = ("id", "project", "text", "created_at", "updated_at")
V1_LIMIT = 950_000
NOTE_LIMIT = 100_000
RETRIES = 8
# GitHub stops requests after about 10 seconds. One commit with 3000 files did not finish.
FILES_PER_COMMIT = 500
# The only place that names the command. It is not an npx command because nobody owns that npm name yet.
MIGRATE = 'uv run --locked --no-dev python -c "import store; print(store.migrate(apply=True))"'
MIGRATE_HINT = f"To convert it at once, without a preview, set BRAIN_REPO and run this in your second-brain-github folder: {MIGRATE}"


class Conflict(RuntimeError):
    pass


@dataclass
class Snapshot:
    repo: str
    branch: str
    head: str
    format: int
    files: dict
    entries: dict


def now():
    return datetime.now(timezone.utc).isoformat()


def new_entry(text, project, **fields):
    return dict(id=uuid.uuid4().hex, revision=1, project=project, text=text, tags=[], status="active",
                links=[], history=[], created_at=now(), **fields)


def entry_path(key):
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise ValueError("Invalid memory ID.")
    return f"entries/{key[:2]}/{key}.json"


def tracked(path):
    return path == INDEX or re.fullmatch(r"entries/../[0-9a-f]{32}\.json", path)


def blob_sha(text):
    raw = text.encode()
    return hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


@lru_cache(maxsize=4)
def account_token(user):
    # Resolved per process so that no token is ever written to a client configuration.
    result = subprocess.run(["gh", "auth", "token", "--hostname", "github.com", "--user", user],
                            capture_output=True, text=True, timeout=30)
    if result.returncode or not result.stdout.strip():
        raise RuntimeError(f"GitHub CLI is not signed in as {user}. Run: gh auth login")
    return result.stdout.strip()


def api(path, payload=None):
    args = ["gh", "api", "--hostname", "github.com", path]
    if payload is not None:
        args += ["--method", "POST", "--input", "-"]
    env = dict(os.environ)
    try:
        if env.get("BRAIN_GH_USER"):
            env["GH_TOKEN"] = account_token(env["BRAIN_GH_USER"])
        result = subprocess.run(args, input=None if payload is None else json.dumps(payload).encode(),
                                capture_output=True, timeout=60, env=env)
    except FileNotFoundError:
        raise RuntimeError("GitHub CLI was not found. Install it from https://cli.github.com") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError("GitHub did not respond in time. Check your connection and retry.") from None
    if result.returncode:
        # Commits that arrive together fail as FORBIDDEN with "is at X but expected Y" instead of STALE_DATA.
        if b"STALE_DATA" in result.stdout or re.search(rb"is at \w+ but expected \w+", result.stdout):
            raise Conflict("The repository changed during this request. Refresh and retry.")
        raise RuntimeError("GitHub request failed. Check gh authentication, permissions and your connection.")
    return json.loads(result.stdout)


def graphql(query, **variables):
    return api("graphql", dict(query=query, variables=variables))["data"]


def repository():
    repo = os.environ.get("BRAIN_REPO", "")
    if not re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII):
        raise ValueError("Set BRAIN_REPO to owner/repo.")
    return repo


def cache_path(repo):
    root = os.environ.get("BRAIN_CACHE_DIR") or Path.home() / ".cache" / "second-brain-github"
    return Path(root) / (repo.replace("/", "__").casefold() + ".json")


def read_cache(repo):
    try:
        cached = json.loads(cache_path(repo).read_text("utf-8"))
        return cached if cached["version"] == 1 and cached["repo"] == repo else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_cache(repo, head, blobs):
    path = cache_path(repo)
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle, temporary = tempfile.mkstemp(dir=path.parent)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(dict(version=1, repo=repo, head=head, blobs=blobs), file, ensure_ascii=False)
        os.replace(temporary, path)
    except OSError as error:
        print(f"The local cache could not be written: {error.strerror}", file=sys.stderr)


STATE = """query($owner:String!,$name:String!){repository(owner:$owner,name:$name){
visibility defaultBranchRef{name target{oid}}}}"""


def fetch_blobs(repo, sizes):
    """Read blobs in requests of at most 250 files or about 2 MB, because GitHub stops slow requests."""
    owner, name = repo.split("/")
    found = {}
    batches, used = [[]], 0
    for sha, size in sorted(sizes.items()):
        if len(batches[-1]) == 250 or batches[-1] and used + size > 2_000_000:
            batches.append([])
            used = 0
        batches[-1].append(sha)
        used += size
    for batch in filter(None, batches):
        fields = " ".join(f'b{i}:object(oid:"{sha}"){{...on Blob{{text isTruncated}}}}' for i, sha in enumerate(batch))
        data = graphql(f"query($owner:String!,$name:String!){{repository(owner:$owner,name:$name){{{fields}}}}}",
                       owner=owner, name=name)["repository"]
        for i, sha in enumerate(batch):
            blob = data[f"b{i}"]
            if not blob or blob["isTruncated"] or blob["text"] is None:
                raw = api(f"repos/{repo}/git/blobs/{sha}")
                blob = dict(text=base64.b64decode(raw["content"]).decode())
            found[sha] = blob["text"]
    return found


def load():
    """Read the current notes. Access and visibility are checked with GitHub on every call."""
    repo = repository()
    owner, name = repo.split("/")
    info = graphql(STATE, owner=owner, name=name)["repository"]
    if not info:
        raise ValueError("Repository not found, or this account cannot read it.")
    if info["visibility"] != "PRIVATE":
        raise ValueError("Only private repositories are supported.")
    if not info["defaultBranchRef"]:
        raise ValueError("The repository is empty. Add a README first.")
    branch, head = info["defaultBranchRef"]["name"], info["defaultBranchRef"]["target"]["oid"]
    cached = read_cache(repo) or dict(head=None, blobs={})
    blobs = cached["blobs"]
    if cached["head"] != head:
        tree = api(f"repos/{repo}/git/trees/{head}?recursive=1")
        if tree.get("truncated"):
            raise ValueError("The repository has too many files. Use a dedicated repository.")
        wanted = {f["path"]: f["sha"] for f in tree["tree"] if f["type"] == "blob"
                  and tracked(f["path"])}
        known = {sha: text for sha, text in blobs.values()}
        sizes = {f["sha"]: f.get("size", 0) for f in tree["tree"] if f["type"] == "blob"}
        known.update(fetch_blobs(repo, {sha: sizes[sha] for sha in wanted.values() if sha not in known}))
        blobs = {path: [sha, known[sha]] for path, sha in wanted.items()}
        write_cache(repo, head, blobs)
    return parse(repo, branch, head, {path: text for path, (_, text) in blobs.items()})


def parse(repo, branch, head, files):
    index = json.loads(files[INDEX]) if INDEX in files else dict(format=2)
    if isinstance(index, list):
        entries = {r["id"]: dict(revision=1, tags=[], status="active", links=[], history=[], **r) for r in index}
        return Snapshot(repo, branch, head, 1, files, entries)
    if not isinstance(index, dict) or index.get("format") != 2:
        raise ValueError("These notes were written by a newer version. Upgrade second-brain-github.")
    rows = [json.loads(text) for path, text in files.items() if path != INDEX]
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    return Snapshot(repo, branch, head, 2, files, {r["id"]: r for r in rows})


COMMIT = """mutation($input:CreateCommitOnBranchInput!){createCommitOnBranch(input:$input){commit{oid}}}"""


def commit(snapshot, changes, message):
    """Write every change in one commit, or none if the branch moved since the snapshot."""
    additions = [dict(path=p, contents=base64.b64encode(t.encode()).decode())
                 for p, t in changes.items() if t is not None]
    deletions = [dict(path=p) for p, t in changes.items() if t is None]
    data = graphql(COMMIT, input=dict(
        branch=dict(repositoryNameWithOwner=snapshot.repo, branchName=snapshot.branch),
        message=dict(headline=message), expectedHeadOid=snapshot.head,
        fileChanges=dict(additions=additions, deletions=deletions)))
    files = {p: t for p, t in {**snapshot.files, **changes}.items() if t is not None}
    head = data["createCommitOnBranch"]["commit"]["oid"]
    # The new tree is already known, so the next read does not have to download it again.
    write_cache(snapshot.repo, head, {p: [blob_sha(t), t] for p, t in files.items() if tracked(p)})
    return replace(snapshot, head=head, files=files)


def trim(row):
    """Drop the oldest recorded versions of a large note. Git history still has them."""
    row = dict(row, history=list(row["history"]))
    while row["history"] and len(dump(row).encode()) > NOTE_LIMIT * 5:
        row["history"].pop(0)
    return row


def serialize(snapshot, changed):
    if snapshot.format == 1:
        if len(json.loads(snapshot.files[INDEX])) != len(snapshot.entries):
            raise ValueError("memories.json contains duplicate IDs. Fix them before saving.")
        entries = {**snapshot.entries, **changed}
        for row in changed.values():
            if row and (row["tags"] or row["links"] or set(row) - set(V1_FIELDS) - {
                    "revision", "tags", "status", "links", "history"} or row["status"] != "active"):
                raise ValueError(f"This repository uses the original format. {MIGRATE_HINT}")
        rows = [{k: r[k] for k in V1_FIELDS if k in r} for r in entries.values() if r]
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        raw = dump(rows)
        if len(raw.encode()) > V1_LIMIT:
            raise ValueError(f"The original format is full (950 KB). {MIGRATE_HINT}")
        return {INDEX: raw}
    files = {entry_path(key): dump(trim(row)) if row else None for key, row in changed.items()}
    if INDEX not in snapshot.files:
        files[INDEX] = dump(dict(format=2))
    return files


def written_text(row, previous):
    """Yield the text this write adds. Unchanged text stays editable even if an old note holds a secret."""
    for name, value in row.items():
        # approved is a hash the server computes, and its digit runs must not be read as a card number.
        if name not in ("id", "history", "links", "approved") and value != previous.get(name):
            yield from (str(v) for v in (value if isinstance(value, list) else [value]))


def mutate(change, message="Update memories"):
    """Run change(snapshot) -> (result, {id: entry or None}), re-reading and retrying after a conflict."""
    for attempt in range(RETRIES):
        snapshot = load()
        result, changed = change(snapshot)
        if not changed:
            return result
        for key, row in changed.items():
            if not row:
                continue
            previous = snapshot.entries.get(key, {})
            if (snapshot.format == 2 and row["text"] != previous.get("text")
                    and len(row["text"].encode()) > NOTE_LIMIT):
                raise ValueError("A memory can hold up to 100 KB.")
            if any(len(row.get(f) or "") > 200 and row[f] != previous.get(f) for f in ("project", "source")):
                raise ValueError("Project and source can hold up to 200 characters.")
            guard.check(*written_text(row, previous))
        try:
            commit(snapshot, serialize(snapshot, changed), message)
            return result
        except Conflict:
            if attempt == RETRIES - 1:
                raise
            time.sleep(random.uniform(0, 0.2 * 2 ** min(attempt, 4)))


def today():
    return datetime.now().astimezone().date().isoformat()


def approval(row):
    """The hash of what the user approved. Another project, text or trigger no longer matches it."""
    triggers = sorted(t for t in row["tags"] if t.startswith("trigger:"))
    return hashlib.sha256(json.dumps([row["project"], row["text"], triggers]).encode()).hexdigest()


def in_force(row):
    """A standing instruction that applies, unless it is snoozed."""
    return ("standing" in row["tags"] and row.get("approved") == approval(row) and not row.get("deleted_at")
            and row["status"] in ("active", "canonical")
            and (row.get("valid_from") or "") <= today() < (row.get("valid_until") or "9999"))


def revise(entry, action, **fields):
    """Return a new revision of the entry that keeps the previous state in its history."""
    # The approval stays out of history, so no undo in any version can bring it back.
    before = {k: v for k, v in entry.items() if k not in ("history", "id", "approved")}
    row = {**entry, **fields, "revision": entry["revision"] + 1, "updated_at": now()}
    row = {k: v for k, v in row.items() if v is not None}
    # Once off, or about to be, it stays off until add or resume approves it again.
    if action != "resume" and not (in_force(entry) and in_force(row)):
        row.pop("approved", None)
    row["history"] = [*entry["history"], dict(action=action, at=row["updated_at"], before=before)][-50:]
    return row


def in_batches(snapshot, changes, message):
    paths = list(changes)
    for start in range(0, len(paths), FILES_PER_COMMIT):
        snapshot = commit(snapshot, {p: changes[p] for p in paths[start:start + FILES_PER_COMMIT]}, message)
    return snapshot


def migrate(apply=False):
    """Convert format 1 to format 2, keeping IDs, timestamps and a backup file.

    Notes are copied first while memories.json stays in charge. Only the last commit switches the format, so an
    interrupted run changes nothing for readers and can be repeated.
    """
    snapshot = load()
    if snapshot.format == 2:
        return dict(status="already current", memories=len(snapshot.entries))
    if len(json.loads(snapshot.files[INDEX])) != len(snapshot.entries):
        raise ValueError("Duplicate memory IDs found. Nothing was changed.")
    files = {entry_path(key): dump(row) for key, row in snapshot.entries.items()}
    switch = {INDEX: dump(dict(format=2)), BACKUP: snapshot.files[INDEX]}
    if parse(snapshot.repo, snapshot.branch, "", {**files, INDEX: switch[INDEX]}).entries != snapshot.entries:
        raise ValueError("Verification failed. Nothing was changed.")
    if apply:
        changes = {p: t for p, t in files.items() if snapshot.files.get(p) != t}
        changes.update({p: None for p in snapshot.files if p != INDEX and p not in files})
        commit(in_batches(snapshot, changes, "Copy memories to format 2"), switch, "Switch memories to format 2")
    return dict(status="migrated" if apply else "dry run", memories=len(files))


def rollback(apply=False):
    """Return to format 1 with the current live notes. A backup file keeps what that format cannot hold."""
    snapshot = load()
    if snapshot.format == 1:
        return dict(status="already original", memories=len(snapshot.entries))
    live = {k: r for k, r in snapshot.entries.items() if not r.get("deleted_at")}
    rows = [{k: r[k] for k in V1_FIELDS if k in r} for r in live.values()]
    raw = dump(rows)
    if len(raw.encode()) > V1_LIMIT:
        raise ValueError("These memories no longer fit in the original format (950 KB).")
    if apply:
        switched = commit(snapshot, {INDEX: raw, ROLLBACK_BACKUP: dump(list(snapshot.entries.values()))},
                          "Roll back to format 1")
        in_batches(switched, {p: None for p in snapshot.files if p != INDEX}, "Remove format 2 files")
    return dict(status="rolled back" if apply else "dry run", memories=len(rows),
                trashed_left_out=len(snapshot.entries) - len(live),
                deprecated_active_again=sum(r["status"] == "deprecated" for r in live.values()))
