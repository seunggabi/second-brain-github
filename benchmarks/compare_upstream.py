"""Compare search with the upstream project and write docs/benchmark.md and the table in README.md.

usage: python benchmarks/compare_upstream.py UPSTREAM_CHECKOUT [quality] [upstream] [speed] [first-note]
       python benchmarks/compare_upstream.py --table
Without a part, all parts run. Each part replaces only its own results in benchmarks/results.json. docs/benchmark.md says how
to prepare the checkout. The search model of this project must be cached. No account is used.
"""
import hashlib
import json
import math
import os
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS, TABLE, PROBE = ROOT / "benchmarks/results.json", ROOT / "docs/benchmark.md", ROOT / "benchmarks/probe.txt"
# The tag installer-v4.2.8, upstream's release 4.2.8.
COMMIT = "310f26075ed09c48b55d2ccfc2bd9ff3490891ed"
# The kept scores of upstream were measured here. The sentence about the files is true for this pair only.
SCORED = "51af78bee3e3f7c275b86684a6ae0a095857bb01"
DATASET = dict(name="xiaowu0162/longmemeval-cleaned", file="longmemeval_s_cleaned.json",
               revision="98d7416c24c778c2fee6e6f3006e7a073259d48f",
               sha256="d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442")
SAMPLE = 50
# A busy computer measures the other programs. One run per core would already share the processor.
MAX_LOAD = (os.cpu_count() or 1) / 2


def machine():
    chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip() \
        if platform.system() == "Darwin" else ""
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2 ** 30
    return f"{chip or platform.machine()}, {os.cpu_count()} cores, {memory} GB, {platform.system()} {platform.release()}"


def probe():
    notes, questions = PROBE.read_text("utf-8").split("[notes]\n")[1].split("[questions]\n")
    notes = [line.split("|") for line in notes.splitlines() if line]
    # One minute apart, so that no answer is newer than another by more than an hour or so.
    sessions = [dict(id=k, text=t, createdAt=1_767_225_600_000 + i * 60_000) for i, (k, t) in enumerate(notes)]
    rows = [line.split("|") for line in questions.splitlines() if line]
    # Upstream's code only knows the question types of LongMemEval. The type does not change the search.
    return sessions, [dict(id=f"q{i:02d}", kind=kind, category="single-session-user", text=text, gold=gold.split(),
                           haystack=[s["id"] for s in sessions]) for i, (kind, text, gold) in enumerate(rows, 1)]


def longmemeval(checkout):
    """Read what upstream's download script made. As upstream does, leave out the questions without an answer."""
    folder = checkout / ".eval-cache/public/longmemeval"
    read = lambda name: [json.loads(line) for line in (folder / name).read_text("utf-8").split("\n") if line.strip()]
    return {s["id"]: s for s in read("corpus.jsonl")}, [q for q in read("questions.jsonl") if q["gold"]]


def stratified(questions, count):
    """Pick the same questions as upstream's `--stratified`: a share of each type, first in the file."""
    kinds = {}
    for q in questions:
        kinds.setdefault(q["category"], []).append(q)
    return [q for rows in kinds.values() for q in rows[:max(1, int(count * len(rows) / len(questions) + 0.5))]]


def score_here(sessions, questions):
    """Rank as the recall tool does, and score as upstream does: the share of the answers in the first 5 and 10."""
    import brain

    out = []
    for q in questions:
        rows = [sessions[k] for k in dict.fromkeys(q["haystack"])]
        # Upstream asks only for notes up to the day of the question.
        rows = sorted((s for s in rows if not q.get("date") or s["createdAt"] <= q["date"]), key=lambda s: -s["createdAt"])
        notes = [dict(id=s["id"], text=s["text"], project="default", tags=[], links=[], status="active",
                      created_at=datetime.fromtimestamp(s["createdAt"] / 1000, UTC).isoformat()) for s in rows]
        ranked, mode = brain.search(notes, q["text"], "", "hybrid", drop_weak=True)
        assert mode == "hybrid", "The search model is not cached."
        ids = [r["id"] for r in ranked[:10]]
        out.append(dict(id=q["id"], kind=q.get("kind", q["category"]), ranked=ids,
                        **{f"recall{k}": sum(g in ids[:k] for g in q["gold"]) / len(q["gold"]) for k in (5, 10)}))
    return out


