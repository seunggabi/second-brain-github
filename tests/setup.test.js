const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");

// Nothing here may read or change the home folder of the person who runs the tests.
const OWN_HOME = fs.mkdtempSync(path.join(os.tmpdir(), "second-brain-home-"));
process.on("exit", () => fs.rmSync(OWN_HOME, { recursive: true, force: true }));
for (const name of Object.keys(process.env)) {
  if (/^(BRAIN_|CLAUDE_CONFIG_DIR$|CODEX_HOME$|COPILOT_HOME$|XDG_CONFIG_HOME$|XDG_DATA_HOME$|XDG_STATE_HOME$|GH_CONFIG_DIR$)/.test(name)) delete process.env[name];
}
Object.assign(process.env, { HOME: OWN_HOME, USERPROFILE: OWN_HOME });

const REPO = path.join(__dirname, "..");
const VENV = path.join(REPO, ".venv");
// FAKE_CLIENTS=1 runs the tests as on a computer without Claude Code and Codex.
const REAL = Object.fromEntries(["claude", "codex", "git"].map((name) =>
  [name, name !== "git" && process.env.FAKE_CLIENTS ? undefined : find(name)]));
const LOGIN = "octo", DATA = "octo/second-brain-data";
const HOOK_STUB = "import json, os, sys\nassert os.environ['BRAIN_REPO'] and os.environ['BRAIN_GH_USER']\nopen(os.environ['HOOK_LOG'], 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n";
const TOML = `# my settings
model = "example" # keep me

[mcp_servers.other]
command = "other" # and me

[projects."/tmp/a b"]
trust_level = "trusted"
`;

assert(fs.existsSync(VENV), "Run this first: uv sync --locked");

function find(name) {
  const dir = process.env.PATH.split(path.delimiter).find((d) => fs.existsSync(path.join(d, name)));
  return dir && fs.realpathSync(path.join(dir, name));
}

const read = (file) => fs.readFileSync(file, "utf8");
const json = (file) => JSON.parse(read(file));

function replace(file, from, to) {
  if (read(file).includes(from)) fs.writeFileSync(file, read(file).replace(from, () => to));
}

function sandbox(t, { accounts = [LOGIN], repos = {}, clients = ["claude", "codex", "cursor"], hook = false } = {}) {
  const base = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "second brain ")));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const home = path.join(base, "my home"), bin = path.join(base, "bin"), app = path.join(base, "app");
  for (const dir of [home, bin, app, path.join(home, ".codex")]) fs.mkdirSync(dir);
  if (clients.includes("cursor")) fs.mkdirSync(path.join(home, ".cursor"));

  for (const name of fs.readdirSync(REPO).filter((n) => /\.(md|toml|lock|json)$/.test(n)).concat("bin", "lib", "src")) {
    fs.cpSync(path.join(REPO, name), path.join(app, name), { recursive: true });
  }
  // The app on this computer must not decide what the tests see. A test adds its own in the home.
  replace(path.join(app, "lib", "clients.js"), '"/Applications"', JSON.stringify(path.join(base, "Applications")));
  fs.rmSync(path.join(app, "src", "hook.py"), { force: true });
  if (hook) fs.writeFileSync(path.join(app, "src", "hook.py"), HOOK_STUB);

  const script = (name, text) => fs.writeFileSync(path.join(bin, name), text, { mode: 0o755 });
  script("gh", `#!/bin/sh\nFAKE_GH_DIR='${bin}' exec '${process.execPath}' '${path.join(__dirname, "fake-gh.js")}' "$@"\n`);
  script("uv", `#!/bin/sh\necho "$@" >> '${path.join(bin, "uv.log")}'\n[ -e .venv ] || ln -s '${VENV}' .venv\n`);
  fs.writeFileSync(path.join(bin, "gh.json"), JSON.stringify({ accounts, repos }));
  fs.symlinkSync(process.execPath, path.join(bin, "node"));
  for (const name of ["git", ...clients]) {
    if (REAL[name]) fs.symlinkSync(REAL[name], path.join(bin, name));
    else if (name !== "cursor") script(name, `#!/bin/sh\nexec '${process.execPath}' '${path.join(__dirname, "fake-client.js")}' ${name} "$@"\n`);
  }

  const env = { HOME: home, CODEX_HOME: path.join(home, ".codex"), PATH: `${bin}:/usr/bin:/bin`, TERM: "dumb",
    HOOK_LOG: path.join(base, "hook.log"), DISABLE_AUTOUPDATER: "1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1" };
  const output = [];
  const run = (args, input = "") => {
    assert(env.HOME.startsWith(base));
    const result = spawnSync(process.execPath, [path.join(app, "bin", "second-brain-github.js"), ...args],
      { env, input, encoding: "utf8", timeout: 120_000 });
    output.push(result.stdout, result.stderr);
    return { code: result.status, text: result.stdout + result.stderr };
  };
  const ok = (args, input) => {
    const result = run(args, input);
    assert.equal(result.code, 0, result.text);
    return result.text;
  };
  const file = (...parts) => path.join(home, ...parts);
  return { base, home, bin, app, env, output, run, ok, file, github: () => json(path.join(bin, "gh.json")) };
}

function snapshot(dir, skip = /\.venv|__pycache__|[/\\]\.cache|\.claude[/\\]backups/) {
  const found = {};
  for (const item of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, item.name);
    if (skip.test(full)) continue;
    if (item.isDirectory()) Object.assign(found, snapshot(full, skip));
    else if (item.isFile()) found[full] = read(full);
  }
  return found;
}

const servers = (box) => json(box.file(".cursor", "mcp.json")).mcpServers;
const runtime = (box) => box.file(".second-brain-github", "versions", json(path.join(REPO, "package.json")).version);

test("package, Python and registry versions match", () => {
  const { name, version, mcpName } = json(path.join(REPO, "package.json")), server = json(path.join(REPO, "server.json"));
  assert.deepEqual([server.name, server.version, server.packages[0].identifier, server.packages[0].version],
    [mcpName, version, name, version]);
  assert(server.description.length <= 100);
  assert.match(read(path.join(REPO, "pyproject.toml")), new RegExp(`^version = "${json(path.join(REPO, "package.json")).version}"$`, "m"));
});

test("the name that the user gave a registration stays", (t) => {
  const box = sandbox(t), file = box.file(".cursor", "mcp.json");
  fs.writeFileSync(file, "{}");
  box.ok(["--yes"]);
  const data = json(file);
  data.mcpServers["second-brain"].env.BRAIN_REGISTRATION = "cursor";
  fs.writeFileSync(file, JSON.stringify(data));
  box.ok(["--yes"]);
  assert.deepEqual(servers(box)["second-brain"].env, { BRAIN_REPO: DATA, BRAIN_GH_USER: LOGIN, BRAIN_REGISTRATION: "cursor" });
});

test("fresh install, repeated install, settings and uninstall", (t) => {
  const box = sandbox(t);
  fs.writeFileSync(box.file(".codex", "config.toml"), TOML);
  fs.writeFileSync(box.file(".claude.json"), JSON.stringify({ zeta: 1, mcpServers: { other: { command: "x" } } }));
  const cursor = '{\n    "mcpServers": {\n        "other": {\n            "command": "x"\n        }\n    },\n    "extra": true\n}\n';
  fs.writeFileSync(box.file(".cursor", "mcp.json"), cursor);

  const text = box.ok(["--yes"]);
  assert.match(text, /Owner: octo\n\s+Name:\s+second-brain-data/);
  assert.equal(box.github().repos[DATA].visibility, "private");
  assert.match(text, /530 MB/);

  const entry = servers(box)["second-brain"];
  assert(entry.command.startsWith(runtime(box)));
  assert.deepEqual(entry.env, { BRAIN_REPO: DATA, BRAIN_GH_USER: LOGIN });
  const claude = json(box.file(".claude.json"));
  assert.equal(claude.zeta, 1);
  assert.deepEqual(claude.mcpServers.other, { command: "x" });
  assert.deepEqual(claude.mcpServers["second-brain"], entry);
  const toml = read(box.file(".codex", "config.toml"));
  for (const line of TOML.split("\n")) assert(toml.includes(line), line);
  assert.match(toml, /\[mcp_servers\.second-brain\]/);
  assert(!fs.existsSync(box.file(".cursor", "hooks.json")), "hooks are off by default");

  const before = snapshot(box.home);
  assert.match(box.ok(["--yes"]), /Cursor: already connected/);
  assert.deepEqual(snapshot(box.home), before);
  const uv = () => read(path.join(box.bin, "uv.log")).trim().split("\n").at(-1);
  assert.doesNotMatch(uv(), /extra/);
  // An update must not take away what the second model of recall needs.
  fs.writeFileSync(box.file(".second-brain-github", "rerank.json"), "{}");
  box.ok(["repair", "--yes"]);
  assert.match(uv(), /--extra rerank/);
  fs.rmSync(box.file(".second-brain-github", "rerank.json"));
  assert.match(box.ok(["doctor"]), /ok {4}Codex: connected, recall off, capture off/);

  assert.match(box.ok(["uninstall", "--yes"]), /Removed/);
  assert.equal(read(box.file(".cursor", "mcp.json")), cursor);
  assert.equal(read(box.file(".codex", "config.toml")), TOML);
  assert.deepEqual(json(box.file(".claude.json")).mcpServers, { other: { command: "x" } });
  assert(!fs.existsSync(box.file(".second-brain-github")));
  assert(box.github().repos[DATA], "the data repository stays");

  assert(!box.output.join("").includes("SENTINEL"));
  assert(!read(path.join(box.bin, "gh.log")).includes("SENTINEL"));
  assert(!read(path.join(box.bin, "gh.log")).includes("switch"));
});

test("no token is stored anywhere in the home directory", (t) => {
  const box = sandbox(t, { hook: true });
  box.ok(["--yes", "--recall", "--capture"]);
  const files = snapshot(box.home, /\.venv/);
  assert(Object.keys(files).length > 5);
  for (const [file, content] of Object.entries(files)) assert(!content.includes("SENTINEL"), file);
});

test("several accounts always need a choice", (t) => {
  const box = sandbox(t, { accounts: ["work", "me"], clients: ["cursor"] });
  const refused = box.run(["--yes"]);
  assert.equal(refused.code, 1);
  assert.match(refused.text, /work, me.*--account/);
  assert.deepEqual(box.github().repos, {});
  assert.equal(box.run([], "\n").code, 1, "an empty answer must not pick the active account");
  assert.deepEqual(box.github().repos, {});
  box.ok([], "2\ny\ny\n");
  assert.equal(servers(box)["second-brain"].env.BRAIN_GH_USER, "me");
  assert.deepEqual(Object.keys(box.github().repos), ["me/second-brain-data"]);
  assert.equal(box.run(["--yes", "--account", "nobody"]).code, 1);
});

test("an account with a failed check still needs a choice", (t) => {
  const box = sandbox(t, { accounts: ["work", "me"], clients: ["cursor"] });
  fs.writeFileSync(path.join(box.bin, "gh.json"), JSON.stringify({ ...box.github(), expired: "me" }));
  assert.match(box.run(["--yes"]).text, /work, me.*--account/);
  assert.deepEqual(box.github().repos, {});
});

test("CLAUDE_CONFIG_DIR is respected", (t) => {
  const box = sandbox(t, { clients: ["claude"], hook: true });
  box.env.CLAUDE_CONFIG_DIR = box.file("claude config");
  box.ok(["--yes", "--recall"]);
  assert(json(box.file("claude config", ".claude.json")).mcpServers["second-brain"]);
  assert(json(box.file("claude config", "settings.json")).hooks.SessionStart);
  assert(!fs.existsSync(box.file(".claude.json")) && !fs.existsSync(box.file(".claude")));
});

test("a missing sign-in is explained", (t) => {
  const result = sandbox(t, { accounts: [], clients: ["cursor"] }).run(["--yes"]);
  assert.equal(result.code, 1);
  assert.match(result.text, /gh auth login/);
});

test("a missing uv is explained and never installed without a yes", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  fs.rmSync(path.join(box.bin, "uv"));
  for (const args of [["--yes"], []]) {
    const result = box.run(args, "\n");
    assert.equal(result.code, 1);
    assert.match(result.text, /releases\/download\/\d+\.\d+\.\d+\/uv-installer\.sh/);
  }
  assert(!fs.existsSync(box.file(".local")));
});

