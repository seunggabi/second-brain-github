"""Facts that cannot both hold: two notes give one property of one subject another value for the same days.

Only a line "Fact: subject | property | value" counts, and it says that the property has this one value. Nothing is guessed
from other text, so a pair that is missed is possible and a wrong one is not meant to be.
"""
import re
import unicodedata
from collections import defaultdict
from decimal import Decimal
from functools import lru_cache
from itertools import combinations, islice, product

import brain
import digest
import evidence
import store

FACT = re.compile(r"^(?:[-*] )?Fact: *([^|\n]+)\|([^|\n]+)\|([^|\n]+)$", re.MULTILINE)
# A tag of the user. Facts of different scopes, or with and without one, are not compared.
SCOPE = "scope:"
MOST, COUNTED = 50, 2_000
NEXT = "Ask the user. One replaces the other: link NEW OLD --type supersedes. Both hold in different places: a tag scope:NAME on each. Neither: evidence apart."


def plain(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


@lru_cache(maxsize=4096)
def meaning(value):
    """Return what a value is compared by. In doubt two are the same: 8080 and 8,080, 10 GB and 10gb, 1.5 and 1.50."""
    value = re.sub(r"(?<=\d),(?=\d{3}(?!\d))|\s|[.\"'`]+$|^[\"'`]+", "", plain(value))
    return Decimal(value) if re.fullmatch(r"[+-]?\d+(\.\d+)?", value) else value


def stated(row):
    """Return {(subject, property): [(value, line)]} of a note."""
    out = defaultdict(list)
    for m in FACT.finditer(row["text"]):
        if all(part.strip() for part in m.groups()):
            out[plain(m[1]), plain(m[2])].append((m[3].strip(), m[0].strip()))
    return out


def pairs(snapshot, project=""):
    """Yield (note, line, other note, its line, first day, end) for facts that differ on common days in one project and scope."""
    groups = defaultdict(list)
    rows = evidence.listed(snapshot)
    for row in rows if project else brain.unarchived(snapshot, rows):
        if "Fact:" in row["text"] and row["status"] in ("active", "canonical") and not digest.is_digest(row) and project in ("", row["project"]):
            scope = frozenset(plain(t) for t in row["tags"] if t.casefold().startswith(SCOPE))
            for key, said in stated(row).items():
                groups[row["project"], scope, key].append((row, said))
    for group in groups.values():
        # A note that gives two values itself shows that this property can have several.
        if any(len({meaning(value) for value, _ in said}) > 1 for _, said in group):
            continue
        # By value, so that many notes that agree cost nothing.
        values = defaultdict(list)
        for row, said in sorted(group, key=lambda g: (g[0]["created_at"], g[0]["id"])):
            values[meaning(said[0][0])].append((row, said[0][1]))
        for (one, line), (other, its) in (p for a, b in combinations(values.values(), 2) for p in product(a, b)):
            start = max(one.get("valid_from") or "", other.get("valid_from") or "")
            end = min(one.get("valid_until") or "9999", other.get("valid_until") or "9999")
            if start < end and not settled(snapshot, one, other):
                yield one, line, other, its, start, end


def settled(snapshot, one, other):
    return any(m["kind"] == "apart" and m["source"] == b["id"] and not evidence.changed(snapshot, a, m)
               for a, b in ((one, other), (other, one)) for m in evidence.marks(a))


def conflicts(project=""):
    """List the pairs with both lines and their days. Writes nothing."""
    snapshot = store.load()
    found = list(islice(pairs(snapshot, brain.known_project(snapshot, project)), COUNTED + 1))

    def side(row, line):
        return dict(id=row["id"], revision=row["revision"], date=digest.changed_on(row), **{k: row[k] for k in ("valid_from", "valid_until") if row.get(k)},
                    **digest.excerpt(line, 300), **store.mark(row))
    items = [dict(project=one["project"], reason="The same property of the same subject has two values on the same days.",
                  both_from=start or "always", both_until="open" if end == "9999" else end, notes=[side(one, line), side(other, its)])
             for one, line, other, its, start, end in found[:MOST]]
    return dict(items=items, omitted=min(len(found), COUNTED) - len(items), **(dict(more="There are more pairs than were counted.") if len(found) > COUNTED else {}), **(dict(next=NEXT) if items else {}))


def apart(id, other, revision, expected_revision):
    """Record that the user looked at a pair and both may stay, until the text or the dates of one change."""
    def change(snapshot):
        row, about = evidence.both(snapshot, id, expected_revision, other, revision)
        if about["revision"] != snapshot.entries[other]["revision"]:
            raise ValueError("This memory changed elsewhere. Review it again.")
        if not any({a["id"], b["id"]} == {id, other} for a, _, b, *_ in pairs(snapshot, row["project"])):
            raise ValueError("These two memories are not listed as facts that differ.")
        return dict(id=id, apart_from=other), {id: store.revise(row, "evidence", tags=evidence.tagged(row, "apart", other, revision, about, brain.today()))}
    return store.mutate(change, "Keep two facts", owns=(evidence.PREFIX,))
