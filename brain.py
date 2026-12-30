import base64
import json
import os
import re
import subprocess
import uuid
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
        raise RuntimeError("GitHub 요청 실패. gh 인증, 저장소 권한과 동시 수정을 확인하세요.")
    return json.loads(result.stdout)


def load():
    repo = os.environ.get("BRAIN_REPO", "")
    if not re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII):
        raise ValueError("BRAIN_REPO=owner/repo 설정이 필요합니다.")
    info = api(f"repos/{repo}")
    if info["visibility"] != "private":
        raise ValueError("비공개 저장소만 사용할 수 있습니다.")
    root = f"repos/{repo}/contents"
    branch = info["default_branch"]
    ref = quote(branch, safe="")
    entries = api(f"{root}?ref={ref}")
    path = root + "/memories.json"
    if any(item["name"] == "memories.json" for item in entries):
        file = api(f"{path}?ref={ref}")
        if file["encoding"] != "base64":
            raise ValueError("파일 크기 또는 형식을 확인하세요.")
        data = json.loads(base64.b64decode(file["content"]))
        if not isinstance(data, list):
            raise ValueError("memories.json 형식 오류")
        return path, branch, file["sha"], data
    if len(entries) >= 1000:
        raise ValueError("전용 저장소를 사용하세요.")
    return path, branch, None, []


def write(path, branch, sha, records):
    raw = (json.dumps(records, ensure_ascii=False, indent=2) + "\n").encode()
    if len(raw) > 950_000:
        raise ValueError("저장 한도 950 KB를 초과했습니다.")
    payload = dict(message="Update memories", branch=branch,
                   content=base64.b64encode(raw).decode())
    if sha:
        payload["sha"] = sha
    api(path, payload)


@server.tool()
def save_memory(text: str, project: str = "default") -> dict:
    """사용자가 저장을 요청한 내용을 기록합니다. 비밀 정보는 제외하세요."""
    text, project = text.strip(), project.strip()
    if not text or not project:
        raise ValueError("본문과 프로젝트를 입력하세요.")
    path, branch, sha, records = load()
    for record in records:
        if record["text"] == text and record["project"] == project:
            return {"id": record["id"], "created": False}
    record = dict(id=uuid.uuid4().hex, project=project, text=text,
                  created_at=datetime.now(timezone.utc).isoformat())
    write(path, branch, sha, [record, *records])
    return {"id": record["id"], "created": True}


@server.tool()
def search_memories(query: str = "", project: str = "", limit: int = 10) -> list[dict]:
    """본문에서 모든 검색어가 포함된 기억을 최신순으로 반환합니다. 빈 검색어는 최근 목록입니다."""
    if not 1 <= limit <= 100:
        raise ValueError("limit은 1~100입니다.")
    terms = query.casefold().split()
    records = load()[-1]
    return [r for r in records if (not project or r["project"] == project)
            and all(t in r["text"].casefold() for t in terms)][:limit]


@server.tool()
def delete_memory(memory_id: str) -> bool:
    """사용자가 지정한 기억을 현재 목록에서 삭제합니다. Git 이력에는 남습니다."""
    path, branch, sha, records = load()
    kept = [r for r in records if r["id"] != memory_id]
    if len(kept) == len(records):
        return False
    write(path, branch, sha, kept)
    return True


if __name__ == "__main__":
    server.run(transport="stdio")