def quality(checkout):
    sessions, questions = probe()
    known, asked = longmemeval(checkout)
    chosen = {q["id"] for q in stratified(asked, SAMPLE)}
    full = score_here(known, asked)
    return dict(probe=score_here({s["id"]: s for s in sessions}, questions), longmemeval=full,
                sample=[r for r in full if r["id"] in chosen])


def ask_upstream(checkout, sessions, questions, asked=()):
    """Run upstream's own evaluation code on its own copy of the open model weights. `asked` are IDs of LongMemEval."""
    shutil.copy(ROOT / "benchmarks/upstream_search.ts", checkout / "test/eval/compare-search.ts")
    with tempfile.TemporaryDirectory() as folder:
        given, out = Path(folder, "in.json"), Path(folder, "out.json")
        given.write_text(json.dumps(dict(sessions=sessions, questions=questions, longmemeval=list(asked))))
        subprocess.run(["node", "scripts/eval-run-ts.mjs", "test/eval/compare-search.ts", given, out], cwd=checkout, check=True,
                       env=dict(PATH=os.environ["PATH"], HOME=folder, WRANGLER_SEND_METRICS="false", CI="1"))
        return json.loads(out.read_text())


def upstream(checkout):
    chosen = [q["id"] for q in stratified(longmemeval(checkout)[1], SAMPLE)]
    return dict(ask_upstream(checkout, *probe(), chosen), commit=COMMIT)


def speed(checkout):
    """Time the search of the recall tool on made-up notes, with the note vectors already computed."""
    import brain

    load = os.getloadavg()[0]
    if load > MAX_LOAD:
        return dict(reason=f"the computer was busy: load {load:.0f}, limit {MAX_LOAD:.0f}")
    sessions, questions = probe()
    words = sorted({w for s in sessions for w in s["text"].split()})
    out = {}
    for count in (1000, 10_000):
        random.seed(count)
        notes = [dict(id=f"{i:032x}", text=" ".join(random.choices(words, k=random.randint(8, 30))) + f" {i}", project="default",
                      tags=[], links=[], status="active", created_at="2026-01-01T00:00:00+00:00") for i in range(count)]
        start = time.perf_counter()
        brain.search(notes, "first", "", "hybrid", drop_weak=True)
        first, runs = time.perf_counter() - start, []
        for _ in range(5):
            times = []
            for q in questions:
                start = time.perf_counter()
                brain.search(notes, q["text"], "", "hybrid", drop_weak=True)
                times.append((time.perf_counter() - start) * 1000)
            runs.append(round(sorted(times)[int(len(times) * 0.95)], 1))
        out[str(count)] = dict(p95_ms=runs, median=statistics.median(runs), worst=max(runs), first_search_s=round(first, 2))
    return dict(out, load_before=round(load, 1), load_after=round(os.getloadavg()[0], 1))


