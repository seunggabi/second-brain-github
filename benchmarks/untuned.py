"""Compare search with upstream on questions that were never used for tuning. The plan is benchmarks/untuned/README.md.

usage: python benchmarks/untuned.py check                  look for mistakes in the questions, without any search
       python benchmarks/untuned.py size                   how many questions the sign test needs
       python benchmarks/untuned.py run UPSTREAM_COPY      score the closed half, once for each version of src/
       python benchmarks/untuned.py open                   score the open half, this project only, writes nothing
UPSTREAM_COPY is a copy of upstream's checkout with its packages and model weights. Files are written into it.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from functools import cache
from math import comb
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_upstream  # noqa: E402

ROOT = compare_upstream.ROOT
FOLDER, RESULTS = ROOT / "benchmarks/untuned", ROOT / "benchmarks/untuned.json"
KINDS = {"ko": "ko meaning", "en": "en meaning", "cross": "cross"}
NAMES = {"ko meaning": "Korean, other words", "en meaning": "English, other words", "cross": "Question and note in different languages"}
OLD = ("other_words.txt", "other_words_2.txt", "probe.txt", "sentences.txt", "standing.txt")
MODELS = ("bge-small-en-v1.5-5c38ec7c405e", "bge-reranker-base-2cfc18c9415c")
# Words that carry no subject. They may stand in a question and in its note.
STOP = set("""a about after again all also am an and any anything are as at away be because been before being both but by can cannot
    could did do does doing don done down each either else ever every few for from get gets getting go goes going got had has have he
    her hers him his how i if in into is isn it its just keep kept last let long made make many may me more most much must my need
    never new next no not now of off often old on once one only or other our ours out over own per put same she should since so some
    something still such t than that the their them then there these they thing things this those three to too two under until up us
    use used very want was way we went were what when where which while who whom whose why will with without won would yet you your s
    first again always anyone d ll re ve m""".split())
# Pairs of Korean letters that are endings or question words.
GRAMMAR = set("""에서 에게 에는 에도 으로 로는 까지 부터 마다 보다 처럼 이나 이고 이다 니다 하는 하고 하기 하면 하지 한다 했다 해야 해서
    하게 하러 하려 려고 려면 으면 면서 는데 은데 인데 지만 거나 어서 아서 어야 아야 여야 야지 야하 는지 은지 을지 할지 었다 았다 였다 된다 되는 되면 되어 돼서
    있는 있다 있어 있을 있나 있던 없는 없다 없이 없어 않는 않는다 않게 않고 않다 지않 어디 언제 무엇 무슨 누가 누구 어떤 어떻 떻게 얼마 마나 우리 그때 이번 지난
    에만 때는 때마 것은 것을 것이 는다 을때 들은 들이 들을 들에 에겐 라고 다고 어도 아도""".split())

PARTICLE = re.compile("(은|는|이|가|을|를|에|의|도|만|와|과|로|으로|에서|에는|까지|부터|보다|마다)$")
# Korean words of one letter that count, point or ask.
SMALL = set("한 두 세 네 몇 안 못 더 덜 다 잘 꼭 왜 것 게 걸 데 때 날 달 해 수 등 뒤 앞 위 밑 속 쪽 번 개 살 명 분 시 년 주 일 내 나 그 이 저 전 후 중 둘 새 첫 큰 는 은".split())


def topics(path):
    """Return [[(ID, note, question or "")]], one list for each topic of a file."""
    out, count = [], 0
    for line in path.read_text("utf-8").splitlines():
        if line.startswith("["):
            out.append([])
        elif line and not line.startswith("#"):
            count += 1
            note, _, question = line.partition("|")
            out[-1].append((f"{path.stem}-{count:02d}", note, question))
    return out


def files(half):
    """The odd files are closed, the even files are open. Decided before the first question was written."""
    return [p for p in sorted(FOLDER.glob("*.txt")) if int(p.stem[-2:]) % 2 == (half == "closed")]


def load(half):
    """Return the notes and questions of one half, in the shape that compare_upstream.probe() returns."""
    found = [(path, *row) for path in files(half) for topic in topics(path) for row in topic]
    # An order that follows from the ID alone, so that no group is newer than another.
    found.sort(key=lambda row: hashlib.sha256(row[1].encode()).hexdigest())
    sessions = [dict(id=key, text=note, createdAt=1_767_225_600_000 + i * 60_000) for i, (_, key, note, _) in enumerate(found)]
    everything = [s["id"] for s in sessions]
    return sessions, [dict(id=f"q-{key}", kind=KINDS[path.stem[:-2]], category="single-session-user", text=question, gold=[key],
                           haystack=everything) for path, key, _, question in sorted(found, key=lambda row: row[1]) if question]


def stems(text):
    """Return what a text says apart from grammar: word stems, numbers, pairs of Korean letters and Korean words of one letter."""
    latin = set(re.findall(r"[a-z0-9]+", text.lower().replace("'", " "))) - STOP
    korean = re.findall(r"[가-힣]+", text)
    single = {bare for w in korean if len(bare := PARTICLE.sub("", w) or w) == 1}
    return {re.sub(r"(ings?|ed|es|s|ly|ers?|e)$", "", w) if len(w) > 4 and w.isalpha() else re.sub(r"(?<=..)s$", "", w) for w in latin} \
        | single - SMALL | {w[i:i + 2] for w in korean for i in range(len(w) - 1)} - GRAMMAR


def shared(one, other):
    """Return what two texts have in common apart from grammar."""
    a, b = stems(one), stems(other)
    return {x for x in a for y in b if x == y or (len(x) > 4 and len(y) > 4 and x[:5] == y[:5])}


def spoken(text):
    """Write the numbers up to 99 as Korean words, so that 30 and 삼십 are the same."""
    def word(found):
        tens, ones = divmod(int(found[0]), 10)
        return ("" if not tens else "십" if tens == 1 else " 일이삼사오육칠팔구"[tens] + "십") + ("" if tens and not ones else "영일이삼사오육칠팔구"[ones])
    return re.sub(r"(?<!\d)\d{1,2}(?!\d)", word, text) if re.search("[가-힣]", text) else text


def old_lines():
    """Return every sentence of the older question files with its file, however the file separates them."""
    return [(name, part.strip()) for name in OLD for line in (ROOT / "benchmarks" / name).read_text("utf-8").splitlines()
            if not line.startswith(("#", "[")) for part in re.split(r"[|;]", line) if len(part) > 5]


def alike():
    """Return pairs of a new and an old text, the most alike first: (share of the shorter one, stems in common, key, new, file, old)."""
    new = [(key, text) for path in sorted(FOLDER.glob("*.txt")) for topic in topics(path) for key, *both in topic for text in both if text]
    old, out = [(name, text, stems(spoken(text))) for name, text in old_lines()], []
    for key, text in new:
        mine = stems(spoken(text))
        for name, there, theirs in old:
            both = shared(spoken(text), spoken(there)) if mine & theirs else set()
            if len(both) > 1:
                out.append((len(both) / min(len(mine), len(theirs)), len(both), key, text, name, there))
    return sorted(out, reverse=True)


def pieces(text):
    text = re.sub(r"[^0-9a-z가-힣]+", " ", text.lower()).strip()
    return frozenset(text[i:i + 3] for i in range(max(1, len(text) - 2)))


def check():
    """Return the mistakes that a script can see. That only one note answers a question is not among them."""
    out, lines = [], []
    for path in sorted(FOLDER.glob("*.txt")):
        kind = path.stem[:-2]
        for topic in topics(path):
            asked = [q for _, _, q in topic if q]
            lures = [note for _, note, q in topic if not q]
            if not any(shared(note, q) for note in lures for q in asked):
                out.append(f"{topic[0][0]}: no note without a question uses a word of a question of its topic")
            for key, note, question in topic:
                lines += [(key, note), *([(key, question)] if question else [])]
                if question and (same := shared(note, question)):
                    out.append(f"{key}: note and question share {sorted(same)}")
                korean = [bool(re.search("[가-힣]", text)) for text in (note, question) if text]
                wrong = korean[0] == korean[-1] if kind == "cross" and question else kind != "cross" and set(korean) != {kind == "ko"}
                if wrong:
                    out.append(f"{key}: wrong language")
                if "|" in question:
                    out.append(f"{key}: more than one question")
    known = [(key, text, pieces(text)) for key, text in old_lines()]
    for key, text in lines:
        mine = pieces(text)
        out += [f"{key}: nearly the same as {other}: {text} / {there}" for other, there, theirs in known
                if 2 * len(mine & theirs) >= len(mine | theirs)]
        known.append((key, text, mine))
    return out + [f"{key}: says much of {name}: {text} / {old}" for share, count, key, text, name, old in alike() if share >= 0.6 and count > 2]


# The smallest p of three must pass this one (Holm), so the number of questions is calculated with it.
LEVEL = 0.05 / len(NAMES)


@cache
def noticed(differ, ahead):
    """The chance of p < LEVEL when `differ` questions are found by one side only, each with the chance `ahead` by the better side."""
    most = max((k for k in range(differ // 2 + 1) if 2 * sum(comb(differ, i) for i in range(k + 1)) < LEVEL * 2 ** differ), default=-1)
    return sum(comb(differ, i) * (1 - ahead) ** i * ahead ** (differ - i) for i in range(most + 1))


def power(n, share, gap):
    """The chance that the exact two-sided sign test gives p < LEVEL.

    n questions, of which a share is found by one side only. The better side finds the part `gap` of all questions more.
    """
    ahead = (share + gap) / 2 / share
    return sum(comb(n, d) * share ** d * (1 - share) ** (n - d) * noticed(d, ahead) for d in range(n + 1))


def holm(ps):
    """Correct p for several tests: the smallest times their number, the next times one less, and never below the one before."""
    out, last = [0] * len(ps), 0
    for place, i in enumerate(sorted(range(len(ps)), key=ps.__getitem__)):
        out[i] = last = max(last, min(1, ps[i] * (len(ps) - place)))
    return out


def summary(ours, theirs, first):
    """Return two lines for each group. Questions with the same result on both sides are ties and do not count in the test.

    Only the first run names a side.
    """
    there, out, tests = {r["id"]: r for r in theirs}, [], []
    for kind, name in NAMES.items():
        for key in ("recall5", "recall10"):
            pairs = [(r[key], there[r["id"]][key]) for r in ours if r["kind"] == kind]
            wins, losses, p = compare_upstream.sign_test([a - b for a, b in pairs])
            if key == "recall5":
                tests.append((len(out), p, wins > losses))
            out.append(f"{name} ({len(pairs)}), first {key[6:]}: upstream {sum(b for _, b in pairs) / len(pairs):.3f}, here "
                       f"{sum(a for a, _ in pairs) / len(pairs):.3f}, only upstream {losses}, only here {wins}, ties "
                       f"{len(pairs) - wins - losses}")
    # Only the main measure names a side.
    for (line, p, ahead), corrected in zip(tests, holm([p for _, p, _ in tests]), strict=True):
        named = "for orientation only" if not first else "no clear difference" if corrected >= 0.05 else "here" if ahead else "upstream"
        out[line] += f", p = {p:.4f}, corrected {corrected:.4f}: {named}"
    return out


def git(*arguments, at=ROOT):
    return subprocess.run(["git", "-C", at, *arguments], capture_output=True, text=True, check=True).stdout.strip()


def closed_digest():
    return hashlib.sha256(b"".join(p.read_bytes() for p in files("closed"))).hexdigest()


def kept_runs(root=ROOT):
    """Return the runs in the result file. Refuse when this checkout has none but another commit of this clone does."""
    path = root / RESULTS.relative_to(ROOT)
    if path.exists():
        return json.loads(path.read_text("utf-8"))
    known = git("log", "--all", "--format=%h", "--", str(path.relative_to(root)), at=root)
    assert not known, f"The closed half was scored already. Bring benchmarks/untuned.json here first, it is in {' '.join(known.split())}."
    return []


def kept_scores(runs, digest, src_tree):
    """Return upstream's scores of an earlier run, or None. Refuse a second run of one version, and any run after the questions changed."""
    assert all(r["set_sha256"] == digest for r in runs), "The closed questions changed after they were measured."
    assert src_tree not in [r["src_tree"] for r in runs], "This version was scored already. The closed half is used once."
    return next((r["upstream"] for r in runs if r["upstream"]["commit"] == compare_upstream.COMMIT), None)


