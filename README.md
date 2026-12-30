# Second Brain GitHub

여러 AI 도구에서 프로젝트 결정과 메모를 공유하는 로컬 MCP 서버입니다.
각 기기에서 같은 비공개 GitHub 저장소를 지정하면 최신 기억을 읽습니다.
Cloudflare 계정이나 별도 서버 배포가 필요 없습니다.

## 시작하기

GitHub CLI(`gh`), Git, `uv`가 필요합니다. 이미 로그인했다면 계정만 확인하세요.

```sh
gh auth login
gh api user --jq .login
gh repo create second-brain-data --private --add-readme
git clone https://github.com/seunggabi/second-brain-github.git
cd second-brain-github
uv sync --locked
codex mcp add second-brain --env "BRAIN_REPO=$(gh api user --jq .login)/second-brain-data" -- "$PWD/.venv/bin/python" "$PWD/brain.py"
```

다른 stdio MCP 클라이언트는 아래 설정에서 절대 경로와 계정명을 바꾸세요.
클라이언트의 PATH에 `gh`가 있어야 합니다.

```json
{
  "mcpServers": {
    "second-brain": {
      "command": "/absolute/path/second-brain-github/.venv/bin/python",
      "args": ["/absolute/path/second-brain-github/brain.py"],
      "env": {"BRAIN_REPO": "YOUR_LOGIN/second-brain-data"}
    }
  }
}
```

## 사용 예시

1. “서재 프로젝트에 ‘검색은 SQLite FTS5로 결정’을 저장해 줘.”
2. “서재 프로젝트에서 SQLite 관련 기억을 찾아 줘.”
3. “방금 찾은 기억을 ID로 삭제해 줘.”

| 도구 | 동작 |
|---|---|
| `save_memory(text, project)` | 같은 프로젝트의 동일 본문은 기존 ID를 반환합니다. |
| `search_memories(query, project, limit)` | 대소문자를 무시하고 모든 검색어가 포함된 본문을 찾습니다. 기본은 최근 10건입니다. |
| `delete_memory(memory_id)` | 현재 목록에서 한 건을 제거합니다. |

## 저장 방식과 한계

- 전용 비공개 저장소의 기본 브랜치에 `memories.json`을 커밋합니다. 초기 커밋과 Contents 읽기·쓰기 권한이 필요합니다.
- 각 요청에서 저장소 공개 범위를 확인합니다. 저장소를 공개로 전환하면 과거 기록도 노출됩니다.
- **삭제해도 Git 이력에 본문이 남습니다.** 민감정보를 저장하지 마세요. 조회 결과는 연결된 AI 클라이언트에 전달됩니다.
- 파일 전체를 읽으며 최대 950 KB까지 저장합니다. 동시 수정으로 쓰기가 거절되면 다시 조회한 뒤 재시도하세요.
- 첫 버전은 키워드 검색을 지원합니다. 벡터 검색과 웹 화면은 제공하지 않습니다.

## 개발

```sh
uv run --locked python -m unittest -v
```

GitHub API는 모의 응답으로 검사하고 MCP 연결은 로컬 프로세스로 검증합니다.

[Second Brain Cloudflare](https://github.com/rahilp/second-brain-cloudflare)의 아이디어를 참고해 독립적으로 구현했습니다. MIT 라이선스로 배포합니다.
