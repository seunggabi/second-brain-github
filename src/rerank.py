"""An optional second pass: a model on this computer puts the first results of recall in a better order. Off until a person turns it on.

It never adds or removes a note, and without the model, the memory or the time the order is that of the normal search.
"""
import hashlib
import importlib
import importlib.util
import json
import os
import shutil
import subprocess
import time
from functools import lru_cache
from pathlib import Path

import brain
import profiles
import store

MODEL = "Xenova/bge-reranker-base"
# A fixed commit and checksums, so that a change there never reaches users unreviewed.
REVISION = "280bcc27a84e0b898c251e06fddb25171bd9b101"
FILES = {"onnx/model_int8.onnx": "2059d8ef0b6e935b4845e11b38c9af9e9e2e7b91f69fc99efe03254e0a7da8d3",
         "tokenizer.json": "48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c"}
FIRST, SECONDS, TOKENS, MEMORY = 20, 3, 512, 7 * 10**9
SLOW = f"The second pass took more than {SECONDS} seconds, so the results are in the normal order."
FAILED = "The second pass could not run ({}), so the results are in the normal order. Run cli.py model_rerank to see its state."


def switch():
    """One file for all profiles, because the model and its runtime belong to the installation. lib/cli.js looks for it too."""
    return profiles.base() / "rerank.json"


def folder():
    return store.cache_path("x/x").parent / "rerank"


def whole():
    """Tell whether every file is there as it was pinned."""
    try:
        for name, expected in FILES.items():
            with (folder() / name).open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != expected:
                    return False
    except OSError:
        return False
    return True


def enough_memory():
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") >= MEMORY
    except (AttributeError, ValueError, OSError):
        return True  # Windows does not say.


@brain.one_at_a_time
@lru_cache(maxsize=1)
def model():
    """Return a function that says how well a text answers a query."""
    import numpy as np
    import onnxruntime
    from tokenizers import Tokenizer

    if not enough_memory():
        raise MemoryError
    if not whole():
        raise FileNotFoundError
    # Its builds for Windows report use to Microsoft otherwise.
    onnxruntime.disable_telemetry_events()
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads, options.inter_op_num_threads = 2, 1
    options.enable_cpu_mem_arena = False
    session = onnxruntime.InferenceSession(str(folder() / "onnx/model_int8.onnx"), options, providers=["CPUExecutionProvider"])
    tokenizer = Tokenizer.from_file(str(folder() / "tokenizer.json"))
    tokenizer.no_padding()
    tokenizer.enable_truncation(TOKENS)

    def score(query, text):
        found = tokenizer.encode(query, text)
        # One pair at a time: in a batch the small model scores a note by what stands beside it.
        return float(session.run(None, dict(input_ids=np.array([found.ids], np.int64),
                                            attention_mask=np.array([found.attention_mask], np.int64)))[0][0, 0])
    return score


def ranked(query, rows):
    """Return what the normal search found, with its first notes in the order of the model, and why it is the normal order if it is.

    A note whose ID is the query, or that holds its words or quoted words, stays where it is: before the others.
    """
    if not switch().is_file() or not query.strip():
        return rows, None
    until, exact = time.monotonic() + SECONDS, brain.phrase_match(brain.fold(query))
    fixed = 1 if brain.named(rows[:1], query) == 0 else 0
    while fixed < len(rows[:FIRST]) and exact(["\n".join(brain.fold(t) for t in (rows[fixed]["text"], *rows[fixed].get("tags", [])))]):
        fixed += 1
    rest = rows[fixed:FIRST]
    if len(rest) < 2:
        return rows, None
    try:
        score, scores = model(), []
        for row in rest:
            if time.monotonic() > until:
                return rows, SLOW
            # A long note counts as its closest part, as in the normal search.
            scores.append(score(query, row.get("part") or row["text"]))
    except Exception as error:
        return rows, FAILED.format(type(error).__name__)
    order = sorted(range(len(rest)), key=lambda i: -scores[i])
    return [*rows[:fixed], *(rest[i] for i in order), *rows[FIRST:]], None


# ---- turning it on and off ----

ABOUT = dict(
    what=f"A second model reads the first {FIRST} results of recall and puts them in a better order. It adds and removes none.",
    download="about 320 MB from Hugging Face and PyPI: the model (279 MB), its word list (17 MB) and ONNX Runtime (about 25 MB)",
    memory="about 1 GB more in each program that searches, while it runs, beside about 2 GB for search by meaning",
    time=f"about 0.3 seconds more for each search with short notes on a busy Apple M1 Max, and more with long ones. After {SECONDS} seconds the normal order is used",
    private="Your notes and queries stay on this computer.",
    licences=f"{MODEL} at {REVISION[:7]}, a smaller copy of BAAI/bge-reranker-base (MIT). ONNX Runtime (MIT)")


def install():
    """Add the optional packages to the environment of this installation, at the versions of uv.lock."""
    here = Path(__file__).resolve().parent
    project = here if (here / "pyproject.toml").is_file() else here.parent
    uv = shutil.which(store.program("uv")) or shutil.which(str(Path.home() / ".local/bin/uv"))
    if not uv:
        raise ValueError("uv was not found, and it installs ONNX Runtime. Nothing was turned on.")
    # inexact: what else is installed there stays.
    done = subprocess.run([uv, "sync", "--locked", "--no-dev", "--inexact", "--extra", "rerank"], cwd=project)
    importlib.invalidate_caches()
    if done.returncode or not importlib.util.find_spec("onnxruntime"):
        raise ValueError("ONNX Runtime could not be installed. It has no package for Macs with an Intel processor. Nothing was turned on.")


def download():
    from huggingface_hub import hf_hub_download

    for name in FILES:
        # token: no sign-in of this computer is sent for a public file.
        hf_hub_download(MODEL, name, revision=REVISION, local_dir=folder(), token=False)
    if not whole():
        for name in FILES:
            (folder() / name).unlink(missing_ok=True)
        raise ValueError("The downloaded model is not the expected one, so it was deleted. Nothing was turned on.")


def command(action, agree):
    if store.WRITER.get() == store.CLIENT:
        raise ValueError("Only the user can change this, on the command line.")
    if action == "off":
        switch().unlink(missing_ok=True)
        return dict(on=False, note=f"Recall uses the normal order again. To free the space, delete the folder {folder()}. "
                                   "The next update or repair of the installation takes ONNX Runtime away.")
    if action == "on":
        if not enough_memory():
            raise ValueError("This computer has less than 8 GB of memory. Nothing was turned on.")
        if not agree(ABOUT, "Download this and turn it on?"):
            return dict(on=switch().is_file(), note="Nothing was changed.")
        if not importlib.util.find_spec("onnxruntime"):
            install()
        if not whole():
            download()
        model()("a question", "a note")
        profiles.base().mkdir(mode=0o700, parents=True, exist_ok=True)
        switch().write_text(json.dumps(dict(model=MODEL, revision=REVISION)) + "\n", "utf-8")
    return dict(on=switch().is_file(), model_is_here=whole(), runtime_is_here=bool(importlib.util.find_spec("onnxruntime")),
                folder=str(folder()), **ABOUT)