def run(checkout):
    assert not git("status", "--porcelain", "--", "src", "benchmarks"), "Commit src/ and benchmarks/ first."
    assert git("rev-parse", "HEAD", at=checkout) == compare_upstream.COMMIT, "Another version of upstream."
    # Upstream's code would download missing weights.
    assert all((checkout / ".eval-cache/models" / name).is_dir() for name in MODELS), "The model weights of upstream are missing."
    assert not check(), "The questions have mistakes."
    digest = closed_digest()
    runs = kept_runs()
    mine = git("rev-parse", "HEAD:src")
    there = kept_scores(runs, digest, mine)
    row = dict(started=datetime.now(UTC).isoformat(timespec="seconds"), commit=git("rev-parse", "HEAD"), src_tree=mine, set_sha256=digest,
               machine=compare_upstream.machine(), load_before=round(os.getloadavg()[0], 1))
    sessions, questions = load("closed")
    row["here"] = compare_upstream.score_here({s["id"]: s for s in sessions}, questions)
    row["upstream"] = there or dict(probe=compare_upstream.ask_upstream(checkout, sessions, questions)["probe"], commit=compare_upstream.COMMIT)
    failed = [r["id"] for r in row["upstream"]["probe"] if r.get("error")]
    assert not failed, f"Upstream's evaluation failed on {failed}."
    row["ended"] = datetime.now(UTC).isoformat(timespec="seconds")
    RESULTS.write_text(json.dumps([*runs, row], ensure_ascii=False, separators=(",", ":")).replace('},{"id"', '},\n{"id"') + "\n", "utf-8")
    print(*summary(row["here"], row["upstream"]["probe"], first=not runs), "Commit benchmarks/untuned.json now.", sep="\n")


