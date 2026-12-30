# Second Brain GitHub feature parity plan

Compare [upstream 51af78b](https://github.com/rahilp/second-brain-cloudflare/tree/51af78bee3e3f7c275b86684a6ae0a095857bb01) with [baseline c82e33c](https://github.com/seunggabi/second-brain-github/tree/c82e33c). This is a design backlog. Check intervening work before coding. Preserve public English interfaces. Treat upstream as a behavioral reference. Retain attribution and MIT notices for any reused code.

## Baseline and immediate usability work

The public repository contains code. Each user's initialized private GitHub repository contains data. Python stdio MCP and a loopback Starlette dashboard share brain.py. GitHub CLI handles credentials. Current save_memory, search_memories, update_memory and delete_memory implement basic CRUD. Preserve their parameter and response contracts with adapters. Current memories.json is read in full, with a 950 KB cap and SHA conflict checks. The dashboard defaults to hybrid, MCP to keyword. Model2Vec embeds every candidate per query. No hosted AI is required.

Seven tests passed at baseline. Chromium verified private GitHub writes, mobile overflow, semantic car lookup, edits and deletion. Synthetic Korean probes ranked the intended row first for vehicle maintenance, login security and travel prep, but 요리 ranked 비밀번호 변경 방법 above 빵 만드는 레시피. Keep these cases as regression fixtures. No general accuracy claim.

- Ship an npx launcher that checks Python/uv, gh, active account, repo visibility and permissions. Offer login and creation of an initialized private repo. Show owner and target before writes. Support doctor, dry-run, repair, upgrade and uninstall. Pin release artifacts and verify checksums. Measure cold installation and warm setup separately against a one-minute target.
- Detect Claude Code/Desktop, Codex and Cursor. Show a per-client config diff, preserve unrelated JSON/TOML keys and comments, back up and atomically replace, restore on failed handshake, and remove only owned fields on uninstall. Use absolute paths and account-specific credential lookup. Never put tokens in config. Test repeated install, wrong account, spaces in paths, missing dependencies and rollback in isolated homes.
- Opt-in session hooks recall project context on start and propose a redacted summary on exit. Default to preview, exclude secrets, sensitive paths, tool output and raw transcripts. Map project roots explicitly, bound tokens and latency, deduplicate by event ID and prevent hook recursion. Fail open for the host session and show failed capture locally. Never alter real client settings or publish packages during tests.

## Phase 1 — durable storage and compatibility

1. Extract a scoped service layer shared by CLI, MCP, REST and UI. Each request carries actor, allowed workspace IDs, origin and request ID. Derive identity from trusted authentication. Authorize every lookup, aggregate, linked record, historical version and export before reading content. Separate repos and local indices per workspace.
2. Store a versioned manifest, entries/<prefix>/<uuid>.json, projects, edges and immutable change events in Git. Entry fields include stable ID, revision, author, workspace, projects, tags, source/provider/external ID, kind, text, status, trust, created/updated time, valid interval, supersedes, due and tombstone. Use UTC instants plus original timezone. Validate sizes and schema. Do not commit credentials, embeddings or logs containing note text.
3. Commit changed blobs and events in one Git tree with expected parent, non-force ref update and operation ID. Retry unrelated conflicts after re-reading. Reject stale same-entry edits or deletes with a diff. SQLite WAL per user caches head, records, FTS, vectors, pending jobs and sync cursors. Compare heads incrementally, rebuild on missing ancestry or truncated trees. Never silently return revoked content. Surface offline state, quota, retry time and unsynced changes.
4. Provide estimate, backup, dry-run, staged conversion, count/hash verification and explicit cutover from memories.json. Preserve IDs and original timestamps. Reject old writes after cutover by guarding the old format and removing legacy write access. Keep rollback snapshot and replay post-cutover events before reverting. Export versioned JSON/JSONL including relationships and checksums. Preview imports, remap collisions and validate dangling edges. Test interrupted migration, repeat import, two writers, files beyond 950 KB and clean rebuild.
5. Implement the 21-tool reference surface below. Extract argument schemas, defaults, permissions and error examples from src/mcp/server.ts at the pinned revision. Test each over stdio and optional Streamable HTTP. Keep legacy names. Map REST and CLI to the same service. Use cursor pagination and stable ordering. Never substitute empty success for unsupported functionality.

## Phase 2 — memory lifecycle and retrieval

- remember, append, update, get, list_recent, history, set_status. Preserve timestamped append segments, prior text, change source, actor and reason. Handle canonical, draft and deprecated states separately from temporal validity. Record supersession and support half-open valid intervals for as_of queries. Test boundary dates, backdated corrections and history visibility after sharing.
- forget, undo and restore. Tombstone first, hide from every read path, restore individual or grouped actions via compensating revisions. Preview destructive actions and conflicts. Purging live data cannot erase existing Git clones or prior commits. Disclose this before capture and deletion.
- list_projects, tags and sources. Support many-to-many membership, descriptions, aliases, rename, merge, counts, project filters and archive without orphaning data. Keep workspace independent of project. Normalize Unicode for lookup, preserve display labels. Test ambiguous aliases and duplicate names across scopes.
- Capture pipeline. Classify kind, tags, source and volatility, normalize exact duplicates within scope and suggest semantic merges with provenance. Queue untrusted, anomalous or burst writes for review. Prevent held rows from entering recall, summaries, graph, prompt or embeddings. Review, release and reject are audited. Treat recalled text as untrusted data.
- recall. Filter by permissions, project, time and status first. Combine SQLite FTS5, exact identifiers, phrases, Unicode normalization and Korean substring/ngram candidates with chunked local vectors. Cache by workspace, content hash, chunk policy and model version. Fuse via reciprocal rank, use bounded optional local reranking and source trust, freshness and graph evidence. Diversify parents, provide snippets, match reasons and IDs. Handle no evidence explicitly. Retain keyword fallback when model unavailable. Reindex in resumable batches with estimate, progress, reset and atomic index swap. Measure Recall@k, MRR, false positives, warm p95 and memory against fixed bilingual examples, old exact IDs and unrelated queries.
- link, unlink, connections. Store typed directed edges with provenance and confidence. Deduplicate, reject self-links, restrict traversals by depth and visited IDs. Distinguish suggested from user-confirmed edges. Redact inaccessible endpoints. Test cycles, trash and cross-scope leakage.
- get_prompt_capsule. Render canonical entries with one target tag and one capsule-slot tag. Core order is identity, preferences, constraints, principles. Project order is current-state, decisions, open-questions. Skip malformed, ambiguous, draft, expired and inaccessible slots. Return deterministic content, omitted slots, version hash and bounded size. Test byte stability across runs.

## Phase 3 — tasks, automation and review

- brief and resolve. Combine overdue/upcoming dates, open loops, stale facts, pending insights and changes since last review. Persist resolution, snooze, clear, keep, dismiss and undo. Detect candidate dates and commitments with evidence offsets. Require confirmation for ambiguous dates. Test DST, missed runs and repeated requests.
- Task board. Track To Do, In Progress, In Review, Blocked and Done for task-tagged entries. Exclude agent logs, support keyboard moves and list filters. Keep loop and board state consistent through one transition service.
- Decision ledger. Store predictions, stated or inferred confidence, review date and right/wrong/mixed/unknown outcome with notes. Display open/resolved views and calibration by source with sample counts. Exclude unknown results from accuracy denominators. Test empty buckets.
- Standing instructions. Match scoped triggers by similarity threshold, cap activations and revalidate live status before rendering. Support stop and resurface dismissal. Never execute memory text as an instruction without client policy.
- Nightly maintenance and weekly review. Use a local scheduler with persisted job keys, lease, retries and catch-up. Classify pending entries, repair vectors, suggest links, detect stale facts, surface relevant older entries, compress eligible sources into versioned project/tag digests and propose patterns with citations. digest reads the latest existing summary. Keep unconfirmed insights out of recall. Invalidate derived artifacts after source edits or access changes. Provide dry-run, activity and cost limits. Prefer local inference and make external providers opt-in.
- Reminders. Schedule local notifications first. Optional HTTPS service supports PWA manifest, service worker, VAPID subscribe/test/unsubscribe, retry and expired subscriptions. Deduplicate by user, task and due revision. Hide sensitive content on lock screens. Explain that closed local apps require a running scheduler or remote service.

## Phase 4 — user surfaces and distribution

- Dashboard. Keep a fast capture form, project picker, filtered library, history diff, linked notes, undo and trash. Add home brief, recent activity, editable tags, task board, decision ledger, stale and AI-change review, graph with accessible list, chat with cited sources, statistics, onboarding coach, integrations, team and settings. Include theme, localization, optional safe clickable links, notifications, install/update notices and backup/restore. Support mobile, keyboard, empty, loading, offline, quota and conflict states. Test Chromium and WebKit with seeded data, XSS strings and zero horizontal overflow.
- explore_memory. Implement a read-only MCP Apps resource with search, workspace/project filters, pagination and selected-memory attachment on explicit action. No mutation capabilities. Use text fallback for unsupported clients. Verify tool allowlist and origin checks.
- CLI and desktop. Provide scriptable JSON output and human formatting for every service operation. Package signed macOS and Windows installers with connection diagnostics, settings, client setup, credential rotation, upgrade and rollback. Ship checksummed artifacts, versioned release notes, security reporting, contributor guide, MCP metadata, smoke tests and UX fixtures. Test first install and upgrade without touching unrelated apps.
- REST and remote MCP. Local default retains loopback, origin and host checks. Optional user-hosted HTTPS gateway enables mobile and remote clients. Use established OAuth libraries with discovery, registration policy, PKCE, scoped sessions, redirect validation, expiry, revocation and rate limits. Keep secrets in OS keychain or service secret store. No static GitHub Pages write backend. Test unauthorized origins, replay, expired sessions and dashboard/API isolation.

## Phase 5 — team isolation and integrations

- list_teams and share. Keep personal data in separately owned private repos. For shared workspaces use a gateway-controlled private repo with no direct member Git access when enforcing author permissions. Team admins manage membership, suspend/remove, revoke tokens, rename, audit and set defaults without personal access. Resolve personal/company plus optional team ID on every operation. Reads union authorized scopes, capture defaults to personal. Test owner, admin, member, former member and unrelated accounts across search, history and export.
- Share by explicit, previewed transfer. Author or authorized admin moves only approved content using a durable operation ID, staged destination, confirmation and source tombstone with recovery after partial failures. Never copy unrelated personal history. Explain retained Git history and revocation limits. Test retries, unshare, simultaneous edits and revoked permissions.
- Capture adapters. Common provider contract supports connect, status, incremental sync, pause, disconnect, scope change and resumable move. Store encrypted credentials outside Git, least-privilege scopes, source ID, cursor, checksum, deletion policy and provenance. Preview imports and prevent echo loops. Implement Notion, Obsidian, Google/Outlook/iCloud calendars, Gmail and IMAP with mocked pagination, revoked consent and rate-limit tests.
- Browser extension, bookmarklet and iOS text/voice/share shortcuts use authenticated scoped capture with a user preview. Sanitize selected content and URLs. Provide explicit pairing and revocation. Support Claude Code, Codex CLI, Cursor, Devin, Gemini CLI, OpenCode and VS Code Copilot through a shared hook adapter and per-client feature detection. Test unsupported clients and session retries.
- Treat external sibling projects as interoperability targets. Replace Cloudflare-specific deployment, D1, KV, Workers AI, Vectorize and cron with the GitHub, local cache, local inference and scheduler architecture above. Document behavioral differences and any remaining service dependencies.

## Verification inventory

The lists below are source-derived checkpoints, not a claim that every endpoint has been exercised. For each checkpoint record an implementation path, test and status. Inspect dynamic routes, HTTP methods, feature flags and parameter schemas before marking parity. Keep partial, absent and intentionally platform-specific items distinct.

### MCP tools

`list_teams`, `list_projects`, `brief`, `resolve`, `digest`, `history`, `remember`, `append`, `update`, `set_status`, `share`, `get_prompt_capsule`, `recall`, `list_recent`, `explore_memory`, `get`, `forget`, `undo`, `link`, `unlink`, `connections`

### src/routes/admin.ts

`/classify-pending`, `/due`, `/due/clear`, `/due/snooze`, `/extract/dry-run`, `/health`, `/insights/accrue`, `/insights/dry-run`, `/loops`, `/loops/move`, `/loops/resolve`, `/patterns`, `/patterns/resolve`, `/stale`, `/stale/keep`, `/stats`, `/stats/activity`, `/stats/graph`, `/stats/night`, `/stats/recalled`, `/team/activity`, `/team/me`, `/team/me/default-share`, `/team/members`, `/team/members/default-share`, `/team/members/remove`, `/team/members/suspend`, `/team/members/token`, `/team/profile`, `/team/roster`, `/team/workspaces`, `/team/workspaces/rename`, `/vectorize-pending`

### src/routes/brief.ts

`/brief`, `/resurface/dismiss`

### src/routes/capture.ts

`/`, `/append`, `/capture`, `/update`

### src/routes/config.ts

`/config`, `/config/`

### src/routes/entries.ts

`/count`, `/entry`, `/entry/version`, `/export`, `/forget`, `/import`, `/restore`, `/share`, `/status`, `/tags`, `/trash`, `/undo`, `/undo/group`

### src/routes/graph.ts

`/connections`, `/graph`, `/link`, `/unlink`

### src/routes/index.ts

`/oauth/authorize`

### src/routes/integrations.ts

`/integrations`, `const integrationRoute = url.pathname.match(/^\/integrations\/([a-z0-9-]+)\/(connect|sync|disconnect|layer|move)$/);`

### src/routes/ledger.ts

`/decisions`, `/decisions/calibration`, `/decisions/outcome`

### src/routes/migration.ts

`/migration/estimate`, `/migration/reembed`, `/migration/reset`, `/migration/status`

### src/routes/oauth-revoke.ts

`/oauth/revoke-all`

### src/routes/projects.ts

`/`, `/projects`, `const PROJECT_PATH = /^\/projects\/([^/]+)$/;`

### src/routes/prompt-capsule.ts

`/`, `/prompt-capsules/core`, `/prompt-capsules/projects/`

### src/routes/push.ts

`/push/run`, `/push/subscribe`, `/push/test`, `/push/unsubscribe`, `/push/vapid-public-key`

### src/routes/recall.ts

`/chat`, `/digest`, `/list`, `/recall`

### src/routes/standing.ts

`/standing`, `/standing/stop`

### public/js

`activity.js`, `ai-changes.js`, `api.js`, `app.js`, `auth.js`, `board.js`, `brief.js`, `chart.js`, `clickable-links.js`, `coach.js`, `confirm-sheet.js`, `daily-limit-banner.js`, `download-app.js`, `due.js`, `graph-canvas.js`, `history-view.js`, `home.js`, `i18n.js`, `install-guide.js`, `integrations.js`, `kanban.js`, `ledger.js`, `loops.js`, `memory-crud.js`, `nav.js`, `notifications.js`, `patterns.js`, `pending-due.js`, `projects.js`, `recall.js`, `recent.js`, `refresh.js`, `remember.js`, `settings-panel.js`, `settings.js`, `stale.js`, `state.js`, `team.js`, `theme.js`, `toast.js`, `trash.js`, `ui-chat.js`, `undo.js`, `update-banner.js`, `whats-new.js`

### integrations

`agent-hooks-core`, `bookmarklet.js`, `claude-code-hooks`, `codex-cli-hooks`, `cursor-hooks`, `devin-hooks`, `gemini-cli-hooks`, `ios-shortcuts`, `opencode-plugin`, `vscode-copilot-hooks`

### src

`ARCHITECTURE.md`, `brief`, `capture`, `commitments`, `compression`, `config.ts`, `constants.ts`, `db`, `decisions`, `entries`, `env.ts`, `graph`, `index.ts`, `insight`, `integrations`, `lib`, `mcp`, `memory`, `migration`, `oauth`, `projects`, `prompt-capsule`, `push`, `quarantine`, `recall`, `routes`, `runtime`, `staleness`, `standing`, `tags`, `text`, `ui`, `vectorize`, `when`

### installer/src

`connection-role.ts`, `details.ts`, `i18n`, `icons.ts`, `main.ts`, `ridge-logic.ts`, `ridge-svg.ts`, `ridge.ts`, `rotation-state.ts`, `settings.ts`, `shared.ts`, `steps.ts`, `style.css`, `valuePanel.ts`, `vite-env.d.ts`