test("repository checks", (t) => {
  const box = sandbox(t, { clients: ["cursor"], repos: {
    [DATA]: { visibility: "public", files: ["README.md"] },
    "octo/internal": { visibility: "internal", files: ["README.md"] },
    "octo/work": { visibility: "private", files: ["README.md", "src"] },
    "octo/empty": { visibility: "private", files: [] } } });
  for (const args of [["--yes"], ["--yes", "--repo", "octo/internal"]]) {
    const result = box.run(args);
    assert.equal(result.code, 1);
    assert.match(result.text, /need a private repository/);
  }
  assert(!fs.existsSync(box.file(".second-brain-github")));
  assert.equal(box.run(["--repo", "octo/work"], "\n").code, 1, "unrelated content defaults to no");
  assert.equal(box.run(["--yes", "--repo", "someone/else"]).code, 1);
  box.ok(["--repo", "octo/work"], "y\ny\n");
  assert.equal(servers(box)["second-brain"].env.BRAIN_REPO, "octo/work");
  box.ok(["--yes", "--repo", "octo/empty"]);
  assert.deepEqual(box.github().repos["octo/empty"].files, ["README.md"]);
});

test("dry run changes nothing", (t) => {
  const box = sandbox(t, { hook: true });
  const before = snapshot(box.home);
  assert.match(box.ok(["--dry-run", "--recall"]), /Nothing was changed/);
  assert.deepEqual(snapshot(box.home), before);
  assert.deepEqual(box.github().repos, {});
});

test("invalid settings are refused and kept", (t) => {
  const box = sandbox(t);
  const broken = { ".claude.json": '{"a": 1,', ".cursor/mcp.json": "// note\n{}", ".codex/config.toml": "bad = [" };
  for (const [name, text] of Object.entries(broken)) fs.writeFileSync(box.file(name), text);
  const result = box.run(["--yes"]);
  assert.equal(result.code, 1);
  assert.match(result.text, /mcp\.json is not valid JSON/);
  for (const [name, text] of Object.entries(broken)) assert.equal(read(box.file(name)), text);
});

test("a failed handshake restores every client", (t) => {
  const box = sandbox(t);
  fs.writeFileSync(path.join(box.app, "src", "brain.py"), "raise SystemExit('broken server')\n");
  fs.writeFileSync(box.file(".codex", "config.toml"), TOML);
  fs.writeFileSync(box.file(".claude.json"), '{"zeta":1}');
  const result = box.run(["--yes"]);
  assert.equal(result.code, 1);
  assert.match(result.text, /broken server/);
  assert.equal(read(box.file(".codex", "config.toml")), TOML);
  assert.equal(read(box.file(".claude.json")), '{"zeta":1}');
  assert(!fs.existsSync(box.file(".cursor", "mcp.json")));
});

test("a server that cannot reach gh fails the handshake", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  box.ok(["--yes"]);
  fs.rmSync(path.join(runtime(box), "tools", "gh"));
  const result = box.run(["doctor"]);
  assert.equal(result.code, 1);
  assert.match(result.text, /FAIL {2}Cursor/);
});

test("doctor says that a profile waits for a broken shared hooks.json", (t) => {
  const box = sandbox(t);
  box.ok(["--yes"]);
  fs.copyFileSync(path.join(REPO, "src", "hook.py"), box.file(".second-brain-github", "versions", require(path.join(REPO, "package.json")).version, "hook.py"));
  fs.mkdirSync(box.file(".second-brain-github", "profiles", "work"), { recursive: true });
  fs.writeFileSync(box.file(".second-brain-github", "hooks.json"), "{");
  fs.mkdirSync(box.file(".second-brain-github", "profiles", "Old Copy"));
  fs.writeFileSync(box.file(".second-brain-github", "profiles", ".DS_Store"), "x");
  fs.symlinkSync(box.file("gone"), box.file(".second-brain-github", "profiles", "moved"));
  fs.symlinkSync("loop", box.file(".second-brain-github", "profiles", "loop"));
  assert.doesNotMatch(box.run(["doctor"]).text, /profile (Old Copy|\.DS_Store)/);
  assert.match(box.run(["doctor"]).text, /FAIL {2}profile work: The shared file .*hooks\.json is not valid, so the profile work waits/);
});

test("doctor names the failed step of a client and what to do", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  box.ok(["--yes"]);
  const file = box.file(".cursor", "mcp.json"), good = read(file), venv = path.join(runtime(box), ".venv");
  const cursor = () => /FAIL {2}Cursor: (.*)/.exec(box.run(["doctor"]).text)?.[1];
  const change = (edit) => {
    const data = JSON.parse(good);
    edit(data.mcpServers["second-brain"]);
    fs.writeFileSync(file, JSON.stringify(data));
    return cursor();
  };
  assert.match(change((entry) => (entry.command = path.join(box.base, "gone"))), /^missing program: .* does not exist\. Run setup/);
  assert.match(change((entry) => (entry.command = "/bin/sh")), /^wrong Python: .*\/bin\/sh\. Run setup/);
  const old = change((entry) => Object.assign(entry.env, { BRAIN_REPO: "octo/old", API_TOKEN: "SENTINEL" }));
  assert.match(old, /^old settings: BRAIN_REPO changed\. Run setup/);
  fs.writeFileSync(file, good);

  const github = box.github();
  fs.writeFileSync(path.join(box.bin, "gh.json"), JSON.stringify({ ...github, repos: {} }));
  assert.match(cursor(), /^repository check failed: .*cannot read it.*gh auth status.*octo can read octo\/second-brain-data/);
  fs.writeFileSync(path.join(box.bin, "gh.json"), JSON.stringify(github));
  const log = path.join(box.bin, "gh.log");
  assert(!/mutation|PUT/.test(read(log)));

  fs.rmSync(venv);
  assert.match(cursor(), /^start failed: missing program: .*python cannot be run\. Run setup/);
  fs.mkdirSync(path.join(venv, "bin"), { recursive: true });
  const python = path.join(venv, "bin", "python");
  fs.writeFileSync(python, "#!/bin/sh\necho \"ModuleNotFoundError: No module named 'mcp' gho_SENTINEL_x\" >&2\nexit 1\n", { mode: 0o755 });
  assert.match(cursor(), /^initialize failed: wrong Python: .*No module named 'mcp' \*\*\*.*Run setup/);
  fs.writeFileSync(python, `#!/bin/sh\nread line\necho '{"jsonrpc":"2.0","id":1,"result":{}}'\nread line\nexit 1\n`);
  assert.match(cursor(), /^tools\/list failed: the server stopped/);
  assert(!box.output.join("").includes("SENTINEL"));
});

test("duplicates: find aliases and shadowed settings and remove only the chosen ones", (t) => {
  const box = sandbox(t);
  // The settings are reached through a linked home, and the work profile has its own files.
  const real = box.home, link = path.join(box.base, "linked home"), project = path.join(box.base, "project");
  fs.symlinkSync(real, link);
  box.env.HOME = link;
  box.env.CODEX_HOME = path.join(link, ".codex");
  fs.mkdirSync(path.join(project, ".cursor"), { recursive: true });
  fs.mkdirSync(path.join(project, ".codex"));
  fs.writeFileSync(box.file(".claude.json"), JSON.stringify({ mcpServers: { other: { command: "x" } } }));
  const work = box.file("work"), untouched = JSON.stringify({ mcpServers: { brain: { command: "y", env: { BRAIN_REPO: DATA } } } });
  fs.mkdirSync(work);
  fs.writeFileSync(path.join(work, ".claude.json"), untouched);
  box.ok(["--yes"]);
  assert.match(box.ok(["duplicates"]), /at most one registration/);

  const claude = json(box.file(".claude.json")), main = claude.mcpServers["second-brain"];
  const stale = { ...main, command: "/old/python", env: { ...main.env, API_TOKEN: "SENTINEL" } };
  claude.projects = { [project]: { mcpServers: { "second-brain": stale, linter: { command: "z" } } }, "/gone": {} };
  claude.mcpServers.home = { ...main, env: { ...main.env, BRAIN_REPO: "octo/other" } };
  fs.writeFileSync(box.file(".claude.json"), JSON.stringify(claude));
  const cursor = json(box.file(".cursor", "mcp.json"));
  // The same program by its real path is still the same server.
  cursor.mcpServers.memory = { command: main.command.replace(link, real), args: main.args, env: main.env };
  fs.writeFileSync(box.file(".cursor", "mcp.json"), JSON.stringify(cursor));
  const shared = JSON.stringify({ mcpServers: { "second-brain": main } });
  fs.writeFileSync(path.join(project, ".mcp.json"), shared);
  fs.writeFileSync(path.join(project, ".codex", "config.toml"), '[mcp_servers.second-brain]\ncommand = "x"\n');

  const before = snapshot(box.base);
  const plan = box.ok(["duplicates", "--dry-run"]);
  assert.deepEqual(snapshot(box.base), before);
  assert.equal(plan.match(/Suggested: remove/g).length, 2, plan);
  assert.equal(plan.match(/Suggested: keep/g).length, 2, plan);
  assert.match(plan, /may be used instead of the entry from setup/);
  assert.match(plan, /every tool appears twice/);
  assert.match(plan, /another repository or account/);
  assert.match(plan, /delete \[mcp_servers\.second-brain\] from that file yourself/);
  assert.match(box.ok(["doctor"]), /note {2}5 other registrations/);

  // The questions come in this order: the other notes, the project entry, the alias and the shared file.
  box.ok(["duplicates"], "\nn\ny\n\n");
  let now = json(box.file(".claude.json"));
  assert.deepEqual(Object.keys(now.mcpServers), ["other", "second-brain", "home"]);
  assert(now.projects[project].mcpServers["second-brain"], "an entry stays without a yes");
  assert.deepEqual(Object.keys(servers(box)), ["second-brain"]);
  assert.match(box.ok(["duplicates", "--yes"]), /1 removed/);
  now = json(box.file(".claude.json"));
  assert.deepEqual(now.projects[project].mcpServers, { linter: { command: "z" } });
  assert.equal(read(path.join(project, ".mcp.json")), shared);
  assert.equal(read(path.join(work, ".claude.json")), untouched);
  box.ok(["doctor"]);
  assert(!box.output.join("").includes("SENTINEL"));

  // An alias with the same settings that comes first in the file is still the one to remove.
  now = json(box.file(".claude.json"));
  const { home, ...rest } = now.mcpServers;
  fs.writeFileSync(box.file(".claude.json"), JSON.stringify({ ...now, projects: {}, mcpServers: { alias: rest["second-brain"], ...rest } }));
  assert.match(box.ok(["duplicates", "--yes"]), /1 removed/);
  assert.deepEqual(Object.keys(json(box.file(".claude.json")).mcpServers), ["other", "second-brain"]);

  // An entry of setup with old settings is not offered, and nothing is suggested before setup has run.
  const older = { ...rest["second-brain"], command: "/old/python" };
  const mixed = JSON.stringify({ mcpServers: { "second-brain": older, alias: rest["second-brain"] } });
  fs.writeFileSync(box.file(".claude.json"), mixed);
  const said = box.ok(["duplicates", "--yes"]);
  assert.match(said, /"alias" in[^]*old settings\. Run setup first/);
  assert(!said.includes('"second-brain" in'), said);
  assert.equal(read(box.file(".claude.json")), mixed);
});

test("a different second-brain entry is shown and kept unless accepted", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  const text = '{"mcpServers":{"second-brain":{"command":"mine"}}}';
  fs.writeFileSync(box.file(".cursor", "mcp.json"), text);
  assert.match(box.ok(["--clients", "cursor"], "y\n\n"), /"command": "mine"/);
  assert.equal(read(box.file(".cursor", "mcp.json")), text);
  box.ok(["uninstall", "--yes"]);
  assert.equal(read(box.file(".cursor", "mcp.json")), text, "uninstall keeps an entry that is not ours");
  box.ok([], "y\n");
  assert.notEqual(servers(box)["second-brain"].command, "mine");
  const copy = fs.readdirSync(box.file(".cursor")).find((name) => name.includes("backup"));
  assert.equal(read(box.file(".cursor", copy)), text);
});

test("a linked settings file stays a link", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  fs.writeFileSync(box.file("dotfile.json"), "{}", { mode: 0o640 });
  fs.symlinkSync(box.file("dotfile.json"), box.file(".cursor", "mcp.json"));
  box.ok(["--yes"]);
  assert(fs.lstatSync(box.file(".cursor", "mcp.json")).isSymbolicLink());
  assert.equal(fs.statSync(box.file("dotfile.json")).mode & 0o777, 0o640);
  assert(json(box.file("dotfile.json")).mcpServers["second-brain"]);
});

test("a link to a missing file is left as it is", (t) => {
  const box = sandbox(t, { clients: ["codex", "cursor"], hook: true });
  const link = box.file(".cursor", "mcp.json"), hooks = box.file(".codex", "hooks.json"), target = box.file("gone.json");
  const refused = (args, file) => {
    const result = box.run(args);
    assert.equal(result.code, 1, result.text);
    assert(result.text.includes(`${file} is a link to a file that does not exist`), result.text);
    assert.equal(fs.readlinkSync(file), target);
    assert(!fs.existsSync(target));
  };
  fs.symlinkSync(target, link);
  refused(["--yes"], link);
  fs.rmSync(link);
  fs.symlinkSync(target, hooks);
  refused(["--yes", "--recall"], hooks);
  assert(fs.existsSync(box.file(".cursor", "hooks.json")), "the other client still gets its hooks");
  box.ok(["--yes"]);
  box.ok(["uninstall", "--yes"]);
  assert.equal(fs.readlinkSync(hooks), target, "no change is needed there, so nothing stops");
});

