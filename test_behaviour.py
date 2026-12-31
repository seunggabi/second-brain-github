"""The same calls on this server and on the upstream project, compared by what they do and what the next read shows.

Upstream needs Node.js, 1 GB of packages and a model, so CI compares with its recorded replies in
test_behaviour_upstream.json. This server runs for real. Record again after a change of CALLS, with an upstream checkout
at the pinned commit and its packages (docs/upstream-behaviour.md says how):

    RECORD_UPSTREAM=/path/to/checkout uv run --locked python -m unittest test_behaviour

After an intended change here, edit DIFFERENT and run with UPDATE_BEHAVIOUR=1 to write the table again.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

from test_contract import ROOT, serve

COMMIT = "51af78bee3e3f7c275b86684a6ae0a095857bb01"
RECORDED = ROOT / "test_behaviour_upstream.json"
TABLE = ROOT / "docs" / "upstream-behaviour.md"
MISSING = "0" * 32
BIG = "lantern " * 25_000

# (item, what happens, tool, arguments, the note it is about, a word of that note). A $name stands for the ID of a note.
# remember gives the note its name. After each call that writes, the note is read back in four ways.
STEPS = [
    ("save", "save a note with a tag and a project", "remember",
     dict(content="The zephyr charger is in the blue drawer", tags=["home"], project="garage"), "a", "zephyr"),
    ("save-second", "save another note in the project", "remember",
     dict(content="Winter tyres hang behind the walnut shelf", project="garage"), "b", "walnut"),
    ("save-korean", "save a Korean note", "remember",
     dict(content="여권 갱신 서류는 서재 금고에 있다", project="papers"), "k", "금고에"),
    ("save-again", "save the same text again", "remember",
     dict(content="The zephyr charger is in the blue drawer", tags=["home"], project="garage"), "a", "zephyr"),
    ("save-too-large", "save 200 KB of text", "remember", dict(content=BIG), "", ""),
    ("save-third", "save a third note", "remember", dict(content="Quartz countertop samples arrive on Monday", project="kitchen"), "q", "quartz"),
    ("save-without-project", "save a note without a project", "remember", dict(content="Violin lessons start at noon"), "n", "violin"),
    ("list", "list the notes, newest first", "list_recent", dict(n=20), "", ""),

    ("search-word", "search a word of one note", "recall", dict(query="zephyr", topK=10), "a", ""),
    ("search-korean", "search a Korean word as it was typed", "recall", dict(query="금고에", topK=10), "k", ""),
    ("search-tag", "search inside a tag", "recall", dict(query="zephyr", tag="home"), "a !b !k", ""),
    ("search-project", "search inside a project", "recall", dict(query="walnut", project="garage"), "b !k", ""),
    ("search-unknown-tag", "search inside a tag that no note has", "recall", dict(query="zephyr", tag="nowhere"), "!a !b !k", ""),
    ("search-unknown-project", "search inside a project that does not exist", "recall",
     dict(query="zephyr", project="nowhere"), "!a !b !k", ""),
    ("search-empty", "search for nothing", "recall", dict(query=" "), "", ""),
    ("search-none", "ask for 0 results", "recall", dict(query="zephyr", topK=0), "", ""),
    ("search-many", "ask for 30 results", "recall", dict(query="zephyr", topK=30), "", ""),

    ("get-missing", "read an ID that does not exist", "get", dict(id=MISSING), "", ""),
    ("edit", "replace the text", "update", dict(id="$a", content="The zephyr charger moved to the attic"), "a", "attic"),
    ("edit-empty", "replace the text with nothing", "update", dict(id="$a", content=" "), "a", "attic"),
    ("edit-missing", "edit an ID that does not exist", "update", dict(id=MISSING, content="x"), "", ""),
    ("edit-text-and-tags", "replace the text and the tags of a note in a project", "update",
     dict(id="$q", content="Quartz samples arrive on Tuesday", tags=["tools"]), "q", "quartz"),
    ("edit-tags", "change only the tags", "update", dict(id="$n", tags=["music"]), "n", "violin"),
    ("append", "add to a note", "append", dict(id="$b", addition="Rotate them in spring"), "b", "rotate"),
    ("append-empty", "add nothing", "append", dict(id="$a", addition=" "), "a", "attic"),
    ("append-missing", "add to an ID that does not exist", "append", dict(id=MISSING, addition="x"), "", ""),
    ("read-first-version", "read the first version of an edited note", "get", dict(id="$a", version=1), "a", ""),
    ("read-unknown-version", "read a version that does not exist", "get", dict(id="$a", version=99), "a", ""),
    ("confirm", "mark a note as confirmed", "set_status", dict(id="$k", status="canonical"), "k", "금고에"),
    ("retire", "mark a note as wrong", "set_status", dict(id="$k", status="deprecated"), "k", "금고에"),
    ("retire-undo", "undo that", "undo", dict(id="$k"), "k", "금고에"),
    ("status-unknown", "set a status that does not exist", "set_status", dict(id="$k", status="maybe"), "k", "금고에"),

    ("delete", "delete a note", "forget", dict(id="$b"), "b", "walnut"),
    ("delete-again", "delete it again", "forget", dict(id="$b"), "b", "walnut"),
    ("delete-missing", "delete an ID that does not exist", "forget", dict(id=MISSING), "", ""),
    ("edit-deleted", "edit a deleted note", "update", dict(id="$b", content="Changed"), "b", "walnut"),
    ("append-deleted", "add to a deleted note", "append", dict(id="$b", addition="More"), "b", "walnut"),
    ("restore", "restore the deleted note", "undo", dict(id="$b"), "b", "walnut"),
    ("undo-to-first", "go back to the first version", "undo", dict(id="$a", to_version=1), "a", "zephyr"),
    ("undo-unknown-version", "go back to a version that does not exist", "undo", dict(id="$a", to_version=99), "a", "zephyr"),
    ("undo-missing", "undo on an ID that does not exist", "undo", dict(id=MISSING), "", ""),
    ("save-unchanged", "save one more note", "remember", dict(content="Copper kettle needs descaling", project="kitchen"), "c", "kettle"),
    ("undo-nothing", "undo on a note that never changed", "undo", dict(id="$c"), "c", "kettle"),
    ("delete-other", "delete that note", "forget", dict(id="$c"), "c", "kettle"),
    ("save-deleted-text", "save the deleted text again", "remember", dict(content="Copper kettle needs descaling", project="kitchen"),
     "d", "kettle"),
    ("list-trash", "list the trash", "list_recent", dict(n=20, in_trash=True), "", ""),
    # From here on the two sides hold different notes, so nothing may follow that depends on it.
    ("delete-korean", "delete a note that has an older change", "forget", dict(id="$k"), "k", "금고에"),
    ("restore-korean", "restore it", "undo", dict(id="$k"), "k", "금고에"),
    ("restore-beside-copy", "restore the deleted note beside its copy", "undo", dict(id="$c"), "c", "kettle"),
    ("edit-to-same-text", "give a note the text of another one in its project", "update",
     dict(id="$b", content="The zephyr charger is in the blue drawer"), "b", "zephyr"),
    ("undo-again", "undo right after a restore, on a note with an older change", "undo", dict(id="$k"), "k", "금고에"),
    ("save-empty", "save an empty text", "remember", dict(content="   "), "", ""),
    ("save-unknown-argument", "save with an argument that does not exist", "remember",
     dict(content="Marble samples arrive on Friday", colour="red"), "", ""),
]
WRITES = {"remember", "update", "append", "set_status", "forget", "undo"}
# The same argument under another name here.
OURS = {("get", "version"): "revision", ("undo", "to_version"): "to_revision"}


def calls():
    """Return every call in order, as (item, fact, call). The reads after a write belong to its item."""
    out = []
    for item, _, tool, args, about, word in STEPS:
        out.append((item, "result", dict(tool=tool, args=args, **(dict(save=about) if tool == "remember" and about else {}))))
        if tool in WRITES and about:
            out += [(item, "note", dict(tool="get", args=dict(id="$" + about))),
                    (item, "search", dict(tool="recall", args=dict(query=word, topK=10))),
                    (item, "list", dict(tool="list_recent", args=dict(n=20))),
                    (item, "trash", dict(tool="list_recent", args=dict(n=20, in_trash=True)))]
    return out


def day(text):
    return re.sub(r"\d{4}-\d\d-\d\d|[A-Z][a-z]{2} \d{1,2}, \d{4}", "<day>", text)


class Upstream:
    """Read the prose replies of upstream."""
    DONE = re.compile(r"(Stored\. ID|Updated entry|Appended to entry|Marked (memory|entry)|Moved entry|Restored entry|"
                      r"Reverted entry)")

    def __init__(self, ids):
        self.names = {v: k for k, v in ids.items()}

    def found(self, reply):
        return [self.names.get(i, "?") for i in re.findall(r"^(?:.*\b)?ID: ([0-9a-f-]{36})", reply["text"], re.MULTILINE)]

    def outcome(self, tool, reply):
        text = reply["text"]
        if tool in WRITES:
            if same := re.search(r"Not stored: this is a \d+% match with memory (\S+),", text):
                return "already saved as " + self.names.get(same[1], "?")
            return "done" if self.DONE.match(text) else "refused"
        if tool == "get":
            return "done" if "\nID: " in text else "refused"
        return "done" if self.found(reply) or re.match("Nothing found|No entries|The trash is empty", text) else "refused"

    def note(self, reply):
        if self.outcome("get", reply) == "refused":
            return None
        head, body = re.split(r"\nID: \S+\n", reply["text"], maxsplit=1)
        tags = (re.search(r"\[([^\[\]]*)\]\](?:\[.*\])?$", head) or ["", ""])[1].split(", ")
        given = {p: [t[len(p):] for t in tags if t.startswith(p)] for p in ("project:", "status:")}
        return dict(text=day(body), tags=sorted(t for t in tags if t and not t.startswith(("project:", "status:", "kind:"))),
                    project="".join(given["project:"]) or "none", status="".join(given["status:"]) or "active")


class Ours:
    """Read the results of this server."""

    def __init__(self, ids):
        self.names = {v: k for k, v in ids.items()}

    def found(self, reply):
        value = reply["value"]
        rows = value if isinstance(value, list) else value.get("results", []) if isinstance(value, dict) else []
        return [self.names.get(r["id"], "?") for r in rows]

    def outcome(self, tool, reply):
        if reply["isError"]:
            return "refused"
        if tool == "remember" and not reply["value"]["created"]:
            return "already saved as " + self.names[reply["value"]["id"]]
        return "done"

    def note(self, reply):
        if reply["isError"]:
            return None
        row = reply["value"]
        return dict(text=day(row["text"]), tags=sorted(row.get("tags", [])), project=row["project"],
                    status=row["status"])


def facts(side, replies):
    """Reduce the replies of one side to {item: fact}, in the same words for both sides."""
    out, about = {}, {s[0]: s[4] for s in STEPS}
    for (item, fact, call), reply in zip(calls(), replies, strict=True):
        tool, key = call["tool"], f"{item}: {fact}"
        if fact == "result":
            out[key] = side.outcome(tool, reply)
            if out[key] == "refused":
                out[f"{item}: error flag"] = "yes" if reply["isError"] else "no"
            elif tool == "get":
                out[key] = side.note(reply)["text"]
            elif tool == "list_recent":
                out[key] = ", ".join(side.found(reply))
            elif tool == "recall" and about[item]:
                found = side.found(reply)
                # Search by meaning may add notes that a word search does not, so only the named notes count.
                out[key] = ", ".join(f"{n.strip('!')} {'found' if n.strip('!') in found else 'not found'}" for n in about[item].split())
        elif fact == "note":
            note = side.note(reply)
            # A new note may get its status from upstream's language model. Only a status that a call set is compared.
            if note and not item.startswith(("confirm", "retire")):
                del note["status"]
            for name, value in (note or dict(text="unreadable")).items():
                out[f"{item}: {name}"] = ", ".join(value) or "none" if isinstance(value, list) else value
        elif fact == "search":
            out[key] = "found" if about[item] in side.found(reply) else "not found"
        else:
            out[key] = "listed" if about[item] in side.found(reply) else "not listed"
    return out


async def run_here():
    """Make every call on this server. Returns (ids, replies)."""
    ids, replies = {}, []
    async with serve() as server:
        for _, _, call in calls():
            args = {OURS.get((call["tool"], k), k): ids.get(v[1:], v) if isinstance(v, str) and v[:1] == "$" else v
                    for k, v in call["args"].items()}
            value = await server.call(call["tool"], **args)
            failed = isinstance(value, str)
            if call.get("save") and not failed and value["created"]:
                ids[call["save"]] = value["id"]
            replies.append(dict(value=value, isError=failed))
    return ids, replies


def record(checkout):
    """Run the calls on an upstream checkout without a network account, a token or the real home folder."""
    checkout = Path(checkout).resolve()
    head = subprocess.run(["git", "-C", checkout, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert head == COMMIT, f"The checkout is at {head}."
    shutil.copy(ROOT / "benchmarks/upstream_calls.ts", checkout / "scripts/ux-harness/compare-calls.ts")
    runs = dict(source="https://github.com/rahilp/second-brain-cloudflare", commit=COMMIT, recorded=date.today().isoformat(),
                license=(checkout / "LICENSE").read_text("utf-8"), calls=[c for _, _, c in calls()])
    with tempfile.TemporaryDirectory() as folder:
        given = Path(folder, "calls.json")
        given.write_text(json.dumps([c for _, _, c in calls()]))
        env = dict(PATH=os.environ["PATH"], HOME=folder, WRANGLER_SEND_METRICS="false", CI="1")
        for chat in ("no-model", "canned"):
            out = Path(folder, chat)
            subprocess.run(["node", "scripts/ux-run-ts.mjs", "scripts/ux-harness/compare-calls.ts", given, out, chat],
                           cwd=checkout, env=env, check=True)
            runs[chat] = json.loads(out.read_text())
    return runs


# Differences that are meant: (reason, facts). A fact that is in neither list and not the same on both sides fails the test.
DIFFERENT = [
    ("MCP has a flag for a failed call. Clients show and handle it. Upstream answers with a normal text",
     [f"{item}: error flag" for item in """
         save-too-large get-missing edit-empty edit-missing append-empty append-missing
         read-unknown-version delete-again delete-missing edit-deleted append-deleted undo-unknown-version undo-missing
         undo-nothing""".split()]),
    ("Every note has a project here. Without one it goes to `default`, as in the first version",
     ["save-without-project: project", "edit-tags: project"]),
    ("A project is a field of the note here, not a tag, so new tags do not remove it", ["edit-text-and-tags: project"]),
    ("Each field can be changed alone here", ["edit-tags: result", "edit-tags: tags"]),
    ("An empty note or query is a mistake of the caller", ["save-empty: result", "search-empty: result"]),
    ("A misspelled argument must not be dropped in silence", ["save-unknown-argument: result"]),
    ("The limit is 50 here and 20 upstream", ["search-many: result"]),
    ("Only the date stamp of an addition is written in another way", ["append: text", "restore: text"]),
    ("One project cannot hold the same text twice here, whatever brings the second copy",
     [f"restore-beside-copy: {fact}" for fact in ("result", "text", "search", "list", "trash")]
     + [f"edit-to-same-text: {fact}" for fact in ("result", "text", "search")]),
]
# Differences that nobody decided on. Upstream may be right.
OPEN = [
    ("Upstream says that the project does not exist and names the known ones. Here the answer is only empty, so a misspelled "
     "project looks like a project without a match", ["search-unknown-project: result"]),
    ("A restore is a change in the history here, so a second undo moves the note to the trash again. Upstream does not record "
     "the restore and undoes the change before it", [f"undo-again: {fact}" for fact in ("text", "list", "trash")]),
]
NOT_CHECKED = [
    ("What a language model decides upstream: merging or replacing a similar note, the first status, kind and importance of a "
     "note, digests, insights", "Cloudflare's model needs an account, and an invented answer would not be upstream's"),
    ("Upstream over its own `/mcp` address with sign-in", "its offline harness calls the same MCP server in the same process"),
    ("The delay until a new note is found on Cloudflare", "Vectorize runs only there. The harness keeps vectors in memory"),
    ("Search by meaning", "this test has no search model here, so only searches for words of a note are compared. "
     "Quality is measured apart"),
    ("Wording of the replies", "upstream answers in sentences, this server in JSON. Only what they say is compared"),
    ("Links, tasks, dates, digests, decisions, capsules, teams and REST", "not part of these calls"),
    ("`save_memory`, `search_memories`, `update_memory`, `delete_memory`", "upstream has no such tools"),
]
LISTED = [item for _, items in DIFFERENT + OPEN for item in items]


def unlisted(different):
    return [k for k in different if k not in LISTED]


def compared(here):
    """Return (same, different, depends on a model) as {item: (upstream, here)}."""
    saved = json.loads(RECORDED.read_text("utf-8"))
    without, canned = (facts(Upstream(run["ids"]), run["replies"]) for run in (saved["no-model"], saved["canned"]))
    same, different, unsure = {}, {}, {}
    for key in without | here:
        pair = without.get(key, "-"), here.get(key, "-")
        group = unsure if without.get(key) != canned.get(key) else same if pair[0] == pair[1] else different
        group[key] = pair
    # A refused call has an error flag and an unreadable note has no tags. The difference that causes it is listed already.
    parts = {k for k in different if "-" in different[k]}
    for key in parts:
        if any(k.split(": ")[0] == key.split(": ")[0] for k in different.keys() - parts):
            del different[key]
    return same, different, unsure


def render(same, different, unsure, broken):
    cell = lambda text: text.replace("\n", "<br>").replace("|", "\\|")
    saved = json.loads(RECORDED.read_text("utf-8"))
    listed = [("Different on purpose", DIFFERENT), ("Different, not decided", OPEN)]
    rows = {}
    for key, (value, _) in same.items():
        item, fact = key.split(": ", 1)
        rows.setdefault(item, []).append(f"{fact}: {value}")
    return "\n".join([
        "# The same calls on upstream and here", "",
        f"Generated by test_behaviour.py. Do not edit. Upstream: https://github.com/rahilp/second-brain-cloudflare/tree/{COMMIT}", "",
        f"{len(STEPS)} calls run in the same order on both sides with made-up notes. After each call that writes, the note is "
        "read again, searched by one of its words, and looked up in the list and in the trash. IDs and dates are replaced.", "",
        f"**{len(same)} facts are the same, {len(different)} differ, {len(unsure)} were left out because upstream's two runs disagree.**", "",
        "- **Here:** the real server, run again by every CI job, with a fake `gh` and without the search model.",
        f"- **Upstream:** replies recorded on {saved['recorded']}, not run in CI: it needs about 1 GB of packages and a model. They "
        "come from upstream's own offline harness: its real MCP server and a local D1 database, with its stand-ins for "
        "Cloudflare's AI and Vectorize. No Cloudflare account was used, so this is not a measurement of a deployed upstream.",
        "- Upstream ran twice, once without a chat model and once with the fixed answers of its harness. A fact that differs "
        "between the two runs is not compared.",
        "- Upstream answers a search in a library this small with nearly every note. \"Found\" on its side shows that the note is not "
        "hidden, not that the word was matched. [Search compared with upstream](benchmark.md) measures the quality.",
        "- All replies are in `test_behaviour_upstream.json`.", "",
        "CI fails when a fact that was the same differs, and when a listed difference disappears.", "",
        *[line for title, groups in listed for line in [
            f"## {title}", "", "| Call | Fact | Upstream | Here | Reason |", "|---|---|---|---|---|",
            *[f"| {k.replace(': ', ' | ')} | {cell(different[k][0])} | {cell(different[k][1])} | {reason} |"
              for reason, items in groups for k in items if k in different], ""]],
        *(["## Broken", "", "| Call | Fact | Upstream | Here |", "|---|---|---|---|",
           *[f"| {k.replace(': ', ' | ')} | {cell(different[k][0])} | {cell(different[k][1])} |" for k in broken], ""] if broken else []),
        "## Same", "", "| Call | What happens | Both sides |", "|---|---|---|",
        *[f"| {s[0]} | {s[1]} | {cell('; '.join(rows[s[0]]))} |" for s in STEPS if s[0] in rows], "",
        "## Not checked", "", "| What | Why |", "|---|---|",
        *[f"| {what} | {why} |" for what, why in NOT_CHECKED],
        *[f"| {k} | upstream's answer depends on its language model |" for k in unsure], "",
        "## Record upstream again", "",
        "Needed after a change of the calls or of the upstream commit. Uses no account, no token and an empty home folder.", "",
        "```sh", "git clone https://github.com/rahilp/second-brain-cloudflare.git upstream", f"git -C upstream checkout {COMMIT}",
        "(cd upstream && npm ci --ignore-scripts)",
        "RECORD_UPSTREAM=upstream uv run --locked python -m unittest test_behaviour", "```", ""])


class BehaviourTest(unittest.TestCase):
    maxDiff = None

    def test_same_calls_do_the_same(self):
        if checkout := os.environ.get("RECORD_UPSTREAM"):
            RECORDED.write_text(json.dumps(record(checkout), ensure_ascii=False, indent=1) + "\n", "utf-8")
        saved = json.loads(RECORDED.read_text("utf-8"))
        self.assertEqual((saved["commit"], saved["calls"]), (COMMIT, [c for _, _, c in calls()]),
                         "The recording is of other calls. Record upstream again.")
        ids, replies = asyncio.run(run_here())
        same, different, unsure = compared(facts(Ours(ids), replies))
        broken = unlisted(different)
        table = render(same, different, unsure, broken)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary, "a", encoding="utf-8") as file:
                file.write(table)
        self.assertEqual(broken, [], "\nNo longer the same as upstream:\n" + "\n".join(
            "{}: upstream {!r}, here {!r}".format(k, *different[k]) for k in broken))
        self.assertEqual([k for k in LISTED if k not in different], [], "Listed as different, but the same now.")
        if checkout or os.environ.get("UPDATE_BEHAVIOUR"):
            TABLE.write_text(table, "utf-8")
        self.assertEqual(TABLE.read_text("utf-8"), table, f"{TABLE.name} is out of date. Run with UPDATE_BEHAVIOUR=1.")

    def test_a_fact_that_breaks_is_named(self):
        saved = json.loads(RECORDED.read_text("utf-8"))["no-model"]
        here = facts(Upstream(saved["ids"]), saved["replies"])
        self.assertEqual(compared(here)[1], {})
        here["delete: search"] = "found"
        # A fact that is gone counts too, unless another fact of that call already says why.
        del here["edit: tags"], here["list: result"]
        self.assertEqual(unlisted(compared(here)[1]), ["list: result", "edit: tags", "delete: search"])


if __name__ == "__main__":
    unittest.main()
