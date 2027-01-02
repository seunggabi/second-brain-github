"""Standing instructions of one project that chosen other projects get too. Only those: never a note, never access to anything."""
import json

import brain
import decisions
import excluded
import hook
import store


def path():
    return hook.home() / "instruction-sets.json"


def stored():
    """Return {subscriber: [dict(name=, ids=)]}. A file that cannot be read is no file without subscriptions."""
    try:
        data = json.loads(path().read_text("utf-8"))
        if not isinstance(data, dict) or not all(isinstance(v, list) and all(
                isinstance(i, dict) and isinstance(i.get("name"), str) and isinstance(i.get("ids"), list) for i in v) for v in data.values()):
            raise ValueError
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        raise ValueError("instruction-sets.json cannot be read, so nobody knows which projects share instructions. Correct or delete it.") from None
    return data


def source_of(snapshot, item):
    """Return the project of the instructions that were subscribed to, or "" when they are gone or apart.

    By their IDs and not by the name, so that a rename is followed and a new project with the old name gets no subscriber.
    """
    # Only while still approved: a client that moves one to another project takes its approval, so nothing follows it there.
    names = {r["project"] for k in item["ids"] if (r := snapshot.entries.get(k)) and not r.get("deleted_at") and store.in_force(r)}
    return names.pop() if len(names) == 1 else ""


def renamed(old, new):
    """Keep the subscriptions of a project under its new name, after a rename on this computer."""
    if not path().exists():
        return
    with store.locked(path()):
        data = stored()
        if items := data.pop(old, None):
            data[new] = [*data.get(new, []), *items]
            store.write_file(path(), json.dumps(data, ensure_ascii=False).encode())


def sources_of(snapshot, project):
    """Return the projects whose instructions this one gets, in the order of the subscriptions, by their names of today."""
    found = []
    for subscriber, sources in stored().items():
        if brain.named_project(snapshot, subscriber) == project:
            found += [source_of(snapshot, item) for item in sources]
    return [n for n in dict.fromkeys(found) if n not in ("", project)]


def shared(snapshot, project):
    """Yield (source, its notes) for each source that may be read now."""
    sources = sources_of(snapshot, project) if project else []
    if not sources:
        return
    about, rows = brain.about_projects(snapshot), brain.live(snapshot)
    for source in sources:
        # An exclusion or the archive counts at once, also after the subscription.
        if not about.get(source, {}).get("archived") and not decisions.left_out(snapshot, [source]):
            yield source, [r for r in rows if "standing" in r["tags"] and r["project"] == source and not store.from_others(r)
                           and not decisions.left_out(snapshot, brain.projects_of(r))]


def anchors(snapshot, project):
    return [r["id"] for r in brain.live(snapshot) if "standing" in r["tags"] and r["project"] == project and store.in_force(r)]


def command(project, source, stop, agree):
    """Show which instructions a project gets and in which order, or change what it subscribes to after a yes."""
    snapshot = store.load()
    if not project.strip():
        raise ValueError("Enter a project.")
    project = brain.named_project(snapshot, project.strip())
    source = source and brain.named_project(snapshot, source.strip())
    if decisions.left_out(snapshot, [n for n in (project, source) if n]):
        raise ValueError("Your hook settings leave out this project.")

    def order(names):
        own = [(project, [r for r in brain.live(snapshot) if "standing" in r["tags"] and r["project"] == project])]
        others = [(n, rows) for n, rows in shared(snapshot, project) if n in names]
        added = [(n, [r for r in brain.live(snapshot) if "standing" in r["tags"] and r["project"] == n and not store.from_others(r)])
                 for n in names if n not in dict(others)]
        return [dict(store.mark(row), source=name, id=row["id"], text=row["text"])
                for name, rows in [*own, *others, *added] for row, _, _, reason in decisions.judge(rows, name, "")
                # One with triggers comes up only for a request that has one.
                if reason in (None, "no_match") and not brain.digests.is_held(row)]

    names = sources_of(snapshot, project)
    if not source:
        return dict(project=project, subscribes=names, order=order(names))
    if store.WRITER.get() == store.CLIENT:
        raise ValueError("Only the user can share instructions between projects, on the command line.")
    if stop:
        if source not in names:
            raise ValueError("This project has no such subscription.")
        after = [n for n in names if n != source]
    else:
        seen, waiting = set(), [source]
        while waiting:
            name = waiting.pop()
            if name == project:
                raise ValueError("That would be a circle: the other project gets the instructions of this one already, or it is the same.")
            if name not in seen:
                seen.add(name)
                waiting += sources_of(snapshot, name)
        if not anchors(snapshot, source):
            raise ValueError("That project has no approved standing instruction.")
        after = list(dict.fromkeys([*names, source]))
    preview = dict(project=project, subscribes=after, order=order(after))
    if not agree(preview, "Change which instructions this project gets?"):
        return dict(preview, applied=False)
    with store.locked(path()):
        data = {k: v for k, v in stored().items() if brain.named_project(snapshot, k) != project}
        if after:
            data[project] = [dict(name=n, ids=anchors(snapshot, n)) for n in after]
        store.write_file(path(), json.dumps(data, ensure_ascii=False).encode())
    return dict(preview, applied=True)
