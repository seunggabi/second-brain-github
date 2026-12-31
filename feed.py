"""Tell a registered local tool which notes of its projects changed. Events hold IDs, never note text."""
import functools
import hashlib
import json
import re
import secrets
from pathlib import Path

import brain
import store

BATCH = 100


def state_path(name):
    if not re.fullmatch(r"[a-z0-9-]{1,40}", name):
        raise ValueError("A consumer name has only a-z, 0-9 and hyphens.")
    copy = store.cache_path(store.repository())
    return copy.parent / "feed" / f"{copy.stem}--{name}.json"


def load(name):
    path = state_path(name)
    if not path.exists():
        raise ValueError(f"{name} is not registered. Run: cli.py feed add {name} --project PROJECT")
    try:
        data = json.loads(path.read_text())
        if {"repository", "projects", "seen", "cursor", "pending"} <= set(data) and data["repository"] == store.repository():
            return data
    except (ValueError, TypeError, RecursionError):
        pass
    raise ValueError(f"{path} is damaged or belongs to another repository. Run: cli.py feed remove {name}, then add it again.")


def save(name, state):
    path = state_path(name)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state))
    temporary.chmod(0o600)
    temporary.replace(path)


def current(projects):
    """Return ({ID: [revision, projects]}, the IDs of which nobody can tell now whether the tool may know them)."""
    # hook imports brain, and brain must be able to import without it.
    import hook

    names, folders, mapped, _ = hook.settings()
    closed = names | {hook.folded(Path(folder).name) for folder in folders} | {
        hook.folded(name) for path, name in mapped.items() if any(Path(path).is_relative_to(f) for f in folders)}
    snapshot = store.load()
    rows = sorted(brain.live(snapshot), key=lambda row: (row.get("updated_at") or row.get("created_at", ""), row["id"]))
    about = brain.about_projects(snapshot)

    unknown, found, unsure = set(), {}, set()
    with hook.read_once():
        for name in {p for own in map(brain.projects_of, rows) if not set(projects).isdisjoint(own) for p in own} - set(projects):
            try:
                if hook.left_out(name, about):
                    closed.add(hook.folded(name))
            except PermissionError:
                unknown.add(name)
    for row in rows:
        own = brain.projects_of(row)
        inside = [name for name in own if name in projects]
        # A note that also belongs to an excluded project stays unannounced for a tool that was not given that project.
        if inside and not any(hook.folded(name) in closed for name in own if name not in projects):
            if unknown.isdisjoint(own):
                found[row["id"]] = [row.get("revision", 1), inside]
            else:
                unsure.add(row["id"])
    return found, unsure


def alone(function):
    """A removal or a smaller scope must not be undone by a read that started before it."""
    @functools.wraps(function)
    def run(name, *args, **kwargs):
        with store.locked(state_path(name)):
            return function(name, *args, **kwargs)
    return run


@alone
def add(name, projects):
    """Register a consumer, or change its projects. Events start from now; a dropped project sends none."""
    projects = sorted({store.composed(project) for project in projects})
    path = state_path(name)
    old = load(name) if path.exists() else dict(projects=[], seen={})
    now, added = current(projects)[0], set(projects) - set(old["projects"])
    # What was pending stays pending. Only notes that the tool could not see before start without an event.
    # A note that is still visible keeps its old revision, also when it moved, so that its change is reported.
    seen = {key: [revision, inside] for key, (revision, before) in {
        **{key: [0, value[1]] for key, value in old.get("told", {}).items()}, **old["seen"]}.items()
            if (inside := now[key][1] if key in now else [p for p in before if p in projects])}
    seen.update((key, value) for key, value in now.items() if key not in seen and set(value[1]) <= added)
    save(name, dict(repository=store.repository(), projects=projects, seen=seen, cursor="", pending=None,
                    round=secrets.token_hex(4)))
    return dict(consumer=name, projects=projects)


@alone
def remove(name):
    state_path(name).unlink(missing_ok=True)
    return dict(consumer=name, removed=True)


@alone
def read(name, after=""):
    """Return the next changes. Passing the cursor of a batch with after confirms that batch."""
    state = load(name)
    if state["pending"] and after == state["pending"]["cursor"]:
        state.update(seen=state["pending"]["seen"], cursor=after, pending=None, told={}, round=secrets.token_hex(4))
    elif after and after != state["cursor"]:
        raise ValueError("Unknown cursor. Read without --after to get the unconfirmed changes again.")
    seen, (now, unsure) = state["seen"], current(state["projects"])
    changes = [(key, value, "changed" if key in seen else "created") for key, value in now.items() if seen.get(key) != value]
    # A note that was sent but never confirmed must still be reported when it goes.
    told = state.get("told", {})
    known = {**told, **seen}
    changes += [(key, None, "removed") for key in known if key not in now and key not in unsure]
    events, reached = [], dict(seen)
    for key, value, kind in changes[:BATCH]:
        revision = value[0] if value else known[key][0]
        # The round keeps an ID apart from the same change later, and the same while it is delivered again.
        events.append(dict(id=f"{key}:{revision}:{kind}:{state.get('round', '')}", note=key, type=kind, revision=revision))
        if value:
            reached[key] = told[key] = value
        else:
            reached.pop(key, None)
    cursor = state["cursor"]
    if events:
        cursor = hashlib.sha256(json.dumps([cursor, reached], sort_keys=True).encode()).hexdigest()[:32]
        state["pending"], state["told"] = dict(cursor=cursor, seen=reached), told
    save(name, state)
    return dict(events=events, cursor=cursor, more=len(changes) > BATCH)