def first_note(checkout):
    """Install the committed files into an empty home, then save a note and find it again over MCP, with a fake GitHub."""
    code = """if 1:
        import asyncio
        from tests import test_contract
        async def run():
            async with test_contract.serve() as server:
                key = (await server.call("remember", content="The zephyr charger is in the blue drawer"))["id"]
                assert (await server.call("recall", query="zephyr"))["results"][0]["id"] == key
        asyncio.run(run())"""
    with tempfile.TemporaryDirectory() as folder:
        app = Path(folder, "app")
        app.mkdir()
        files = subprocess.run(["git", "-C", ROOT, "archive", "HEAD"], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", app], input=files, check=True)
        env = dict(PATH=os.environ["PATH"], HOME=folder, UV_CACHE_DIR=f"{folder}/uv", UV_PYTHON_DOWNLOADS="never")
        load, start = os.getloadavg()[0], time.perf_counter()
        subprocess.run(["uv", "sync", "--locked", "--no-dev", "-q"], cwd=app, env=env, check=True)
        installed = time.perf_counter() - start
        subprocess.run([app / ".venv/bin/python", "-c", code], cwd=app, env=env, check=True)
        return dict(install_s=round(installed, 1), total_s=round(time.perf_counter() - start, 1), load_before=round(load, 1))


def wilson(share, n):
    """The interval that upstream prints beside its scores."""
    z, d = 1.96, 1 + 1.96 ** 2 / n
    middle, half = (share + z * z / (2 * n)) / d, z * (share * (1 - share) / n + z * z / (4 * n * n)) ** 0.5 / d
    return max(0, middle - half), min(1, middle + half)


def mean(rows, key, kind=""):
    values = [r[key] for r in rows if r["kind"].startswith(kind)]
    return sum(values) / len(values)


def sign_test(gaps):
    """Return the questions won here, those won by upstream, and the exact two-sided p over the questions that differ.

    A gap is the score here minus the score upstream on one question.
    """
    wins, losses = sum(g > 1e-3 for g in gaps), sum(g < -1e-3 for g in gaps)
    n = wins + losses
    return wins, losses, min(1, 2 * sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / 2 ** n)


def better(gaps):
    """Name a side only if the sign test gives p < 0.05."""
    wins, losses, p = sign_test(gaps)
    return "no clear difference" if p >= 0.05 else "here" if wins > losses else "upstream"


def paired(ours, there):
    """Count the questions on which one side found more. The averages hide how few they are."""
    if not there:
        return ""
    theirs = {r["id"]: r["recall5"] for r in there["longmemeval"]}
    gaps = [r["recall5"] - theirs[r["id"]] for r in ours]
    return (f"In the first 5, this project found more on {sum(g > 0 for g in gaps)} questions and upstream on "
            f"{sum(g < 0 for g in gaps)}. The other {sum(g == 0 for g in gaps)} are equal.")


def untuned_groups():
    """Return the first run on the questions that were never used for tuning, and the numbers of each of its groups."""
    import untuned

    run, out = json.loads(untuned.RESULTS.read_text("utf-8"))[0], []
    found = {r["id"]: r for r in run["upstream"]["probe"]}
    for kind, name in untuned.NAMES.items():
        pairs = [(r, found[r["id"]]) for r in run["here"] if r["kind"] == kind]
        wins, losses, p = sign_test([a["recall5"] - b["recall5"] for a, b in pairs])
        out.append(dict(name=name, n=len(pairs), wins=wins, losses=losses, p=p, both=sum(a["recall5"] * b["recall5"] == 1 for a, b in pairs),
                        **{key: (sum(b[key] for _, b in pairs) / len(pairs), sum(a[key] for a, _ in pairs) / len(pairs))
                           for key in ("recall5", "recall10")}))
    for group, corrected in zip(out, untuned.holm([g["p"] for g in out]), strict=True):
        group |= dict(corrected=corrected, better="no clear difference" if corrected >= 0.05 else
                      "here" if group["wins"] > group["losses"] else "upstream")
    return run, out


def untuned_lines():
    """Return the section of the page about them."""
    run, groups = untuned_groups()
    small = lambda p: "< 0.0001" if p < 0.0001 else f"{p:.4f}"
    return [
        "## Questions that were never used for tuning", "",
        "380 made-up questions, scored once. The [plan](../benchmarks/untuned/README.md), the questions and the test were committed "
        "before the run, and nothing in them was changed after it. Each question has one right note among 456. The measure that decides is recall in the first 5.", "",
        "| Group | Questions | Upstream | This project | Only upstream found it | Only this project found it | Both | Neither | p | p, corrected | Better |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        *["| {name} | {n} | {0:.3f} | {1:.3f} | {losses} | {wins} | {both} | {neither} | {p} | {corrected} | {better} |".format(
            *g["recall5"], **dict(g, neither=g["n"] - g["wins"] - g["losses"] - g["both"], p=small(g["p"]), corrected=small(g["corrected"]))) for g in groups], "",
        "Questions that both or neither found are ties and are left out of the test. p is from the exact two-sided sign test, corrected for the three groups (Holm).", "",
        f"Versions: this project at `{run['commit'][:7]}`, upstream at `{run['upstream']['commit'][:7]}`, its release 4.2.8. "
        f"Run on {run['started'][:10]}, {run['machine']}, while other programs ran. Recall does not depend on that. No search time was measured.", "",
        "What these numbers do not show:", "",
        "- **A language model wrote the questions and notes, and a language model checked them. No person has read them.** They are cleaner than "
        "notes of real people. The numbers compare two searches on this set and do not say how often a search finds a real note.",
        "- **The set is harder for a search that leans on equal words.** A question shares no word with its right note that the script can see. "
        "Some other notes do share one with it.",
        "- **Korean and across languages: upstream ran with its default model, which is made for English.** With its multilingual bge-m3 it was not measured.",
        "- **Across languages both find little.** Most of the first 5 notes are in the language of the question: with Korean questions 95% here and 100% "
        "upstream, with English ones 90% and 96%. On the 8 probe questions of this kind this project finds all, but those were in view when a setting was chosen.",
        "- **Questions of one topic are related,** so the chance of naming a side wrongly can be higher than the 5% of the test.",
        "- **The plan expected fewer questions to differ in English:** 30%, and it was 43%. That lowers the chance to notice a difference, not the meaning of one that was noticed.",
        "- **The other half of the questions is open,** for work on the search. This project at the same version finds 0.256, 0.560 and 0.183 of them "
        "in the first 5, in the order of the table. Upstream was not run on them.", ""]