test("hooks: opt in, run, keep others, turn off and uninstall", (t) => {
  const box = sandbox(t, { hook: true });
  const other = { hooks: [{ type: "command", command: "echo mine" }] };
  fs.mkdirSync(box.file(".claude"));
  fs.writeFileSync(box.file(".claude", "settings.json"), JSON.stringify({ model: "x", hooks: { Stop: [other], PreToolUse: [other] } }));

  const text = box.ok(["--yes", "--recall", "--capture"]);
  assert.match(text, /run \/hooks/);
  const claude = json(box.file(".claude", "settings.json")), codex = json(box.file(".codex", "hooks.json"));
  const cursor = json(box.file(".cursor", "hooks.json"));
  assert.equal(claude.model, "x");
  assert.deepEqual(Object.keys(codex.hooks).sort(), ["SessionEnd", "SessionStart"]);
  assert.deepEqual(claude.hooks.Stop, [other]);
  assert.equal(codex.hooks.SessionEnd[0].hooks[0].timeout, 3);
  assert.equal(codex.hooks.SessionStart[0].hooks[0].additionalContextLimit, 0);
  assert.equal(cursor.version, 1);

  const commands = [...["SessionStart", "SessionEnd"].flatMap((event) =>
    [claude.hooks[event].at(-1).hooks[0].command, codex.hooks[event][0].hooks[0].command]),
  ...["sessionStart", "stop", "sessionEnd"].map((event) => cursor.hooks[event][0].command)];
  for (const command of commands) {
    const result = spawnSync("sh", ["-c", command], { env: box.env, encoding: "utf8" });
    assert.equal(result.status, 0, result.stderr);
  }
  const calls = read(box.env.HOOK_LOG).trim().split("\n").sort();
  assert.deepEqual(calls, ["claude", "codex", "cursor"].flatMap((client) => ["start", ...(client === "cursor" ? ["stop"] : []), "end"]
    .map((event) => JSON.stringify(["--client", client, "--event", event]).replaceAll(",", ", "))).sort());

  const before = snapshot(box.home);
  box.ok(["--yes"]);
  assert.deepEqual(snapshot(box.home), before, "a repeated install keeps the choice");

  box.ok(["--clients", "claude,codex,cursor"], "y\nn\n");
  const kept = json(box.file(".claude", "settings.json")).hooks;
  assert.deepEqual(kept.Stop, [other]);
  assert(kept.SessionStart && !kept.SessionEnd);

  box.ok(["uninstall", "--yes"]);
  assert.deepEqual(json(box.file(".claude", "settings.json")), { model: "x", hooks: { Stop: [other], PreToolUse: [other] } });
  assert(!fs.existsSync(box.file(".codex", "hooks.json")));
});

test("hooks need hook.py and an explicit yes", (t) => {
  const missing = sandbox(t, { clients: ["cursor"] });
  assert.match(missing.run(["--yes", "--recall"]).text, /not available in this version/);
  assert(!fs.existsSync(missing.file(".cursor", "hooks.json")));
  const box = sandbox(t, { clients: ["cursor"], hook: true });
  const text = box.ok([], "y\ny\n\n\n");
  assert(!fs.existsSync(box.file(".cursor", "hooks.json")));
  for (const warning of ["personal details are not", "without a code block", "later delete"]) {
    assert(text.includes(warning) && text.indexOf(warning) < text.indexOf("Capture: let"), warning);
  }
  box.ok(["--yes", "--recall"]);
  assert.deepEqual(Object.keys(json(box.file(".cursor", "hooks.json")).hooks), ["sessionStart"], "recall never turns on capture");
});

test("migrate is a dry run by default", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  assert.match(box.run(["migrate"]).text, /not installed/);
  box.ok(["--yes"]);
  assert.match(box.ok(["migrate"]), /already current: 0 memories/);
  fs.writeFileSync(path.join(runtime(box), "store.py"),
    "REQUEST_SECONDS = 10\n"
    + "def migrate(apply): return dict(status='migrated', memories=3) if apply else dict(status='dry run', memories=3, estimate=dict(notes=3, commits=2, requests=7, minutes=2))\n"
    + "def rollback(apply=False):\n    if apply: raise ValueError('no room')\n"
    + "    return dict(status='dry run', memories=3, trashed_left_out=2, digests_left_out=4, from_others_left_out=5, deprecated_active_again=1,\n"
    + "                written_later=6, left_out=dict(n1='in the trash'), loses={'due_time': ['n2'], '\\x1b[2Jx': ['n3']}, backup='backup/x.json')\n");
  assert.match(box.ok(["migrate"]), /dry run: 3[^]*3 memories, 2 commits, about 7 requests to GitHub\. At 10 seconds for each request that is 2 minutes[^]*nor a limit[^]*--apply/);
  // The estimate comes before the first write with --apply too.
  assert.match(box.ok(["migrate", "--apply"]), /that is 2 minutes[^]*migrated: 3/);
  assert.doesNotMatch(box.ok(["migrate", "--apply", "--dry-run"]), /migrated/);
  assert(!box.ok(["migrate", "--rollback"]).includes("\u001b[2J"));
  assert.match(box.ok(["migrate", "--rollback"]), /6 written after the migration, kept[^]*Left out: n1 \(in the trash\)[^]*Without due_time: 1 memories: n2[^]*backup\/x\.json/);
  assert.match(box.ok(["migrate", "--rollback", "--yes"]), /dry run: 3[^]*2 in the trash[^]*4 digests[^]*5 written by someone else[^]*1 deprecated[^]*--apply/);
  assert.match(box.ok(["migrate", "--rollback", "--apply", "--dry-run"]), /dry run: 3/);
  const result = box.run(["migrate", "--rollback", "--apply"]);
  assert.equal(result.code, 1);
  assert.match(result.text, /dry run: 3[^]*no room/);
  assert(!result.text.includes("Traceback"));
});

test("unknown input is refused", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  for (const args of [["nope"], ["--nope"], ["--clients", "vim"], ["--yes", "--repo", "bad"]]) assert.equal(box.run(args).code, 1);
});

test("secrets in an existing entry are never printed", (t) => {
  const box = sandbox(t);
  const secret = "tok_SYNTHETIC1234", url = `https://user:${secret}@example.com/${secret}?key=${secret}`;
  const env = { API_TOKEN: secret, BRAIN_REPO: "octo/old", BRAIN_GH_USER: "octo" };
  const local = { command: "mine", args: ["--token", secret, `--key=${secret}`, `-p${secret}`, url, "/bin/sh"], env };
  const remote = { type: "http", url, headers: { Authorization: `Bearer ${secret}` }, custom: secret };
  fs.writeFileSync(box.file(".claude.json"), JSON.stringify({ mcpServers: { "second-brain": remote } }));
  fs.writeFileSync(box.file(".cursor", "mcp.json"), JSON.stringify({ mcpServers: { "second-brain": local } }));
  const config = box.file(".codex", "config.toml");
  fs.writeFileSync(config, `[mcp_servers.second-brain]\ncommand = "mine"\nargs = ["${secret}"]\nenv = { API_TOKEN = "${secret}" }\n`);
  const text = box.ok(["--dry-run"]);
  assert(!text.includes("SYNTHETIC"), text);
  for (const shown of ['"command": "mine"', "API_TOKEN", "octo/old", "Authorization", "--token", "example.com", "/bin/sh"]) {
    assert(text.includes(shown), shown);
  }
  for (const broken of [`token = "${secret}`, `model = ["${secret}"]\n`]) {
    fs.writeFileSync(config, broken);
    const result = box.run(["--yes", "--clients", "codex"]);
    assert.equal(result.code, 1);
    assert(!result.text.includes("SYNTHETIC"), result.text);
    assert.equal(read(config), broken);
  }
});

test("serve runs the MCP server with the saved settings", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  assert.match(box.run(["serve"]).text, /not installed/);
  box.ok(["--yes"]);
  const hello = { jsonrpc: "2.0", id: 1, method: "initialize",
    params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test", version: "1" } } };
  const lines = box.ok(["serve"], JSON.stringify(hello) + "\n").split("\n").filter((line) => line.startsWith("{"));
  assert.equal(JSON.parse(lines[0]).result.serverInfo.name, "second-brain-github");
});

test("uninstall keeps hook files unless the user agrees", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  const log = box.file(".second-brain-github", "hooks.log");
  box.ok(["--yes"]);
  fs.writeFileSync(log, "x");
  // A choice such as automatic links must not come back unseen with the next setup.
  fs.writeFileSync(box.file(".second-brain-github", "links.json"), "{}");
  fs.writeFileSync(box.file(".second-brain-github", "choices.json"), "{}");
  const records = box.file(".second-brain-github", "operations", "user__notes.operations");
  fs.mkdirSync(path.dirname(records));
  fs.writeFileSync(records, "{}");
  const work = box.file(".second-brain-github", "profiles", "work");
  fs.mkdirSync(path.join(work, "hooks"), { recursive: true });
  fs.writeFileSync(path.join(work, "hooks", "session.json"), "{}");
  const said = box.ok(["uninstall", "--yes"]);
  assert.match(said, /the records of changes \(operations\)[^]*choices\.json[^]*hooks\.log[^]*links\.json[^]*\/operations\n[^]*kept/);
  // The settings and unsaved sessions of a profile are named too.
  assert.match(said, / 1 files of automatic memory/);
  assert(said.includes(`\n  ${work}\n`), said);
  assert(fs.existsSync(log) && fs.existsSync(work) && fs.existsSync(records));
  box.ok(["uninstall"], "y\ny\n");
  assert(!fs.existsSync(box.file(".second-brain-github")));
});

test("a project cannot load code through PYTHONPATH", (t) => {
  const box = sandbox(t, { clients: ["cursor"], hook: true });
  const project = path.join(box.base, "project"), marker = path.join(box.base, "planted");
  fs.mkdirSync(project);
  fs.writeFileSync(path.join(project, "sitecustomize.py"), `open(${JSON.stringify(marker)}, "w").close()\n`);
  box.env.PYTHONPATH = project;
  box.ok(["--yes", "--recall", "--capture"]);
  box.ok(["doctor"]);
  box.ok(["migrate"]);
  const { hooks } = json(box.file(".cursor", "hooks.json"));
  const commands = Object.values(hooks).map(([hook]) => hook.command);
  const start = (command) => assert.equal(spawnSync("sh", ["-c", command], { env: box.env, cwd: project }).status, 0);
  assert.equal(commands.length, 3);
  commands.forEach(start);
  assert(!fs.existsSync(marker));
  start(commands[0].replace(" -I ", " "));
  assert(fs.existsSync(marker), "the planted file runs without -I, so this test can fail");
});

test("older entries without -I or env are updated and removed", (t) => {
  const box = sandbox(t, { clients: ["cursor"], hook: true });
  const hooks = box.file(".cursor", "hooks.json"), mcp = box.file(".cursor", "mcp.json");
  const age = () => {
    const data = json(hooks);
    for (const [hook] of Object.values(data.hooks)) hook.command = hook.command.replace(/^.*?BRAIN_GH_USER='\w+' /, "").replace(" -I ", " ");
    fs.writeFileSync(hooks, JSON.stringify(data));
    const servers = json(mcp);
    servers.mcpServers["second-brain"].args.shift();
    fs.writeFileSync(mcp, JSON.stringify(servers));
    assert(!read(hooks).includes("BRAIN_REPO") && !read(hooks).includes(" -I "));
  };
  box.ok(["--yes", "--recall", "--capture"]);
  const current = json(hooks);
  age();
  box.ok(["--yes"]);
  assert.deepEqual(json(hooks), current);
  assert.equal(servers(box)["second-brain"].args[0], "-I");
  box.ok(["uninstall", "--yes"]);
  assert(!fs.existsSync(hooks));
  box.ok(["--yes", "--recall", "--capture"]);
  age();
  box.ok(["uninstall", "--yes"]);
  assert(!fs.existsSync(hooks));
  assert(!read(mcp).includes("second-brain"));
});

