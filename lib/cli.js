const { spawn, spawnSync } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const readline = require("node:readline");
const zlib = require("node:zlib");
const { parseArgs } = require("node:util");
const { ROOT, VERSIONS, readBytes, refuseDangling, writeAtomic, readJson, writeJson } = require("./files.js");
const { CLIENTS, HOOK_ONLY, which, program, isOurs, masked, sameEntry, difference, handshake, withServer, register, unregister, registrations, sameNotes, hookState, holdsHook, setHooks } = require("./clients.js");
const { version, hookErrors, category, CLIENT_NAMES } = require("./diagnostics.js");

const PACKAGE = path.join(__dirname, "..");
const { version: VERSION, files: PACKED } = require("../package.json");
// Nobody owns the npm name yet, so no text may tell people to run it with npx. Change this once it is published.
const COMMAND = "node bin/second-brain-github.js";
const RUNTIME = path.join(VERSIONS, VERSION);
const WINDOWS = process.platform === "win32";
const PYTHON = path.join(RUNTIME, ".venv", ...(WINDOWS ? ["Scripts", "python.exe"] : ["bin", "python"]));
const STATE = path.join(ROOT, "config.json");
const CACHE = path.join(os.homedir(), ".cache", "second-brain-github");
const DATA_FILES = /^(README(\.md)?|LICENSE|\.gitignore|\.gitattributes|memories\.json|entries|backup|imports)$/i;
// Both come from the GitHub release of this uv version. Change them together: docs/release.md says how to check them.
// The installer holds the checksums of the uv programs that it downloads.
const UV_INSTALLER = "https://github.com/astral-sh/uv/releases/download/0.13.13/uv-installer.sh";
const UV_INSTALLER_SHA256 = "6a1d7a83617dc91eaf8a991bc49a9995582d729805fb49eccc4706e9066c0f4d";
const PROFILE = 1;
const UV_HELP = "https://docs.astral.sh/uv/getting-started/installation/";
// The oldest and newest Python 3 that pyproject.toml allows.
const PYTHONS = [11, 14];
// Not Homebrew or a version manager: they remove a Python that the server would still need.
const PYTHON_DIRS = process.platform === "darwin" ? "/Library/Frameworks/Python.framework/Versions/3.*/bin" : "/usr/bin";
const HELP = `Usage: ${COMMAND} [command] [options]

Commands
  setup       Install or update the memory server and connect your AI clients (default)
  doctor      Check the installation without changing anything
  duplicates  Find other registrations of the server and choose which to remove
  diagnostics Show a support report without personal data. Add --output FILE to save it
  dashboard   Start the local web page and print its address
  migrate     Preview the move to the current storage format. Add --apply to do it
  serve       Run the memory server for an MCP client. Needs setup first
  profile     Show the clients and automatic memory choices. Add --output FILE to save them
  repair      Install the server again for the clients that already use it
  uninstall   Remove the server and its client settings. Your data repository stays
  disconnect  The same as uninstall

Options
  --yes               Accept the suggested answers
  --dry-run           Show what would change
  --account LOGIN     GitHub account to use
  --repo OWNER/NAME   Data repository (default: LOGIN/second-brain-data)
  --clients LIST      Comma-separated: claude,codex,cursor,claude-desktop
  --recall            Turn on automatic recall
  --capture           Turn on automatic capture
  --no-recall, --no-capture   Turn them off
  --recall-in LIST    With setup: turn on recall in gemini, copilot, devin or opencode
  --capture-in LIST   With setup: turn on capture in devin or opencode
  --profile FILE      With setup: use the choices saved by the profile command
  --export FILE       With uninstall: save all notes to a file before removing anything
  --apply             With migrate: write the change
  --rollback          With migrate: return to the original format instead
  --help, --version`;

const CAPTURE_NOTICE = `
Before you turn on capture:
  - Secrets are filtered by pattern, but names, addresses and other personal details are not.
  - Text pasted without a code block may be saved as if you wrote it.
  - In Codex, a conversation that you later delete may already have been saved.`;

const say = (text = "") => console.log(text);
const show = (entry) => JSON.stringify(entry, null, 2).replace(/^/gm, "    ");

// ---- questions ----

let prompt = null;

async function ask(question) {
  if (!prompt) {
    const input = readline.createInterface({ input: process.stdin, output: process.stdin.isTTY ? process.stdout : undefined });
    input.on("SIGINT", () => process.exit(130));
    prompt = { input, lines: input[Symbol.asyncIterator]() };
  }
  process.stdout.write(`${question} `);
  const { value, done } = await prompt.lines.next();
  if (done) throw new Error("\nNo answer was given. Run this in a terminal, or add --yes.");
  return value.trim();
}

function closePrompt() {
  if (prompt) prompt.input.close();
  prompt = null;
}

async function yes(question, fallback) {
  for (;;) {
    const answer = (await ask(`${question} [${fallback ? "Y/n" : "y/N"}]`)).toLowerCase();
    if (!answer) return fallback;
    if (/^(y|yes)$/.test(answer)) return true;
    if (/^(n|no)$/.test(answer)) return false;
  }
}

const confirm = async (options, question, fallback = true) =>
  options.yes || options["dry-run"] || yes(question, fallback);

// ---- GitHub ----

function cleanEnv(extra) {
  const env = { ...process.env, ...extra };
  // Tokens from the shell would hide which account is used, uv must not leave our directory,
  // and PYTHONPATH could load code from the current project.
  for (const key of ["GH_TOKEN", "GITHUB_TOKEN", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "UV_PYTHON",
    "PYTHONPATH", "PYTHONHOME"]) {
    if (!extra || !(key in extra)) delete env[key];
  }
  return env;
}

function gh(args, { token, input } = {}) {
  const env = cleanEnv(token ? { GH_TOKEN: token, GH_HOST: "github.com" } : undefined);
  const result = spawnSync(program("gh"), args, { env, input, encoding: "utf8", timeout: 60_000 });
  if (result.error) throw new Error(`GitHub CLI failed: ${result.error.message}`);
  return result;
}

function accounts() {
  const { stdout, stderr } = gh(["auth", "status", "--hostname", "github.com"]);
  // Count accounts whose check failed too, so that one working account is never picked silently.
  const found = (stdout + stderr).matchAll(/ to github\.com account (\S+)/g);
  return [...new Set([...found].map((match) => match[1]))];
}

