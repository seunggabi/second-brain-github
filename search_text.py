"""Word matching for search, and text preparation for the static embedding model."""
import re

FILLER = {"방법", "법", "하는", "것", "관련", "대한", "위한", "절차", "요령",
          "how", "to", "a", "an", "the", "of", "in", "is", "with", "for"}
PARTICLE = re.compile(r"(?<=[가-힣]{2})(으로|에서|에게|까지|부터|은|는|이|가|을|를|의|에|로|와|과|도|만)$")
# The tokenizer splits these loanwords into unrelated syllables, so their English form carries the meaning.
LOANWORDS = {"레시피": "recipe", "릴리스": "release", "릴리즈": "release"}


def spaced(term):
    """Match a Korean term written with spaces inside, but only from the start of a word."""
    first, *rest = re.split(r"(?<=[가-힣])(?=[가-힣])", term)
    if not rest:
        return None
    # The first letters stay ahead of the word-start check so that the engine can skip to them quickly.
    head = re.escape(first)
    return re.compile(rf"{head}(?<!\w{head})" + "".join(rf"[^\S\n]*{re.escape(part)}" for part in rest))


def exact_match(query):
    """Score folded fields: 2 when every word appears as typed, 1 without particles or spacing, else 0."""
    words = query.split()
    terms = [(term, spaced(term)) for term in (PARTICLE.sub("", word) for word in words)]

    def score(fields):
        # A line break between fields keeps a spaced match from joining two of them.
        text = "\n".join(fields)
        if all(word in text for word in words):
            return 2
        return int(all(term in text or pattern is not None and pattern.search(text) is not None
                       for term, pattern in terms))
    return score


MAX_GRAMS = 64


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
    line = max((part for part in text.split("\n") if part.strip()),
               key=lambda part: sum(g in part.casefold() for g in wanted), default="")
    starts = [at for at in (line.casefold().find(g) for g in wanted) if at >= 0]
    start = max(0, min(min(starts, default=0) - size // 4, len(line) - size))
    return line[start:start + size].strip()


def prepare(text, tokenizer):
    """Return the words worth embedding, or the original text when nothing would remain."""
    kept = []
    for word in re.findall(r"\w+", text.casefold()):
        word = PARTICLE.sub("", word)
        if word in FILLER:
            continue
        if word in LOANWORDS:
            kept.append(LOANWORDS[word])
            continue
        pieces = [t.strip("▁") for t in tokenizer.encode(word, add_special_tokens=False).tokens]
        pieces = [p for p in pieces if p]
        shredded = len(pieces) > 1 and re.fullmatch("[가-힣]+", word) and all(len(p) == 1 for p in pieces)
        if not shredded:
            kept.append(word)
    return " ".join(kept) or text