def rows(saved):
    """Return the table as (measure, upstream measured here, published by upstream, here, who is better)."""
    here, there = saved["quality"], saved.get("upstream")
    published = {"recall5": "0.850 (0.726 to 0.924)", "recall10": "0.893 (0.778 to 0.952)"}
    missing, out = "not measured", []

    def add(name, ours, theirs, key, kind="", note="-", tuned=False):
        a, b = mean(theirs, key, kind) if theirs else None, mean(ours, key, kind)
        named = "-"
        if theirs:
            found = {r["id"]: r[key] for r in theirs}
            named = better([r[key] - found[r["id"]] for r in ours if r["kind"].startswith(kind)])
            named += ", tuned on these questions" if tuned else ""
        out.append((name, missing if a is None else f"{a:.3f}", note, f"{b:.3f}", named))

    for key, top in (("recall5", 5), ("recall10", 10)):
        for g in untuned_groups()[1]:
            out.append((f"New questions, {g['name'][0].replace('Q', 'q') + g['name'][1:]} ({g['n']}), recall in the first {top}",
                        f"{g[key][0]:.3f}", "-", f"{g[key][1]:.3f}", g["better"] if top == 5 else "not tested"))
    for key, top in (("recall5", 5), ("recall10", 10)):
        add(f"LongMemEval \"s\", {SAMPLE} questions, recall in the first {top}", here["sample"], there and there["longmemeval"], key,
            note=published[key], tuned=True)
    for key, top in (("recall5", 5), ("recall10", 10)):
        add(f"LongMemEval \"s\", all {len(here['longmemeval'])} questions, recall in the first {top}", here["longmemeval"], None, key)
    for key, top, kind, name in ((*k, *n) for k in (("recall5", 5), ("recall10", 10)) for n in (
                       ("ko words", "Korean, same words"), ("ko meaning", "Korean, other words"), ("ko id", "Korean, codes and numbers"),
                       ("en words", "English, same words"), ("en meaning", "English, other words"),
                       ("en id", "English, codes and numbers"), ("cross", "question and note in different languages"))):
        n = sum(r["kind"] == kind for r in here["probe"])
        add(f"Probe set, {name} ({n}), recall in the first {top}", here["probe"], there and there["probe"], key, kind,
            tuned=kind in ("ko meaning", "cross"))
    for count in ("1000", "10000"):
        part = saved.get("speed", {})
        found, reason = part.get(count), f", {part['reason']}" if "reason" in part else ""
        out.append((f"Search among {int(count):,} notes, p95", missing, "-",
                    f"{found['median']} ms (worst of 5 runs {found['worst']} ms)" if found else missing + reason, "-"))
    first = saved.get("first-note")
    out.append(("Empty home to the first note saved and found", missing, "\"about two minutes\" with the desktop app",
                f"{first['total_s']} s, one run at load {first['load_before']:.0f}, without the GitHub sign-in and the search model" if first else missing, "-"))
    out.append(("Accounts", "Cloudflare", "-", "GitHub", "same"))
    out.append(("Programs to install before setup", "none with the desktop app", "-", "Node.js, Git, GitHub CLI, uv", "upstream"))
    return out


def short(saved):
    """Return the rows for the README: every row that upstream wins, and one row for each other subject."""
    found = rows(saved)
    chosen = ("50 questions", "all 500", "Korean, other", "English, other", "in different languages", "p95", "Empty home", "Accounts")
    return [r for r in found if r[4].startswith("upstream") or "first 10" not in r[0] and any(word in r[0] for word in chosen)]


def markdown(found):
    return ["| Measure | Upstream, measured here | Published by upstream, not measured here | This project | Better |",
            "| --- | --- | --- | --- | --- |", *[f"| {' | '.join(row)} |" for row in found]]