async function chooseAccount(options) {
  let known = accounts();
  if (!known.length) {
    if (options.yes || options["dry-run"]) throw new Error("GitHub CLI is not signed in. Run: gh auth login");
    if (!(await yes("GitHub CLI is not signed in. Run gh auth login now?", true))) {
      throw new Error("Sign in with: gh auth login");
    }
    closePrompt();
    spawnSync(program("gh"), ["auth", "login", "--hostname", "github.com"], { env: cleanEnv(), stdio: "inherit" });
    known = accounts();
    if (!known.length) throw new Error("Sign-in did not finish. Run: gh auth login");
  }
  if (options.account) {
    const match = known.find((login) => login.toLowerCase() === options.account.toLowerCase());
    if (!match) throw new Error(`GitHub CLI is not signed in as ${options.account}. Signed in: ${known.join(", ")}`);
    return match;
  }
  if (known.length === 1) return known[0];
  if (options.yes) throw new Error(`Several GitHub accounts are signed in: ${known.join(", ")}. Choose one with --account.`);
  say("Several GitHub accounts are signed in. Your memories will be stored in the one you choose.");
  known.forEach((login, index) => say(`  ${index + 1}. ${login}`));
  const before = known.find((login) => login === loadState()?.account);
  for (;;) {
    const answer = (await ask(`Account [1-${known.length}${before ? `, Enter for ${before}` : ""}]:`)) || before || "";
    const login = known[Number(answer) - 1] || known.find((name) => name.toLowerCase() === answer.toLowerCase());
    if (login) return login;
  }
}

function accountToken(account) {
  const { status, stdout } = gh(["auth", "token", "--hostname", "github.com", "--user", account]);
  if (status || !stdout.trim()) {
    throw new Error(`GitHub CLI gave no token for ${account}. Update gh to 2.40 or later, or run: gh auth login`);
  }
  return stdout.trim();
}

function api(token, route, { missing, method, body } = {}) {
  const args = ["api", "--hostname", "github.com", route];
  if (method) args.push("--method", method, "--input", "-");
  const result = gh(args, { token, input: body && JSON.stringify(body) });
  if (result.status === 0) return JSON.parse(result.stdout);
  if (missing && /HTTP 404/.test(result.stderr)) return null;
  throw new Error(`GitHub request failed. ${result.stderr.trim()}`);
}

function inspectRepository(token, repo) {
  const info = api(token, `repos/${repo}`, { missing: true });
  if (!info) return null;
  if (info.visibility !== "private") {
    throw new Error(`${info.full_name} is ${info.visibility}. Memories need a private repository. Choose another with --repo.`);
  }
  if (info.archived || !info.permissions?.push) throw new Error(`This account cannot write to ${info.full_name}.`);
  return info;
}

/** Read the rules of the default branch and the token scopes. Nothing is written to find them out. */
function writeAccess(token, info) {
  const branch = encodeURIComponent(info.default_branch || "main"), blocked = [], unknown = [];
  const read = (route) => {
    try {
      return api(token, route);
    } catch {
      return null;
    }
  };
  const rules = read(`repos/${info.full_name}/rules/branches/${branch}`);
  // Commits through the API are signed, and these other rules allow a direct commit.
  const harmless = ["creation", "deletion", "non_fast_forward", "required_linear_history", "required_signatures"];
  if (!rules) unknown.push("the repository rules could not be read");
  else blocked.push(...rules.filter((rule) => !harmless.includes(rule.type)).map((rule) => `repository rule ${rule.type}`));
  const details = read(`repos/${info.full_name}/branches/${branch}`);
  if (!details) unknown.push("the branch protection could not be read");
  // A protection may only forbid force pushes, and only an administrator can read which kind it is.
  else if (details.protected) unknown.push("the default branch is protected, so saving may fail");
  const headers = gh(["api", "--hostname", "github.com", "-i", `repos/${info.full_name}`], { token }).stdout || "";
  const scopes = /^x-oauth-scopes:(.*)$/im.exec(headers);
  if (!scopes) unknown.push("the permissions of this token cannot be read");
  else if (!scopes[1].split(",").some((scope) => scope.trim() === "repo")) blocked.push("the token has no repo scope");
  return { blocked, unknown };
}

// Never stop here: the owner may be allowed to bypass a rule, and not every kind of token sends scopes.
const BLOCKED = "Saving may fail. Ask the owner of the repository about its rules, "
  + "or keep notes in a repository of their own and name it with --repo.";

function checkWrites(token, info) {
  const { blocked, unknown } = writeAccess(token, info);
  if (unknown.length) say(`Write access is not certain: ${unknown.join("; ")}.`);
  if (blocked.length) say(`WARNING: ${blocked.join("; ")}.\n${BLOCKED}`);
}

async function prepareRepository(options, account, token, repo) {
  const dry = options["dry-run"];
  const info = inspectRepository(token, repo);
  if (!info) {
    const [owner, name] = repo.split("/");
    if (owner.toLowerCase() !== account.toLowerCase()) {
      throw new Error(`${repo} was not found, or ${account} cannot read it. Setup creates repositories only under ${account}.`);
    }
    if (options.repair) throw new Error(`${repo} was not found. Repair does not create it. Run setup if you want a new one.`);
    say(`\nNew private repository\n  Owner: ${owner}\n  Name:  ${name}`);
    if (dry) return repo;
    if (!(await confirm(options, "Create it?"))) throw new Error("Stopped. Nothing was created.");
    const created = gh(["repo", "create", repo, "--private", "--add-readme"], { token });
    if (created.status) throw new Error(`The repository was not created. ${created.stderr.trim()}`);
    const check = inspectRepository(token, repo);
    if (!check) throw new Error(`${repo} was created but cannot be read yet. Run setup again.`);
    return check.full_name;
  }
  say(`\nData repository: ${info.full_name} (private, already exists)`);
  if (info.full_name.split("/")[0].toLowerCase() !== account.toLowerCase()) {
    say(`It does not belong to ${account}. Its owner and collaborators can read every note you save there.`);
    if (options.yes) throw new Error("Stopped. To use it, run setup without --yes and confirm. Or choose your own with --repo.");
    if (!(await confirm(options, "Store memories there?", false))) throw new Error("Stopped. Choose another with --repo.");
  }
  const files = api(token, `repos/${info.full_name}/contents/`, { missing: true });
  if (!files) {
    checkWrites(token, info);
    say("It is empty and needs a README.");
    if (dry) return info.full_name;
    if (!(await confirm(options, "Add one?"))) throw new Error("Stopped. Nothing was changed.");
    const content = Buffer.from("# Second Brain data\n\nPrivate notes saved by second-brain-github.\n").toString("base64");
    api(token, `repos/${info.full_name}/contents/README.md`, { method: "PUT", body: { message: "Add README", content } });
    return info.full_name;
  }
  const other = files.map((file) => file.name).filter((name) => !DATA_FILES.test(name));
  if (other.length) {
    say(`It holds other content: ${other.slice(0, 8).join(", ")}${other.length > 8 ? ", ..." : ""}`);
    if (options.yes && !options.repo) throw new Error("Name it with --repo to confirm that you want to use it.");
    if (!(await confirm(options, "Store memories there anyway?", false))) throw new Error("Stopped. Choose another with --repo.");
  }
  checkWrites(token, info);
  return info.full_name;
}

// ---- local installation ----

