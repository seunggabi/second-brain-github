"""Text preparation for the static embedding model, which has no context to absorb noisy tokens."""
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