def table():
    saved = json.loads(RESULTS.read_text("utf-8"))
    here, there = saved["quality"], saved.get("upstream")
    source = f"https://github.com/rahilp/second-brain-cloudflare/blob/{COMMIT}"
    scored, kept = there.get("commit", COMMIT) if there else COMMIT, []
    if scored != COMMIT:
        assert scored == SCORED, "Run the part upstream again."
        kept = [f"**The scores of upstream were measured at `{scored[:7]}`, not at this release.** They were kept after "
                "comparing the names of all files that changed between the two. None is in `test/eval`, none is an evaluation "
                "script, and `package.json` and its lock file are the same. In `src` four changed: `env.ts` (the version number), "
                "`memory/validity.ts`, `when/input.ts` and `when/timezone.ts` (the reading of dates that a caller gives). The "
                "evaluation gives none.", ""]
    kinds = sorted({r["kind"] for r in here["longmemeval"]})
    low, high = wilson(mean(here["sample"], "recall5"), SAMPLE)
    used = {r["id"] for r in here["sample"]}
    unused = [r for r in here["longmemeval"] if r["id"] not in used]
    lines = [
        "# Search compared with upstream", "",
        "Generated by benchmarks/compare_upstream.py from benchmarks/results.json and benchmarks/untuned.json, which hold the rank of every question. Do not edit.", "",
        f"Upstream is [Second Brain Cloudflare](https://github.com/rahilp/second-brain-cloudflare/tree/{COMMIT}) at `{COMMIT[:7]}`, "
        "its release 4.2.8.", "",
        *kept,
        *markdown(rows(saved)), "",
        "For a row of questions, \"Better\" names a side only if the exact two-sided sign test over the questions on which the two differ gives p < 0.05. \"Tuned on these questions\" marks rows whose questions "
        "were in view when a setting of this project was chosen. \"New questions\" were never used for that, and their p is corrected for three groups.", "",
        f"Published numbers: the scores are from upstream's [LONGMEMEVAL.md]({source}/test/eval/LONGMEMEVAL.md), where they are called "
        f"sample results, with the 95% interval in brackets. \"About two minutes\" is from its [README]({source}/README.md). The run of "
        f"upstream's code at `{scored[:7]}` gave the same scores to three decimals, overall and for each type of question.", "",
        *untuned_lines(),
        "## What the other numbers do not show", "",
        "- **Upstream was not measured on Cloudflare.** That needs an account. Its search code, its scoring code and the open BGE model "
        "weights ran on this computer through its own offline evaluation, which keeps vectors in memory. Upstream says itself that "
        "these vectors are not identical to those of Cloudflare.",
        "- **Speed of upstream is not measured.** Network, D1 and Vectorize make up its search time, and none of them is here.",
        f"- **{SAMPLE} questions are few.** The interval for this project in the first 5 is {low:.3f} to {high:.3f}. A gap inside it is no proof. "
        f"{paired(here['sample'], there)}",
        f"- **Two settings were chosen on the same {SAMPLE} questions, so the scores here can be a little too good.** Long notes are "
        "compared in parts of up to 1,000 characters, and such a note is weak below a similarity of 0.3. Both numbers were picked with "
        f"these {SAMPLE} questions and some conversations of this data in view. On the other {len(unused)} questions this project scores "
        f"{mean(unused, 'recall5'):.3f} in the first 5 and {mean(unused, 'recall10'):.3f} in the first 10. Before notes were compared "
        "in parts it was 0.826 and 0.880. These questions had been scored once before the limit was set, and gave the same with 0.2 and 0.3.",
        f"- **All 500 questions were not run on upstream.** The reason is the cost: {SAMPLE} took 39 minutes here on a busy computer, so "
        "all would take this computer about 6.5 hours. That is a calculation, not a measurement. Upstream estimates 8 to 9 hours.",
        "- **On all 500 questions, no search can score above 0.933 with upstream's method.** It searches only notes up to the date of "
        "the question. In 46 questions an answer has a later date in upstream's copy of the data, in none of the sample. The likely "
        "cause is that a conversation shared by several questions keeps one date. This was not checked in the original file.",
        "- **500 or 470 questions.** Upstream's text speaks of 470, without the 30 that have no answer. At this version its code drops "
        "none of them, so all 500 are scored here.",
        "- **This project can return fewer than 10 results.** It leaves out weak ones, upstream always fills the list. That can only lower the scores here.",
        "- **The probe set is small and made up by this project.** It was committed before any search ran on it. A few questions decide a row.",
        "- **The gain on the Korean probe questions in other words, 0.500 to 0.667, is not proof of a better search.** They were in view when the "
        "weight of split Korean words was chosen. The same holds for the questions in another language than the note, 0.750 to 1.000. Of 40 other Korean questions that were scored once, 14 were found before that change and 16 after it.",
        "- **Upstream's default model, bge-small-en-v1.5, is made for English.** The model is a setting, and its code also handles the "
        "multilingual bge-m3. That was not measured. It could change the rows with Korean, also those that this project wins.",
        "- **Search time here** starts with the note vectors in memory. It leaves out the check of GitHub before each search, which "
        "needs the network. Notes are random words.",
        "- **The time to the first note is one run.** Each run downloads about 80 MB of packages again, so the network counts too.",
        "- **The first note** was saved through MCP with a stand-in for GitHub and found by its words. Signing in, answering setup and "
        "the download of the search model (about 530 MB) come on top.", "",
        "## LongMemEval by type of question", "", "Recall in the first 5.", "",
        f"| Type | Upstream, {SAMPLE} | This project, {SAMPLE} | This project, all |", "| --- | --- | --- | --- |",
        *["| {} | {} | {:.3f} ({}) | {:.3f} ({}) |".format(
            k, f"{mean(there['longmemeval'], 'recall5', k):.3f}" if there else "not measured", mean(here["sample"], "recall5", k),
            sum(r["kind"] == k for r in here["sample"]), mean(here["longmemeval"], "recall5", k),
            sum(r["kind"] == k for r in here["longmemeval"])) for k in kinds], "",
        "## Setup", "", "Upstream, by its README: download the desktop app, choose a password, sign in to Cloudflare. "
        "Or: the deploy button and a form with a token, or three commands. None of these was run.", "",
        "This project: clone, run one command, then answer four questions. See [Install](../README.md#install).", "",
        "## Data and computer", "",
        f"- LongMemEval: `{DATASET['name']}`, `{DATASET['file']}`, revision `{DATASET['revision']}`, SHA-256 `{DATASET['sha256']}`, MIT. "
        "Wu et al., ICLR 2025. Not part of this repository.",
        f"- Probe set: [benchmarks/probe.txt](../benchmarks/probe.txt), SHA-256 `{here['probe_sha256']}`.",
        *[f"- `{name}`: {part['measured']}, {part['machine']}" + (f", load average {part['load_before']} at the start" if "load_before" in part else "")
          + (". The code of this project has changed since." if part.get("stale") else "")
          for name, part in saved.items()], "",
        "## Repeat it", "", "Downloads about 1.8 GB for upstream. The search model of this project must be in the cache: "
        "one search by meaning in the installed server puts it there. Speed is left out when the computer is busy.", "",
        "```sh", "git clone https://github.com/rahilp/second-brain-cloudflare.git upstream", f"git -C upstream checkout {COMMIT}",
        "(cd upstream && npm ci --ignore-scripts && node scripts/eval-fetch-public.mjs longmemeval)",
        "uv run --locked python benchmarks/compare_upstream.py upstream", "```", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    os.environ["HF_HUB_OFFLINE"] = "1"
    sys.path.insert(0, str(ROOT / "src"))
    parts = dict(quality=quality, upstream=upstream, speed=speed)
    parts["first-note"] = first_note
    if sys.argv[1:] != ["--table"]:
        source = Path(sys.argv[1]).resolve()
        head = subprocess.run(["git", "-C", source, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        assert head == COMMIT, f"The checkout is at {head}."
        for name in sys.argv[2:] or parts:
            result = parts[name](source)
            saved = json.loads(RESULTS.read_text("utf-8")) if RESULTS.exists() else {}
            saved[name] = dict(measured=date.today().isoformat(), machine=machine(), probe_sha256=hashlib.sha256(PROBE.read_bytes()).hexdigest(), **result)
            # One question per line keeps a later change readable.
            RESULTS.write_text(json.dumps(saved, ensure_ascii=False, separators=(",", ":")).replace('},{"id"', '},\n{"id"') + "\n", "utf-8")
    TABLE.write_text(table(), "utf-8")
    readme = (ROOT / "README.md").read_text("utf-8")
    before, rest = readme.split("--table -->\n")
    after = rest.split("<!-- /benchmark -->")[1]
    rowed = "\n".join(markdown(short(json.loads(RESULTS.read_text("utf-8")))))
    (ROOT / "README.md").write_text(f"{before}--table -->\n\n{rowed}\n\n<!-- /benchmark -->{after}", "utf-8")
