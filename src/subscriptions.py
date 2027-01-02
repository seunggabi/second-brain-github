"""Standing instructions of one project that chosen other projects get too. Only those: never a note, never access to anything."""
import json

import brain
import decisions
import excluded
import hook
import store


STOPPED = "Their instructions are no longer where you chose them. Subscribe again, or end it with --stop."


def path():
    return hook.home() / "instruction-sets.json"


def stored():
    """Return {subscriber: [dict(name=, ids=)]}, with the names that the person chose. A file that cannot be read is no file without subscriptions."""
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
    """Return the name that the person chose, or "" when no approved instruction of the subscription is in that project now.

    A note that a client moved never takes the subscriber with it to another project.
    """
    rows = (snapshot.entries.get(k) for k in item["ids"])
    here = any(r and not r.get("deleted_at") and store.in_force(r) and r["project"] == item["name"] for r in rows)
    return item["name"] if here else ""


def renamed(old, new):
    """Follow a rename by the person, of a subscriber or of a source. A rename by a client changes nothing here."""
    if store.WRITER.get() != store.USER or old == new or not path().exists():
        return
    with store.locked(path()):
        data = stored()
        if not any(old == k or any(old == i["name"] for i in v) for k, v in data.items()):
            return
        if items := data.pop(old, None):
            data[new] = [*data.get(new, []), *items]
        for items in data.values():
            for item in items:
                if item["name"] == old:
                    item["name"] = new
        store.write_file(path(), json.dumps(data, ensure_ascii=False).encode())


def sources_of(snapshot, project):
    """Return the projects whose instructions this one gets, in the order of the subscriptions."""
    found = [source_of(snapshot, item) for item in stored().get(project, [])]
    return [n for n in dict.fromkeys(found) if n not in ("", project)]


def stopped(snapshot, project):
    """Return the chosen projects that give nothing, so that the person hears of it."""
    return [i["name"] for i in stored().get(project, []) if not source_of(snapshot, i)
            and not decisions.left_out(snapshot, [i["name"]])]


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
        gone = stopped(snapshot, project)
        return dict(project=project, subscribes=names, order=order(names), **(dict(stopped=gone, stopped_why=STOPPED) if gone else {}))
    if store.WRITER.get() == store.CLIENT:
        raise ValueError("Only the user can share instructions between projects, on the command line.")
    if stop:
        if source not in [i["name"] for i in stored().get(project, [])]:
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
        data = stored()
        # One that gives nothing now is kept until the person ends it, so that it is still said.
        kept = [i for i in data.pop(project, []) if i["name"] != source]
        if not stop:
            kept.append(dict(name=source, ids=anchors(snapshot, source)))
        if kept:
            data[project] = kept
        store.write_file(path(), json.dumps(data, ensure_ascii=False).encode())
    return dict(preview, applied=True)