async function requireTools(options) {
  const brew = process.platform === "darwin";
  const missing = [];
  if (!which("git")) missing.push(`Git: ${brew ? "xcode-select --install" : "https://git-scm.com/downloads"}`);
  if (!which("gh")) missing.push(`GitHub CLI: ${brew ? "brew install gh" : "https://github.com/cli/cli#installation"}`);
  const findUv = () => which("uv") || [path.join(os.homedir(), ".local", "bin", WINDOWS ? "uv.exe" : "uv")].find((file) => fs.existsSync(file));
  let uv = findUv();
  if (!uv) {
    say(`uv is missing. It installs Python and the server packages.${WINDOWS ? "" : `\n  ${UV_INSTALLER}`}`);
    // --yes does not cover running an installer from the internet. The pinned one is a shell script.
    if (!WINDOWS && !missing.length && !options.yes && !options["dry-run"] && (await yes("Download this installer, check it and run it now?", false))) {
      closePrompt();
      installUv();
      uv = findUv();
    }
    if (!uv) missing.push(`uv: ${brew ? "brew install uv, or " : ""}${UV_HELP}`);
  }
  if (missing.length) throw new Error(`Install these first, then run setup again.\n  ${missing.join("\n  ")}`);
  return uv;
}

/** Download the uv installer to a file and run it only if it is the pinned one. */
function installUv() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "second-brain-uv-")), file = path.join(dir, "uv-installer.sh");
  try {
    const got = spawnSync("curl", ["--proto", "=https", "-LsSf", "-o", file, UV_INSTALLER], { env: cleanEnv(), stdio: "inherit" });
    if (got.error || got.status) throw new Error("The uv installer could not be downloaded. Nothing was run.");
    const found = crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex");
    if (found !== UV_INSTALLER_SHA256) {
      throw new Error(`The uv installer is not the expected file, so it was not run.\n  Expected SHA-256: ${UV_INSTALLER_SHA256}\n  Downloaded:       ${found}\nInstall uv yourself: ${UV_HELP}`);
    }
    spawnSync("sh", [file], { env: cleanEnv(), stdio: "inherit" });
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

/** Return a Python that came with the system or from python.org, which saves a download of about 26 MB. */
function systemPython() {
  // There /usr/bin is a folder of the current drive that any user may create.
  if (WINDOWS) return null;
  for (let minor = PYTHONS[1]; minor >= PYTHONS[0]; minor--) {
    const file = path.join(PYTHON_DIRS.replace("*", minor), `python3.${minor}`);
    // An installed server keeps the Python that it has.
    if (fs.existsSync(file) && (!fs.existsSync(PYTHON) || fs.realpathSync(PYTHON) === fs.realpathSync(file))
      // It can be broken or lack a part of the standard library, as python3-minimal on Debian does.
      && spawnSync(file, ["-I", "-c", "import asyncio, ctypes, sqlite3, ssl"], { env: cleanEnv(), stdio: "ignore", timeout: 20_000 }).status === 0) return file;
  }
  return null;
}

function installRuntime(uv, reinstall) {
  fs.mkdirSync(RUNTIME, { recursive: true, mode: 0o700 });
  const names = PACKED.filter((name) => !name.endsWith("/") && fs.existsSync(path.join(PACKAGE, name)));
  for (const name of names) {
    const content = fs.readFileSync(path.join(PACKAGE, name));
    // Installed copies have no src/, since the settings of the clients name the files there.
    const target = path.join(RUNTIME, name.replace(/^src\//, ""));
    if (!readBytes(target)?.equals(content)) writeAtomic(target, content, 0o644);
  }
  // On Windows a link needs administrator rights, and desktop apps there have the whole PATH of the user.
  if (!WINDOWS) {
    const link = path.join(RUNTIME, "tools", "gh");
    fs.mkdirSync(path.dirname(link), { recursive: true });
    if (!fs.existsSync(link) || fs.readlinkSync(link) !== which("gh")) {
      fs.rmSync(link, { force: true });
      fs.symlinkSync(which("gh"), link);
    }
  }
  const python = systemPython();
  const result = spawnSync(uv, ["sync", "--locked", "--no-dev", ...(fs.existsSync(path.join(ROOT, "rerank.json")) ? ["--extra", "rerank"] : []), ...(reinstall ? ["--reinstall"] : []),
    ...(python ? ["--python", python] : ["--managed-python"])],
    { cwd: RUNTIME, env: cleanEnv(), stdio: ["ignore", "inherit", "inherit"] });
  if (result.error || result.status) throw new Error("uv could not install the server packages. Check your connection and run setup again.");
}

const loadState = () => (fs.existsSync(STATE) ? readJson(STATE) : null);

function requireState() {
  const state = loadState();
  if (!state || !fs.existsSync(PYTHON)) throw new Error(`This version is not installed yet. Run: ${COMMAND}`);
  return state;
}

const serverEnv = (state) => ({ BRAIN_REPO: state.repo, BRAIN_GH_USER: state.account });
/** before: the entry that is there. The user can have named it for client_rights, and without its name it would get no notes. */
const serverEntry = (state, before) => ({ command: PYTHON, args: ["-I", path.join(RUNTIME, "brain.py")],
  env: { ...serverEnv(state), ...(before?.env?.BRAIN_REGISTRATION ? { BRAIN_REGISTRATION: before.env.BRAIN_REGISTRATION } : {}) } });

// ---- commands ----

function requestedClients(options) {
  if (options.clients === undefined) return null;
  const names = options.clients.split(",").map((name) => name.trim().toLowerCase()).filter(Boolean);
  for (const name of names) {
    if (!Object.hasOwn(CLIENTS, name)) throw new Error(`Unknown client: ${name}. Use ${Object.keys(CLIENTS).join(", ")}.`);
    if (!CLIENTS[name].detected()) {
      refuseDangling(CLIENTS[name].file);
      throw new Error(`${CLIENTS[name].label} was not found on this computer.`);
    }
  }
  return names;
}

async function connect(options, name, entry) {
  const client = CLIENTS[name];
  const previous = client.read();
  if (!sameEntry(previous, entry)) {
    if (previous) say(`\n${client.label} already has a second-brain server:\n${show(masked(previous))}`);
    if (previous && !isOurs(previous) && options.yes) {
      say(`${client.label}: kept the existing entry, because setup did not create it. To replace it, run setup without --yes and answer y.`);
      return false;
    }
    say(`\n${client.label}: ${previous ? "replace it with" : "add"} this in ${client.file}\n${show(entry)}`);
    if (options["dry-run"]) return true;
    const sure = Boolean(options.clients) && (!previous || isOurs(previous));
    if (!sure && !(await confirm(options, previous ? "Replace it?" : `Connect ${client.label}?`, !previous || isOurs(previous)))) {
      return false;
    }
  }
  if (options["dry-run"]) {
    say(`${client.label}: no change`);
    return true;
  }
  const changed = await register(client, entry);
  say(`${client.label}: ${changed ? "connected" : "already connected"}, and the server answered.`);
  return true;
}

/** What hook.py keeps of sessions, in every profile. */
const keptFiles = () => [ROOT, ...profileFolders()].map((root) => path.join(root, "hooks")).filter((root) => fs.existsSync(root))
  .flatMap((folder) => fs.readdirSync(folder).map((entry) => path.join(folder, entry)));

/** Count the new notes that outbox.py keeps because GitHub did not get them. Their text is never shown. */
function unsentNotes() {
  let count = 0;
  const unread = [];
  for (const file of [ROOT, ...profileFolders()].map((root) => path.join(root, "outbox.json")).filter((name) => fs.existsSync(name))) {
    try {
      const items = JSON.parse(fs.readFileSync(file, "utf8"));
      if (!Array.isArray(items)) throw new Error("not a list");
      count += items.length;
    } catch {
      unread.push(file);
    }
  }
  return { count, unread };
}

/** What is kept of sessions that are not saved has no use without capture. */
function dropKept(name) {
  for (const file of keptFiles()) {
    const unsent = file.endsWith(".unsent") && (readBytes(file) || "").includes(`"client": "${name}"`);
    if (unsent || (name === "devin" && file.endsWith(".prompts"))) fs.rmSync(file, { force: true });
  }
}

async function configureHooks(options, names, env) {
  const source = path.join(PACKAGE, "src", "hook.py");
  if (!fs.existsSync(source)) {
    if (options.recall || options.capture) throw new Error("Automatic memory is not available in this version.");
    return [];
  }
  if (names.includes("claude-desktop") && (options.recall || options.capture)) {
    say("\nClaude Desktop has no hooks, so automatic recall and capture do not work there.");
  }
  names = names.filter((name) => CLIENTS[name].hooks);
  const states = {}, failures = [];
  for (const name of names) {
    try {
      states[name] = hookState(CLIENTS[name]);
    } catch (error) {
      failures.push(`${CLIENTS[name].label} hooks: ${error.message}`);
    }
  }
  names = Object.keys(states);
  if (!names.length) return failures;
  const choose = async (kind, question) => {
    if (options[kind]) return true;
    if (options[`no-${kind}`]) return false;
    if (options.yes || options["dry-run"]) return undefined;
    return yes(question, names.some((name) => states[name][kind]));
  };
  say("\nAutomatic memory is optional. Both parts are off unless you turn them on.");
  const recall = await choose("recall", "Recall: give your client related memories when a session starts?");
  if (options.capture || !(options.yes || options["no-capture"])) say(CAPTURE_NOTICE);
  const capture = await choose("capture", "Capture: let your client save memories from your sessions?");
  for (const name of names) {
    const client = CLIENTS[name];
    // Only "end" saves. Cursor also needs "stop", which tells the hook where the transcript is.
    const events = [...((recall ?? states[name].recall) ? ["start"] : []),
      ...((capture ?? states[name].capture) ? [...(name === "cursor" ? ["stop"] : []), "end"] : [])];
    if (options["dry-run"]) {
      try {
        if (events.length) refuseDangling(client.hooks);
        say(`${client.label}: hooks in ${client.hooks} would be: ${events.join(", ") || "none"}`);
      } catch (error) {
        failures.push(`${client.label} hooks: ${error.message}`);
      }
    } else {
      try {
        const changed = setHooks(name, events, PYTHON, path.join(RUNTIME, "hook.py"), env);
        if (capture === false) dropKept(name);
        if (!changed) continue;
      } catch (error) {
        failures.push(`${client.label} hooks: ${error.message}`);
        continue;
      }
      say(`${client.label}: hooks updated (${events.join(", ") || "none"}).`);
      if (name === "codex" && events.length) {
        say("  Codex skips new or changed hooks until you trust them. Open Codex, run /hooks and approve them.");
      }
    }
  }
  return failures;
}

/** Read --recall-in or --capture-in. */
function requestedIn(options, kind) {
  const names = (options[`${kind}-in`] ?? "").split(",").map((name) => name.trim().toLowerCase()).filter(Boolean);
  const known = Object.keys(HOOK_ONLY).filter((name) => kind === "recall" || HOOK_ONLY[name].capture);
  for (const name of names) {
    if (!known.includes(name)) throw new Error(`--${kind}-in takes ${known.join(", ")}, not ${name}.`);
  }
  if (names.length && options[`no-${kind}`]) throw new Error(`Use --${kind}-in or --no-${kind}, not both.`);
  return names;
}

/** Add, update or remove the hooks of the hooks-only clients. Ones that have a part keep it. */
function configureHookOnly(options, asked, env) {
  const failures = [];
  if (!fs.existsSync(path.join(PACKAGE, "src", "hook.py"))) return failures;
  if (asked.recall.length) say("\nRecall sends your notes to the AI provider of these clients at the start of every session.");
  if (asked.capture.length) say(CAPTURE_NOTICE);
  for (const [name, client] of Object.entries(HOOK_ONLY)) {
    const wanted = asked.recall.includes(name) || asked.capture.includes(name);
    try {
      const state = hookState(client);
      if (!wanted && !state.recall && !state.capture) continue;
      const on = (kind) => !options[`no-${kind}`] && (state[kind] || asked[kind].includes(name));
      const events = [...(on("recall") ? client.recall ?? ["start"] : []), ...(on("capture") ? client.capture : [])];
      if (events.length) refuseDangling(client.hooks);
      if (options["dry-run"]) say(`${client.label}: hooks in ${client.hooks} would be: ${events.join(", ") || "none"}`);
      else if (setHooks(name, events, PYTHON, path.join(RUNTIME, "hook.py"), env)) {
        say(`${client.label}: hooks updated (${events.join(", ") || "none"}).`);
      }
      if (options["no-capture"] && !options["dry-run"]) dropKept(name);
    } catch (error) {
      // A file that cannot be read matters only when it was asked for or holds our hook.
      if (wanted || holdsHook(name, client.hooks)) {
        failures.push(`${client.label} hooks: ${error.message}`);
      }
    }
  }
  return failures;
}

/** A broken link hides a client that is found by its folder. Name it, but it stops nobody who does not use that client. */
function nameBrokenLinks() {
  for (const client of Object.values(CLIENTS).filter((client) => !client.detected())) {
    try {
      refuseDangling(client.file);
    } catch (error) {
      say(`note  ${client.label}: ${error.message}`);
    }
  }
}

/** The choices of this computer: no repository, account, path or note. */
function profile(options) {
  const attempt = (name, action, problem) => {
    try {
      return action(CLIENTS[name]);
    } catch (error) {
      // Not on stdout, which carries the profile.
      console.error(`${CLIENTS[name].label}: ${problem}. ${error.message}`);
      return null;
    }
  };
  const names = Object.keys(CLIENTS).filter((name) => attempt(name, (client) => client.detected() && isOurs(client.read()), "left out"));
  const states = names.map((name) => attempt(name, hookState, "recall and capture could not be read"));
  // An unknown choice is left out of the file, because "off" would turn it off on the other computer.
  const on = (kind) => states.some((state) => state?.[kind]) || (states.includes(null) ? undefined : false);
  const text = JSON.stringify({ profile: PROFILE, clients: names, recall: on("recall"), capture: on("capture") }, null, 2) + "\n";
  if (!options.output) return say(text);
  fs.writeFileSync(options.output, text, { flag: "wx" });
  say(`Saved. On the other computer run: ${COMMAND} setup --profile FILE`);
}

/** Turn a profile into setup options. Options typed on the command line win. */
async function withProfile(options) {
  if (!options.profile) return options;
  if (!fs.existsSync(options.profile)) throw new Error(`${options.profile} was not found.`);
  const { profile: schema, clients, recall, capture } = readJson(options.profile);
  if (schema > PROFILE) throw new Error("This profile comes from a newer version. Update the package first.");
  if (schema !== PROFILE || !Array.isArray(clients) || !clients.every((name) => Object.hasOwn(CLIENTS, name))) {
    throw new Error("This is not a setup profile.");
  }
  const found = clients.filter((name) => CLIENTS[name].detected());
  for (const name of clients.filter((name) => !found.includes(name))) say(`${CLIENTS[name].label} is not on this computer. Skipped.`);
  const next = { ...options };
  next.clients ??= found.join(",");
  for (const [kind, on] of Object.entries({ recall, capture })) {
    if (on !== undefined && !options[kind] && !options[`no-${kind}`]) next[on === true ? kind : `no-${kind}`] = true;
  }
  // A file from elsewhere must not connect clients or turn on capture unseen.
  const choice = (kind) => (next[kind] ? "on" : next[`no-${kind}`] ? "off" : "as it is");
  say(`The profile connects ${next.clients || "no client"}, with recall ${choice("recall")} and capture ${choice("capture")}.`);
  if (next.capture) say(CAPTURE_NOTICE);
  if (!(await confirm(options, "Use these choices?", !next.capture))) throw new Error("Stopped. Nothing was changed.");
  return next;
}

// A fixed text, so that a test that was cut off finds its own note again.
const TEST_NOTE = "Setup test of second-brain-github: the blue kite flies on Sunday.", TEST_PROJECT = "second-brain-setup-test";

/** With a yes, save one made-up note through the entry of a client, recall it there and delete it for good. */
async function tryNote(options, name) {
  const label = CLIENTS[name].label, later = "To test a save and a recall, run setup again without --yes and answer y to the last question.";
  if (options.yes) return say(later);
  say(`\nTest it now? This saves one made-up note through ${label}, recalls it and deletes it for good.
These are commits in your data repository. Its Git history keeps them and the text of the test note.`);
  // Everything before this is finished, so a missing answer is a no and no failure.
  if (!(await yes("Save and recall the test note?", false).catch(() => false))) return say("\nNot tested. To do it later, run setup again and answer y.");
  const entry = CLIENTS[name].read();
  let step = "save", found, problem;
  try {
    await withServer(entry, async (call) => {
      const { id } = await call("save_memory", { text: TEST_NOTE, project: TEST_PROJECT });
      try {
        step = "recall";
        found = await call("recall", { query: "blue kite", project: TEST_PROJECT });
        if (!found.results.some((row) => row.id === id)) throw new Error("the saved note was not found.");
      } catch (error) {
        problem = `${step}: ${error.message}`;
      }
      step = "removal";
      const { revision } = await call("get", { id });
      const gone = await call("forget", { id, reason: "setup test", expected_revision: revision });
      const result = spawnSync(entry.command, ["cli.py", "purge", `${id}:${gone.revision}`, "--apply"],
        { cwd: RUNTIME, env: cleanEnv(entry.env), encoding: "utf8", timeout: 60_000 });
      if (result.error || result.status) throw new Error(`the test note ${id} may still be in the trash. Delete it there in the dashboard.`);
    });
  } catch (error) {
    problem = [problem, `${step}: ${error.message}`].filter(Boolean).join("\n  ");
  }
  if (problem) {
    throw new Error(`Setup is finished, but its test failed.\n  ${problem}\nA test note that is left is in the project ${TEST_PROJECT}. Run ${COMMAND} doctor, then run setup again. It finds that note and tries again.`);
  }
  say(`\nSaved, recalled and removed one test note through ${label}.
  Search by words:   ready
  Search by meaning: ${found.semantic_model === "ready" ? "ready" : "not yet. Its model of about 530 MB downloads while your client runs. Until then recall uses words"}`);
}

/** Run the steps of setup. Each looks at what is there, so a second run goes on where the first one stopped. */
async function setup(given) {
  const finished = [];
  let now = "your choices";
  const step = (name) => {
    if (finished.at(-1) !== now && now !== "your choices") finished.push(now);
    now = name;
  };
  try {
    await install(given, step);
  } catch (error) {
    if (now === "test") throw error;
    throw new Error(`${error.message}\n\nFinished: ${finished.join(", ") || "nothing yet"}\nStopped at: ${now}
Next: solve what is named above, then run the same command again. It checks the finished steps and goes on from there.`);
  }
}

async function install(given, step) {
  const options = await withProfile(given);
  const dry = options["dry-run"];
  const requested = requestedClients(options);
  const hookOnly = { recall: requestedIn(options, "recall"), capture: requestedIn(options, "capture") };
  step("programs");
  const uv = await requireTools(options);
  step("GitHub sign-in");
  const account = await chooseAccount(options);
  say(`GitHub account: ${account}`);
  const state = loadState();
  const wanted = options.repo || (state?.account === account && state.repo) || `${account}/second-brain-data`;
  if (!/^[\w-]+\/[\w.-]+$/.test(wanted)) throw new Error("--repo must look like OWNER/NAME.");
  step("data repository");
  const repo = await prepareRepository(options, account, accountToken(account), wanted);

  const next = { account, repo };
  if (dry) {
    say(`\nThe server would be installed in ${RUNTIME}`);
  } else {
    step("memory server");
    // A first run that stops here keeps the chosen account and repository for the next one. A working setup changes only after the install.
    if (!state) writeJson(STATE, next);
    say(`\n${fs.existsSync(PYTHON) ? "Checking" : "Installing"} the memory server. The first time can take a minute.`);
    installRuntime(uv, options.repair);
    if (JSON.stringify(state) !== JSON.stringify(next)) writeJson(STATE, next);
  }

  step("AI clients");
  const failures = [], connected = [];
  const names = requested || Object.keys(CLIENTS).filter((name) => CLIENTS[name].detected());
  if (!names.length) say("\nNo supported client was selected. Supported: Claude Code, Codex, Cursor and Claude Desktop.");
  if (!requested) nameBrokenLinks();
  for (const name of names) {
    try {
      if (await connect(options, name, serverEntry(next, CLIENTS[name].read()))) connected.push(name);
    } catch (error) {
      failures.push(`${CLIENTS[name].label}: ${error.message}`);
    }
  }
  if (connected.length) failures.push(...(await configureHooks(options, connected, serverEnv(next))));
  failures.push(...configureHookOnly(options, hookOnly, serverEnv(next)));
  if (failures.length) throw new Error(failures.join("\n"));
  if (dry) return say("\nDry run. Nothing was changed.");
  if (!connected.length) return say("\nThe server is installed, but no client is connected to it.");
  say(`\nDone. Restart your AI client, then ask it to remember something.
Keyword search works now. Search by meaning starts after a model of about 530 MB downloads on first use.
See your memories with: ${COMMAND} dashboard`);
  step("test");
  if (!options.repair) await tryNote(options, connected[0]);
}

/** Install this version again for the clients that are already ours. No new client and no new choice. */
async function repair(options) {
  const state = loadState();
  if (!state) throw new Error("There is nothing to repair. Run setup first.");
  if (options.profile || options.clients !== undefined) {
    throw new Error("Repair takes no --profile and no --clients. It keeps your choices. Use setup to change them.");
  }
  const names = Object.keys(CLIENTS).filter((name) => {
    try {
      return CLIENTS[name].detected() && isOurs(CLIENTS[name].read());
    } catch (error) {
      // A broken file of one client must not stop the repair of the server.
      say(`${CLIENTS[name].label}: left as it is. ${error.message}`);
      return false;
    }
  });
  return setup({ ...options, repair: true, yes: true, account: options.account ?? state.account, clients: names.join(",") });
}

async function doctor() {
  let healthy = true;
  const check = async (label, action) => {
    try {
      const detail = await action();
      say(`ok    ${label}${detail ? `: ${detail}` : ""}`);
    } catch (error) {
      healthy = false;
      say(`FAIL  ${label}: ${error.message}`);
    }
  };
  for (const tool of ["git", "gh"]) {
    await check(tool, () => which(tool) || Promise.reject(new Error("not found on PATH")));
  }
  await check("server", () => requireState() && RUNTIME);
  const state = loadState();
  if (state) {
    await check("data repository", () => {
      const info = inspectRepository(accountToken(state.account), state.repo);
      if (!info) throw new Error(`${state.repo} was not found`);
      return `${info.full_name} (private, account ${state.account})`;
    });
    await check("write access", () => {
      const token = accountToken(state.account), info = inspectRepository(token, state.repo);
      if (!info) throw new Error(`${state.repo} was not found`);
      const { blocked, unknown } = writeAccess(token, info);
      if (blocked.length) return `WARNING: ${blocked.join("; ")}. ${BLOCKED}`;
      return unknown.length ? `unknown: ${unknown.join("; ")}` : "no rule blocks a commit";
    });
    // A profile waits when the shared hooks.json is wrong. excluded.py judges it, so that the rules are the same.
    for (const folder of [path.join(ROOT, "hooks.json"), path.join(RUNTIME, "excluded.py")].every((file) => fs.existsSync(file))
      // A file such as .DS_Store and a folder that no profile can be named after are no profiles.
      ? profileFolders().filter((entry) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(path.basename(entry)) && fs.existsSync(entry) && fs.statSync(entry).isDirectory()) : []) {
      const profile = path.basename(folder);
      await check(`profile ${profile}`, () => {
        const read = spawnSync(PYTHON, ["-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import excluded; excluded.settings(); print(excluded.shared_note())", RUNTIME],
          { cwd: RUNTIME, env: cleanEnv({ ...serverEnv(state), BRAIN_PROFILE: profile }), encoding: "utf8", timeout: 20000 });
        if (read.error?.code === "ETIMEDOUT") throw new Error("Python did not answer within 20 seconds");
        if (read.error) throw new Error(`Python could not be run (${read.error.code}): ${PYTHON}`);
        if (read.status !== 0) throw new Error(String(read.stderr).trim().split("\n").pop().replace(/^[\w.]+: /, "") || `Python ended with ${read.signal || read.status}`);
        // Python or a module of it can print something of its own.
        const note = String(read.stdout).split("\n").find((line) => line.startsWith("The shared file "));
        return note ? `WARNING: ${note}` : "its exclusions can be read";
      });
    }
    for (const [name, client] of Object.entries(CLIENTS)) {
      if (!client.detected()) continue;
      await check(client.label, async () => {
        const entry = client.read();
        if (!entry) return "not connected";
        if (!sameEntry(entry, serverEntry(state, entry))) throw new Error(difference(entry, serverEntry(state, entry)));
        await handshake(entry);
        if (!client.hooks) return "connected";
        try {
          refuseDangling(client.hooks);
          const { recall, capture } = hookState(client);
          return `connected, recall ${recall ? "on" : "off"}, capture ${capture ? "on" : "off"}`;
        } catch (error) {
          if (holdsHook(name, client.hooks)) throw error;
          return `connected. Note: ${error.message}`;
        }
      });
    }
    nameBrokenLinks();
  }
  const others = extraRegistrations(state).others.length;
  if (others) say(`note  ${others} other ${others === 1 ? "registration" : "registrations"} of this server. See: ${COMMAND} duplicates`);
  const kept = keptFiles(), waiting = (ending) => kept.filter((file) => file.endsWith(ending)).length;
  const unsent = waiting(".unsent"), review = waiting(".review");
  if (unsent) say(`note  ${unsent} captured ${unsent === 1 ? "session waits" : "sessions wait"} on this computer to be saved. The reasons are in ${path.join(ROOT, "hooks.log")}, or in the folder of a profile`);
  if (review) say(`note  ${review} captured ${review === 1 ? "session waits" : "sessions wait"} on this computer for your decision in the dashboard`);
  const notes = unsentNotes();
  if (notes.count) say(`note  ${notes.count} new ${notes.count === 1 ? "note waits" : "notes wait"} on this computer, because GitHub did not get ${notes.count === 1 ? "it" : "them"}. Send or discard ${notes.count === 1 ? "it" : "them"} in the dashboard or with cli.py outbox`);
  for (const file of notes.unread) say(`note  ${file} cannot be read. It may hold notes that were never sent`);
  const logs = [ROOT, ...profileFolders()].map((root) => String(readBytes(path.join(root, "hooks.log")) || "")).join("");
  const gone = logs.split("that could not be saved was removed").length - 1;
  if (gone) say(`note  ${gone} captured ${gone === 1 ? "session was" : "sessions were"} given up, as far back as hooks.log goes. It names the day and the reason`);
  if (!healthy) process.exitCode = 1;
}

/** Split what registrations() finds into the entry that setup keeps for each client and all others. */
function extraRegistrations(state) {
  const { found, unread } = registrations(), kept = {};
  for (const item of found) {
    // Setup and uninstall look only for this name. It is never offered for removal, also when its settings are old.
    if (!item.project && item.name === "second-brain") {
      kept[item.client] = item;
      item.current = Boolean(state) && sameEntry(item.entry, serverEntry(state, item.entry));
    }
  }
  return { kept, unread, others: found.filter((item) => item !== kept[item.client]) };
}

async function duplicates(options) {
  const { kept, others, unread } = extraRegistrations(loadState());
  const failures = unread.map((file) => `${file} could not be read. It was not changed.`);
  if (!others.length && !unread.length) return say("Every client has at most one registration of this server.");
  let removed = 0;
  for (const item of others) {
    const { client, name, entry, file, project } = item, main = kept[client], { label } = CLIENTS[client];
    say(`\n${label}: "${name}" in ${file}${project ? `, for the project ${project}` : ""}`);
    if (Object.keys(entry).length) say(show(masked(entry)));
    const shared = project && path.basename(file) !== path.basename(CLIENTS.claude.file) && file.startsWith(project);
    if (!main) say(`  ${label} has no entry from setup. Run setup first, or this may be the only one.`);
    else if (name === main.name) say("  In that project it may be used instead of the entry from setup.");
    else say("  The client starts it next to the entry from setup, so every tool appears twice.");
    if (main && !main.current) say("  The entry from setup has old settings. Run setup first, then this again.");
    if (!item.remove) {
      say(`  To remove it, delete [mcp_servers.${name}] from that file yourself.`);
      continue;
    }
    if (main && !sameNotes(entry, main.entry)) say("  It uses another repository or account. Keep it if you want both.");
    if (shared) say("  This file is in the project folder, so other people may share it.");
    const suggested = Boolean(main?.current && sameNotes(entry, main.entry) && !shared);
    if (options["dry-run"]) {
      say(`  Suggested: ${suggested ? "remove" : "keep"}`);
    } else if (options.yes ? suggested : await yes("  Remove it?", suggested)) {
      try {
        item.remove();
        removed++;
        say("  Removed. A copy of the old file is next to it.");
      } catch (error) {
        failures.push(`${file}: ${error.message}`);
      }
    } else {
      say("  Kept.");
    }
  }
  if (failures.length) throw new Error(failures.join("\n"));
  say(options["dry-run"] ? "\nDry run. Nothing was changed." : `\n${removed} removed.${removed ? " Restart your AI client." : ""}`);
}

async function diagnostics(options) {
  const state = loadState();
  const report = { report: 1, package: VERSION, platform: process.platform, arch: process.arch,
    tools: { node: process.versions.node, git: version(which("git")), gh: version(which("gh")), uv: version(which("uv")),
      python: version(PYTHON) },
    installed: Boolean(state && fs.existsSync(PYTHON)), configured: Boolean(state), repository: "not-checked",
    clients: {}, hookErrors: hookErrors() };
  if (state) {
    try {
      report.repository = inspectRepository(accountToken(state.account), state.repo) ? "ok" : "not-found";
    } catch (error) {
      report.repository = category(error);
    }
  }
  for (const name of CLIENT_NAMES) {
    const client = CLIENTS[name];
    let found = "not-detected";
    try {
      if (client.detected()) found = isOurs(client.read()) ? "connected" : "not-connected";
    } catch {
      found = "unreadable-settings";
    }
    report.clients[name] = found;
  }
  const text = JSON.stringify(report, null, 2) + "\n";
  say(text);
  if (!options.output) return say("Nothing was saved. Add --output FILE to save this report as a gzip file.");
  fs.writeFileSync(options.output, zlib.gzipSync(text), { flag: "wx", mode: 0o600 });
  say("Saved. Read the report above before you send the file to anyone.");
}

function dashboard() {
  requireState();
  say("Starting the dashboard. Press Ctrl+C to stop.");
  start("dashboard.py");
}

const serve = () => start("brain.py");

function start(script) {
  const state = requireState();
  const child = spawn(PYTHON, [script], { cwd: RUNTIME, env: cleanEnv(serverEnv(state)), stdio: "inherit" });
  // The terminal sends Ctrl+C to both processes. Wait here so the server can close first.
  process.on("SIGINT", () => {});
  process.on("SIGTERM", () => child.kill());
  child.on("exit", (code) => (process.exitCode = code ?? 0));
}

async function migrate(options) {
  const state = requireState();
  const apply = options.apply && !options["dry-run"];
  if (options.rollback) {
    say(`Return ${state.repo} to the original format. It cannot hold tags, links, tasks or change history. Migrating again does not bring them back.`);
  }
  const name = options.rollback ? "rollback" : "migrate";
  // The preview comes first with --apply too, so that everything is named before the first write.
  const code = `import store, sys
def show(result):
    print(f"{result['status']}: {result['memories']} memories")
    for key, text in dict(trashed_left_out="in the trash, left out",
                          digests_left_out="digests, left out", from_others_left_out="written by someone else, left out", manual_only_left_out="manual only, left out",
                          deprecated_active_again="deprecated, active again", written_later="written after the migration, kept",
                          changed_later="changed after the migration, kept").items():
        if key in result:
            print(f"  {result[key]} {text}")
    gone = list(result.get("left_out", {}).items())
    for key, reason in gone[:50]:
        print(f"  Left out: {key} ({reason})")
    if len(gone) > 50:
        print(f"  Left out: {len(gone) - 50} more")
    for field, ids in result.get("loses", {}).items():
        more = f" and {len(ids) - 50} more" if len(ids) > 50 else ""
        # The name of an unknown field can hold anything, also codes for the terminal.
        field = field if field.isidentifier() else ascii(field[:40])
        print(f"  Without {field}: {len(ids)} memories: {', '.join(ids[:50])}{more}")
    if result.get("only_in_backup"):
        print(f"  Left-over files with another text than the list or a note that is not in it, kept in the backup: {', '.join(result['only_in_backup'])}")
    if result.get("backup"):
        print(f"  The backup with all of this: {result['backup']}")
    if found := result.get("estimate"):
        print(f"Estimate: {found['notes']} memories, {found['commits']} commits, about {found['requests']} requests to GitHub. At {store.REQUEST_SECONDS} seconds for each request that is {found['minutes']} minutes.")
        print("  This is neither a measured speed nor a limit: a slow connection or a wait for the request limit of GitHub takes longer.")
try:
    first = store.${name}(apply=False)
    show(first)
    sys.stdout.flush()
    if ${apply ? "True" : "False"} and first["status"] == "dry run":
        done = store.${name}(apply=True)
        # Another computer can have written in between.
        same = all(done.get(k) == v for k, v in first.items() if k not in ("status", "estimate"))
        show(dict(status=done["status"], memories=done["memories"]) if same else done)
except (ValueError, RuntimeError) as error:
    sys.exit(str(error))`;
  const result = spawnSync(PYTHON, ["-c", code], { cwd: RUNTIME, env: cleanEnv(serverEnv(state)), stdio: "inherit" });
  if (result.status) throw new Error("Migration did not finish.");
  if (!apply) say("Dry run. Nothing was changed. Add --apply to do it.");
}

// The names that access.py, choices.py, contacts.py, links.py, local_copy.py, operations.py, outbox.py, preferences.py, proposals.py, push.py, search_text.py, sources.py and store.py use for the choices of the user.
const HOOK_DATA = ["access.json", "choices.json", "cleanup-rules.json", "contacts.json", "hooks", "hooks.json", "hooks.log", "instruction-sets.json", "keep-unsent.json", "links.json", "local-copy.json", "operations", "outbox.json", "outbox.lock", "push.json", "renamed.json", "rerank.json", "review.json", "search.json", "sources.json", "storage.json", "suggest.json", "suggest.lock", "versions.json", "profiles"].map((name) => path.join(ROOT, name));
const PROFILES = path.join(ROOT, "profiles");
/** Each profile has the same settings and captures in its own folder, so each one is named. */
const profileFolders = () => (fs.statSync(PROFILES, { throwIfNoEntry: false })?.isDirectory() ? fs.readdirSync(PROFILES).map((name) => path.join(PROFILES, name)) : []);

const isLink = (file) => Boolean(fs.lstatSync(file, { throwIfNoEntry: false })?.isSymbolicLink());

// readdirSync cannot recurse on every Node version that the package allows.
const count = (folder) => (fs.existsSync(folder) ? fs.readdirSync(folder, { withFileTypes: true })
  .reduce((sum, entry) => sum + (entry.isDirectory() ? count(path.join(folder, entry.name)) : 1), 0) : 0);

/** Removing through a link would delete files of another place. */
function refuseLinks() {
  // ~/.cache itself may be a link, which many people set up. Removal never follows a link inside what it removes.
  const link = [ROOT, path.join(ROOT, "versions"), STATE, CACHE, ...HOOK_DATA, ...profileFolders()].find(isLink);
  if (link) throw new Error(`${link} is a link. Nothing was changed. Remove the link or the files yourself.`);
}

function preview(state) {
  say("This removes:");
  for (const [name, client] of Object.entries({ ...CLIENTS, ...HOOK_ONLY })) {
    const files = [client.file, client.hooks].filter((file) => file && (readBytes(file) || "").includes(path.basename(ROOT)));
    if (files.length) say(`  settings of ${client.label}: ${files.join(", ")}`);
  }
  say(`  the server and its settings in ${ROOT}`);
  say(`  ${count(CACHE)} local files in ${CACHE}: note copies, search data, imports records and local server tokens`);
  const unsent = [ROOT, ...profileFolders()].reduce((sum, folder) => sum + count(path.join(folder, "hooks")), 0);
  if (unsent) say(`  ${unsent} files of automatic memory, which may hold sessions that are not saved yet and the last messages of open Devin sessions (asked separately)`);
  const notes = unsentNotes();
  if (notes.count) say(`  ${notes.count} new ${notes.count === 1 ? "note that was" : "notes that were"} never sent to GitHub (asked separately). To keep ${notes.count === 1 ? "it" : "them"}, send ${notes.count === 1 ? "it" : "them"} first: cli.py outbox`);
  if (notes.unread.length) say(`  ${notes.unread.join(", ")}: cannot be read, and may hold notes that were never sent (asked separately)`);
  if (process.env.BRAIN_CACHE_DIR) say(`BRAIN_CACHE_DIR is set. ${process.env.BRAIN_CACHE_DIR} is not removed.`);
  say("Quit your AI clients and the dashboard first: a server that an older version started can write its local copy of your notes again.");
  say("A reminder schedule that you added to launchd or cron stays: remove it there.");
  say(`Your data repository${state ? ` ${state.repo}` : ""} and your GitHub CLI sign-ins are not touched.`);
}

function exportNotes(state, file) {
  if (!state || !fs.existsSync(PYTHON)) throw new Error("The server is not installed, so it cannot export. Nothing was changed.");
  const real = (name) => (fs.existsSync(name) ? fs.realpathSync.native(name) : name);
  const folder = real(path.dirname(path.resolve(file))) + path.sep;
  if ([ROOT, CACHE].some((gone) => folder.startsWith(real(gone) + path.sep))) {
    throw new Error("That folder is about to be removed. Choose another place for the export. Nothing was changed.");
  }
  const result = spawnSync(PYTHON, [path.join(RUNTIME, "cli.py"), "export", path.resolve(file)],
    { cwd: RUNTIME, env: cleanEnv(serverEnv(state)), stdio: "inherit" });
  if (result.status) throw new Error("The export did not finish. Nothing was removed.");
}

async function uninstall(options) {
  const dry = options["dry-run"];
  const state = loadState();
  refuseLinks();
  preview(state);
  if (options.export && !dry) exportNotes(state, options.export);
  else if (!options.export) say("To keep a copy of your notes first, stop here and add --export FILE.");
  if (!(await confirm(options, "Continue?", false))) return say("Stopped. Nothing was changed.");
  const failures = [];
  for (const [name, client] of Object.entries({ ...CLIENTS, ...HOOK_ONLY })) {
    const mentions = (file) => Boolean(file) && (readBytes(file) || "").includes(path.basename(ROOT));
    try {
      if (client.hooks && holdsHook(name, client.hooks)) {
        if (dry) say(`Would remove our hooks from ${client.hooks}`);
        else if (setHooks(name, [])) say(`${client.label}: hooks removed.`);
      }
      if (mentions(client.file)) {
        if (dry) say(`Would remove our server from ${client.file}`);
        else if (unregister(client)) say(`${client.label}: disconnected.`);
      }
    } catch (error) {
      failures.push(`${client.label}: ${error.message}`);
    }
  }
  if (failures.length) throw new Error(`${failures.join("\n")}\nThe server files were kept. Run uninstall again after fixing this.`);
  if (dry) return say("Dry run. Nothing was changed.");
  for (const target of [VERSIONS, STATE, CACHE]) fs.rmSync(target, { recursive: true, force: true });
  say("Restart your AI clients: a server that is still running keeps what it has read.");
  const hookData = HOOK_DATA.filter((file) => fs.existsSync(file));
  if (hookData.length) {
    say(`Your settings, the log or unsaved sessions of automatic memory, notes that were never sent, or the records of changes (operations) are still here:\n  ${hookData.flatMap((file) => (file === PROFILES && profileFolders().length ? profileFolders() : file)).join("\n  ")}`);
    if (!options.yes && (await yes("Remove these too?", false))) {
      for (const file of hookData) fs.rmSync(file, { recursive: true, force: true });
    } else {
      say("They were kept.");
    }
  }
  try {
    fs.rmdirSync(ROOT);
  } catch (error) {
    if (error.code !== "ENOENT" && !hookData.length) say(`${ROOT} still holds files that setup did not create.`);
  }
  say("Removed. The search model, if downloaded, stays in the Hugging Face cache because other apps may use it.");
}

const COMMANDS = { setup, repair, doctor, duplicates, diagnostics, dashboard, migrate, serve, profile, uninstall, disconnect: uninstall };

async function main(argv) {
  try {
    const flag = { type: "boolean" }, text = { type: "string" };
    const { values: options, positionals } = parseArgs({ args: argv, allowPositionals: true, options: {
      yes: flag, "dry-run": flag, account: text, repo: text, clients: text, recall: flag, capture: flag,
      "no-recall": flag, "no-capture": flag, "recall-in": { type: "string" }, "capture-in": { type: "string" },
      apply: flag, rollback: flag, output: text, profile: text, export: text, help: flag, version: flag } });
    if (options.help) return say(HELP);
    for (const kind of ["recall", "capture"]) {
      if (options[kind] && options[`no-${kind}`]) throw new Error(`Use either --${kind} or --no-${kind}.`);
    }
    if (options.version) return say(VERSION);
    const name = positionals[0] || "setup";
    if (positionals.length > 1 || !Object.hasOwn(COMMANDS, name)) throw new Error(`Unknown command: ${positionals.join(" ")}\n\n${HELP}`);
    await COMMANDS[name](options);
  } catch (error) {
    console.error(`\n${error.message}`);
    process.exitCode = 1;
  } finally {
    closePrompt();
  }
}

module.exports = { main, systemPython };