test("--yes keeps a second-brain entry that is not ours", (t) => {
  const box = sandbox(t);
  const other = { type: "http", url: "https://example.com/mcp", headers: { Authorization: "Bearer x" } };
  const text = JSON.stringify({ mcpServers: { "second-brain": other } });
  const toml = '[mcp_servers.second-brain]\nurl = "https://example.com/mcp"\n';
  const files = { ".claude.json": text, ".cursor/mcp.json": text, ".codex/config.toml": toml };
  for (const [name, content] of Object.entries(files)) fs.writeFileSync(box.file(name), content);
  for (const args of [["--yes"], ["--yes", "--clients", "claude,codex,cursor"], ["--yes", "--dry-run"]]) {
    const output = box.ok(args);
    for (const label of ["Claude Code", "Codex", "Cursor"]) {
      assert.match(output, new RegExp(`${label}: kept the existing entry[^]*without --yes`));
    }
    assert.doesNotMatch(output, /replace it with/);
  }
  for (const [name, content] of Object.entries(files)) assert.equal(read(box.file(name)), content, name);
});

test("a repository of another owner needs an explicit yes", (t) => {
  const box = sandbox(t, { clients: ["cursor"], repos: { "team/notes": { visibility: "private", files: ["README.md"] } } });
  const refused = box.run(["--yes", "--repo", "team/notes"]);
  assert.equal(refused.code, 1, refused.text);
  assert.match(refused.text, /owner and collaborators can read/);
  assert.equal(box.run(["--repo", "team/notes"], "\n").code, 1, "the default is no");
  assert(!fs.existsSync(box.file(".second-brain-github")));
  box.ok(["--repo", "team/notes"], "y\ny\n");
  assert.equal(servers(box)["second-brain"].env.BRAIN_REPO, "team/notes");
});

test("a failure after a concurrent save restores the entry exactly", (t) => {
  const box = sandbox(t);
  // The server saves a setting as a running client would, and then stops.
  fs.writeFileSync(path.join(box.app, "src", "brain.py"), `import json, os
path = os.environ["CHANGE"]
text = open(path).read()
if path.endswith(".toml"):
    text += '\\n[projects."/new"]\\ntrust_level = "trusted"\\n'
else:
    text = json.dumps({**json.loads(text), "concurrent": 1})
open(path, "w").write(text)
raise SystemExit("broken server")
`);
  const remote = { url: "https://example.com/mcp", headers: { "X-Key": "a" }, note: [1] };
  const block = '[mcp_servers.second-brain] # mine\nurl = "https://example.com/mcp"\n\n[mcp_servers.second-brain.http_headers]\nX-Key = "a" # keep\n';
  const cases = { claude: [".claude.json", JSON.stringify({ zeta: 1, mcpServers: { "second-brain": { type: "http", ...remote } } })],
    cursor: [".cursor/mcp.json", JSON.stringify({ zeta: 1, mcpServers: { "second-brain": remote } })],
    codex: [".codex/config.toml", `${TOML}\n${block}\n# next\n[projects."/z"]\ntrust_level = "trusted"\n`] };
  for (const [name, [file, content]] of Object.entries(cases)) {
    fs.writeFileSync(box.file(file), content);
    box.env.CHANGE = box.file(file);
    const result = box.run(["--clients", name], "y\ny\n".slice(name === "claude" ? 0 : 2));
    assert.equal(result.code, 1);
    assert.match(result.text, /broken server[^]*settings were restored/, name);
    if (name === "codex") {
      const text = read(box.file(file));
      assert(text.includes(block) && text.includes('[projects."/new"]') && text.includes(TOML.trim()), text);
      assert(!text.includes(".second-brain-github"));
      assert.equal(text.split("# next").length, 2, text);
    } else {
      const data = json(box.file(file)), { mcpServers } = JSON.parse(content);
      assert.deepEqual([data.concurrent, data.zeta, data.mcpServers], [1, 1, mcpServers], name);
    }
  }
});

test("the server uses the gh that setup found, not another one on PATH", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  box.ok(["--yes"]);
  const other = path.join(box.base, "other");
  fs.mkdirSync(other);
  fs.writeFileSync(path.join(other, "gh"), "#!/bin/sh\nexit 1\n", { mode: 0o755 });
  box.env.PATH = `${other}:${box.env.PATH}`;
  box.ok(["migrate"]);
});

test("the package holds every product file and nothing else", () => {
  const tracked = spawnSync("git", ["ls-files", "src"], { cwd: REPO, encoding: "utf8" }).stdout.trim().split("\n");
  assert(tracked.includes("src/brain.py"));
  const result = spawnSync("npm", ["pack", "--dry-run", "--json"], { cwd: REPO, encoding: "utf8" });
  const output = JSON.parse(result.stdout), [{ files }] = Array.isArray(output) ? output : Object.values(output);
  const packed = files.map((file) => file.path).filter((file) => !/^(bin|lib)\//.test(file)).sort();
  assert.deepEqual(packed, [...tracked, "CHANGELOG.md", "LICENSE", "README.md", "package.json", "pyproject.toml", "uv.lock"].sort());
});

test("setup from the unpacked package starts the server", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  const packed = spawnSync("npm", ["pack", "--pack-destination", box.base], { cwd: REPO, encoding: "utf8" });
  assert.equal(packed.status, 0, packed.stderr);
  const archive = fs.readdirSync(box.base).find((name) => name.endsWith(".tgz"));
  fs.rmSync(box.app, { recursive: true });
  fs.mkdirSync(box.app);
  assert.equal(spawnSync("tar", ["xzf", path.join(box.base, archive), "--strip-components=1", "-C", box.app]).status, 0);
  assert.match(box.ok(["--yes"]), /Cursor: connected, and the server answered/);
});

test("folders that the server writes are not other content", (t) => {
  const box = sandbox(t, { clients: ["cursor"], repos: {
    [DATA]: { visibility: "private", files: ["README.md", "memories.json", "entries", "backup", "imports"] } } });
  assert.doesNotMatch(box.ok(["--yes"]), /other content/);
});

test("Python shows the same command as the launcher", () => {
  const command = /const COMMAND = "(.+)";/.exec(read(path.join(REPO, "lib", "cli.js")))[1];
  assert(read(path.join(REPO, "src", "store.py")).includes(`MIGRATE = "${command} migrate"`));
  assert(read(path.join(REPO, "docs", "cli.md")).includes(`${command} migrate --apply`));
  assert(read(path.join(REPO, "README.md")).includes(`\n${command}\n`));
});

test("one broken hook file does not stop the other clients", (t) => {
  const box = sandbox(t, { hook: true });
  fs.mkdirSync(box.file(".claude"));
  fs.writeFileSync(box.file(".claude", "settings.json"), "{broken");
  const result = box.run(["--yes", "--recall"]);
  assert.equal(result.code, 1);
  assert.match(result.text, /Claude Code hooks: .*settings\.json is not valid JSON/);
  assert.equal(read(box.file(".claude", "settings.json")), "{broken");
  assert(json(box.file(".codex", "hooks.json")).hooks.SessionStart);
  assert(json(box.file(".cursor", "hooks.json")).hooks.sessionStart);
});

test("--no-capture turns capture off and leaves recall on", (t) => {
  const box = sandbox(t, { clients: ["cursor"], hook: true });
  const events = () => Object.keys(json(box.file(".cursor", "hooks.json")).hooks);
  box.ok(["--yes", "--recall", "--capture"]);
  assert.equal(events().length, 3);
  // What could not be saved yet goes too, but not that of a client that setup does not change here.
  const kept = (name, client, ...folder) => {
    const file = box.file(".second-brain-github", ...folder, "hooks", `${name}.unsent`);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify({ text: "x", client }).replace('"client":', '"client": '));
    return file;
  };
  const files = [kept("a", "cursor"), kept("b", "cursor", "profiles", "work"), kept("c", "claude")];
  box.ok(["--yes"]);
  assert.deepEqual(files.map((file) => fs.existsSync(file)), [true, true, true]);
  assert.match(box.ok(["uninstall", "--dry-run"]), /3 files of automatic memory, which may hold sessions that are not saved yet/);
  const review = box.file(".second-brain-github", "profiles", "work", "hooks", "d.review");
  fs.writeFileSync(review, "{}");
  fs.writeFileSync(box.file(".second-brain-github", "hooks.log"), "2027-01-01T00:00:00+00:00 claude save A session of 2026-06-01 that could not be saved was removed, because more than 20 wait.\n");
  const told = box.ok(["doctor"]);
  assert.match(told, /note {2}1 captured session was given up/);
  assert.match(told, /note {2}3 captured sessions wait on this computer to be saved/);
  assert.match(told, /note {2}1 captured session waits on this computer for your decision in the dashboard/);
  for (const file of [review, box.file(".second-brain-github", "hooks.log")]) fs.rmSync(file);
  box.ok(["--yes", "--no-capture"]);
  assert.deepEqual(files.map((file) => fs.existsSync(file)), [false, false, true]);
  files.forEach((file) => fs.rmSync(file, { force: true }));
  assert.doesNotMatch(box.ok(["doctor"]), /captured session/);
  assert.deepEqual(events(), ["sessionStart"]);
  assert.equal(box.run(["--yes", "--capture", "--no-capture"]).code, 1);
});

test("the uv installer runs only when it is the pinned file", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  const uv = path.join(box.bin, "uv"), ran = box.file("ran");
  const installer = `touch '${ran}'\nmkdir -p "$HOME/.local/bin"\ncp '${path.join(box.base, "uv")}' "$HOME/.local/bin/uv"\n`;
  fs.renameSync(uv, path.join(box.base, "uv"));
  fs.writeFileSync(path.join(box.base, "installer.sh"), installer);
  // Answers both ways to call it: into a pipe and with -o into a file.
  fs.writeFileSync(path.join(box.bin, "curl"), `#!/bin/sh
out=/dev/stdout
while [ $# -gt 0 ]; do [ "$1" = -o ] && out=$2; shift; done
cat '${path.join(box.base, "installer.sh")}' > "$out"
`, { mode: 0o755 });

  const refused = box.run(["--clients", "cursor"], "y\n");
  assert.equal(refused.code, 1);
  assert(!fs.existsSync(ran), "a changed installer was run");
  assert.match(refused.text, /not the expected file, so it was not run/);
  assert(!fs.existsSync(box.file(".second-brain-github")));

  replace(path.join(box.app, "lib", "cli.js"), /UV_INSTALLER_SHA256 = "(\w{64})"/.exec(read(path.join(box.app, "lib", "cli.js")))[1],
    createHash("sha256").update(installer).digest("hex"));
  // The installer gets the terminal, so answers that are piped in end here. The next run finds uv.
  box.run(["--clients", "cursor"], "y\n");
  assert(fs.existsSync(ran));
  assert.match(box.ok(["--yes"]), /Cursor: connected/);
});

test("setup uses a Python from the system and keeps the one that it has", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  const python = path.join(box.base, "python3.12"), cli = path.join(box.app, "lib", "cli.js");
  fs.writeFileSync(python, "#!/bin/sh\nexit 0\n", { mode: 0o755 });
  // Newer ones that do not work: setup must pass over them.
  fs.writeFileSync(path.join(box.base, "python3.14"), "#!/bin/sh\nexit 1\n", { mode: 0o755 });
  fs.writeFileSync(path.join(box.base, "python3.13"), "");
  replace(cli, /const PYTHON_DIRS = .*/.exec(read(cli))[0], `const PYTHON_DIRS = ${JSON.stringify(box.base)};`);
  box.ok(["--yes"]);
  box.ok(["--yes"]);
  const calls = read(path.join(box.bin, "uv.log")).trim().split("\n");
  assert(calls[0].endsWith(`--python ${python}`), calls[0]);
  // The second time the server already runs on another Python.
  assert(calls[1].endsWith("--managed-python"), calls[1]);
  const [, oldest, newest] = /requires-python = ">=3\.(\d+),<3\.(\d+)"/.exec(read(path.join(REPO, "pyproject.toml")));
  assert(read(cli).includes(`const PYTHONS = [${oldest}, ${newest - 1}];`));
});

