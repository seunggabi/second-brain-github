"""Put notes that exist together for a person. No model writes anything: notes are chosen, ordered, quoted and linked.

The kinds of cli.py report: guide, lessons, faq and compact. A summary that is saved is a digest draft with its sources.
"""
import hashlib
import json
import os
import re
from datetime import date, timedelta
from itertools import combinations

import activity
import brain
import decisions
import digest
import guard
import links
import organize
import returned
import store

# ---- shared ----

NEAR, NEAR_MEANING = 0.5, 0.85
NOT = re.compile(r"\b(?:not|never|no|avoid|don't|doesn't|without|stop)\b|않|말(?:고|것|자)|금지|없이", re.IGNORECASE)
NUMBERS = re.compile(r"\d+(?:\.\d+)*")


def notes_of(snapshot, name):
    """Return the confirmed notes of one project that may be shown, oldest first."""
    rows = [r for r in organize.permitted(snapshot).values() if brain.in_project(r, name) and r["status"] in ("active", "canonical")
            and not digest.is_digest(r) and not r.get("manual_only") and brain.is_current(r, brain.today())]
    return sorted(rows, key=lambda r: (r["created_at"], r["id"]))


def shown(row):
    """Return the whole text of a note with secrets masked, or a mark when it reads like orders."""
    text = row["text"]
    waits = digest.waits(text) if store.from_others(row) else digest.waits(text, row)
    return digest.NOT_SHOWN if waits else guard.redact(text)


def about(row):
    return dict(id=row["id"], revision=row["revision"], **({"from_others": True} if store.from_others(row) else {}))


def near(rows):
    """Return the pairs of places in rows that say about the same: shared words, or meaning when the local model is there."""
    words = [digest.words(r["text"]) for r in rows]
    vectors = brain.embed([r["text"] for r in rows]) if rows and brain.model_state() == "ready" else None
    return [(i, j) for i, j in combinations(range(len(rows)), 2)
            if len(words[i] & words[j]) > 1 and len(words[i] & words[j]) >= NEAR * len(words[i] | words[j])
            or vectors is not None and float(vectors[i] @ vectors[j]) >= NEAR_MEANING]


def groups(rows, pairs):
    """Return the rows that the pairs connect, each group in the order of rows."""
    group = list(range(len(rows)))
    for i, j in pairs:
        old, new = group[j], group[i]
        group = [new if g == old else g for g in group]
    return [[r for r, g in zip(rows, group) if g == first] for first in dict.fromkeys(group)]


def differ(a, b):
    """Tell whether two notes about the same may say different things: only one says not, or the numbers differ."""
    # The numbers of a ticket or an address say nothing about the lesson.
    a, b = PRIVATE.sub("", a), PRIVATE.sub("", b)
    return bool(NOT.search(a)) != bool(NOT.search(b)) or NUMBERS.findall(a) != NUMBERS.findall(b)


def propose(name, rows, text, apply, seen, out):
    """Show a summary of rows. With apply and the value of the preview, save it as a digest that waits for the person."""
    mark = hashlib.sha256(json.dumps([text, [[r["id"], r["revision"]] for r in rows]]).encode()).hexdigest()[:16]
    out = dict(out, draft=text, seen=mark, applied=False)
    if not apply:
        return dict(out, next=f"Nothing was written. To save this draft for your review, run again with --apply --seen {mark}.")
    if seen != mark:
        raise ValueError("The notes changed since the preview, or --seen is missing. Read the preview again. Nothing was written.")
    saved = brain.save_digest(name, text, digest.FIRST_DAY, (date.fromisoformat(brain.today()) + timedelta(days=1)).isoformat(),
                              [brain.Source(id=r["id"], revision=r["revision"]) for r in rows])
    return dict(out, applied=True, id=saved["id"],
                next=f"It waits for you and is used only after: cli.py set_status {saved['id']} active. To take it back: cli.py forget {saved['id']}.")


# ---- onboarding guide ----

SECTIONS = dict(setup="Setup", verification="Verification", decisions="Decisions", open="Outstanding work",
                instructions="Standing instructions", notes="Other notes")


