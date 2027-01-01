"""The week in review for the dashboard: what changed, and proposals that only the user can turn into notes.

Everything is worked out from one snapshot when the page asks. No note changes until the user says yes.
"""
import hashlib
import re
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import activity
import brain
import dates
import digest
import excluded
import links as proposed_links
import maintenance
import memo
import organize
import store

DAYS, RECENT, PATTERNS, LINKS, PROJECTS = 7, 10, 5, 5, 20
# A word in two notes is usually chance.
ENOUGH = 3
OLDER_DAYS = 60
MEANING_DAYS = 90
# Lower than for a pair of links: three notes have to agree. Checked on only 49 synthetic notes, so a group can be wrong.
SUBJECT = 0.5
DATED, DATED_NOTES = 20, 500
# How many changed notes are worth a new digest, and how far back to look in a project without one.
DIGEST_NOTES, DIGEST_DAYS = 5, 30
# A pattern that was kept is stored as a digest too, but it says nothing about the rest of the project.
KEPT = re.compile(r"\d+ notes (?:of this week )?(?:share: |about the same subject\n)")


local_day = digest.local_day


def changes(rows, on):
    """Count the changes of the last days by day and by kind, and list the notes that changed last."""
    days = [(date.fromisoformat(on) - timedelta(days=n)).isoformat() for n in reversed(range(DAYS))]
    by_day, kinds, recent = Counter(), Counter(), []
    for row in rows:
        found = [(at, kind) for at, kind in [(row["created_at"], "created"), *((h["at"], h["action"]) for h in row["history"])]
                 if days[0] <= local_day(at) <= on]
        by_day.update(local_day(at) for at, _ in found)
        kinds.update(kind for _, kind in found)
        if found:
            at, kind = max(found)
            recent.append(dict(id=row["id"], text=row["text"][:300], project=row["project"], at=at, kind=kind, **store.mark(row)))
    recent.sort(key=lambda r: r["at"], reverse=True)
    return dict(days=[dict(day=d, count=by_day[d]) for d in days], kinds=dict(kinds.most_common()), recent=recent[:RECENT])


def key(*ids):
    return hashlib.sha256(" ".join(sorted(ids)).encode()).hexdigest()[:24]


def already_saved(snapshot):
    """The notes of every summary in use. A pattern that was saved is no proposal any more, until its summary is deleted."""
    return {frozenset(digest.drawn_from(r)) for r in brain.stored(snapshot) if digest.is_digest(r) and r["status"] in ("active", "canonical")}


def related(snapshot, project, on, saved):
    """Return groups of notes of one project from the last months that are about the same subject, by the local model."""
    end = (date.fromisoformat(on) + timedelta(days=1)).isoformat()
    start = (date.fromisoformat(end) - timedelta(days=MEANING_DAYS)).isoformat()
    # As in patterns, text by other people stays out.
    rows = [r for r in digest.eligible(snapshot, project, "", start, end) if not store.from_others(r)][:digest.SUGGEST_NOTES]
    if len(rows) < ENOUGH:
        return []
    # The search of the dashboard keeps the same vectors, so only new notes are computed.
    _, vectors = memo.embed(brain.embedding_model(), "", [r["text"] for r in rows], brain.embed)
    near, left, out = vectors @ vectors.T >= SUBJECT, set(range(len(rows))), []
    while left and len(out) < PATTERNS:
        # The note with the most neighbors makes the group, so that a chain of small steps does not join two subjects.
        group = max(([j for j in sorted(left) if near[i][j] or i == j] for i in sorted(left)), key=len)[:digest.MAX_SOURCES]
        if len(group) < ENOUGH:
            break
        left -= set(group)
        notes = [rows[i] for i in group]
        if {r["id"] for r in notes} not in saved:
            words = Counter(w for r in notes for w in digest.words(r["text"]) if not w.isdigit())
            shared = sorted(w for w, n in words.most_common() if n * 2 > len(notes))[:5]
            out.append(dict(key=key(*(r["id"] for r in notes)), project=project, by="meaning", words=shared, start=start, end=end,
                            notes=[dict(id=r["id"], revision=r["revision"], text=r["text"][:300], **store.mark(r)) for r in notes]))
    return out


