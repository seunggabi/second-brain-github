"""Try another local embedding model beside the active one, on made-up sentences. Changes nothing.

A model is a folder with config.json, tokenizer.json and model.safetensors. An adapter is anything with name,
license and encode(texts) that returns one vector per text.
"""
import re
import time
from pathlib import Path
from types import SimpleNamespace

import brain

NOTES = ("Change the engine oil of the car every ten thousand kilometres",
         "The puppy gets its vaccination in March",
         "Bread needs flour, water, salt and yeast",
         "Rent is paid on the fifth of each month",
         "Renew the passport six months before it ends",
         "제주도 여행은 첫날 성산일출봉에 간다",
         "치과 정기검진은 여섯 달마다 예약한다",
         "Database backups run every night")
# (query, position of the note that answers it)
QUERIES = (("vehicle maintenance", 0), ("dog shots", 1), ("how to bake a loaf", 2), ("housing payment", 3),
           ("travel document expiry", 4), ("관광 일정", 5), ("teeth appointment", 6), ("data copies", 7))


def stated_license(folder):
    try:
        card = (Path(folder) / "README.md").read_text("utf-8")
    except (OSError, UnicodeError):
        return "unknown: no model card in the folder"
    found = re.search(r"^license:\s*(\S+)", card, re.MULTILINE)
    return found[1] if found else "unknown: the model card names none"


def adapter(folder):
    """Load the model in a folder, or the active model for the word `active`. Never downloads."""
    if folder == "active":
        folder = brain.cached_model()
        if not folder:
            raise ValueError("The active search model is not on this computer yet.")
        name, license = brain.MODEL, "MIT (recorded by this program, not read from the model files)"
    else:
        name, license = Path(folder).name, stated_license(folder)
    if not all((Path(folder) / file).is_file() for file in brain.MODEL_FILES):
        raise ValueError(f"A model folder needs {', '.join(brain.MODEL_FILES)}.")
    from model2vec_rs import StaticModel

    return SimpleNamespace(name=name, license=license, encode=StaticModel.from_pretrained(str(folder)).encode)


def evaluate(model):
    import numpy as np

    def unit(texts):
        vectors = np.asarray(model.encode(list(texts)), dtype=float)
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)

    start = time.perf_counter()
    notes, queries = unit(NOTES), unit(query for query, _ in QUERIES)
    seconds = time.perf_counter() - start
    order = np.argsort(-(queries @ notes.T), axis=1)
    ranks = [list(row).index(answer) + 1 for row, (_, answer) in zip(order, QUERIES)]
    return dict(model=model.name, license=model.license, dimensions=notes.shape[1],
                found_in_top_3=f"{sum(r <= 3 for r in ranks)}/{len(ranks)}",
                mean_reciprocal_rank=round(sum(1 / r for r in ranks) / len(ranks), 3),
                seconds=round(seconds, 3), answer_ranks=ranks)


def compare(first, second):
    # Each model keeps its own vectors here, so different sizes never meet the stored ones.
    return dict(results=[evaluate(adapter(first)), evaluate(adapter(second))],
                note="Made-up probes only. Your notes, the search index and the active model did not change.")
