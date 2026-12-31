# Second Brain GitHub feature parity plan

Compare [upstream 51af78b](https://github.com/rahilp/second-brain-cloudflare/tree/51af78bee3e3f7c275b86684a6ae0a095857bb01) with [baseline c82e33c](https://github.com/seunggabi/second-brain-github/tree/c82e33c). This is a design backlog with a [status](#status) for each item. Check intervening work before coding. Preserve public English interfaces. Treat upstream as a behavioral reference. Retain attribution and MIT notices for any reused code.

## Status

Checked against the code of `main` at c84608e on 2026-12-31. The plan below describes goals. Only this section and the tables under [Verification inventory](#verification-inventory) describe what exists.

- **implemented**: the code does what the item names.
- **partial**: some of it is missing. An item with several parts is partial when one part is missing. A route is partial when only an MCP tool or a command exists.
- **missing**: no code for it.
- **replaced**: upstream needs this part for its platform, and it works another way here.

MCP tools were compared by argument names and some routes by their request fields. Everything else was compared by name and purpose, so its status is a judgment. Behavior was not compared side by side.

| Section | Implemented | Partial | Missing | Replaced | Total |
| --- | --: | --: | --: | --: | --: |
| Plan items | 3 | 25 | 2 | 0 | 30 |
| MCP tools | 4 | 15 | 2 | 0 | 21 |
| src/routes/admin.ts | 2 | 15 | 16 | 0 | 33 |
| src/routes/brief.ts | 0 | 1 | 1 | 0 | 2 |
| src/routes/capture.ts | 0 | 4 | 0 | 0 | 4 |
| src/routes/config.ts | 0 | 1 | 1 | 0 | 2 |
| src/routes/entries.ts | 1 | 11 | 1 | 0 | 13 |
| src/routes/graph.ts | 0 | 4 | 0 | 0 | 4 |
| src/routes/index.ts | 0 | 0 | 1 | 0 | 1 |
| src/routes/integrations.ts | 0 | 0 | 2 | 0 | 2 |
| src/routes/ledger.ts | 0 | 3 | 0 | 0 | 3 |
| src/routes/migration.ts | 0 | 0 | 4 | 0 | 4 |
| src/routes/oauth-revoke.ts | 0 | 0 | 1 | 0 | 1 |
| src/routes/projects.ts | 0 | 2 | 1 | 0 | 3 |
| src/routes/prompt-capsule.ts | 0 | 3 | 0 | 0 | 3 |
| src/routes/push.ts | 0 | 0 | 5 | 0 | 5 |
| src/routes/recall.ts | 0 | 3 | 1 | 0 | 4 |
| src/routes/standing.ts | 0 | 2 | 0 | 0 | 2 |
| public/js | 5 | 22 | 17 | 1 | 45 |
| integrations | 4 | 5 | 1 | 0 | 10 |
| src | 1 | 23 | 7 | 3 | 34 |
| installer/src | 0 | 0 | 15 | 0 | 15 |
| **All** | 20 | 139 | 78 | 4 | 241 |

### Plan items

| Item | Status | In this repository |
| --- | --- | --- |
| Setup launcher | partial | `lib/cli.js` checks tools, account, repository and permissions, with `doctor`, `--dry-run` and `uninstall`. Missing: npm release, repair command, measured install times |
| Client detection | partial | `lib/clients.js` for Claude Code, Codex, Cursor and, on macOS, Claude Desktop. Missing: Claude Desktop on other systems |
| Session hooks | implemented | `hook.py`. With `review` on, a draft waits for your decision before it is saved |
| Scoped service layer | partial | CLI, dashboard, REST and MCP share `brain.py`. Missing: actor, workspaces, authorization per request |
| Versioned storage | partial | `store.parse`, one file per note. Missing: manifest of projects, edges and events, author, workspace, kind, trust |
| Commits and cache | partial | `store.commit`, `store.mutate`, `store.landed`, JSON cache. Missing: SQLite, full-text index, offline changes, diff for stale edits |
| Migration, export and import | partial | `store.migrate`, `store.rollback`, `portability.export_notes` (JSON and JSONL), `portability.import_notes`, `portability.rollback_import`. Missing: estimate, replay of later changes before a rollback |
| 21-tool reference surface | partial | 19 of 21 names, over stdio and local HTTP. Missing: `list_teams`, `share`, several arguments (see below) |
| Capture, edit and history | partial | `brain.remember`, `brain.append`, `brain.update`, `brain.set_status`, `brain.history`. Missing: actor and reason in history |
| Forget, undo and restore | partial | `brain.forget`, `brain.undo`. Missing: undo of grouped actions |
| Projects, tags and sources | partial | `brain.list_projects` counts notes, `brain.move_project` renames and merges. `organize.set_project` adds descriptions, aliases and archive, and `organize.bulk_edit` several projects per note |
| Capture pipeline | partial | `guard.check` refuses secrets, `brain.duplicate` finds exact copies. Missing: classification, merge suggestions, review queue |
| Recall | partial | `brain.rank` combines exact words, Korean particles and local vectors, `memo.embed` caches vectors in memory. Missing: full-text index, chunks, rank fusion, match reasons, stored index |
| Links | partial | `brain.link`, `brain.unlink`, `brain.connections`, `brain.suggest_links`. Missing: confidence, provenance |
| Prompt capsules | implemented | `brain.get_prompt_capsule` |
| Brief and resolve | partial | `brain.brief`, `brain.resolve`, `brain.review_stale`, `brain.keep`. Dashboard: changes of the week and dates in the text. Missing: insights |
| Task board | partial | `brain.move_task` and the dashboard board. Filters and new tasks per column. Missing: agent log exclusion |
| Decision ledger | implemented | `decisions.record_decision`, `decisions.resolve_decision`, `decisions.list_decisions`, `decisions.calibration`. Tools only, no dashboard view |
| Standing instructions | partial | `decisions.standing_instructions` matches words and phrases, with stop and snooze. Missing: similarity threshold, resurfacing |
| Nightly maintenance and weekly review | partial | `maintenance.run` counts proposals once a day and what is new, and changes no note. The user schedules it with `reminders.py --maintain`. `weekly.week` proposes patterns, links, dates and projects that need a digest. `reminders.py --weekly` announces the review. `jobs.py` keeps job keys, leases, retries and the last success, so a missed job runs once. Missing: classification, which needs a model, and digests and links written without the user |
| Reminders | partial | `reminders.remind` shows local notifications. The user schedules it. Missing: push notifications |
| Dashboard | partial | `index.html`: library, today, tasks, decisions, trash, history, links, undo, theme, AI changes, statistics, map, projects, backup. Missing: digests, chat, settings, localization |
| explore_memory | partial | `explorer.register` with panel, filters, pages and text fallback. Missing: workspace filter |
| CLI and desktop | partial | `cli.py`, `docs/release.md`, a manual package check. Missing: signed installers, a published release |
| REST and remote MCP | partial | `http_api.py` on this computer only. Missing: remote gateway, OAuth |
| Teams | missing | - |
| Sharing | missing | - |
| Capture adapters | partial | `obsidian.import_vault` imports a vault once per run. `sync.py` has the provider contract and sync, tested with mock providers only. Synced text that reads like orders to an AI waits in the review queue. A large sync is not held for its size, because it starts with a preview. Missing: real providers, so no command yet, Notion, calendars, mail |
| Browser, phone and other client capture | partial | `hook.py` for three clients. A bookmark and `webpage.save_page` for a selected part of a page. `phone.py` for issues written on a phone. Missing: extension, shortcuts, other clients |
| Cloudflare replacements | partial | GitHub storage, local cache and local inference. Missing: scheduler |

## Baseline and immediate usability work

The next two paragraphs describe the baseline c82e33c, not the current code.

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

The lists below are source-derived checkpoints, not a claim that every endpoint has been exercised. Update the status when the code changes. Inspect dynamic routes, HTTP methods, feature flags and parameter schemas before marking parity. Keep partial, absent and intentionally platform-specific items distinct.

### MCP tools

| Item | Status | In this repository |
| --- | --- | --- |
| `list_teams` | missing | - |
| `list_projects` | partial | `brain.list_projects`. No workspace, team, archive |
| `brief` | partial | `brain.brief`. No workspace, team |
| `resolve` | partial | `brain.resolve`. Decisions, stale notes and standing instructions have their own tools. No insights |
| `digest` | partial | `brain.digest` returns sources and saved digests, `brain.save_digest` stores the client's summary. Always needs a project. No workspace, team |
| `history` | implemented | `brain.history` |
| `remember` | partial | `brain.remember`. No date kind, workspace, team. Volatility is only given, never classified |
| `append` | partial | `brain.append`. No date kind |
| `update` | partial | `brain.update`. Volatility is only given, never classified |
| `set_status` | implemented | `brain.set_status` |
| `share` | missing | - |
| `get_prompt_capsule` | partial | `brain.get_prompt_capsule`. No workspace, team |
| `recall` | partial | `brain.recall`. No kind, explanation, workspace, team |
| `list_recent` | partial | `brain.list_recent`. No actor, workspace, team |
| `explore_memory` | implemented | `explorer.register`. Panel features were not compared |
| `get` | partial | `brain.get`. The argument is `revision`, not `version` |
| `forget` | implemented | `brain.forget` |
| `undo` | partial | `brain.undo`. No groups, `to_revision` instead of `to_version` |
| `link` | partial | `brain.link`. No person or project links |
| `unlink` | partial | `brain.unlink`. No person or project links |
| `connections` | partial | `brain.connections`. No links to persons or projects |

### src/routes/admin.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/classify-pending` | missing | - |
| `/due` | partial | `brain.brief`. No REST route of its own, use `GET /brief` |
| `/due/clear` | partial | `brain.resolve` through `POST /loops/resolve` |
| `/due/snooze` | partial | `brain.resolve` through `POST /loops/resolve` |
| `/extract/dry-run` | partial | `weekly.dated` lists the newest 500 notes that name a later day, in the `week` action of the dashboard |
| `/health` | partial | `GET /health` says only that the server runs |
| `/insights/accrue` | partial | `maintenance.run` records when a pattern first came up. No model writes a text |
| `/insights/dry-run` | partial | `weekly.related` groups notes by meaning and writes nothing |
| `/loops` | partial | `brain.brief`. No REST route of its own, use `GET /brief` |
| `/loops/move` | implemented | `POST /loops/move` |
| `/loops/resolve` | partial | `POST /loops/resolve`. Same limits as `resolve` |
| `/patterns` | partial | `weekly.proposed`, in the `week` action of the dashboard |
| `/patterns/resolve` | missing | - |
| `/stale` | partial | `brain.review_stale`. No REST route |
| `/stale/keep` | partial | `brain.keep`. No REST route |
| `/stats` | partial | `overview.statistics` in the dashboard. No REST route |
| `/stats/activity` | partial | New notes by day, week or month in the dashboard. No REST route |
| `/stats/graph` | partial | Links by type and most linked notes in the dashboard. No REST route |
| `/stats/night` | missing | - |
| `/stats/recalled` | implemented | `GET /stats/recalled` |
| `/team/activity` | missing | - |
| `/team/me` | missing | - |
| `/team/me/default-share` | missing | - |
| `/team/members` | missing | - |
| `/team/members/default-share` | missing | - |
| `/team/members/remove` | missing | - |
| `/team/members/suspend` | missing | - |
| `/team/members/token` | missing | - |
| `/team/profile` | missing | - |
| `/team/roster` | missing | - |
| `/team/workspaces` | missing | - |
| `/team/workspaces/rename` | missing | - |
| `/vectorize-pending` | missing | - |

### src/routes/brief.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/brief` | partial | `GET /brief`. Same limits as `brief` |
| `/resurface/dismiss` | missing | - |

### src/routes/capture.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/` | partial | Listed upstream without a method. Capture is `POST /capture` |
| `/append` | partial | `POST /append`. Same limits as `append` |
| `/capture` | partial | `POST /capture`. Same limits as `remember` |
| `/update` | partial | `POST /update`. Same limits as `update` |

### src/routes/config.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/config` | partial | `GET /config` shows limits and the repository. Settings cannot be changed |
| `/config/` | missing | - |

### src/routes/entries.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/count` | partial | The dashboard shows a total. No REST route |
| `/entry` | partial | `GET /entry`. Same limits as `get` |
| `/entry/version` | partial | `GET /entry` with `revision` |
| `/export` | partial | `portability.export_notes` in `cli.py`. No REST route |
| `/forget` | partial | `POST /forget`. No permanent delete |
| `/import` | partial | `portability.import_notes` in `cli.py`. No REST route |
| `/restore` | partial | `POST /undo` restores from the trash |
| `/share` | missing | - |
| `/status` | implemented | `POST /status` |
| `/tags` | partial | The dashboard lists tags. No REST route |
| `/trash` | partial | `GET /trash` with pages. No retention period |
| `/undo` | partial | `POST /undo`. Same limits as `undo` |
| `/undo/group` | partial | `overview.undo_changes` in the dashboard, from the log of this computer. No REST route |

### src/routes/graph.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/connections` | partial | `GET /connections`. Same limits as `connections` |
| `/graph` | partial | `overview.library_map` in the dashboard. No REST route |
| `/link` | partial | `POST /link`. Same limits as `link` |
| `/unlink` | partial | `POST /unlink`. Same limits as `unlink` |

### src/routes/index.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/oauth/authorize` | missing | - |

### src/routes/integrations.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/integrations` | missing | - |
| `/integrations/<name>/<connect, sync, disconnect, layer or move>` | missing | - |

### src/routes/ledger.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/decisions` | partial | `decisions.list_decisions`. No REST route |
| `/decisions/calibration` | partial | `decisions.calibration`. No REST route |
| `/decisions/outcome` | partial | `decisions.resolve_decision`. No REST route |

### src/routes/migration.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/migration/estimate` | missing | Rebuilds embeddings upstream. Nothing is stored here |
| `/migration/reembed` | missing | - |
| `/migration/reset` | missing | - |
| `/migration/status` | missing | - |

### src/routes/oauth-revoke.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/oauth/revoke-all` | missing | - |

### src/routes/projects.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/` | partial | Listed upstream without a method. Projects are `GET /projects` |
| `/projects` | partial | `GET /projects`. Projects cannot be created or described |
| `/projects/<name>` | missing | - |

### src/routes/prompt-capsule.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/` | partial | Listed upstream without a method. Capsules are the two routes below |
| `/prompt-capsules/core` | partial | `GET /prompt-capsules/core`. Same limits as `get_prompt_capsule` |
| `/prompt-capsules/projects/` | partial | `GET /prompt-capsules/project` with `project` |

### src/routes/push.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/push/run` | missing | - |
| `/push/subscribe` | missing | - |
| `/push/test` | missing | - |
| `/push/unsubscribe` | missing | - |
| `/push/vapid-public-key` | missing | - |

### src/routes/recall.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/chat` | missing | - |
| `/digest` | partial | `http_api.py`, `GET /digest`: `brain.digest`. It returns the sources, and the client writes the summary |
| `/list` | partial | `GET /list` with pages. Same limits as `list_recent` |
| `/recall` | partial | `GET /recall`. Same limits as `recall` |

### src/routes/standing.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/standing` | partial | `decisions.standing_instructions`. No REST route |
| `/standing/stop` | partial | `decisions.set_standing_instruction`. No REST route |

### public/js

| Item | Status | In this repository |
| --- | --- | --- |
| `activity.js` | missing | - |
| `ai-changes.js` | partial | Changes of 30 days with undo, from this computer only |
| `api.js` | partial | Requests to the local server. No project or share calls |
| `app.js` | partial | Views and start. No localization |
| `auth.js` | replaced | GitHub CLI login and a token per run |
| `board.js` | partial | Home panels. No statistics |
| `brief.js` | partial | Due notes and open tasks only |
| `chart.js` | implemented | Stacked bars with a table |
| `clickable-links.js` | missing | - |
| `coach.js` | partial | Three hints that can be closed. No guided steps |
| `confirm-sheet.js` | partial | Browser dialog |
| `daily-limit-banner.js` | missing | - |
| `download-app.js` | missing | - |
| `due.js` | partial | List of due notes. No notifications |
| `graph-canvas.js` | partial | A still map with a list. No zoom or dragging |
| `history-view.js` | partial | Earlier versions, and the program for changes from this computer. No reason |
| `home.js` | partial | Separate capture and search forms |
| `i18n.js` | missing | - |
| `install-guide.js` | missing | - |
| `integrations.js` | missing | - |
| `kanban.js` | partial | Task board with filters and new tasks. No agent log exclusion |
| `ledger.js` | missing | - |
| `loops.js` | partial | Open tasks. Owed items only in `brief` |
| `memory-crud.js` | partial | Add, edit, append, delete. No review queue |
| `nav.js` | partial | Project and tag filters. No tag management |
| `notifications.js` | missing | - |
| `patterns.js` | missing | - |
| `pending-due.js` | missing | - |
| `projects.js` | partial | Describe, archive, rename and merge. No empty projects |
| `recall.js` | partial | Search. No written answers |
| `recent.js` | partial | Newest first. No bulk selection |
| `refresh.js` | implemented | Refresh button, and reloads after changes, when online again and on coming back |
| `remember.js` | partial | Capture form, and after saving the place, dates and a similar note. Tags only from #words |
| `settings-panel.js` | missing | - |
| `settings.js` | partial | Export and import only |
| `stale.js` | missing | - |
| `state.js` | implemented | Page script |
| `team.js` | missing | - |
| `theme.js` | implemented | Theme choice |
| `toast.js` | implemented | Short messages with undo |
| `trash.js` | partial | List and restore. No permanent delete or retention |
| `ui-chat.js` | missing | - |
| `undo.js` | partial | One change at a time |
| `update-banner.js` | missing | - |
| `whats-new.js` | missing | - |

### integrations

| Item | Status | In this repository |
| --- | --- | --- |
| `agent-hooks-core` | implemented | `hook.py` |
| `bookmarklet.js` | partial | A bookmark in `docs/cli.md` that copies the selection. `webpage.save_page` previews and saves it |
| `claude-code-hooks` | implemented | `hook.py`, registered by `lib/clients.js` |
| `codex-cli-hooks` | implemented | `hook.py`, registered by `lib/clients.js` |
| `cursor-hooks` | implemented | `hook.py`, registered by `lib/clients.js` |
| `devin-hooks` | partial | `hook.py`, recall only. The format of the transcript is not documented |
| `gemini-cli-hooks` | partial | `hook.py`, recall only |
| `ios-shortcuts` | missing | - |
| `opencode-plugin` | partial | `lib/opencode-plugin.js`, recall only |
| `vscode-copilot-hooks` | partial | `hook.py`, recall only |

### src

| Item | Status | In this repository |
| --- | --- | --- |
| `ARCHITECTURE.md` | missing | - |
| `brief` | partial | `brain.agenda` |
| `capture` | partial | `brain.remember` |
| `commitments` | missing | - |
| `compression` | partial | `digest.py`. The AI client writes the summary, on request |
| `config.ts` | missing | - |
| `constants.ts` | partial | Constants in each module |
| `db` | replaced | GitHub files and a local cache in `store.py` |
| `decisions` | implemented | `decisions.py` |
| `entries` | partial | `store.py`, `brain.py`. No sharing or grouped undo |
| `env.ts` | replaced | Environment variables |
| `graph` | partial | `brain.link`, `brain.neighbors` |
| `index.ts` | replaced | `brain.py` over stdio, `http_api.py` over HTTP |
| `insight` | partial | `weekly.related`. The AI client writes the text on request |
| `integrations` | partial | `obsidian.py` only |
| `lib` | partial | No teams, audit or usage limits |
| `mcp` | partial | `brain.py`, `http_api.py` |
| `memory` | partial | Status, trash and history |
| `migration` | partial | `store.migrate`. No stored embeddings to rebuild |
| `oauth` | missing | - |
| `projects` | partial | `brain.list_projects` |
| `prompt-capsule` | partial | `brain.get_prompt_capsule`. Same limits as the tool |
| `push` | missing | - |
| `quarantine` | missing | `guard.check` refuses secrets but holds nothing for review |
| `recall` | partial | `brain.recall`, `brain.rank` |
| `routes` | partial | `http_api.py` |
| `runtime` | missing | - |
| `staleness` | partial | `digest.stale`. Rules only, on request |
| `standing` | partial | `decisions.standing_instructions` |
| `tags` | partial | `brain.clean_tags` |
| `text` | partial | `search_text.py`. No chunks or date detection |
| `ui` | partial | `explorer.html` |
| `vectorize` | partial | `memo.embed`, in memory only |
| `when` | partial | `brain.day` reads explicit dates. `dates.proposed` finds dates in a text, `weekly.dated` in the newest notes |

### installer/src

| Item | Status | In this repository |
| --- | --- | --- |
| `connection-role.ts` | missing | - |
| `details.ts` | missing | - |
| `i18n` | missing | - |
| `icons.ts` | missing | - |
| `main.ts` | missing | - |
| `ridge-logic.ts` | missing | - |
| `ridge-svg.ts` | missing | - |
| `ridge.ts` | missing | - |
| `rotation-state.ts` | missing | - |
| `settings.ts` | missing | - |
| `shared.ts` | missing | - |
| `steps.ts` | missing | - |
| `style.css` | missing | - |
| `valuePanel.ts` | missing | - |
| `vite-env.d.ts` | missing | - |
