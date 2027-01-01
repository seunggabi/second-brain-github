"""Word matching for search, and text preparation for the static embedding model."""
import json
import re
import unicodedata
from bisect import bisect_right

FILLER = {"방법", "법", "하는", "것", "관련", "대한", "위한", "절차", "요령",
          "how", "to", "a", "an", "the", "of", "in", "is", "with", "for"}
PARTICLE = re.compile(r"(?<=[가-힣]{2})(으로|에서|에게|까지|부터|은|는|이|가|을|를|의|에|로|와|과|도|만)$")
# The tokenizer splits these loanwords into unrelated syllables, so their English form carries the meaning.
LOANWORDS = {"레시피": "recipe", "릴리스": "release", "릴리즈": "release"}


def fold(text):
    return unicodedata.normalize("NFKC", text).casefold()


def spaced(term):
    """Match a Korean term written with spaces inside, but only from the start of a word."""
    first, *rest = re.split(r"(?<=[가-힣])(?=[가-힣])", term)
    if not rest:
        return None
    # The first letters stay ahead of the word-start check so that the engine can skip to them quickly.
    head = re.escape(first)
    return re.compile(rf"{head}(?<!\w{head})" + "".join(rf"[^\S\n]*{re.escape(part)}" for part in rest))


def exact_match(query):
    """Score folded fields: 2 when every word appears as typed, 1 without particles or spacing or in a longer number, else 0."""
    words = query.split()
    # v2.1 is also the beginning of v2.10, which is another version.
    numbers = [re.compile((r"(?<!\d)" if word[0].isdecimal() else "") + re.escape(word) + (r"(?!\d)" if word[-1].isdecimal() else ""))
               for word in words if word[0].isdecimal() or word[-1].isdecimal()]
    terms = [(term, spaced(term)) for term in (PARTICLE.sub("", word) for word in words)]

    def score(fields):
        # A line break between fields keeps a spaced match from joining two of them.
        text = "\n".join(fields)
        # Plain loops: this runs for every note, where all() with a generator takes much longer.
        for word in words:
            if word not in text:
                break
        else:
            for number in numbers:
                if number.search(text) is None:
                    return 1
            return 2
        for term, pattern in terms:
            if term not in text and (pattern is None or pattern.search(text) is None):
                return 0
        return 1
    return score


MAX_GRAMS = 64


# How close in meaning, and how much of its letters in common, a note without the words of the query needs to be found, in
# percent. Measured with benchmarks/search.py, so the defaults belong to the pinned model.
NEEDED = dict(meaning=20, letters=34)
RANGES = dict(meaning=(10, 60), letters=(20, 100))
# The closest of many parts is close to anything by chance, so a long note needs more.
LONG_NOTE = 10


def needed_file():
    import hook

    return hook.home() / "search.json"


def needed():
    """Return the least values that the user chose. What is damaged or out of its range counts as not chosen."""
    try:
        found = json.loads(needed_file().read_text("utf-8"))
    except (OSError, ValueError, RecursionError):
        found = {}
    found = found if isinstance(found, dict) else {}
    return {k: v if type(v := found.get(k)) is int and RANGES[k][0] <= v <= RANGES[k][1] else default for k, default in NEEDED.items()}


def set_needed(name, value):
    import hook
    import store

    with store.locked(needed_file()):
        hook.replace(needed_file(), json.dumps(dict(needed(), **{name: value})) + "\n")


def quoted(query):
    """Return the quoted phrases of a folded query, and the query without its quote marks."""
    phrases = [" ".join(p.split()) for p in re.findall(r'"([^"]+)"', query) if p.strip()]
    return phrases, query.replace('"', " ") if phrases else query


def phrase_match(query):
    """Like exact_match, but a note must also hold every quoted phrase as written."""
    phrases, plain = quoted(query)
    score = exact_match(plain)
    if not phrases:
        return score

    def check(fields):
        # A phrase stays on one line, so it cannot join a note to its tags.
        texts = [" ".join(line.split()) for field in fields for line in field.split("\n")]
        return max(score(fields), 1) if all(any(p in t for t in texts) for p in phrases) else 0
    return check


def grams(query):
    """Split a folded query into Korean letter pairs and whole words of other scripts."""
    found = set()
    for word in re.findall(r"\w+", query):
        word = PARTICLE.sub("", word)
        if word in FILLER:
            continue
        if re.search("[가-힣]", word) and len(word) > 1:
            found.update(word[i:i + 2] for i in range(len(word) - 1))
        else:
            found.add(word)
    return found


def compared(query):
    """Return the grams to look up, or none for a query so long that looking them up would take seconds."""
    found = grams(query)
    return list(found) if len(found) <= MAX_GRAMS else []


def shared(query, texts):
    """Return for each text the share of the query's grams it holds, where a rare gram counts for more."""
    import numpy as np

    wanted, held, count = compared(query), bytearray(), 0
    for text in texts:
        held.extend([gram in text for gram in wanted])
        count += 1
    hits = np.frombuffer(held, bool).reshape(count, len(wanted))
    weights = np.log(1 + count / (1 + hits.sum(axis=0)))
    return hits @ weights / weights.sum() if wanted else np.zeros(count)


def snippet(query, text, size=200):
    """Return the line of the note that holds most of the query, cut to size around the first match."""
    wanted = compared(query)
    # Composed letters, so that the size counts syllables and a cut never splits one.
    line = max((part for part in unicodedata.normalize("NFC", text).split("\n") if part.strip()),
               key=lambda part: sum(g in fold(part) for g in wanted), default="")
    folded = fold(line)
    first = min((at for at in map(folded.find, wanted) if at >= 0), default=0)
    if len(folded) != len(line) > size:
        # Folding changed the length, so find the letter of the line that became the match.
        first = bisect_right(range(len(line)), first, key=lambda end: len(fold(line[:end]))) - 1
    start = max(0, min(first - size // 4, len(line) - size))
    return line[start:start + size].strip()


# The model reads about 512 tokens and ignores the rest, which Korean text reaches at about 1,500 letters.
PART = 1000


def parts(text, size=PART):
    """Split a long note for the model, at the end of a line or else of a word. Joined, the parts are the note."""
    out, start = [], 0
    while len(text) - start > size:
        middle, end = start + size // 2, start + size
        cut = text.rfind("\n", middle, end) + 1 or text.rfind(" ", middle, end) + 1 or end
        out.append(text[start:cut])
        start = cut
    return [*out, text[start:]]


def prepare(text, tokenizer):
    """Return the words worth embedding, or the original text when nothing would remain."""
    known, split = [], []
    for word in re.findall(r"\w+", text.casefold()):
        word = PARTICLE.sub("", word)
        if word in FILLER:
            continue
        if word in LOANWORDS:
            known.append(LOANWORDS[word])
            continue
        pieces = [t.strip("▁") for t in tokenizer.encode(word, add_special_tokens=False).tokens]
        pieces = [p for p in pieces if p]
        shredded = len(pieces) > 1 and re.fullmatch("[가-힣]+", word) and all(len(p) == 1 for p in pieces)
        (split if shredded else known).append(word)
    # Single syllables carry less meaning, so whole words count twice beside them. The copy goes last: a long text is cut there.
    return " ".join([*known, *split, *known] if split else known) or text
