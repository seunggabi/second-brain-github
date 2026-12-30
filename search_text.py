"""Text preparation for the static embedding model, which has no context to absorb noisy tokens."""
import re

FILLER = {"방법", "법", "하는", "것", "관련", "대한", "위한", "절차", "요령",
          "how", "to", "a", "an", "the", "of", "in", "is", "with", "for"}
PARTICLE = re.compile(r"(?<=[가-힣]{2})(으로|에서|에게|까지|부터|은|는|이|가|을|를|의|에|로|와|과|도|만)$")
# Korean spacing varies between writers. Spaces between two words of other scripts still separate them.
KOREAN_GAP = re.compile(r"(?<=[가-힣])[^\S\n]+|(?<![^\S\n])[^\S\n]++(?=[가-힣])")
# The tokenizer splits these loanwords into unrelated syllables, so their English form carries the meaning.
LOANWORDS = {"레시피": "recipe", "릴리스": "release", "릴리즈": "release"}


def join_korean(text):
    return KOREAN_GAP.sub("", text)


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
