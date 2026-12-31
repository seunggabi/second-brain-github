"""Carry the search model to a computer without a network connection."""
import hashlib
import json
import os
import shutil
from pathlib import Path

import brain

MANIFEST = "manifest.json"


def manifest():
    return dict(model=brain.MODEL, revision=brain.MODEL_REVISION, files=dict(brain.MODEL_SHA256))


def check(folder):
    """Fail with what to do when the folder is not a complete bundle of the pinned model."""
    folder = Path(folder)
    again = "Make the bundle again with model_export on a computer that has the model."
    try:
        stated = json.loads((folder / MANIFEST).read_text("utf-8"))
    except (OSError, ValueError):
        raise ValueError(f"{MANIFEST} is missing or unreadable. {again}") from None
    if not isinstance(stated, dict) or stated.get("revision") != brain.MODEL_REVISION:
        raise ValueError(f"This bundle holds another model revision than this version needs. {again}")
    # The hashes come from the program, not from the bundle.
    for name, expected in brain.MODEL_SHA256.items():
        try:
            with open(folder / name, "rb") as file:
                found = hashlib.file_digest(file, "sha256").hexdigest()
        except OSError:
            raise ValueError(f"{name} is missing from the bundle. {again}") from None
        if found != expected:
            raise ValueError(f"{name} in the bundle is damaged. {again}")
    return manifest()


def export(folder):
    source = brain.cached_model()
    if not source:
        raise ValueError("The search model is not on this computer yet. Run a search with recall first.")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if folder.samefile(source):
        raise ValueError("This folder already holds the search model. Choose another folder for the copy.")
    for name in brain.MODEL_FILES:
        shutil.copyfile(os.path.join(source, name), folder / name)
    (folder / MANIFEST).write_text(json.dumps(manifest(), indent=2) + "\n", "utf-8")
    return check(folder)


def install(folder):
    """Check the bundle and put its files where the search finds them."""
    from huggingface_hub import constants

    check(folder)
    target = Path(constants.HF_HUB_CACHE, f"models--{brain.MODEL.replace('/', '--')}", "snapshots",
                  brain.MODEL_REVISION)
    target.mkdir(parents=True, exist_ok=True)
    for name in brain.MODEL_FILES:
        temporary = target / f"{name}.new"
        shutil.copyfile(Path(folder, name), temporary)
        os.replace(temporary, target / name)
    brain.embedding_model.cache_clear()
    return dict(installed=brain.MODEL, revision=brain.MODEL_REVISION)