test("the server starts without cryptography", () => {
  const lock = read(path.join(REPO, "uv.lock"));
  assert.deepEqual(lock.match(/\{ name = "cryptography",.*(?<!\.whl.*)/g).filter((line) => !line.includes("sys_platform == 'never'")), []);
  const code = "import sys\nsys.modules['cryptography'] = None\nimport brain, cli, dashboard, http_api, hook\nfrom model2vec_rs import StaticModel\nfrom tokenizers import Tokenizer\nfrom huggingface_hub import snapshot_download";
  const result = spawnSync(path.join(VENV, "bin", "python"), ["-c", code], { cwd: path.join(REPO, "src"), encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr);
});

test("Claude Desktop: connect, keep other settings, doctor and uninstall", { skip: process.platform !== "darwin" }, (t) => {
  const box = sandbox(t, { clients: [], hook: true });
  const file = box.file("Library", "Application Support", "Claude", "claude_desktop_config.json");
  const before = '{\n    "globalShortcut": "Alt+Space",\n    "mcpServers": {\n        "other": {\n            "command": "x"\n        }\n    }\n}\n';
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, before);
  assert.match(box.run(["--yes", "--clients", "claude-desktop"]).text, /Claude Desktop was not found/);
  box.ok(["--yes"]);
  assert.equal(read(file), before, "without the app nothing is written");

  fs.mkdirSync(box.file("Applications", "Claude.app"), { recursive: true });
  const text = box.ok(["--yes", "--recall"]);
  assert.match(text, /Claude Desktop: connected, and the server answered/);
  assert.match(text, /Claude Desktop has no hooks/);
  const data = json(file);
  assert.deepEqual([data.globalShortcut, data.mcpServers.other], ["Alt+Space", { command: "x" }]);
  assert(data.mcpServers["second-brain"].command.startsWith(runtime(box)));
  assert.match(read(file), /^ {4}"globalShortcut"/m);
  assert.match(box.ok(["doctor"]), /ok {4}Claude Desktop: connected\n/);
  assert.match(box.ok(["uninstall", "--yes"]), /Claude Desktop: disconnected/);
  assert.equal(read(file), before);

  fs.writeFileSync(path.join(box.app, "src", "brain.py"), "raise SystemExit('broken server')\n");
  assert.equal(box.run(["--yes"]).code, 1);
  assert.equal(read(file), before, "a failed handshake puts the settings back");
});

test("uninstall removes a hook file that setup made and keeps one that was there", (t) => {
  const box = sandbox(t, { hook: true });
  const codex = box.file(".codex", "hooks.json"), cursor = box.file(".cursor", "hooks.json"), claude = box.file(".claude", "settings.json");
  fs.mkdirSync(path.dirname(claude));
  fs.writeFileSync(claude, "{}\n");
  box.ok(["--yes", "--recall", "--capture"]);
  // A second change makes a copy of a file that setup itself wrote.
  box.ok(["--yes", "--no-capture"]);
  box.ok(["uninstall", "--yes"]);
  assert(!fs.existsSync(codex));
  assert(!fs.existsSync(cursor));
  assert.equal(read(claude), "{}\n");
});

test("uninstall names the file of renames, which holds project names", (t) => {
  const box = sandbox(t, { hook: true });
  box.ok(["--yes", "--capture"]);
  fs.writeFileSync(box.file(".second-brain-github", "renamed.json"), "{}");
  assert(box.ok(["uninstall", "--yes"]).includes(box.file(".second-brain-github", "renamed.json")));
});

test("uninstall counts the notes that were never sent, and removes them only after a yes of their own", (t) => {
  const box = sandbox(t, { hook: true }), root = box.file(".second-brain-github"), work = path.join(root, "profiles", "work");
  box.ok(["--yes", "--capture"]);
  const main = ["outbox.json", "outbox.lock", "keep-unsent.json"].map((name) => path.join(root, name));
  const other = ["outbox.json", "outbox.lock", "keep-unsent.json"].map((name) => path.join(work, name));
  fs.mkdirSync(work, { recursive: true });
  for (const file of [...main, ...other]) fs.writeFileSync(file, file.endsWith("outbox.json") ? "[]" : "");
  assert.doesNotMatch(box.ok(["uninstall", "--dry-run"]), /never sent to GitHub|cannot be read/);
  fs.writeFileSync(main[0], JSON.stringify([{ note: { text: "PLANT one" } }, { note: { text: "PLANT two" } }]));
  fs.writeFileSync(other[0], JSON.stringify([{ note: { text: "PLANT three" } }]));
  const doctor = box.run(["doctor"]).text;
  assert.match(doctor, /3 new notes wait on this computer/);
  // --yes answers for the program only. So does a no to the second question.
  for (const [args, input] of [[["uninstall", "--yes"]], [["uninstall"], "y\nn\n"]]) {
    const said = box.ok(args, input);
    assert.match(said, /3 new notes that were never sent to GitHub \(asked separately\)/);
    assert.match(said, /They were kept\./);
    for (const file of main) assert(said.includes(file), file);
    assert(said.includes(work));
    assert.doesNotMatch(said + doctor, /PLANT/);
    for (const file of [...main, ...other]) assert(fs.existsSync(file), file);
  }
  fs.writeFileSync(other[0], "{");
  const last = box.ok(["uninstall"], "y\ny\n");
  assert.match(last, /2 new notes that were never sent/);
  assert(last.includes(`${other[0]}: cannot be read`));
  for (const file of [...main, ...other]) assert(!fs.existsSync(file), file);
});

test("the diagnostics report holds no planted secret, name, path or note", (t) => {
  const box = sandbox(t, { accounts: ["PLANT-account"], clients: ["cursor"] });
  box.ok(["--yes", "--repo", "PLANT-account/PLANT-repo"]);
  const secret = "ghp_" + "PLANT".repeat(8);
  fs.writeFileSync(box.file(".second-brain-github", "hooks.log"),
    `2026-01-01T00:00:00 cursor end RuntimeError at hook.py:1: PLANT note text ${secret} ${box.home}\n`
    + `2026-01-01T00:00:00 PLANT-client end PLANT_TYPE PLANT\n`);
  fs.writeFileSync(box.file(".second-brain-github", "PLANT-notes.json"), secret);
  const saved = path.join(box.base, "report.gz");
  assert.match(box.ok(["diagnostics"]), /Nothing was saved/);
  assert(!fs.existsSync(saved));
  const shown = box.ok(["diagnostics", "--output", saved]);
  const report = require("node:zlib").gunzipSync(fs.readFileSync(saved)).toString();
  for (const bad of ["PLANT", "SENTINEL", box.base, "second-brain-data"]) {
    assert(!report.includes(bad) && !shown.includes(bad), bad);
  }
  const data = JSON.parse(report);
  assert.equal(data.repository, "ok");
  assert.equal(data.clients.cursor, "connected");
  assert.deepEqual(data.hookErrors, { "cursor end RuntimeError": 1 });
  assert.notEqual(box.run(["diagnostics", "--output", saved]).code, 0, "an existing file is kept");
});

test("rules that may block commits are shown without a test commit, and only certain cases stop setup", (t) => {
  const repos = { [DATA]: { visibility: "private", files: ["README.md"], protected: true, rules: [{ type: "pull_request" }] },
    "octo/old": { visibility: "private", files: ["README.md"], archived: true },
    "octo/weak": { visibility: "private", files: ["README.md"], scopes: "gist" } };
  const box = sandbox(t, { clients: ["cursor"], repos });
  const warned = box.ok(["--yes"]);
  assert.match(warned, /default branch is protected, so saving may fail[^]*WARNING: repository rule pull_request[^]*Cursor/);
  assert.doesNotMatch(warned, /bypass|disable/i);
  assert.match(box.ok(["doctor"]), /ok {4}write access: WARNING/);
  assert.match(box.ok(["--yes", "--repo", "octo/weak"]), /WARNING: the token has no repo scope/);
  assert.match(box.run(["--yes", "--repo", "octo/old"]).text, /cannot write to octo\/old/);
  const calls = read(path.join(box.bin, "gh.log"));
  // GraphQL reads are sent with POST, so only the other methods count.
  assert(!/"(PUT|PATCH|DELETE)"|"create"/.test(calls), "nothing was written");
});

test("a setup profile carries choices to a second computer and nothing private", (t) => {
  const first = sandbox(t, { accounts: ["PLANT-account"], clients: ["claude", "cursor"], hook: true });
  first.ok(["--yes", "--repo", "PLANT-account/PLANT-repo", "--recall", "--no-capture"]);
  const saved = path.join(first.base, "profile.json");
  first.ok(["profile", "--output", saved]);
  assert.deepEqual(json(saved), { profile: 1, clients: ["claude", "cursor"], recall: true, capture: false });
  for (const bad of ["PLANT", "SENTINEL", first.home]) assert(!read(saved).includes(bad), bad);

  const second = sandbox(t, { accounts: ["other"], clients: ["cursor"], hook: true });
  assert.match(second.ok(["setup", "--yes", "--profile", saved]), /Claude Code is not on this computer. Skipped/);
  assert.equal(servers(second)["second-brain"].env.BRAIN_GH_USER, "other");
  assert(servers(second)["second-brain"].command.startsWith(runtime(second)), "paths are those of this computer");
  assert.match(second.ok(["doctor"]), /Cursor: connected, recall on, capture off/);

  const third = sandbox(t, { clients: ["cursor"], hook: true });
  fs.writeFileSync(saved, JSON.stringify({ profile: 1, clients: ["cursor"], recall: false, capture: true }));
  const asked = third.run(["setup", "--profile", saved], "\n");
  assert.match(asked.text, /capture on[^]*Use these choices\? \[y\/N\][^]*Nothing was changed/);
  assert(!fs.existsSync(third.file(".cursor", "mcp.json")) && !fs.existsSync(third.file(".cursor", "hooks.json")));

  for (const [data, message] of [[{ profile: 2 }, /newer version/], [{ clients: [] }, /not a setup profile/],
    [{ profile: 1, clients: ["rm"] }, /not a setup profile/]]) {
    fs.writeFileSync(saved, JSON.stringify(data));
    assert.match(second.run(["setup", "--yes", "--profile", saved]).text, message);
  }
});

test("disconnect shows what goes, refuses links and can export first", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  // The export runs the real cli.py, which needs the real hook.py of the package.
  fs.copyFileSync(path.join(REPO, "src", "hook.py"), path.join(box.app, "src", "hook.py"));
  box.ok(["--yes"]);
  const cache = box.file(".cache", "second-brain-github"), elsewhere = path.join(box.base, "elsewhere");
  fs.mkdirSync(elsewhere);
  fs.writeFileSync(path.join(elsewhere, "keep"), "x");
  fs.rmSync(cache, { recursive: true, force: true });
  fs.mkdirSync(path.dirname(cache), { recursive: true });
  fs.symlinkSync(elsewhere, cache);
  const before = snapshot(box.home, /\.venv|__pycache__/);
  assert.match(box.run(["disconnect", "--yes"]).text, /is a link. Nothing was changed/);
  assert.deepEqual(snapshot(box.home, /\.venv|__pycache__/), before);
  assert(fs.existsSync(path.join(elsewhere, "keep")));
  fs.unlinkSync(cache);
  // rm follows the versions folder, which ends in a separator, so this link is the dangerous one.
  for (const linked of [box.file(".second-brain-github", "versions"), box.file(".second-brain-github")]) {
    fs.renameSync(linked, `${linked}.real`);
    fs.symlinkSync(`${linked}.real`, linked);
    assert.match(box.run(["disconnect", "--yes"]).text, /is a link. Nothing was changed/);
    fs.unlinkSync(linked);
    fs.renameSync(`${linked}.real`, linked);
    assert(fs.existsSync(runtime(box)));
  }
  fs.mkdirSync(cache);
  fs.writeFileSync(path.join(cache, "octo__second-brain-data.json"), "{}");

  const shown = box.ok(["disconnect"], "n\n");
  assert.match(shown, /settings of Cursor[^]*1 local files[^]*not touched[^]*--export FILE[^]*Stopped/);
  assert(fs.existsSync(cache));

  const repos = JSON.stringify(box.github().repos);
  const notes = path.join(box.base, "notes.json");
  assert.match(box.run(["disconnect", "--yes", "--export", path.join(box.base, "no", "folder.json")]).text, /Nothing was removed/);
  assert(fs.existsSync(runtime(box)) && servers(box)["second-brain"]);
  fs.symlinkSync(cache, path.join(box.base, "way-in"));
  for (const doomed of [cache, box.file(".second-brain-github", "versions"), path.join(box.base, "way-in")]) {
    assert.match(box.run(["disconnect", "--yes", "--export", path.join(doomed, "notes.json")]).text, /about to be removed[^]*Nothing was changed/);
  }
  assert(fs.existsSync(cache) && fs.existsSync(runtime(box)));
  box.ok(["disconnect", "--yes", "--export", notes]);
  assert(fs.existsSync(notes), "the copy is written before anything is removed");
  assert(!fs.existsSync(cache) && !fs.existsSync(box.file(".second-brain-github")));
  assert.equal(JSON.stringify(box.github().repos), repos);
});

test("hooks.log as a folder does not stop diagnostics", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  box.ok(["--yes"]);
  fs.mkdirSync(box.file(".second-brain-github", "hooks.log"));
  assert.match(box.ok(["diagnostics"]), /"hookErrors": \{\}/);
});