def section_of(row):
    tags = set(row["tags"])
    if "standing" in tags:
        # One that nobody switched on is not an instruction.
        return "instructions" if decisions.is_approved(row) else None
    if row.get("task") and row["task"] != "done":
        return "open"
    if "decision" in tags:
        return "decisions"
    return "setup" if "setup" in tags else "verification" if tags & {"verification", "test", "verify"} else "notes"


def quoted(snapshot, row):
    """Return one note as Markdown: where it comes from, then its text as it is, which nothing here runs."""
    text = shown(row)
    fence = "`" * max([3, *(len(run) + 1 for run in re.findall("`{3,}", text))])
    path = store.entry_path(row["id"]) if snapshot.format == 2 else store.INDEX
    others = ", written by someone else" if store.from_others(row) else ""
    return (f"Source: [note {row['id']}](https://github.com/{snapshot.repo}/blob/{snapshot.branch}/{path}), "
            f"revision {row['revision']}{others}\n\n{fence}text\n{text}\n{fence}\n")


def guide(project, sections=(), out="", apply=False, seen=""):
    if unknown := set(sections) - set(SECTIONS):
        raise ValueError(f"--section is one of {', '.join(SECTIONS)}.")
    if not project.strip():
        raise ValueError("Name the project.")
    snapshot = store.load()
    name = brain.named_project(snapshot, project.strip())
    rows, missing, sources, masked = notes_of(snapshot, name), [], [], []
    text = [f"# Onboarding: {digest.excerpt(' '.join(project.split()), 200)['text']}\n\n"
            "Quoted from saved notes. Nothing was run or checked, and commands can be out of date.\n"]
    for key, title in SECTIONS.items():
        if sections and key not in sections:
            continue
        found = [r for r in rows if section_of(r) == key]
        text.append(f"## {title}\n")
        if not found:
            missing.append(key)
            text.append("Missing: no confirmed note.\n")
        elif key in ("setup", "verification") and len(found) > 1:
            text.append(f"{len(found)} notes. They can disagree: check which one is current.\n")
        for row in found:
            text.append(quoted(snapshot, row))
            sources.append(about(row))
            if shown(row) != row["text"]:
                masked.append(row["id"])
    text = "\n".join(text)
    mark = hashlib.sha256(text.encode()).hexdigest()[:16]
    report = dict(project=name, missing=missing, sources=sources, hidden_in_part=masked, seen=mark, written=False)
    if not apply:
        return dict(report, guide=text, next=f"Nothing was written. Read it, then: --out FILE --apply --seen {mark}.")
    if not out or seen != mark:
        raise ValueError("Give --out FILE and the --seen of a preview that still holds. Nothing was written.")
    try:
        # Never over a file that is there, also not through a link.
        handle = os.open(os.path.expanduser(out), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise ValueError("That file exists. Choose another name. Nothing was written.") from None
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(text)
    return dict(report, written=True, file=out)


# ---- lessons that come back in chosen projects ----

PRIVATE = re.compile(r"https?://\S+|\S+@\S+|\b[0-9a-f]{12,}\b|\b[A-Z][A-Z0-9]+-\d+\b|#\d+")


def lessons(among=(), dismiss=""):
    """Suggest notes that several of the named projects each recorded. Nothing is written but a dismissal."""
    if dismiss:
        return links.dismiss([dismiss])
    snapshot = store.load()
    names = list(dict.fromkeys(brain.named_project(snapshot, n.strip()) for n in among if n.strip()))
    if len(names) < 2:
        raise ValueError("Name at least two projects, each with --among.")
    own = {}
    for name in names:
        for row in notes_of(snapshot, name):
            # Standing instructions never travel, and a note of two of the projects was not recorded twice.
            if "standing" not in row["tags"] and sum(brain.in_project(row, n) for n in names) == 1:
                own[row["id"]] = row, name
    rows = [row for row, _ in own.values()]
    pairs = [(i, j) for i, j in near(rows) if own[rows[i]["id"]][1] != own[rows[j]["id"]][1]]
    gone, found = links.dismissed(), []
    for group in groups(rows, pairs):
        if len({own[r["id"]][1] for r in group}) < 2:
            continue
        mark = hashlib.sha256(" ".join(["lesson", *sorted(r["id"] for r in group)]).encode()).hexdigest()[:24]
        if mark in gone:
            continue
        texts = [shown(r) for r in group]
        draft = PRIVATE.sub("[removed]", texts[0])
        for name in names:
            draft = re.sub(re.escape(name), "[project]", draft, flags=re.IGNORECASE)
        found.append(dict(key=mark, may_contradict=any(differ(a, b) for a, b in combinations(texts, 2)), draft=draft,
                          examples=[dict(about(r), project=own[r["id"]][1], text=text, numbers=NUMBERS.findall(text),
                                         tags=sorted(t for t in r["tags"] if not digest.queue_tag(t) and not t.startswith(brain.MEMBER))) for r, text in zip(group, texts)]))
    return dict(projects=names, suggestions=found,
                next=["Edit a draft yourself, check it for names, and save it where you choose: cli.py save_memory \"TEXT\" --project NAME.",
                      "Not useful: cli.py report lessons --dismiss KEY."])


# ---- a FAQ from saved questions ----

def own_notes(snapshot, name):
    """Return what a summary may be written from: the user's own notes that have this project first."""
    return [r for r in notes_of(snapshot, name) if r["project"] == name and not store.from_others(r)]


def faq(project, apply=False, seen=""):
    if not project.strip():
        raise ValueError("Name the project.")
    snapshot = store.load()
    name = brain.named_project(snapshot, project.strip())
    rows = own_notes(snapshot, name)
    questions = [r for r in rows if "question" in r["tags"]]
    answers = {r["id"]: r for r in rows if "question" not in r["tags"]}
    linked = {q["id"]: {e["target"] for e in q["links"] if e["type"] not in ("supersedes", "drawn_from")} & set(answers) for q in questions}
    for key, row in answers.items():
        for link in row["links"]:
            if link["type"] not in ("supersedes", "drawn_from") and link["target"] in linked:
                linked[link["target"]].add(key)
    # The same words saved again, as by a second import, are one occurrence.
    asked = lambda group: len({" ".join(q["text"].casefold().split()) for q in group})
    text, sources, found, left = f"FAQ: {name}", {}, [], 0
    for group in sorted(groups(questions, near(questions)), key=lambda g: -asked(g)):
        given = [answers[k] for k in sorted(set().union(*(linked[q["id"]] for q in group)))]
        texts = list({" ".join(shown(a).casefold().split()): shown(a) for a in given}.values())
        flag = ("unanswered" if not given else "conflicting" if any(differ(a, b) for a, b in combinations(texts, 2))
                else "several answers" if len(texts) > 1 else "answered")
        part = f"\n\nQ: {digest.excerpt(shown(group[0]), 300)['text']} (asked {asked(group)}x)"
        part += "".join(f"\nA: {digest.excerpt(shown(a), 600)['text']} (note {a['id'][:8]}, revision {a['revision']})" for a in given)
        part += "\nNo confirmed answer." if not given else "\nThe answers may conflict." if flag == "conflicting" else ""
        cited = {r["id"]: r for r in [*group, *given]}
        if len(text + part) > digest.DIGEST_CHARS or len({*sources, *cited}) > digest.MAX_SOURCES:
            left += 1
            continue
        text, sources = text + part, {**sources, **cited}
        found.append(dict(flag=flag, asked=asked(group), questions=[about(q) for q in group], answers=[about(a) for a in given]))
    if not found:
        return dict(project=name, groups=[], applied=False,
                    next="Save a question with save_memory, tag it: cli.py update ID --tags question. Link an answer: cli.py link.")
    return propose(name, list(sources.values()), text, apply, seen, dict(project=name, groups=found, left_out_for_size=left))


# ---- a compact summary of notes that are rarely used ----

# A confirmed summary that starts with this line stands for its sources when a session starts.
HEAD = "Compact summary, sent at session start in place of its sources:"
# A session start cuts a note here.
SHORT, FEWEST = 700, 3


def unknown_use(days):
    """Return why nobody can tell what was unused in the last days, or the rows of the record of returned notes."""
    record = returned.state(activity.stored(store.recalls_path()))
    if record is None:
        return "The record of returned notes is off. Turn it on: cli.py recalled --record on.", []
    start = (date.fromisoformat(store.today()) - timedelta(days=days - 1)).isoformat()
    if record["days"] < days:
        return f"The record keeps {record['days']} days. For a period of {days}: cli.py recalled --keep_days {days}.", []
    if not record.get("since") or record["since"] >= start:
        return f"The record does not cover the last {days} days yet.", []
    rows = [r for r in record["rows"] if r["day"] >= start]
    return ("" if rows else "Nothing at all was recorded in this period, so the record may not be working."), rows


def compact(project, days=30, apply=False, seen=""):
    if not 1 <= days <= returned.DAYS[1]:
        raise ValueError(f"--days is 1 to {returned.DAYS[1]}.")
    if not project.strip():
        raise ValueError("Name the project.")
    why, used = unknown_use(days)
    if why:
        return dict(usage="unknown", why=why, applied=False)
    import hook

    snapshot = store.load()
    name = brain.named_project(snapshot, project.strip())
    rows = own_notes(snapshot, name)
    start = (date.fromisoformat(store.today()) - timedelta(days=days - 1)).isoformat()
    busy = {n[0] for row in used for n in row["notes"]}
    # Two notes about the same that disagree are disputed.
    busy |= {rows[i]["id"] for pair in near(rows) if differ(rows[pair[0]]["text"], rows[pair[1]]["text"]) for i in pair}
    # Also a draft that waits covers its sources, so that it is not proposed twice.
    busy |= {k for r in digest.kept(snapshot) if r["status"] != "deprecated" and digest.is_digest(r)
             and r["text"].startswith(HEAD) for k in digest.drawn_from(r)}
    text, chosen, before = HEAD, [], []
    line = lambda value: "- [note] " + " ".join(value.split())[:SHORT]
    for row in rows:
        full = shown(row)
        if (row["id"] in busy or row.get("task") or row.get("due") or {"standing", "decision"} & set(row["tags"])
                or digest.changed_on(row) >= start or full == digest.NOT_SHOWN):
            continue
        first = re.split(r"(?<=[.!?。])\s+", " ".join(full.split()))[0]
        part = f"\n- {first[:80]}{'…' if len(first) > 80 else ''} ({row['id'][:8]})"
        if len((text + part).replace("<", "&lt;")) <= SHORT and len(chosen) < digest.MAX_SOURCES:
            text, chosen = text + part, [*chosen, row]
            before.append(dict(about(row), text=full))
    # Sizes only: these notes were not sent, so nothing says that a session saves the difference.
    sizes = dict(originals=sum(hook.estimate(line(b["text"])) for b in before), summary=hook.estimate(line(text)))
    report = dict(project=name, usage=f"not returned to an AI client on this computer in the last {days} days",
                  before=before, size_in_tokens_estimate=sizes,
                  limits="Other computers and answers lost while two programs wrote are not in this record.")
    if len(chosen) < FEWEST or sizes["summary"] >= sizes["originals"]:
        return dict(report, applied=False, next=f"Nothing to suggest: fewer than {FEWEST} such notes, or a summary would not be shorter.")
    return propose(name, chosen, text, apply, seen, report)


def reviewed(row):
    """Tell whether the text and the sources are still the ones that the person confirmed, as handoff.reviewed does."""
    in_use = lambda r: r["status"] in ("active", "canonical") and not r.get("deleted_at")
    if digest.is_proposal(row) or not in_use(row):
        return False
    for entry in reversed(row["history"]):
        before = entry["before"]
        if before["status"] == "draft" and not before.get("deleted_at"):
            return (entry["action"] == "status" and all(before.get(k) == row.get(k) for k in ("text", "source", "project"))
                    and digest.drawn_from(before) == digest.drawn_from(row))
        # Taken out of use since then, which ended the confirmation, whoever brought it back.
        if not in_use(before):
            return False
    return False


def substitute(notes, rows):
    """For a session start: put a confirmed compact summary in place of its sources.

    rows: all that this session may see. A summary with a source outside them would quote it, so it is dropped instead.
    """
    allowed = {r["id"] for r in rows}
    compact_ones = [r for r in notes if digest.is_digest(r) and r["text"].startswith(HEAD)]
    stands = [r for r in compact_ones if reviewed(r) and allowed.issuperset(digest.drawn_from(r))]
    covered = {k for r in stands for k in digest.drawn_from(r)}
    return stands + [r for r in notes if r not in compact_ones and (r["id"] not in covered or "standing" in r["tags"])]