def proposed(snapshot, project, on, saved=None):
    """Return the patterns by meaning when the local model works, else those by words. Never starts a download.

    saved: what already_saved returns, for a caller that asks for many projects.
    """
    saved = already_saved(snapshot) if saved is None else saved
    if brain.model_state() == "ready":
        try:
            return related(snapshot, project, on, saved)
        except Exception:
            # As in the search of the dashboard: a damaged model must not take the page down.
            pass
    return patterns(snapshot, project, on, saved)


def patterns(snapshot, project, on, saved):
    """Return words that several notes of one project from this week share. The same notes are proposed once."""
    start, end = digest.period("", "", on)
    # A kept pattern copies first lines, and automatic recall must not get those of other people without their mark.
    rows = [r for r in digest.eligible(snapshot, project, "", start, end) if not store.from_others(r)][:digest.MAX_SOURCES]
    found = {}
    for row in rows:
        for word in digest.words(row["text"]):
            if not word.isdigit():
                found.setdefault(word, []).append(row)
    groups = {}
    for word, notes in found.items():
        if len(notes) >= ENOUGH and {r["id"] for r in notes} not in saved:
            groups.setdefault(tuple(r["id"] for r in notes), (notes, []))[1].append(word)
    out = [dict(key=key(*ids), project=project, words=sorted(words)[:5], start=start, end=end,
                notes=[dict(id=r["id"], revision=r["revision"], text=r["text"][:300], **store.mark(r)) for r in notes])
           for ids, (notes, words) in groups.items()]
    return sorted(out, key=lambda p: (-len(p["notes"]), p["words"]))[:PATTERNS]


def older(snapshot, rows, on):
    """Choose one confirmed note that nobody touched for a long time. It stays the same for the whole week.

    Nobody asked to see it now, so text by other people and projects that hooks.json excludes are left out.
    """
    day = date.fromisoformat(on)
    monday, before = (day - timedelta(days=day.weekday())).isoformat(), (day - timedelta(days=OLDER_DAYS)).isoformat()
    rows = [r for r in rows if r["status"] in ("active", "canonical") and not r.get("task") and not digest.is_digest(r)
            and not store.from_others(r) and brain.is_current(r, on) and "" < digest.changed_on(r) < before]
    closed, about = {}, brain.about_projects(snapshot)
    with excluded.read_once():
        for row in sorted(rows, key=lambda r: key(monday, r["id"])):
            for name in brain.projects_of(row):
                if name not in closed:
                    try:
                        closed[name] = excluded.left_out(name, about)
                    except (RuntimeError, OSError):
                        # The settings or an excluded folder cannot be read, so nobody knows what is excluded.
                        return None
            if not any(closed[name] for name in brain.projects_of(row)):
                return dict(id=row["id"], text=row["text"][:300], project=row["project"], on=digest.changed_on(row), key=key(monday, row["id"]))
    return None


def dated(snapshot, rows, on):
    """List notes without a due date whose text names a later day, the newest first. Only the user sets the date."""
    if snapshot.format == 1:
        return []
    rows = [r for r in rows if not r.get("due") and r.get("task") != "done" and r["status"] != "deprecated" and not digest.is_digest(r)]
    out = []
    for row in sorted(rows, key=digest.changed_on, reverse=True)[:DATED_NOTES]:
        # Today's date in a note is mostly the day it was written, not a deadline.
        found = [dict(d, days=days) for d in dates.proposed(row["text"], local_day(row["created_at"]), on)
                 if (days := [day for day in d["days"] if day > on])]
        if found:
            # The days are part of the key, so another date in the same note is offered again.
            out.append(dict(id=row["id"], revision=row["revision"], text=row["text"][:300], project=row["project"], dates=found,
                            key=key(row["id"], *(day for d in found for day in d["days"])), **store.mark(row)))
    return out[:DATED]


def by_project(snapshot, names):
    """Return {project: a snapshot with only its notes}, so that a question for each project does not read all notes again."""
    notes = {name: {} for name in names}
    for row in digest.kept(snapshot):
        if row["project"] in notes:
            notes[row["project"]][row["id"]] = row
    return {name: replace(snapshot, entries=own) for name, own in notes.items()}