test("uninstall works when ~/.cache is a link and never follows a link inside", (t) => {
  const box = sandbox(t, { clients: ["cursor"] });
  const disk = path.join(box.base, "disk"), outside = path.join(box.base, "outside");
  fs.mkdirSync(disk);
  fs.mkdirSync(outside);
  fs.writeFileSync(path.join(outside, "keep"), "x");
  fs.symlinkSync(disk, box.file(".cache"));
  box.ok(["--yes"]);
  const cache = box.file(".cache", "second-brain-github");
  fs.mkdirSync(cache, { recursive: true });
  fs.symlinkSync(outside, path.join(cache, "inner"));
  box.ok(["uninstall", "--yes"]);
  assert(!fs.existsSync(cache));
  assert(fs.lstatSync(box.file(".cache")).isSymbolicLink() && fs.existsSync(disk));
  assert(fs.existsSync(path.join(outside, "keep")));
});

test("repair rebuilds the server without a new client or a new choice", (t) => {
  const box = sandbox(t, { hook: true, accounts: [LOGIN, "other"] });
  assert.match(box.run(["repair"]).text, /nothing to repair/);
  box.ok(["setup", "--yes", "--account", LOGIN, "--clients", "cursor", "--recall"]);
  const before = snapshot(box.home);
  fs.rmSync(path.join(runtime(box), "brain.py"));
  assert.doesNotMatch(read(path.join(box.bin, "uv.log")), /--reinstall/);
  box.ok(["repair"]);
  assert.match(read(path.join(box.bin, "uv.log")), /--reinstall/);
  assert.deepEqual(snapshot(box.home), before);
  for (const extra of [["--clients", "cursor"], ["--profile", "x.json"]]) {
    assert.match(box.run(["repair", ...extra]).text, /Repair takes no --profile/);
  }
  fs.writeFileSync(box.file(".claude.json"), "{");
  fs.rmSync(path.join(runtime(box), "brain.py"));
  assert.match(box.ok(["repair"]), /Claude Code: left as it is/);
  assert(fs.existsSync(path.join(runtime(box), "brain.py")));
  fs.rmSync(box.file(".claude.json"));
  fs.writeFileSync(path.join(box.bin, "gh.json"), JSON.stringify({ accounts: [LOGIN], repos: {} }));
  const gone = box.run(["repair"]);
  assert.equal(gone.code, 1);
  assert.match(gone.text, /Repair does not create it/);
  assert.deepEqual(box.github().repos, {});
});

test("an older version can be set up again over a newer one", (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const release = (version) => {
    const file = path.join(box.app, "package.json");
    fs.writeFileSync(file, JSON.stringify({ ...json(file), version }));
    box.ok(["setup", "--yes", "--recall"]);
    return box.file(".second-brain-github", "versions", version);
  };
  const newer = release("9.0.0"), older = release("8.0.0");
  assert(JSON.stringify(servers(box)).includes(older));
  assert(!read(box.file(".cursor", "hooks.json")).includes(newer));
  assert(fs.existsSync(path.join(newer, "brain.py")));
});

test("recall-only clients get their hook on request, keep it and lose it at uninstall", (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  fs.mkdirSync(box.file(".gemini"));
  fs.writeFileSync(box.file(".gemini", "settings.json"), '{"theme":"x"}');
  const copilot = box.file(".copilot", "hooks", "second-brain.json"), devin = box.file(".config", "devin", "config.json");
  assert.match(box.run(["setup", "--yes", "--recall-in", "other"]).text, /--recall-in takes/);
  box.ok(["setup", "--yes", "--clients", "", "--recall-in", "gemini,copilot,devin"]);
  const gemini = json(box.file(".gemini", "settings.json"));
  assert.equal(gemini.theme, "x");
  assert.equal(gemini.hooks.SessionStart[0].hooks[0].timeout, 30000);
  assert.match(json(copilot).hooks.sessionStart[0].command, /--client copilot --event start$/);
  assert.equal(json(copilot).hooks.sessionStart[0].type, "command");
  assert.equal(json(devin).hooks.SessionStart[0].hooks[0].timeout, 30);
  assert(!fs.existsSync(box.file(".cursor", "mcp.json")));
  const before = snapshot(box.home);
  box.ok(["setup", "--yes", "--clients", ""]);
  assert.deepEqual(snapshot(box.home), before);
  box.ok(["uninstall", "--yes"]);
  assert(!fs.existsSync(copilot) && !fs.existsSync(devin));
  assert.deepEqual(json(box.file(".gemini", "settings.json")), { theme: "x" });
});

test("the OpenCode plugin adds notes once to a new session of its own folder", async (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const file = box.file(".config", "opencode", "plugins", "second-brain.js");
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, "export default {}");
  assert.match(box.run(["setup", "--yes", "--clients", "", "--recall-in", "opencode"]).text, /was not made by setup/);
  assert.equal(read(file), "export default {}");
  fs.rmSync(file);
  box.ok(["setup", "--yes", "--clients", "", "--recall-in", "opencode"]);
  const command = JSON.parse(/^const \[file, \.\.\.args\] = (.*)$/m.exec(read(file))[1]);
  assert.deepEqual(command.slice(-3), ["--client", "opencode", "--event"]);
  assert(command.includes("-I") && command[1].startsWith("BRAIN_REPO="));
  const before = snapshot(box.home);
  box.ok(["setup", "--yes", "--clients", ""]);
  assert.deepEqual(snapshot(box.home), before);

  // A stand-in for hook.py that answers with what it was given.
  const echo = `let s = ""; process.stdin.on("data", (d) => s += d).on("end", () => {
    const p = JSON.parse(s); if (p.cwd === "/broken") process.exit(1);
    console.log(JSON.stringify({ hookSpecificOutput: { additionalContext: p.session_id + " in " + p.cwd } })) })`;
  const copy = box.file("plugin.mjs");
  fs.writeFileSync(copy, read(file).replace(/^const \[file.*$/m, () => `const [file, ...args] = ${JSON.stringify([process.execPath, "-e", echo])}`));
  const plugin = (await import(require("node:url").pathToFileURL(copy))).default;
  const session = (sessionID, directory, more) => ({ type: "session.created", data: { sessionID, location: { directory }, ...more } });
  const added = async (directory, events) => {
    const calls = [];
    let asked;
    const stop = plugin.setup({ location: { directory }, session: { synthetic: async (input) => calls.push(input),
      get: async ({ sessionID }) => ({ location: { directory: sessionID === "else" ? "/else" : "/work" }, ...(sessionID === "child" ? { parentID: "one" } : {}) }) },
      event: { subscribe: async function* (options) { asked = options; yield* events; } } });
    for (let i = 0; i < 100 && !calls.length; i++) await new Promise((done) => setTimeout(done, 20));
    await stop();
    assert.deepEqual(asked.types, ["session.created", "session.compaction.ended"]);
    assert(asked.signal.aborted);
    return calls;
  };
  const calls = await added("/work", [session("child", "/work", { parentID: "one" }), session("other", "/else"), session("one", "/work")]);
  assert.deepEqual(calls.map(({ sessionID, text, resume }) => [sessionID, text, resume]), [["one", "one in /work", false]]);
  assert.deepEqual(await added("/broken", [session("two", "/broken")]), []);
  const compacted = (sessionID) => ({ type: "session.compaction.ended", data: { sessionID, reason: "auto", text: "a summary" } });
  assert.deepEqual((await added("/work", ["child", "else", "one"].map(compacted))).map(({ sessionID, resume }) => [sessionID, resume]), [["one", false]]);
  box.ok(["uninstall", "--yes"]);
  assert(!fs.existsSync(file));
});

test("the OpenCode plugin hands over the typed messages of a finished session once", async (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const file = box.file(".config", "opencode", "plugins", "second-brain.js"), log = box.file("ends.jsonl"), copy = box.file("capture.mjs");
  box.ok(["setup", "--yes", "--clients", "", "--capture-in", "opencode"]);
  const note = `let s = ""; process.stdin.on("data", (d) => s += d).on("end", () => require("fs").appendFileSync(${JSON.stringify(log)}, process.argv.at(-1) + " " + s + "\\n"))`;
  fs.writeFileSync(copy, read(file).replace(/^const \[file.*$/m, () => `const [file, ...args] = ${JSON.stringify([process.execPath, "-e", note])}`)
    .replace("30 * 60_000", "300"));
  const plugin = (await import(require("node:url").pathToFileURL(copy))).default;
  const user = (id, text) => ({ id, type: "user", text, time: { created: 1 } }), other = (type) => ({ id: "x", type, text: "not typed" });
  // Examples in the shape of session-event.ts and session-message.ts of release 2.7.0, not recorded with the program.
  const run = async (steps, wait = 0) => {
    fs.rmSync(log, { force: true });
    let messages = [], asked;
    const stop = plugin.setup({ location: { directory: "/work" },
      session: { context: async () => messages, synthetic: async () => assert.fail("capture alone recalls nothing"),
        get: async ({ sessionID }) => sessionID === "deleted" ? assert.fail("not found") : ({ location: { directory: sessionID === "else" ? "/else" : "/work" }, ...(sessionID === "child" ? { parentID: "one" } : {}),
          ...(forks[sessionID] ? { fork: { sessionID: forks[sessionID], boundary: { type: "through", messageID: "b" } } } : {}) }) },
      event: { subscribe: async function* (options) {
        asked = options.types;
        for (const [type, sessionID, now] of steps) {
          messages = now ?? messages;
          yield { type: `session.${type}`, data: { sessionID } };
          await new Promise((done) => setTimeout(done, 20));
        }
      } } });
    await new Promise((done) => setTimeout(done, 20 * steps.length + 40 + wait));
    const early = fs.existsSync(log);
    await stop();
    assert(!asked.includes("session.created"));
    const lines = fs.existsSync(log) ? read(log).trim().split("\n") : [];
    return { early, ends: lines.map((line) => { assert(line.startsWith("end ")); return JSON.parse(line.slice(4)); }) };
  };
  const texts = ({ ends }) => ends.map(({ session_id, cwd, messages }) => [session_id, cwd, messages.map(({ message }) => message.content)]);
  const one = [user("a", "first"), other("synthetic"), other("assistant"), user("b", "second")];
  const done = "execution.succeeded";
  const forks = { third: "second", second: "one", gone: "deleted" };
  const unloaded = await run([[done, "one", one], [done, "child"], [done, "else"]]);
  assert.equal(unloaded.early, false);
  assert.deepEqual(texts(unloaded), [["one", "/work", ["first", "second"]]]);
  assert.deepEqual(unloaded.ends[0].messages[0], { type: "user", cwd: "/work", message: { content: "first" } });
  // hook.py leaves out what the sessions that a fork came from have saved.
  const forked = await run([[done, "one", one], [done, "third"], [done, "gone"]]);
  assert.deepEqual(forked.ends.map((end) => [end.session_id, end.forks]).sort(), [["gone", ["deleted"]], ["one", []], ["third", ["second", "one"]]]);
  const quiet = await run([[done, "one", one]], 900);
  assert.equal(quiet.early, true);
  assert.equal(quiet.ends.length, 1);
  // A turn that runs for long is not a quiet session.
  assert.equal((await run([[done, "one", one], ["execution.started", "one"]], 600)).early, false);
  assert.equal((await run([[done, "one", one], ["execution.started", "one"], ["compaction.started", "one"]], 600)).early, false);
  assert.equal((await run([[done, "one", one], ["compaction.started", "one"]], 900)).early, true);
  assert.equal((await run([[done, "one", one], ["archived", "one"]], 300)).early, true);
  assert.deepEqual(texts(await run([["compaction.started", "one", one], [done, "one", [other("compaction"), user("b", "second"), user("c", "third")]]])),
    [["one", "/work", ["first", "second", "third"]]]);
  // hook.py reads 5,000,000 characters. It leaves out a message over 20,000, and the others must still arrive.
  const long = (await run([[done, "one", [...Array.from({ length: 19 }, (_, n) => user(`long${n}`, "\u{1F600}\n".repeat(200_000))), user("last", "short")]]])).ends;
  assert(JSON.stringify(long[0]).length < 5_000_000);
  const sizes = texts({ ends: long })[0][2].map((text) => [...text].length);
  assert(sizes.length === 20 && sizes.slice(0, -1).every((size) => size > 20_000) && sizes[19] === 5);
  // Going back in a session without a compaction drops the message there, and here.
  assert.deepEqual(texts(await run([[done, "one", one], [done, "one", [user("a", "first")]]])), [["one", "/work", ["first"]]]);
  for (const steps of [[[done, "one", one], ["deleted", "one"]], [[done, "one", one], ["moved", "one"], [done, "one"]], [[done, "one", [...one, other("location-switched")]]]]) {
    assert.deepEqual((await run(steps)).ends, []);
  }
});

test("recall and capture of Devin and OpenCode turn on and off alone and leave other hooks as they are", (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const devin = box.file(".config", "devin", "config.json"), plugin = box.file(".config", "opencode", "plugins", "second-brain.js");
  const mine = { theme: "x", hooks: { UserPromptSubmit: [{ matcher: "", hooks: [{ type: "command", command: "mine" }] }] } };
  const original = JSON.stringify(mine, null, 2) + "\n";
  fs.mkdirSync(path.dirname(devin), { recursive: true });
  fs.writeFileSync(devin, original);
  const setup = (...more) => box.ok(["setup", "--yes", "--clients", "", ...more]);
  const state = () => [Object.entries(json(devin).hooks).flatMap(([event, items]) => items.flatMap(({ hooks }) => hooks)
    .filter(({ command }) => command !== "mine").map(({ command }) => `${event} ${command.split(" ").at(-1)}`)).sort().join(", "),
  fs.existsSync(plugin) ? /^const EVENTS = (.*)$/m.exec(read(plugin))[1] : "none"];
  const recall = ["PostCompaction compact", "SessionStart start", "UserPromptSubmit again"], capture = ["SessionEnd end", "UserPromptSubmit prompt"];
  assert.match(box.run(["setup", "--yes", "--capture-in", "gemini"]).text, /--capture-in takes devin, opencode, not gemini/);
  assert.match(box.run(["setup", "--yes", "--capture-in", "devin", "--no-capture"]).text, /not both/);
  assert.match(setup("--capture-in", "devin,opencode"), /Before you turn on capture/);
  assert.deepEqual(state(), [capture.join(", "), '["end"]']);
  setup("--recall-in", "devin,opencode");
  const both = [[...recall, ...capture].sort().join(", "), '["start","end"]'];
  assert.deepEqual(state(), both);
  const before = snapshot(box.home);
  setup();
  assert.deepEqual(snapshot(box.home), before);
  const left = box.file(".second-brain-github", "hooks", "a.prompts"), other = box.file(".second-brain-github", "hooks", "a.review");
  const profile = box.file(".second-brain-github", "profiles", "work", "hooks", "b.prompts");
  for (const file of [left, other, profile]) {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, "{}");
  }
  assert.match(box.ok(["uninstall", "--dry-run"]), /last messages of open Devin sessions/);
  setup("--no-capture");
  assert(!fs.existsSync(left) && !fs.existsSync(profile) && fs.existsSync(other));
  assert.deepEqual(state(), [recall.join(", "), '["start"]']);
  setup("--capture-in", "devin,opencode", "--no-recall");
  assert.deepEqual(state(), [capture.join(", "), '["end"]']);
  assert.deepEqual(json(devin).hooks.UserPromptSubmit[0], mine.hooks.UserPromptSubmit[0]);
  // A plugin of the version before capture only recalls, and an update keeps that.
  fs.writeFileSync(plugin, read(plugin).replace(/^const EVENTS.*$/m, ""));
  setup("--no-capture");
  assert.deepEqual(state(), ["", '["start"]']);
  assert.equal(fs.readFileSync(devin, "utf8"), original);
  setup("--capture-in", "devin,opencode");
  box.ok(["uninstall", "--yes"]);
  assert(!fs.existsSync(plugin));
  assert.equal(fs.readFileSync(devin, "utf8"), original);
});

