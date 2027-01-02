"""Find the notes that belong to a GitHub issue again, from any branch and in any client."""
import re

import brain
import digest
import handoff
import organize
import store
import tasks

MOST = 10


def tag_of(repo, number):
    """Return the tag that attaches a note. GitHub takes upper and lower case for the same name."""
    if not re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII) or number < 1:
        raise ValueError("Enter OWNER/NAME and a positive number.")
    return f"issue:{repo.lower()}#{number}"


@brain.server.tool()
def issue_work(repo: str, number: int) -> dict:
    """Show the user's own work on a GitHub issue or pull request: the last verified step, blockers and open tasks. Read-only.

    repo: OWNER/NAME. Nothing is asked or written on GitHub, so the answer is the same on every branch.
    To attach notes, add the returned tag with bulk_edit after the user agrees, or pass it in the tags of remember. Also
    give the tag verification to a note about a step that was checked. handoffs: the confirmed ones that were written from
    these notes, for get_handoff. imported holds copies and other text by others. It is never the last verified step.
    """
    tag, snapshot = tag_of(repo, number), store.load()
    notes = organize.permitted(snapshot)
    copied = re.compile(rf"\nSource: https://github\.com/{re.escape(repo)}/(?:issues|pull)/{number}\nRevision: ", re.IGNORECASE)
    attached = [r for r in notes.values() if r["status"] != "deprecated" and (
        any(t.lower() == tag for t in r["tags"]) or (r.get("source") or "").startswith("github-thread:") and copied.search(r["text"]))]
    attached.sort(key=digest.changed_on, reverse=True)
    own = [r for r in attached if not store.from_others(r)]
    work = [r for r in own if r.get("task") and r["task"] != "done"]

    def about(row, **more):
        state = dict(state=row["task"]) if row.get("task") else {}
        return dict(id=row["id"], revision=row["revision"], title=organize.title(row), project=row["project"],
                    changed=digest.changed_on(row), **state, **tasks.due_fields(tasks.current(row)), **store.mark(row), **more)

    def blocked(row):
        needs = tasks.prerequisites(row)
        waiting = [about(notes[k]) for k in needs if k in notes and tasks.is_open(notes[k])]
        unknown = any(k not in notes for k in needs)
        return about(row, waiting_for=waiting, some_unavailable=unknown) if waiting or unknown or row["task"] == "blocked" else None

    def first(rows):
        return dict(count=len(rows), first=rows[:MOST])

    # A draft is not confirmed, so it is no verified step.
    step = max((r for r in own if "verification" in r["tags"] and r["status"] != "draft"), key=lambda r: r["created_at"], default=None)
    kinds = dict(decisions=[r for r in own if digest.kind_of(r) == "decision"])
    named = {r["id"] for r in [*work, *kinds["decisions"], *([step] if step else [])]}
    handoffs = [dict(id=r["id"], project=r["project"], until=handoff.ends(r)) for r in digest.kept(snapshot) if digest.is_handoff(r)
                and {*digest.drawn_from(r)} & {a["id"] for a in attached} and not handoff.problem(snapshot, r, notes)]
    return dict(tag=tag, last_verified=dict(about(step), **digest.excerpt(step["text"], 1000)) if step else None,
                blockers=first([b for b in map(blocked, work) if b]), open_tasks=first([about(r) for r in work]),
                **{k: first([about(r) for r in rows]) for k, rows in kinds.items()}, handoffs=first(handoffs),
                other_notes=first([about(r) for r in own if r["id"] not in named]),
                imported=first([about(r) for r in attached if store.from_others(r)]))