def digests_due(snapshot, names, on):
    """List the projects with enough changed notes since their last digest, and the period to give the digest tool."""
    out, end = [], (date.fromisoformat(on) + timedelta(days=1)).isoformat()
    for name, own in by_project(snapshot, names).items():
        # A proposal counts: the project waits for a yes then, not for another digest.
        past = [r for r in own.entries.values() if digest.is_digest(r) and r["status"] != "deprecated" and not digest.MARK.fullmatch(r["source"])[1] and not KEPT.match(r["text"])]
        last = max(past, key=lambda r: r["created_at"], default=None)
        start = local_day(last["created_at"]) if last else (date.fromisoformat(on) - timedelta(days=DIGEST_DAYS)).isoformat()
        changed = [r for r in digest.eligible(own, name, "", start, end)
                   if not last or (r.get("updated_at") or r["created_at"]) > last["created_at"]]
        if len(changed) >= DIGEST_NOTES:
            out.append(dict(project=name, changed=len(changed), last=start if last else "", start=start, end=end,
                            key=key("digest", name, last["id"] if last else "")))
    return sorted(out, key=lambda d: -d["changed"])


def week(snapshot, project):
    """Return the review of one project, or of all of them. Notes that recall leaves out count nowhere."""
    on = brain.today()
    rows = [r for r in brain.live(snapshot) if brain.in_project(r, project)]
    rows = rows if project else brain.unarchived(snapshot, rows)
    seen = changes(rows, on)
    names = [project] if project else list(dict.fromkeys(r["project"] for r in sorted(rows, key=digest.changed_on, reverse=True)))[:PROJECTS]
    own, saved = by_project(snapshot, names), already_saved(snapshot)
    links = [dict(p, key=key(p["source"]["id"], p["target"]["id"]), project=name)
             for name, notes in own.items() for p in proposed_links.found(notes, name, LINKS)]
    summaries = [r for r in brain.stored(snapshot) if r["status"] == "draft"
                 and digest.is_proposal(r) and brain.in_project(r, project)]
    since = (datetime.now(timezone.utc) - timedelta(days=DAYS)).isoformat()
    log = [r for r in activity.read(store.activity_path()) if r["at"] >= since]
    return dict(seen, older=older(snapshot, rows, on), dates=dated(snapshot, rows, on), digests=digests_due(snapshot, names, on),
                patterns=[p for name, notes in own.items() for p in proposed(notes, name, on, saved)],
                links=sorted(links, key=lambda p: -p["confidence"]),
                summaries=[dict(brain.shown(snapshot, r), ready=not digest.source_changes(snapshot, r)) for r in summaries],
                night=maintenance.summary(), model=brain.model_state(), writes=len(log), failed=sum(r["result"] != "ok" for r in log))


def keep_pattern(project, start, end, sources):
    """Save a pattern that the user approved as a confirmed digest, so that it goes out of recall with its sources."""
    def change(snapshot):
        fields = digest.draft(snapshot, project, "", start, end, sources)
        notes = [snapshot.entries[s["id"]] for s in sources]
        if any(map(store.from_others, notes)):
            raise ValueError("A pattern cannot use text that other people wrote.")
        shared = sorted(set.intersection(*(digest.words(r["text"]) for r in notes)) - {""})
        shared = [w for w in shared if not w.isdigit()][:5]
        days = (date.fromisoformat(end) - date.fromisoformat(start)).days
        # Notes that belong together by meaning need no common word. draft has checked that none of them changed.
        if not shared and days <= DAYS:
            raise ValueError("These notes no longer have a word in common.")
        when = "" if days > DAYS else "of this week "
        head = f"{len(notes)} notes {when}share: {', '.join(shared)}" if shared else f"{len(notes)} notes about the same subject"
        lines = [f"- {digest.excerpt(organize.title(r), 120)['text']}" for r in notes]
        text, _ = brain.clean(head + "\n\n" + "\n".join(lines), project)
        for row in brain.stored(snapshot):
            if row["project"] == project and row["text"] == text and row.get("source") == fields["source"]:
                return dict(brain.view(row), changed=False), {}
        row = {**store.new_entry(text, project), **fields, "status": "active"}
        return dict(brain.view(row), changed=True), {row["id"]: row}
    return store.mutate(change, "Propose digest")