test("a settings file with comments that only names our folder does not stop setup, repair or uninstall", (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const file = box.file(".gemini", "settings.json");
  fs.mkdirSync(path.dirname(file));
  const mine = '{\n  // added by hand\n  "mcpServers": {"notes": {"command": "~/.second-brain-github/run"}}\n}\n';
  fs.writeFileSync(file, mine);
  for (const command of ["setup", "repair", "uninstall"]) box.ok([command, "--yes"]);
  assert.equal(fs.readFileSync(file, "utf8"), mine);
  assert(!fs.existsSync(box.file(".second-brain-github", "versions")));
});

test("the bookmark of the command line guide copies the selection and asks when it may not", async () => {
  const codes = [...read(path.join(REPO, "docs", "cli.md")).matchAll(/^javascript:(.*)$/gm)].map(([, code]) => code);
  const [, code] = codes;
  // Browsers decode a percent sign and cut the address at a hash.
  assert.equal(codes.length, 2);
  assert(!codes.some((text) => /[%#]/.test(text)));
  const page = (navigator) => {
    const said = [];
    new Function("document", "location", "getSelection", "navigator", "alert", "prompt", code)({ title: "T" }, { href: "https://example.org/" },
      () => ({ toString: () => "picked" }), navigator, (text) => said.push(["alert", text]), (_, text) => said.push(["prompt", text]));
    return new Promise((done) => setTimeout(() => done(said), 10));
  };
  const wanted = { title: "T", url: "https://example.org/", text: "picked" };
  let copied;
  assert.equal((await page({ clipboard: { writeText: async (text) => { copied = text; } } }))[0][0], "alert");
  assert.deepEqual(JSON.parse(copied), wanted);
  const [[kind, text]] = await page({});
  assert.deepEqual([kind, JSON.parse(text)], ["prompt", wanted]);
});

test("setup asks every question as a line of text that the keyboard answers", (t) => {
  const box = sandbox(t, { accounts: ["other", LOGIN], clients: ["cursor"], hook: true });
  // A typed line for each question: wrong answers ask again, and an empty line takes the shown default.
  const text = box.ok([], "0\n2\nmaybe\n\n\n\ny\n");
  for (const question of ["Account [1-2]: Account [1-2]:", "Create it? [Y/n] Create it? [Y/n]", "Connect Cursor? [Y/n]",
    "Recall: give your client related memories when a session starts? [y/N]",
    "Capture: let your client save memories from your sessions? [y/N]"]) assert(text.includes(question), question);
  // Setup itself adds no colour, cursor movement or redrawn line. In a terminal, readline draws the typed line.
  assert.doesNotMatch(text, /[\x1b\r]/);
});

test("our hook written with other quotes is replaced and removed, and the hooks of the user stay", (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const cursor = box.file(".cursor", "hooks.json"), gemini = box.file(".gemini", "settings.json");
  const setup = ["--yes", "--recall", "--recall-in", "gemini"];
  box.ok(setup);
  const versions = box.file(".second-brain-github", "versions");
  const mine = [`/usr/bin/env BRAIN_REPO=a/b my-tool --log ${versions}/x`, `echo "${versions}/x"`,
    `'${versions}/0.1.0/.venv/bin/python' '${box.file("hook.py")}' --client cursor --event start`,
    `python3 '${box.file("lint.py")}' '${versions}/0.1.0/hook.py'`];
  const change = (file, event, rewrite) => {
    const data = json(file), item = data.hooks[event][0], hook = item.hooks ? item.hooks[0] : item;
    hook.command = rewrite(hook.command);
    data.hooks[event].push(...mine.map((command) => (item.hooks ? { hooks: [{ type: "command", command }] } : { command })));
    fs.writeFileSync(file, JSON.stringify(data, null, 2));
  };
  const commands = (file, event) => json(file).hooks[event].map((item) => (item.hooks ? item.hooks[0] : item).command);
  const wanted = commands(cursor, "sessionStart")[0];
  change(cursor, "sessionStart", (command) => command.replaceAll("'", '"'));
  change(gemini, "SessionStart", (command) => command.replaceAll("'", '"').replace("--client gemini", '"--client" "gemini"'));
  box.ok(setup);
  assert.deepEqual(commands(cursor, "sessionStart"), [...mine, wanted]);
  assert.equal(commands(gemini, "SessionStart").length, mine.length + 1);
  const quoted = JSON.stringify(json(gemini)).replaceAll("--client gemini", "'--client' 'gemini'");
  fs.writeFileSync(gemini, quoted);
  box.ok(["uninstall", "--yes"]);
  assert.deepEqual(commands(cursor, "sessionStart"), mine);
  assert.deepEqual(commands(gemini, "SessionStart"), mine);
});

test("a comment with the words of our hook stops nothing, and a real hook beside a comment does", (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const gemini = box.file(".gemini", "settings.json"), cursor = box.file(".cursor", "hooks.json");
  fs.mkdirSync(path.dirname(gemini));
  const folder = box.file(".second-brain-github", "versions");
  const comment = (name) => `{\n  // '${folder}/x' --client ${name} --event start\n  /* --client ${name} --event end */\n  "url": "http://x"\n}\n`;
  fs.writeFileSync(gemini, comment("gemini"));
  for (const command of ["setup", "repair"]) box.ok([command, "--yes"]);
  fs.writeFileSync(cursor, comment("cursor"));
  const real = `{\n  // mine\n  "x": "'${folder}/x/hook.py' --client gemini --event start"\n}\n`;
  fs.writeFileSync(gemini, real);
  const result = box.run(["uninstall", "--yes"]);
  assert.equal(result.code, 1);
  assert.match(result.text, /Gemini CLI: .*not valid JSON/);
  assert.doesNotMatch(result.text, /Cursor: .*not valid JSON/);
  assert.equal(read(gemini), real);
  fs.writeFileSync(gemini, comment("gemini"));
  box.ok(["uninstall", "--yes"]);
  assert.equal(read(gemini), comment("gemini"));
  assert.equal(read(cursor), comment("cursor"));
});

test("a settings file on one line stays on one line, and {} is {} again", (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const servers = box.file(".cursor", "mcp.json"), hooks = box.file(".cursor", "hooks.json"), gemini = box.file(".gemini", "settings.json");
  fs.mkdirSync(path.dirname(gemini));
  const mine = '{"mcpServers":{"other":{"command":"x"}}}', theme = '{"theme":"dark"}\n';
  fs.writeFileSync(servers, mine);
  fs.writeFileSync(hooks, "{}");
  fs.writeFileSync(gemini, theme);
  box.ok(["--yes", "--recall", "--capture", "--recall-in", "gemini"]);
  assert(!read(servers).includes("\n"));
  assert.equal(read(gemini).trimEnd().split("\n").length, 1);
  // A second change makes a copy that holds our hook.
  box.ok(["--yes", "--no-capture"]);
  box.ok(["uninstall", "--yes"]);
  assert.equal(read(servers), mine);
  assert.equal(read(hooks), "{}");
  assert.equal(read(gemini), theme);

  fs.writeFileSync(hooks, '{"version": 1}\n');
  box.ok(["--yes", "--recall"]);
  box.ok(["uninstall", "--yes"]);
  assert.deepEqual(json(hooks), { version: 1 }, "a version of the user stays");
});

test("a folder that is a link to a missing folder is named for each client", (t) => {
  const box = sandbox(t, { hook: true });
  box.env.CLAUDE_CONFIG_DIR = box.file("claude");
  box.ok(["--yes"]);
  const gone = box.file("gone"), folders = [box.file("claude"), box.file(".codex"), box.file(".cursor")];
  for (const folder of folders) {
    fs.renameSync(folder, `${folder}.old`);
    fs.symlinkSync(gone, folder);
  }
  for (const args of [["--yes"], ["--dry-run"], ["doctor"]]) {
    const { code, text } = box.run(args);
    assert.equal(code, 1, text);
    for (const folder of folders) assert(text.includes(`${folder} is a link to a folder that does not exist`), `${args}: ${text}`);
  }
  for (const folder of folders) assert.equal(fs.readlinkSync(folder), gone);
  assert(!fs.existsSync(gone));
});

test("a hook folder that is a link to a missing folder is named before the first write too", (t) => {
  const box = sandbox(t, { hook: true, clients: ["claude"] });
  const claude = box.file(".claude"), gemini = box.file(".gemini");
  for (const folder of [claude, gemini]) fs.symlinkSync(box.file("gone"), folder);
  const asked = ["--yes", "--recall", "--recall-in", "gemini"];
  for (const args of [[...asked, "--dry-run"], asked]) {
    const { code, text } = box.run(args);
    assert.equal(code, 1, text);
    for (const folder of [claude, gemini]) assert(text.includes(`${folder} is a link to a folder that does not exist`), `${args}: ${text}`);
  }
});

test("our hook with variables or blanks that the user added is still ours", (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const hooks = box.file(".cursor", "hooks.json");
  const forms = {
    "another variable": (command) => command.replace("env ", "env GH_CONFIG_DIR=/x HTTPS_PROXY=http://proxy:1 "),
    "a value with a blank": (command) => command.replace(" BRAIN_GH_USER", ` PATH='/a b:/bin' NOTE="c d" OTHER=e\\ f BRAIN_GH_USER`),
    "two blanks": (command) => command.replace("env ", "env  ").replace(" BRAIN_GH_USER", "  BRAIN_GH_USER"),
    "a variable that is quoted as a whole": (command) => command.replace("env ", 'env "PATH=/a b:/bin" '),
    "another program in front": (command) => `nice -n 5 ${command}`,
    "a line that goes on": (command) => command.replace(" --client", " \\\n  --client"),
    "other order": (command) => command.replace(/(--client \w+) (--event \w+)/, "$2 $1"),
  };
  for (const [name, form] of Object.entries(forms)) {
    const change = () => {
      const data = json(hooks);
      for (const hook of Object.values(data.hooks).flat()) {
        assert.notEqual(form(hook.command), hook.command);
        hook.command = form(hook.command);
      }
      fs.writeFileSync(hooks, JSON.stringify(data, null, 2));
    };
    const count = () => Object.fromEntries(Object.entries(json(hooks).hooks).map(([event, items]) => [event, items.length]));
    box.ok(["--yes", "--recall", "--capture"]);
    change();
    assert.match(box.ok(["doctor"]), /Cursor: connected, recall on, capture on/, name);
    box.ok(["--yes", "--no-capture"]);
    assert.deepEqual(count(), { sessionStart: 1 }, name);
    change();
    box.ok(["--yes", "--capture"]);
    assert.deepEqual(count(), { sessionStart: 1, stop: 1, sessionEnd: 1 }, name);
    change();
    box.ok(["uninstall", "--yes"]);
    assert(!fs.existsSync(hooks), name);
  }
});

test("a hook that also holds something of the user is named with its copy, and never printed", (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const file = box.file(".cursor", "hooks.json"), setup = ["--yes", "--recall"], secret = "tok-PLANTED";
  const said = /^Cursor: 1 hook held more than our command and was replaced or removed\. The file from before is (.*)$/m;
  const check = (args, command) => {
    const data = json(file);
    data.hooks.sessionStart[0].command = command;
    fs.writeFileSync(file, JSON.stringify(data));
    const text = box.ok(args), copy = said.exec(text)?.[1];
    assert(copy, text);
    assert(!text.includes(secret), text);
    assert.equal(json(copy).hooks.sessionStart[0].command, command);
  };
  assert.doesNotMatch(box.ok(setup), said);
  const ours = json(file).hooks.sessionStart[0].command;
  for (const command of [`my-tool ${secret} && ${ours}`, `${ours} ; my-tool ${secret}`, `${ours} || my-tool ${secret}`, `${ours} | tee ${secret}`,
    `echo "${ours}" >> ${secret}`, `my-tool ${secret} # ${ours}`]) check(setup, command);
  assert.equal(json(file).hooks.sessionStart[0].command, ours);
  check(["uninstall", "--yes"], `my-tool ${secret} && ${ours}`);
  assert(!fs.existsSync(file), "setup made this file");
});

test("our hook is found with the paths of Windows and a blank in the home folder", (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "windows "));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, "hooks.json"), home = "C:\\Users\\first last", versions = `${home}\\.second-brain-github\\versions\\0.1.0`;
  const state = (script) => {
    const command = `'${versions}\\.venv\\bin\\python' -I '${script}' --client cursor --event start`;
    fs.writeFileSync(file, JSON.stringify({ hooks: { sessionStart: [{ command }] } }));
    const code = `const modules = require("node:module"), { win32 } = require("node:path"), load = modules._load;
      modules._load = (name, ...rest) => (name === "node:path" ? win32 : load(name, ...rest));
      const { hookState } = require(${JSON.stringify(path.join(REPO, "lib", "clients.js"))});
      console.log(hookState({ hooks: process.argv[1], events: { start: "sessionStart" } }).recall);`;
    const result = spawnSync(process.execPath, ["-e", code, file], { env: { ...process.env, HOME: home }, encoding: "utf8" });
    return result.stdout.trim() || result.stderr;
  };
  assert.equal(state(`${versions}\\hook.py`), "true");
  assert.equal(state(`${home}\\hook.py`), "false");
});