if __name__ == "__main__":
    os.environ["HF_HUB_OFFLINE"] = "1"
    sys.path.insert(0, str(ROOT / "src"))
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "check":
        mistakes = check()
        for half in ("closed", "open"):
            notes, asked = load(half)
            print(half, f"{len(notes)} notes,", ", ".join(f"{sum(q['kind'] == k for q in asked)} {k}" for k in NAMES))
        print(*mistakes, f"{len(mistakes)} mistakes", sep="\n")
        sys.exit(bool(mistakes))
    elif command == "size":
        for gap, share in ((0.10, 0.20), (0.15, 0.20), (0.15, 0.30), (0.25, 0.30), (0.25, 0.40)):
            # Up to the last size that is too small: the chance goes up and down a little from one size to the next.
            need = next(n for n in range(300, 9, -1) if power(n, share, gap) < 0.8) + 1
            print(f"difference {gap:.2f}, {share:.0%} of the questions differ: {need} questions")
    elif command == "run":
        run(Path(sys.argv[2]).resolve())
    elif command == "open":
        notes, asked = load("open")
        found = compare_upstream.score_here({s["id"]: s for s in notes}, asked)
        print(*[f"{name}: {compare_upstream.mean(found, 'recall5', kind):.3f} in the first 5" for kind, name in NAMES.items()], sep="\n")
    else:
        sys.exit(__doc__)
