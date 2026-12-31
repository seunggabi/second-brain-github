"""Tell a registered local tool which notes of its projects changed. Events hold IDs, never note text."""
import hashlib
import json
import re

import brain
import store

BATCH = 100


def state_path(name):
    if not re.fullmatch(r"[a-z0-9-]{1,40}", name):
        raise ValueError("A consumer name has only a-z, 0-9 and hyphens.")
    return store.cache_path(store.repository()).parent / "feed" / f"{name}.json"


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
    rows = sorted(brain.live(store.load()), key=lambda row: (row.get("updated_at") or row.get("created_at", ""), row["id"]))
    return {row["id"]: [row.get("revision", 1), row["project"]] for row in rows if row["project"] in projects}


def add(name, projects):
    """Register a consumer, or change its projects. Events start from now; a dropped project sends none."""
    projects = sorted({store.composed(project) for project in projects})
    path = state_path(name)
    old = load(name) if path.exists() else dict(projects=[], seen={})
    seen = {key: value for key, value in old["seen"].items() if value[1] in projects}
    now = current([project for project in projects if project not in old["projects"]])
    save(name, dict(repository=store.repository(), projects=projects, seen={**seen, **now}, cursor="", pending=None))
    return dict(consumer=name, projects=projects)


def remove(name):
    state_path(name).unlink(missing_ok=True)
    return dict(consumer=name, removed=True)


def read(name, after=""):
    """Return the next changes. Passing the cursor of a batch with after confirms that batch."""
    state = load(name)
    if state["pending"] and after == state["pending"]["cursor"]:
        state.update(seen=state["pending"]["seen"], cursor=after, pending=None)
    elif after and after != state["cursor"]:
        raise ValueError("Unknown cursor. Read without --after to get the unconfirmed changes again.")
    seen, now = state["seen"], current(state["projects"])
    changes = [(key, value, "changed" if key in seen else "created") for key, value in now.items() if seen.get(key) != value]
    changes += [(key, None, "removed") for key in seen if key not in now]
    events, reached = [], dict(seen)
    for key, value, kind in changes[:BATCH]:
        revision = value[0] if value else seen[key][0]
        events.append(dict(id=f"{key}:{revision}:{kind}", note=key, type=kind, revision=revision))
        if value:
            reached[key] = value
        else:
            del reached[key]
    cursor = state["cursor"]
    if events:
        cursor = hashlib.sha256(json.dumps([cursor, reached], sort_keys=True).encode()).hexdigest()[:32]
        state["pending"] = dict(cursor=cursor, seen=reached)
    save(name, state)
    return dict(events=events, cursor=cursor, more=len(changes) > BATCH)