test("on Windows programs come from PATH only, never from the current folder", (t) => {
  const dir = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "windows programs ")));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const bin = path.join(dir, "bin"), project = path.join(dir, "project");
  for (const folder of [bin, project]) {
    fs.mkdirSync(folder);
    fs.writeFileSync(path.join(folder, "gh.exe"), "", { mode: 0o755 });
  }
  fs.writeFileSync(path.join(project, "uv.exe"), "", { mode: 0o755 });
  const code = `Object.defineProperty(process, "platform", { value: "win32" });
    const { which, program } = require(${JSON.stringify(path.join(REPO, "lib", "clients.js"))});
    let missing; try { program("uv"); } catch (error) { missing = error.message; }
    console.log(JSON.stringify([program("gh"), which("uv"), missing]));`;
  const result = spawnSync(process.execPath, ["-e", code], { cwd: project, env: { ...process.env, PATH: [".", "", bin].join(path.delimiter) }, encoding: "utf8" });
  assert.deepEqual(JSON.parse(result.stdout || result.stderr), [path.join(bin, "gh.exe"), null, "uv was not found on PATH."]);
});

test("on Windows setup takes no Python from /usr/bin", () => {
  const code = `Object.defineProperty(process, "platform", { value: process.argv[1] });
    require("node:fs").existsSync = (file) => file.startsWith("/usr/bin");
    require("node:child_process").spawnSync = () => ({ status: 0 });
    console.log(require(${JSON.stringify(path.join(REPO, "lib", "cli.js"))}).systemPython());`;
  const python = (system) => spawnSync(process.execPath, ["-e", code, system], { encoding: "utf8" }).stdout.trim();
  assert.deepEqual([python("linux"), python("win32")], ["/usr/bin/python3.14", "null"]);
});

test("a profile leaves out what could not be read, and setup then keeps the choice of that computer", (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const hooks = box.file(".cursor", "hooks.json"), saved = box.file("profile.json");
  box.ok(["--yes", "--recall"]);
  const before = read(hooks);
  fs.writeFileSync(hooks, "{broken");
  assert.match(box.ok(["profile", "--output", saved]), /Cursor: recall and capture could not be read/);
  assert.deepEqual(json(saved), { profile: 1, clients: ["cursor"] });
  fs.writeFileSync(hooks, before);
  assert.match(box.ok(["--yes", "--profile", saved]), /recall as it is and capture as it is/);
  assert.equal(read(hooks), before);
});

test("a broken link of Cursor stops only somebody who uses Cursor", (t) => {
  const box = sandbox(t, { clients: ["claude"] });
  const cursor = box.file(".cursor"), message = `${cursor} is a link to a folder that does not exist`;
  fs.symlinkSync(box.file("gone"), cursor);
  for (const args of [["--dry-run"], ["--yes"], ["doctor"]]) assert(box.ok(args).includes(message), args[0]);
  const kept = box.file(".second-brain-github", "hooks");
  fs.mkdirSync(kept, { recursive: true });
  fs.writeFileSync(path.join(kept, "a.unsent"), "{}");
  const notes = box.ok(["doctor"]);
  assert(notes.includes(message) && /1 captured session waits/.test(notes), notes);
  const named = box.run(["--yes", "--clients", "cursor"]);
  assert.equal(named.code, 1);
  assert(named.text.includes(message), named.text);
  fs.writeFileSync(path.join(box.bin, "cursor"), "#!/bin/sh\n", { mode: 0o755 });
  for (const args of [["--yes"], ["doctor"]]) assert.equal(box.run(args).code, 1, args[0]);
  const saved = box.file("profile.json");
  assert(box.ok(["profile", "--output", saved]).includes(message));
  assert.deepEqual(json(saved).clients, ["claude"]);
});

test("doctor fails for broken hook settings only when they hold our hook", (t) => {
  const box = sandbox(t, { hook: true, clients: ["cursor"] });
  const hooks = box.file(".cursor", "hooks.json");
  box.ok(["--yes", "--recall"]);
  const ours = read(hooks);
  fs.writeFileSync(hooks, "{broken");
  assert.match(box.ok(["doctor"]), /ok +Cursor: connected\. Note: .*not valid JSON/);
  fs.writeFileSync(hooks, `// mine\n${ours}`);
  assert.equal(box.run(["doctor"]).code, 1);
  fs.rmSync(hooks);
  fs.symlinkSync(box.file("gone.json"), hooks);
  assert.match(box.ok(["doctor"]), /ok +Cursor: connected\. Note: .*is a link to a file that does not exist/);
});

// Stands in for the server and for cli.py purge. It keeps its notes in a file, and STOP_AT names the tool that fails.
const NOTE_SERVER = `import json, os, sys
path, stop = os.environ["NOTES"], os.environ.get("STOP_AT")
def notes(new=None):
    if new is not None:
        open(path, "w").write(json.dumps(new))
    return json.load(open(path)) if os.path.exists(path) else {}
def call(name, a):
    open(path + ".log", "a").write(name + "\\n")
    if name == stop:
        raise ValueError(name + " broke")
    kept = notes()
    if name == "list_projects":
        return []
    if name == "save_memory":
        notes({**kept, "a1": dict(a, revision=1)})
        return dict(id="a1")
    if name == "recall":
        return dict(semantic_model=os.environ.get("MODEL", "missing"), results=[dict(id=k) for k in kept])
    if name == "get":
        return dict(id="a1", revision=kept["a1"]["revision"])
    assert name == "forget" and a["expected_revision"] == 1
    notes({"a1": dict(kept["a1"], revision=2, deleted=True)})
    return dict(id="a1", revision=2)
if "purge" in sys.argv:
    assert sys.argv[2:] == ["a1:2", "--apply"] and notes()["a1"]["deleted"]
    notes({})
    raise SystemExit
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    result = {}
    if m["method"] == "tools/call":
        try:
            result = dict(isError=False, content=[dict(type="text", text=json.dumps(call(m["params"]["name"], m["params"]["arguments"])))])
        except ValueError as error:
            result = dict(isError=True, content=[dict(type="text", text=str(error))])
    print(json.dumps(dict(jsonrpc="2.0", id=m["id"], result=result)), flush=True)
`;

function noteBox(t, given) {
  const box = sandbox(t, { clients: ["cursor"], ...given });
  for (const name of ["brain.py", "cli.py"]) fs.writeFileSync(path.join(box.app, "src", name), NOTE_SERVER);
  box.env.NOTES = path.join(box.base, "notes.json");
  box.calls = () => (fs.existsSync(`${box.env.NOTES}.log`) ? read(`${box.env.NOTES}.log`).split("\n").filter((n) => n && n !== "list_projects") : []);
  return box;
}

test("setup ends with one test note that is saved, recalled and deleted for good", (t) => {
  const box = noteBox(t);
  const text = box.ok(["--clients", "cursor", "--no-recall", "--no-capture"], "y\ny\n");
  assert.match(text, /Git history keeps them[^]*Saved, recalled and removed one test note through Cursor[^]*by words: +ready[^]*by meaning: not yet/);
  assert.deepEqual(box.calls(), ["save_memory", "recall", "get", "forget"]);
  assert.deepEqual(json(box.env.NOTES), {});
  box.env.MODEL = "ready";
  assert.match(box.ok(["--clients", "cursor"], "y\n"), /by meaning: ready/);
  assert.equal(Object.keys(servers(box)).length, 1);
});

test("no yes, no note: not with --yes, a no, no answer, a dry run or repair", (t) => {
  const box = noteBox(t);
  assert.match(box.ok(["--yes"]), /To test a save and a recall, run setup again without --yes/);
  assert.match(box.ok(["--clients", "cursor"], "\n"), /Not tested/);
  assert.match(box.ok(["--clients", "cursor"]), /Not tested/);
  box.ok(["--dry-run"]);
  box.ok(["repair"]);
  assert.deepEqual(box.calls(), []);
});

test("a recall that fails still removes the test note and says that setup is finished", (t) => {
  const box = noteBox(t);
  box.env.STOP_AT = "recall";
  const result = box.run(["--clients", "cursor", "--no-recall", "--no-capture"], "y\ny\n");
  assert.equal(result.code, 1);
  assert.match(result.text, /Setup is finished, but its test failed\.\n  recall: recall broke/);
  assert.doesNotMatch(result.text, /Stopped at/);
  assert.deepEqual(json(box.env.NOTES), {});
});

test("setup that stopped names the step and goes on there with the same account and repository", (t) => {
  const box = noteBox(t, { accounts: [LOGIN, "second"] });
  const uv = path.join(box.bin, "uv"), works = read(uv);
  fs.writeFileSync(uv, "#!/bin/sh\nexit 1\n");
  const stopped = box.run(["--yes", "--account", "second", "--repo", "second/notes"]);
  assert.equal(stopped.code, 1);
  assert.match(stopped.text, /Finished: programs, GitHub sign-in, data repository\nStopped at: memory server\nNext: /);
  fs.writeFileSync(uv, works);
  // Enter keeps the account, and the repository is the one from before.
  const text = box.ok(["--clients", "cursor", "--no-recall", "--no-capture"], "\n");
  assert.match(text, /Enter for second/);
  assert.equal(servers(box)["second-brain"].env.BRAIN_REPO, "second/notes");
  const created = read(path.join(box.bin, "gh.log")).split("\n").filter((line) => line.startsWith('["repo","create"'));
  assert.equal(created.length, 1);
  assert(!box.output.join("").includes("gho_SENTINEL"));
  assert(!read(path.join(box.home, ".second-brain-github", "config.json")).includes("gho_"));
});
