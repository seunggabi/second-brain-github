"""Tell the person once when a watched task changes so that the work that waits for it needs another look."""
import json

import brain
import organize
import store
import tasks

CHANGED = "1 watched task changed, and work depends on it. See cli.py watch."


def path():
    # Not .json, because each such file here counts as a copy of a repository.
    return store.cache_path(store.repository()).with_suffix(".watched")


def load():
    """Return {ID: what was known of it at the last review}. It holds no text of a note."""
    try:
        state = json.loads(path().read_text("utf-8"))
        if all(isinstance(v["open"], bool) and type(v["revision"]) is int and type(v["told"]) is int and v.keys() >= {"due", "due_time"}
               for v in state.values()):
            return state
    except FileNotFoundError:
        return {}
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        pass
    raise ValueError(f"{path()} is damaged. Move it away, then add the tasks again.")


def save(state):
    # Not store.write_file, which only prints an error: a review that was not saved must not look saved.
    path().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path().with_suffix(".watched-tmp")
    temporary.touch(0o600)
    temporary.write_text(json.dumps(state), "utf-8")
    temporary.replace(path())


def facts(row, told=0):
    return dict(revision=row["revision"], open=tasks.is_open(row), due=row.get("due"), due_time=row.get("due_time"), told=told)


def reasons(row, known):
    """Say what changed since the last review and matters to a task that waits. Another text, tag or link does not."""
    if row["revision"] == known["revision"] or not tasks.is_open(row):
        return []
    # It can have been done and reopened between two looks.
    between = [h["before"] for h in row["history"] if h["before"]["revision"] > known["revision"]]
    found = ["reopened"] if not known["open"] or not all(map(tasks.is_open, between)) else []
    if (row.get("due"), row.get("due_time")) != (known["due"], known["due_time"]):
        day = lambda at: " ".join(filter(None, (at["due"], at["due_time"]))) or "no date"
        found.append(f"due date changed from {day(known)} to {day(facts(row))}")
    return found


def affected(notes, key):
    """Return the open tasks that wait for this one, directly or through others, each of them once."""
    waiting = {}
    for row in notes.values():
        for target in tasks.prerequisites(row):
            waiting.setdefault(target, []).append(row["id"])
    found, edge = {}, [key]
    while edge:
        edge = [k for target in edge for k in waiting.get(target, ()) if k not in found and k != key]
        found.update(dict.fromkeys(edge))
    return [notes[k] for k in found if notes[k].get("task") not in (None, "done") and notes[k]["status"] != "deprecated"]


def inbox():
    """Return what to show and, for told, how many entries are new with the state after and before."""
    with store.locked(path()):
        state = load()
        if not state:
            return dict(items=[], watched=[], some_unavailable=False), None
        snapshot = store.load()
        # One that is held, in the trash or in an excluded project is not here, and gets no name, reason or count.
        notes = organize.permitted(snapshot)
        items, fresh, after = [], 0, dict(state)

        def about(row):
            return dict(id=row["id"], title=organize.title(row), project=row["project"], **store.mark(row))

        for key, known in state.items():
            if key not in notes:
                continue
            row = notes[key]
            why = reasons(row, known)
            if not why:
                after[key] = facts(row, known["told"])
            elif touched := affected(notes, key):
                new = known["told"] != row["revision"]
                after[key] = dict(known, told=row["revision"])
                fresh += new
                items.append(dict(about(row), reasons=why, new=new, tasks=[dict(about(r), state=r["task"]) for r in touched],
                                  review=f"watch review {key}:{row['revision']}"))
        return dict(items=items, watched=[about(notes[k]) for k in state if k in notes],
                    some_unavailable=any(k not in notes for k in state)), (fresh, after, state)


def told(result):
    """Save what an answer of inbox told. Not before it was shown, so that a failed notification comes again."""
    _, after, before = result
    with store.locked(path()):
        now = load()
        # A review or a removal in the meantime counts.
        save({k: after[k] if v == before.get(k) else v for k, v in now.items()})


def announce():
    """Show one notification for what is new, without any text of a note. Return how many entries are new."""
    import reminders

    if not path().exists():
        return 0
    _, result = inbox()
    if not result:
        return 0
    if result[0]:
        reminders.notify(CHANGED if result[0] == 1 else CHANGED.replace("1 watched task", f"{result[0]} watched tasks", 1))
    told(result)
    return result[0]


def watch(action="list", item=""):
    if action == "list":
        if item:
            raise ValueError("list takes no ID.")
        found, result = inbox()
        if result:
            told(result)
        return found
    key, _, revision = item.partition(":")
    if not key or (action == "review") != revision.isdecimal():
        raise ValueError("Give ID:REVISION for review, as the list shows it, and only the ID for add and remove.")
    with store.locked(path()):
        state = load()
        if action == "remove":
            if key not in state:
                raise ValueError("This task is not watched.")
            del state[key]
            save(state)
            return dict(id=key, watched=False)
        row = organize.permitted(store.load()).get(key)
        if action == "review":
            if not row or key not in state:
                raise ValueError("This task is not watched.")
            if row["revision"] != int(revision):
                raise ValueError("This task changed since the list was shown. Look at the list again.")
        elif not row or not row.get("task"):
            raise ValueError("No task with this ID was found.")
        elif tasks.repeats(row):
            raise ValueError("A repeating task has a new date each time, so it cannot be watched.")
        elif key in state:
            return dict(id=key, watched=True)
        state[key] = facts(row, row["revision"])
        save(state)
        return dict(id=key, watched=True)
