import base64
import json
import os
import re
import subprocess
import uuid
from functools import lru_cache
from typing import Literal
from datetime import datetime, timezone
from urllib.parse import quote

from mcp.server.fastmcp import FastMCP

server = FastMCP("second-brain-github")


def api(path, payload=None):
    args = ["gh", "api", "--hostname", "github.com", path]
    if payload is not None:
        args.extend(["--method", "PUT", "--input", "-"])
    result = subprocess.run(
        args, input=json.dumps(payload).encode() if payload else None,
        capture_output=True, timeout=30,
    )
    if result.returncode:
        raise RuntimeError("GitHub request failed. Check gh authentication, permissions and concurrent changes.")
    return json.loads(result.stdout)


def load():
    repo = os.environ.get("BRAIN_REPO", "")
    if not re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII):
        raise ValueError("Set BRAIN_REPO to owner/repo.")
    info = api(f"repos/{repo}")
    if info["visibility"] != "private":
        raise ValueError("Only private repositories are supported.")
    root = f"repos/{repo}/contents"
    branch = info["default_branch"]
    ref = quote(branch, safe="")
    entries = api(f"{root}?ref={ref}")
    path = root + "/memories.json"
    if any(item["name"] == "memories.json" for item in entries):
        file = api(f"{path}?ref={ref}")
        if file["encoding"] != "base64":
            raise ValueError("Check the file size and encoding.")
        data = json.loads(base64.b64decode(file["content"]))
        if not isinstance(data, list):
            raise ValueError("Invalid memories.json format.")
        return path, branch, file["sha"], data
    if len(entries) >= 1000:
        raise ValueError("Use a dedicated repository.")
    return path, branch, None, []


def write(path, branch, sha, records):
    raw = (json.dumps(records, ensure_ascii=False, indent=2) + "\n").encode()
    if len(raw) > 950_000:
        raise ValueError("Storage limit exceeded (950 KB).")
    payload = dict(message="Update memories", branch=branch,
                   content=base64.b64encode(raw).decode())
    if sha:
        payload["sha"] = sha
    api(path, payload)


@server.tool()
def save_memory(text: str, project: str = "default") -> dict:
    """Save a memory at the user's request. Exclude secrets."""
    text, project = text.strip(), project.strip()
    if not text or not project:
        raise ValueError("Enter both text and project.")
    path, branch, sha, records = load()
    for record in records:
        if record["text"] == text and record["project"] == project:
            return {"id": record["id"], "created": False}
    record = dict(id=uuid.uuid4().hex, project=project, text=text,
                  created_at=datetime.now(timezone.utc).isoformat())
    write(path, branch, sha, [record, *records])
    return {"id": record["id"], "created": True}


@lru_cache(maxsize=1)
def embedding_model():
    from model2vec import StaticModel

    return StaticModel.from_pretrained("minishlab/potion-multilingual-128M")


def rank(records, query, project, mode):
    rows = [r for r in records if not project or r["project"] == project]
    terms = query.casefold().split()
    if not terms or not rows:
        return rows

    def matches(row):
        return all(term in row["text"].casefold() for term in terms)

    if mode == "keyword":
        return [r for r in rows if matches(r)]
    if mode not in ("semantic", "hybrid"):
        raise ValueError("Unknown search mode.")

    import numpy as np

    vectors = embedding_model().encode([query] + [r["text"] for r in rows])
    vectors = vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
    scores = vectors[1:] @ vectors[0]
    scored = [dict(r, similarity=round(float(score), 4)) for r, score in zip(rows, scores)]
    return sorted(scored, key=lambda r: (
        mode == "hybrid" and matches(r), r["similarity"]
    ), reverse=True)


@server.tool()
def search_memories(query: str = "", project: str = "", limit: int = 10,
                    mode: Literal["keyword", "semantic", "hybrid"] = "keyword") -> list[dict]:
    """Use keyword for all terms, semantic for vector similarity or hybrid for exact matches first."""
    if not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100.")
    return rank(load()[-1], query, project, mode)[:limit]


@server.tool()
def update_memory(memory_id: str, text: str, project: str, expected_text: str,
                  expected_project: str) -> bool:
    """Edit a memory only if the original text and project still match."""
    text, project = text.strip(), project.strip()
    if not text or not project:
        raise ValueError("Enter both text and project.")
    path, branch, sha, records = load()
    for row in records:
        if row["id"] != memory_id and (row["text"], row["project"]) == (text, project):
            raise ValueError("This memory already exists.")
    for row in records:
        if row["id"] == memory_id:
            if (row["text"], row["project"]) != (expected_text, expected_project):
                raise ValueError("This memory changed elsewhere. Refresh before editing.")
            row.update(text=text, project=project, updated_at=datetime.now(timezone.utc).isoformat())
            write(path, branch, sha, records)
            return True
    raise ValueError("Memory not found.")


@server.tool()
def delete_memory(memory_id: str) -> bool:
    """Remove a memory from the current list. Git history retains previous versions."""
    path, branch, sha, records = load()
    kept = [r for r in records if r["id"] != memory_id]
    if len(kept) == len(records):
        return False
    write(path, branch, sha, kept)
    return True


if __name__ == "__main__":
    server.run(transport="stdio")
