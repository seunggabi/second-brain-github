# Second Brain GitHub feature parity plan

Compare [upstream 51af78b](https://github.com/rahilp/second-brain-cloudflare/tree/51af78bee3e3f7c275b86684a6ae0a095857bb01), and [4.2.8](#upstream-428) since, with [baseline c82e33c](https://github.com/seunggabi/second-brain-github/tree/c82e33c). This is a design backlog with a [status](#status) for each item. Check intervening work before coding. Preserve public English interfaces. Treat upstream as a behavioral reference. Retain attribution and MIT notices for any reused code.

## Status

Compared with upstream at 51af78b and with [release 4.2.8](#upstream-428) (310f2607). The rows were graded on 2027-01-01 by somebody who did not write the code. At `main` 4219257 upstream 4.2.8 was tried, and `staleness` of the partial rows was run again. The other partial and missing rows were judged from what changed since, and full rows were not run again. The rows about push were judged again after [messages of your browser](reminders.md#messages-of-your-browser) came. They are not among the 155 below, so that number stays. The plan below describes goals. Only this section and the tables under [Verification inventory](#verification-inventory) describe what exists.

- **implemented**: the code does what the item names.
- **partial**: some of it is missing. An item with several parts is partial when one part is missing.
- **missing**: no code for it.
- **replaced**: it works another way here, for example with a tool or a page instead of a route.

MCP tools were compared by argument names and some routes by their request fields. Everything else was compared by name and purpose, so its status is a judgment. Many items were also run here with synthetic notes. [The same calls on upstream and here](upstream-behaviour.md) compares what saving, searching, editing, deleting and restoring do.

Of the 155 items that make sense for a local program with one user, **87.1 of 100** are covered: implemented and replaced count 1, partial counts 0.5. With every doubtful item counted lower it is 79.4 ([how](#how-the-number-is-counted)). Hosting, teams, installers and provider accounts are left out. The number says what exists, not how well it works.

The number before was 87.7. A later count gave 89.4 and was too high. A review found rows that are called full although their own text names a part that is absent, so the status is a judgment. Of 125 rows of the 155 that were full, the 21 whose text says "missing", "not", "only" or "no" were decided again, and of the other 104 only `board.js` was looked at a second time. Five of the 21 are partial now (`i18n.js`, `list_projects`, `ai-changes.js`, `/stats/recalled` and capture from other clients), and so is `config.ts`. `board.js` is partial too: it is not among the 21 and was found by comparing it with `/stats/recalled`.

| Section | Implemented | Partial | Missing | Replaced | Total |
| --- | --: | --: | --: | --: | --: |
| Plan items | 11 | 16 | 2 | 1 | 30 |
| MCP tools | 15 | 4 | 2 | 0 | 21 |
| src/routes/admin.ts | 2 | 6 | 14 | 11 | 33 |
| src/routes/brief.ts | 0 | 1 | 0 | 1 | 2 |
| src/routes/capture.ts | 3 | 1 | 0 | 0 | 4 |
| src/routes/config.ts | 0 | 0 | 0 | 2 | 2 |
| src/routes/entries.ts | 4 | 0 | 1 | 8 | 13 |
| src/routes/graph.ts | 4 | 0 | 0 | 0 | 4 |
| src/routes/index.ts | 0 | 1 | 0 | 0 | 1 |
| src/routes/integrations.ts | 0 | 0 | 2 | 0 | 2 |
| src/routes/ledger.ts | 0 | 0 | 0 | 3 | 3 |
| src/routes/migration.ts | 0 | 0 | 4 | 0 | 4 |
| src/routes/oauth-revoke.ts | 0 | 0 | 0 | 1 | 1 |
| src/routes/projects.ts | 0 | 1 | 0 | 2 | 3 |
| src/routes/prompt-capsule.ts | 2 | 1 | 0 | 0 | 3 |
| src/routes/push.ts | 0 | 1 | 0 | 4 | 5 |
| src/routes/recall.ts | 2 | 1 | 1 | 0 | 4 |
| src/routes/standing.ts | 0 | 0 | 0 | 2 | 2 |
| public/js | 23 | 13 | 6 | 3 | 45 |
| integrations | 8 | 1 | 0 | 1 | 10 |
| src | 13 | 16 | 2 | 3 | 34 |
| installer/src | 0 | 1 | 14 | 0 | 15 |
| **All** | 87 | 64 | 48 | 42 | 241 |

### How the number is counted

The 155 items are all 241 rows of the tables under [Verification inventory](#verification-inventory) except these 86, which are about hosting, teams, installers, accounts of providers, and parts that no local program with one user has:

- **Plan items** (11): Setup launcher, Client detection, Scoped service layer, Versioned storage, Commits and cache, CLI and desktop, REST and remote MCP, Teams, Sharing, Capture adapters, Cloudflare replacements
- **MCP tools** (2): `list_teams`, `share`
- **src/routes/admin.ts** (14): `/health`, `/team/activity`, `/team/me`, `/team/me/default-share`, `/team/members`, `/team/members/default-share`, `/team/members/remove`, `/team/members/suspend`, `/team/members/token`, `/team/profile`, `/team/roster`, `/team/workspaces`, `/team/workspaces/rename`, `/vectorize-pending`
- **src/routes/capture.ts** (1): `/`
- **src/routes/entries.ts** (1): `/share`
- **src/routes/index.ts** (1): all rows
- **src/routes/integrations.ts** (2): all rows
- **src/routes/migration.ts** (4): all rows
- **src/routes/oauth-revoke.ts** (1): all rows
- **src/routes/projects.ts** (1): `/`
- **src/routes/prompt-capsule.ts** (1): `/`
- **src/routes/push.ts** (5): all rows
- **public/js** (12): `activity.js`, `api.js`, `app.js`, `auth.js`, `daily-limit-banner.js`, `download-app.js`, `install-guide.js`, `integrations.js`, `notifications.js`, `pending-due.js`, `state.js`, `team.js`
- **integrations** (1): `ios-shortcuts`
- **src** (14): `ARCHITECTURE.md`, `constants.ts`, `db`, `env.ts`, `index.ts`, `integrations`, `lib`, `mcp`, `migration`, `oauth`, `push`, `routes`, `runtime`, `vectorize`
- **installer/src** (15): all rows

The share is the sum of the points of the 155 divided by 155: 135.0 of 155.

The careful count also takes half a point from each of these 24 full rows, where another judgment is reasonable:

- The client or the program was never tried, or it takes a second click: `remember` (MCP tools), `append` (MCP tools), `/capture`, `devin-hooks`, `opencode-plugin`, `bookmarklet.js`
- A part is there in another way: automatic links are off, the kind is guessed by rules, a rollback drops fields: `graph`, Links, `memory`, Migration, export and import
- A standing instruction that fits only by meaning does not come when another fits by words: `recall` (MCP tools), `/recall`, Standing instructions, `standing`
- With many tags a tag must stand out more than upstream to be named: `/decisions/calibration`, `ledger.js`, `decisions`
- Some dates in a sentence are read in another way: `when`
- A chart or a view of upstream is shown as text or a list: `chart.js`, Decision ledger
- Another name of a project does not claim notes with that tag, and a figure about links is absent: `projects`, `/stats/graph`
- `valid_from` and `valid_until` take days only: `update` (MCP tools), `/update`

That is 135.0 - 12 = 123.0 of 155.

### Upstream 4.2.8

Each entry of upstream's changelog that came with 4.2.8, tried here with made-up notes and the fake GitHub of the tests. Upstream was read and not run. Its tag `installer-v4.2.8` is at 310f2607, which holds the last three changes (#505 to #507) made after its commit "Release 4.2.8".

| Entry | Here | What was seen |
| --- | --- | --- |
| Finish a first setup that failed partway | same | A second run finished the setup after the server failed to start, with the repository already there. An empty repository was given a README |
| Forget or mark wrong also removes digests built on a note | gap | In the trash: the text is hidden and the digest leaves recall. Marked wrong: it leaves recall, **This week** says that it cannot be confirmed, but the project summary shows it without a warning and confirms it ([#287](https://github.com/seunggabi/second-brain-github/issues/287)). The other notes can go into a new digest. Proposed links and patterns leave the note out |
| A note marked wrong is not in new digests | same | After one of three notes was marked wrong, `digest` offered the other two |
| Notion and calendar sync do not bring back a deleted note | gap | A note in the trash stays there. A calendar note that you restore follows its event again, and an event that was cancelled and comes back does too. Deleted for good, it is saved again ([#288](https://github.com/seunggabi/second-brain-github/issues/288)). Here these are imports of files, and a Notion import never rewrites a note, on purpose |
| Dates that do not exist, with a time zone | same | `when` refuses them, and also `Jun 15 2026 09:00:00 GMT-0500`. `valid_from` and `valid_until` refuse them too, because they refuse any time |
| The Codex hooks follow `CODEX_HOME` | same | Setup wrote `hooks.json` there and nothing to `~/.codex/hooks.json` |
| Current instruction files for the clients, and new tips of the connect script | does not apply | The instructions are part of the server, and there is no connect script |
| `valid_from`, `valid_until` and `as_of` take the formats of `when` | different on purpose | Here they are days, and any time is refused with a message, which was so before this release too (`brain.day`) |

4.2.8 adds no route, tool or page script, so the 155 items are the same.

### Plan items

| Item | Status | In this repository |
| --- | --- | --- |
| Setup launcher | partial | `lib/cli.js` checks tools, account, repository and permissions, with `doctor`, `repair`, `diagnostics`, `profile`, `--dry-run` and `uninstall`. Missing: npm release, measured install times |
| Client detection | partial | `lib/clients.js` for Claude Code, Codex, Cursor and, on macOS, Claude Desktop. Missing: Claude Desktop on other systems |
| Session hooks | implemented | `hook.py`. With `review` on, a draft waits for your decision before it is saved |
| Scoped service layer | partial | CLI, dashboard, REST and MCP share `brain.py`. Missing: actor, workspaces, authorization per request |
| Versioned storage | partial | `store.parse`, one file per note. Missing: manifest of projects, edges and events, author, workspace, kind, trust |
| Commits and cache | partial | `store.commit`, `store.mutate`, `store.landed`, JSON cache that is checked on each read and goes on after an interruption. SQLite with a full-text index is not planned: it would not shorten the slow parts. Missing: offline changes, diff for stale edits |
| Migration, export and import | implemented | `store.migrate`, `store.rollback`, `portability.export_notes`, `portability.import_notes`, `portability.rollback_import`, `care.restore_drill`, `readers.check_backup`, `mend.check_notes`. `migrate` starts with an estimate. A rollback keeps later notes and changes, and names what the original format cannot hold |
| 21-tool reference surface | partial | 19 of 21 names, over stdio and local HTTP. Missing: `list_teams`, `share`, several arguments (see below) |
| Capture, edit and history | implemented | `brain.remember`, `brain.append`, `brain.update`, `brain.set_status`, `brain.history`. `history` names the program, the AI client and the reason of a change |
| Forget, undo and restore | implemented | `brain.forget`, `brain.undo`, `organize.undo_bulk`, and `overview.undo_changes` for a group of changes by AI tools, also with `group` in `undo`. `trash.purge` and `trash.retention` delete for good, only for the user |
| Projects, tags and sources | implemented | `organize.set_project` (description, aliases, archive), `organize.bulk_edit` (several projects per note), `brain.move_project`, `organize.list_tags`, `organize.rename_tag` |
| Capture pipeline | partial | `guard.check`, `brain.duplicate`, `brain.suggest_merges`, and a review queue: `digest.hold_reason`, `brain.review_held`, `brain.settle_held`. Missing: automatic classification |
| Recall | partial | `brain.rank` and `brain.fuse` combine exact words, Korean particles, shared letters and local vectors by rank. `brain.evidence` gives a snippet and a reason. `recall` filters by date and `kind`, and dates and words such as "last week" in a question put notes of these days first. Long notes are compared in parts, with stored vectors. Origin and age decide only between equal matches |
| Links | implemented | `brain.link`, `brain.unlink`, `brain.connections`, `brain.suggest_links`, `links.accept` and `links.automatic` for proposed links with a confidence, which the history of the note holds |
| Prompt capsules | implemented | `brain.get_prompt_capsule` |
| Brief and resolve | partial | `brain.brief` with stale notes, drafts, what is owed and a count of changes by AI tools, `brain.resolve`, `brain.review_stale`, `brain.keep`. The page shows an older note. Missing: insights, and the list of changes in `brief` |
| Task board | implemented | `brain.move_task` and `board` in `index.html`, with filters by words, project and tag, and a new task in a column |
| Decision ledger | implemented | `decisions.py` with reviews, and the Decisions view of the dashboard. `calibration` gives the accuracy by source, one sentence, the Brier score and the tags that stand out |
| Standing instructions | implemented | `decisions.judge` matches words and phrases, with stop and snooze, and the dashboard can try one. `recall` brings up to two of the project, or of `default` without one, by their words or by meaning, and up to two of `default` beside a project |
| Nightly maintenance and weekly review | partial | `weekly.week`, `brain.digest`, `brain.review_stale`, `brain.suggest_links` on request. `reminders.py --weekly` announces the review, `--maintain` counts daily what waits, and **This week** shows both. `jobs.py` keeps leases, retries and the last success, so a missed job runs once. Missing: automatic links, digests and insights |
| Reminders | replaced | `reminders.remind` shows desktop notifications, and `reminders.schedule` prints the setup for your scheduler. Upstream uses push messages; here a browser on this computer can get them, without the text of a note, if you [turn them on](reminders.md#messages-of-your-browser). Missing: push to a phone |
| Dashboard | partial | `index.html`: library, today, tasks, decisions, review, links with a graph and the shortest path between two memories, week, overview with statistics and a map, trash, history, bulk changes, undo, backup, hints, theme, English, Korean and Spanish, all settings in one view. Missing: written answers |
| explore_memory | implemented | `explorer.register` with panel, filters, pages and text fallback. Workspaces do not exist here |
| CLI and desktop | partial | `cli.py`, `docs/release.md`, a manual package check, unsigned test archives for macOS and Windows with checksums (`scripts/build_test_archives.js`) and a smoke test of install, upgrade, failed update, rollback and uninstall. Missing: signed and notarized installers, a published release |
| REST and remote MCP | partial | `http_api.py`, with [sign-in](remote.md) behind an HTTPS proxy of the owner. Missing: a hosted gateway, a trial at a real public address |
| Teams | partial | `cli.py team` with a [profile](team.md) for each shared private repository: members, roles, invitations, removal. Missing: rights to only the own notes, a pause for a member, which need a server |
| Sharing | partial | `share.share` and `share.unshare` copy one note to the repository of another profile and take it back, on the command line only |
| Capture adapters | partial | `obsidian.import_vault`, and `cli.py notion`, `calendar_import` and `mail` read exported files. When you run them, `mailbox` reads chosen days of an IMAP mailbox, `calendar_import --address` reads the private ICS address of one calendar and `notion_pages` reads chosen pages from Notion, tested with local servers only. `sync.py` has the provider contract. Synced text that reads like orders to an AI waits in the review queue. A large sync is not held for its size, because it starts with a preview. Missing: lasting connections to accounts of the providers, with a choice among their calendars. A note that was deleted for good can come back ([#288](https://github.com/seunggabi/second-brain-github/issues/288)) |
| Browser, phone and other client capture | partial | `hook.py`: capture for five clients, recall for seven. `clip.html`, `webpage.py` and the folder `extension` save the selected part of a page after a preview. `phone.py` saves issues written on a phone, and [iPhone shortcuts](phone.md), not tried on a device, fill in that issue. `scripts/build_firefox.py` makes a Firefox package of the extension, not run in Firefox yet. Missing: an extension in a store or for Safari, a signed Firefox package, other clients, and a try with the real Devin and OpenCode |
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
| `list_projects` | partial | `brain.list_projects` with description, aliases and `archived`. Archived projects are always listed. No workspace, team. Missing: `include_archived` |
| `brief` | partial | `brain.brief`: due notes, tasks, what is owed, stale notes, drafts and how many notes AI tools changed. No insights, no list or group key of these changes, no older note |
| `resolve` | partial | `brain.resolve` with `received`. Decisions, stale notes and standing instructions have their own tools. No insights |
| `digest` | partial | `brain.digest` returns sources and saved digests, `brain.save_digest` stores the client's summary. No automatic summary, always needs a project |
| `history` | implemented | `brain.history` with the program, the AI client and the reason of each change |
| `remember` | implemented | `brain.remember` with `volatility`, `owed_by`, `owed_to` and `when_kind` (`due`, `event` or `valid_until`), where `wake` is stored as `due`. `when` takes a time of day. Decisions and standing instructions have their own tools |
| `append` | implemented | `brain.append` with `when`, `when_kind` and `volatility` |
| `update` | implemented | `brain.update` with `volatility` and `when_kind`. `none` removes `valid_from` or `valid_until` |
| `set_status` | implemented | `brain.set_status` |
| `share` | missing | - |
| `get_prompt_capsule` | implemented | `brain.get_prompt_capsule` with `duplicate_slots`, `too_long` and `invalid_entries`. The argument is `project`, not `project_id` |
| `recall` | implemented | `brain.recall` with `after`, `before` and `kind` (`task`, `decision`, `event`, `fact` or `note`). Each result has a reason, and `may_be_outdated` or `likely_to_change` if it may no longer be true. It reads dates and words such as "yesterday", and brings up to two standing instructions of a project by their words or by meaning. The kinds are read from the note, not chosen by a model |
| `list_recent` | implemented | `brain.list_recent` with `after` and `before` |
| `explore_memory` | implemented | `explorer.register` |
| `get` | implemented | `brain.get`. The argument is `revision`, not `version` |
| `forget` | implemented | `brain.forget` |
| `undo` | implemented | `brain.undo` for one note, or with `group` for a bulk change or the latest changes by AI clients. `to_revision` instead of `to_version` |
| `link` | implemented | `brain.link`, also to a person or a project |
| `unlink` | implemented | `brain.unlink`, also of a person or a project |
| `connections` | implemented | `brain.connections` with a filter by type, `linked_at` and `linked_by`. Both come from the kept versions of the note, so an old link can be without them |

### src/routes/admin.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/classify-pending` | missing | - |
| `/due` | replaced | `brain.agenda` through `GET /brief`, the Today view of the dashboard |
| `/due/clear` | replaced | `brain.resolve` with `clear_date`, through `POST /loops/resolve` |
| `/due/snooze` | replaced | `brain.resolve` with `snooze`, through `POST /loops/resolve` |
| `/extract/dry-run` | replaced | `weekly.dated` looks through the newest 500 notes. **Notes that name a date** in **This week** shows up to 20 with their dates, and changes nothing until you pick one. By rules, without a kind of date |
| `/health` | partial | `GET /health` says only that the server runs |
| `/insights/accrue` | missing | - |
| `/insights/dry-run` | partial | `weekly.patterns` and `weekly.related` preview groups by shared words or meaning. No reasoning |
| `/loops` | replaced | `brain.agenda` through `GET /brief`, the board and the Today view |
| `/loops/move` | implemented | `POST /loops/move` |
| `/loops/resolve` | implemented | `POST /loops/resolve` |
| `/patterns` | partial | `weekly.related` groups notes of 90 days by meaning with the local model, else `weekly.patterns` by words of one week. No written insight |
| `/patterns/resolve` | replaced | `weekly.keep_pattern` saves one. Dismissing is remembered in the browser |
| `/stale` | replaced | `brain.review_stale`, and **Needs a look** in the dashboard |
| `/stale/keep` | replaced | `brain.keep`, and **Keep** in the dashboard |
| `/stats` | partial | `overview.statistics`: notes, projects, open tasks and links, also through `GET /stats`. No importance. `organize.list_tags` counts tags |
| `/stats/activity` | replaced | `overview.statistics`: new notes by source for 30 days, 12 weeks or 12 months, in the Overview |
| `/stats/graph` | replaced | `overview.statistics` counts links by type and notes without a link. `organize.check_links` lists broken links |
| `/stats/night` | partial | `maintenance.py` counts once a day what waits and what is new, if you schedule it. **This week** shows the result. It writes no links, digests or insights |
| `/stats/recalled` | partial | `GET /stats/recalled`, `recalled` in `cli.py`, and **Most recalled** in the Overview, with the number of all recalls and of replaced notes. Counted on this computer only. Missing: the recalls of other computers |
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
| `/vectorize-pending` | replaced | A search computes the vectors that are missing and keeps them in a private local file (`memo.embed`) |

### src/routes/brief.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/brief` | partial | `GET /brief`. Same limits as `brief` |
| `/resurface/dismiss` | replaced | `weekly.older` chooses one note a week. **An older note** in **This week** shows it, and **Dismiss** is remembered in the browser |

### src/routes/capture.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/` | partial | Listed upstream without a method. Capture is `POST /capture` |
| `/append` | implemented | `POST /append` with `volatility`, `when` and `when_kind`. Upstream takes only `volatility` here |
| `/capture` | implemented | `POST /capture`. Same limits as `remember` |
| `/update` | implemented | `POST /update`, as `update` |

### src/routes/config.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/config` | replaced | `GET /config` shows limits, the repository, and settings with default, range and value. Change them in the dashboard or with `cli.py settings`, not over HTTP |
| `/config/` | replaced | **Set back to default** in the dashboard, and `cli.py settings NAME --reset` |

### src/routes/entries.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/count` | replaced | `dashboard.load` returns `total`, shown above the list |
| `/entry` | implemented | `GET /entry` |
| `/entry/version` | implemented | `GET /entry` with `revision` |
| `/export` | replaced | `portability.export_notes` in `cli.py`, with a checksum |
| `/forget` | replaced | `POST /forget`. Delete for good is in the trash of the dashboard and in `cli.py purge`, only for the user |
| `/import` | replaced | `portability.import_notes` in `cli.py`, with a preview and `rollback` |
| `/restore` | replaced | `POST /undo` restores from the trash |
| `/share` | missing | - |
| `/status` | implemented | `POST /status` |
| `/tags` | replaced | `organize.list_tags`, and the tag filter of the dashboard |
| `/trash` | replaced | `GET /trash` with pages and `delete_after_days`. The trash of the dashboard shows who deleted a note and how many days are left |
| `/undo` | implemented | `POST /undo`. The argument is `to_revision`, not `to_version` |
| `/undo/group` | replaced | `overview.undo_changes`, **Preview undo** in the Overview, `group` in `POST /undo`, and `organize.undo_bulk` |

### src/routes/graph.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/connections` | implemented | `GET /connections` with `type`, as `connections` |
| `/graph` | implemented | `overview.library_map` with `seed` and `limit` as upstream, up to 1,500 linked notes over HTTP. Without `limit` it gives 1,000, as the map of the dashboard does, because moving 1,500 was not smooth in WebKit. The answer has another shape |
| `/link` | implemented | `POST /link`, as `link` |
| `/unlink` | implemented | `POST /unlink`, as `unlink` |

### src/routes/index.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/oauth/authorize` | partial | `/authorize` of `http_api.py --public-url`. The owner approves with `remote approve` at a terminal, not on the page. Missing: a trial at a real public address |

### src/routes/integrations.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/integrations` | missing | - |
| `/integrations/<name>/<connect, sync, disconnect, layer or move>` | missing | - |

### src/routes/ledger.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/decisions` | replaced | `decisions.list_decisions`, and the Decisions view |
| `/decisions/calibration` | replaced | `decisions.calibration`, and the Decisions view, with one sentence, the Brier score and the tags that were right less or more often than expected |
| `/decisions/outcome` | replaced | `decisions.resolve_decision`, and the Decisions view |

### src/routes/migration.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/migration/estimate` | missing | Upstream estimates a rebuild of its stored embeddings. Here a search rebuilds the local file without a question |
| `/migration/reembed` | missing | - |
| `/migration/reset` | missing | - |
| `/migration/status` | missing | - |

### src/routes/oauth-revoke.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/oauth/revoke-all` | replaced | `remote revoke --all` on the command line, and `remote revoke` for one session |

### src/routes/projects.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/` | partial | Listed upstream without a method. Projects are `GET /projects` |
| `/projects` | replaced | `GET /projects`. `organize.set_project` describes a project, and saving a note creates one |
| `/projects/<name>` | replaced | `organize.set_project` and `brain.move_project` |

### src/routes/prompt-capsule.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/` | partial | Listed upstream without a method. Capsules are the two routes below |
| `/prompt-capsules/core` | implemented | `GET /prompt-capsules/core`. `ETag` and 304 |
| `/prompt-capsules/projects/` | implemented | `GET /prompt-capsules/project` with `project`. `ETag` and 304 |

### src/routes/push.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/push/run` | replaced | `reminders.py`, which your hourly schedule runs, sends the message (`reminders.remind`, `push.send`). One message says that something is due, without the note |
| `/push/subscribe` | partial | **Turn on in this browser** in Settings (`push.on`), up to ten browsers. Missing: a phone, and the choice to show the note in the message |
| `/push/test` | replaced | **Send a test** in Settings (`push.test`), to this browser only. The page says when the push service did not take it |
| `/push/unsubscribe` | replaced | **Turn off** in Settings (`push.off`), for this browser or for all |
| `/push/vapid-public-key` | replaced | The page asks the dashboard for the key (`push.key`). The first click makes it |

### src/routes/recall.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/chat` | missing | Upstream writes an answer from notes that it is given. **Ask** in the dashboard (`dashboard.ask`) only finds the notes |
| `/digest` | partial | `GET /digest` returns sources and saved digests. No summary written by the program |
| `/list` | implemented | `GET /list` with pages, `after` and `before` |
| `/recall` | implemented | `GET /recall`. The same answer as `recall` |

### src/routes/standing.ts

| Item | Status | In this repository |
| --- | --- | --- |
| `/standing` | replaced | `decisions.standing_instructions`, and **Try standing instructions** |
| `/standing/stop` | replaced | `decisions.set_standing_instruction` |

### public/js

| Item | Status | In this repository |
| --- | --- | --- |
| `activity.js` | missing | - |
| `ai-changes.js` | partial | **Changed by AI tools** in the Overview, with the name of the AI client, undo for one note or a group, and the text of a held note with **Release** and **Reject**. Edits of the last 30 days from every computer, read from the history. New notes only on the computer that saved them, except captured sessions. Status, tags, deletes and undos are listed too. Missing: new notes that an AI client saved on another computer |
| `api.js` | partial | Requests to the local server. No project or share calls |
| `app.js` | partial | Views and start |
| `auth.js` | replaced | GitHub CLI login and a token per run |
| `board.js` | partial | Home panels, held notes, review, week with the daily check and an older note, statistics with top tags, tags without a digest, recalls, replaced notes and connected sources, and the most recalled notes. The core capsule stands beside tasks and decisions, with the note behind each slot, and an empty slot sets the tags of a new note. The capsule of a project is under **Settings**. The recall figures are counted on this computer only. Missing: the recalls of other computers |
| `brief.js` | implemented | Due notes, open tasks, **Needs a look**, and **This week** with changes by day, patterns to keep or dismiss and an older note. Sources are in the Overview |
| `chart.js` | implemented | `bars` in `index.html`: new notes by source, with a table |
| `clickable-links.js` | implemented | **Show formatted** makes http and https links clickable (`inline` in `index.html`). An address ends before the punctuation or the Korean particle behind it and keeps its brackets |
| `coach.js` | implemented | Hints in the page that stay closed, and `walkthrough.py` |
| `confirm-sheet.js` | replaced | Browser dialog (`confirm` in `index.html`) |
| `daily-limit-banner.js` | missing | - |
| `download-app.js` | missing | - |
| `due.js` | implemented | The Today view (`plan`) with done, snooze and edit |
| `graph-canvas.js` | partial | `libraryMap` in `index.html` shows all groups with zoom, up to 1,000 notes, and `graph` one note. 1,500 were not smooth in WebKit |
| `history-view.js` | implemented | Earlier versions with a comparison, the kind of change, the program with the name of the AI client, and the reason |
| `home.js` | replaced | Separate forms, `#capture` and `#filters` in `index.html` |
| `i18n.js` | partial | `korean.json`, `spanish.json` and `dashboard.translated`. Three languages like upstream: English, Korean and Spanish (upstream has Italian, not Korean), also for server messages with a value in them. The first visit follows the language of the browser |
| `install-guide.js` | partial | **Install and update** in Settings names the commands. It does not run them |
| `integrations.js` | missing | - |
| `kanban.js` | implemented | Task board with filters, a new task in a column and a switch for done tasks |
| `ledger.js` | implemented | `decided`, `calibration` and `outcomeForm` in `index.html`, with the sentence, the tags and the Brier score |
| `loops.js` | implemented | Open tasks, each with who owes it to whom. **Today** lists what others owe you and what you owe |
| `memory-crud.js` | implemented | Add, edit, append, delete, compare after a conflict, held notes |
| `nav.js` | implemented | Project and tag filters, `tagbook` renames and merges tags |
| `notifications.js` | partial | `push-settings` in `index.html` turns the messages on and off and sends a test. Missing: a phone, and the choice to show the note in the message |
| `patterns.js` | partial | `week` in `index.html`. Groups by meaning or shared words. No written insight, no choice of several |
| `pending-due.js` | missing | - |
| `projects.js` | partial | `aboutProjects`, `projectbook` and `projectSummary` describe, archive, rename and merge projects, show the capsule and the newest digest, write a digest and move all notes to the trash. **Preview the delete** removes the project and moves its notes to another one, with one undo. The newest digest comes without a word about a source that changed or was marked wrong ([#287](https://github.com/seunggabi/second-brain-github/issues/287)) |
| `recall.js` | partial | Search. No written answers |
| `recent.js` | implemented | List with order, filters, saved searches and bulk changes (`bulk`) |
| `refresh.js` | implemented | Reloads after changes, when online again and when you return to the page, and a **Refresh** button |
| `remember.js` | implemented | `receipt` in `index.html`: project, tags, task and due date, a similar note, dates in the text |
| `settings-panel.js` | implemented | `preferred` in `index.html`: days in the trash, versions to keep and the other settings, each with a way back to the default |
| `settings.js` | partial | Theme, language, all settings, and export and import under **Backup**. No digest or classification from the page |
| `stale.js` | implemented | `needs` in `index.html`, from `dashboard.review` |
| `state.js` | implemented | Page script |
| `team.js` | missing | - |
| `theme.js` | implemented | Theme choice (`#theme` in `index.html`) |
| `toast.js` | implemented | `say` in `index.html`, short messages with undo |
| `trash.js` | implemented | List with who deleted a note and the days left, restore, delete for good after a question, and a retention period that is off by default |
| `ui-chat.js` | partial | `markdown` and `inline` in `index.html` show a formatted note. `evidence` shows the notes behind a question. No written answers to show |
| `undo.js` | implemented | `undo` and `takeBack` in `index.html` |
| `update-banner.js` | implemented | `dashboard.newest` and `updates` in `index.html`, off until the user turns it on |
| `whats-new.js` | implemented | `whatsNew` in `index.html`: one line after the version changed, shown once. Without a published release it was tried only with a made-up older version |

### integrations

| Item | Status | In this repository |
| --- | --- | --- |
| `agent-hooks-core` | implemented | `hook.py` |
| `bookmarklet.js` | replaced | A bookmark opens a small page of the dashboard with a preview and a Save button. It holds no token, unlike upstream, so a dashboard tab must be open |
| `claude-code-hooks` | implemented | `hook.py`, registered by `lib/clients.js` |
| `codex-cli-hooks` | implemented | `hook.py`, registered by `lib/clients.js` |
| `cursor-hooks` | implemented | `hook.py`, registered by `lib/clients.js` |
| `devin-hooks` | implemented | `hook.py` with `setup --recall-in devin --capture-in devin`. Tested with events built from the documentation, not with Devin |
| `gemini-cli-hooks` | implemented | `hook.py` with `setup --recall-in`. Recall only, as upstream |
| `ios-shortcuts` | partial | `phone_shortcut` shows how to build [shortcuts](phone.md) for the share sheet, typed and dictated text that fill in a GitHub issue, which `phone.py` imports. Not tried on an iPhone, and no shortcut file to install |
| `opencode-plugin` | implemented | `lib/opencode-plugin.js` with `setup --recall-in opencode --capture-in opencode`, and recall again after a compaction. Tested with events built from the documentation, not with OpenCode |
| `vscode-copilot-hooks` | implemented | `hook.py` with `setup --recall-in`. Recall only, as upstream |

### src

| Item | Status | In this repository |
| --- | --- | --- |
| `ARCHITECTURE.md` | missing | - |
| `brief` | partial | `brain.agenda`, `brain.brief`, `weekly.older`. No insights or list of changes |
| `capture` | partial | `brain.remember`, `brain.suggest_merges`. No classification |
| `commitments` | implemented | `owed_by` and `owed_to` in `brain.remember`, `owed_to_you` and `you_owe` in `brain.brief`, `received` in `brain.resolve` |
| `compression` | partial | `digest.py`. The AI client writes the summary, on request |
| `config.ts` | partial | `preferences.py` has 18 settings with default and range, among them two for search, the days until a note is old, the size of a burst, the closeness of a trigger, the length of a snippet and the days until a decision is reviewed. `preferences.ranking` shows the fixed values that also decide the order. Upstream has about 50, most of them for search and for its models. Missing: limits that can be set upstream and are fixed here, such as the days until a note of the state or volatile kind is old (`digest.VOLATILE_DAYS`) and the number of active standing instructions (`decisions.ACTIVE_LIMIT`) |
| `constants.ts` | partial | Constants in each module |
| `db` | replaced | GitHub files and a local cache in `store.py` |
| `decisions` | implemented | `decisions.py`. `whole`, `measured` and `striking_tags` compare confidence and outcome |
| `entries` | implemented | `portability.import_notes`, in `cli.py` and under **Backup** in the dashboard |
| `env.ts` | replaced | Environment variables |
| `graph` | implemented | `brain.link`, `brain.neighbors`, `dashboard.graph`. `links.automatic` links sure pairs when the dashboard starts, off until you turn it on |
| `index.ts` | replaced | `brain.py` over stdio, `http_api.py` over HTTP |
| `insight` | partial | `weekly.related` and `weekly.patterns`, by meaning or shared words. No reasoning |
| `integrations` | partial | `obsidian.py`, `notion.py`, `calendar_import.py` and `mail.py` import files. `imap_mail.py` reads an IMAP mailbox, `notion_pages.py` chosen pages of Notion and `calendar_import.py` the private address of one calendar, each only when the user runs it. No lasting connection to a provider |
| `lib` | partial | No teams, audit or usage limits |
| `mcp` | partial | `brain.py`, `http_api.py` |
| `memory` | implemented | Status, trash, history, validity, volatility, an undo of groups, a retention period, and a number of versions to keep. `kind` finds events and lasting facts, read from the note |
| `migration` | partial | `store.migrate`. The local file of embeddings is rebuilt by a search, not by a migration |
| `oauth` | partial | `sign_in.py`, with the OAuth parts of the MCP SDK. Missing: a trial with the apps of others |
| `projects` | implemented | `brain.about_projects`, `organize.set_project`, `brain.move_project` |
| `prompt-capsule` | implemented | `brain.get_prompt_capsule`, with an `ETag` over HTTP |
| `push` | partial | `push.py`, `push_seal.cjs` and `push_worker.js`. Missing: push to a phone, and the note in the message |
| `quarantine` | implemented | `digest.hold_reason`, `brain.review_held`, `brain.settle_held`, and **Held for review** in the dashboard |
| `recall` | partial | `brain.recall`, `brain.rank`, `brain.fuse`, `brain.evidence`, `dates.asked`. Filters by date and kind. The origin of a note decides only between equal matches |
| `routes` | partial | `http_api.py` |
| `runtime` | missing | - |
| `staleness` | partial | `digest.stale` with the volatility that you set. `recall` warns, also by a guess from the words. The guess is not stored |
| `standing` | implemented | `decisions.judge` matches words, and `decisions.fitting` for `recall` also the meaning. Up to two of a project come |
| `tags` | implemented | `brain.clean_tags`, `organize.list_tags`, `organize.rename_tag` |
| `text` | implemented | `search_text.py`, and the dashboard offers `#words` as tags. `search_text.parts` splits long notes. `dates.asked` reads words such as "yesterday" and dates such as "June 5" in a question |
| `ui` | implemented | `explorer.html` |
| `vectorize` | partial | `memo.embed`, in memory and in a private local file |
| `when` | implemented | `dates.proposed` offers dates in a saved or open note, `remember` names a clear one in `offered_dates`, `brain.day` reads explicit ones, and `when_kind` names the kind. With `set_clear_dates` on, the one clear later day of a new note becomes its due date. It is off by default |

### installer/src

| Item | Status | In this repository |
| --- | --- | --- |
| `connection-role.ts` | missing | - |
| `details.ts` | missing | - |
| `i18n` | partial | As `i18n.js` |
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
