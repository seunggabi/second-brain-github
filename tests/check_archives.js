// Tries the unsigned test archives with fakes of GitHub CLI and uv in a new home: install, upgrade, failed update,
// rollback and uninstall. Usage: node tests/check_archives.js (after uv sync --locked)
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const REPO = path.join(__dirname, ".."), VENV = path.join(REPO, ".venv"), WINDOWS = process.platform === "win32";
const { version: VERSION } = require("../package.json");
const LOGIN = "octo", DATA = "octo/second-brain-data", SYSTEM = WINDOWS ? "windows" : "macos";
const read = (file) => fs.readFileSync(file, "utf8"), json = (file) => JSON.parse(read(file));

assert(fs.existsSync(VENV), "Run this first: uv sync --locked");
const base = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "second brain 기억 ")));
process.on("exit", () => fs.rmSync(base, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }));
const at = (...parts) => path.join(base, ...parts);
const PLANTED = at("planted.txt");
const home = at("my home 집"), bin = at("bin"), ROOT = path.join(home, ".second-brain-github");
for (const dir of [home, bin, path.join(home, ".cursor")]) fs.mkdirSync(dir);

const run = (command, args, options) => {
  const result = spawnSync(command, args, { encoding: "utf8", timeout: 120_000, input: "", ...options });
  if (result.error) throw result.error;
  return { code: result.status, text: result.stdout + result.stderr };
};
const must = (...args) => {
  const { code, text } = run(...args);
  assert.equal(code, 0, text);
  return text;
};

// ---- fakes ----
fs.writeFileSync(path.join(bin, "gh.json"), JSON.stringify({ accounts: [LOGIN], repos: {} }));
fs.copyFileSync(path.join(__dirname, "fake-gh.js"), path.join(bin, "gh.js"));
fs.writeFileSync(path.join(bin, "uv.js"), `const fs = require("node:fs");
if (fs.existsSync(${JSON.stringify(path.join(bin, "uv.fails"))})) { console.error("made-up network error"); process.exit(2); }
if (!fs.existsSync(".venv")) fs.symlinkSync(${JSON.stringify(VENV)}, ".venv", "junction");\n`);
if (WINDOWS) {
  // Programs start without a shell there, so a fake must be an .exe. The compiler comes with Windows.
  fs.writeFileSync(at("fake.cs"), `using System; using System.Diagnostics; using System.IO; using System.Reflection;
class Fake { static int Main() {
  string self = Assembly.GetExecutingAssembly().Location, line = Environment.CommandLine;
  int end = line.StartsWith("\\"") ? line.IndexOf('"', 1) + 1 : (line + " ").IndexOf(' ');
  var start = new ProcessStartInfo(@"${process.execPath}", "\\"" + Path.ChangeExtension(self, ".js") + "\\" " + line.Substring(end)) { UseShellExecute = false };
  using (var child = Process.Start(start)) { child.WaitForExit(); return child.ExitCode; }
} }`);
  must(path.join(process.env.SystemRoot, "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe"), ["/nologo", "/out:fake.exe", "fake.cs"], { cwd: base });
  for (const name of ["gh", "uv"]) fs.copyFileSync(at("fake.exe"), path.join(bin, `${name}.exe`));
} else {
  for (const name of ["gh", "uv"]) fs.writeFileSync(path.join(bin, name), `#!/bin/sh\nexec '${process.execPath}' '${path.join(bin, `${name}.js`)}' "$@"\n`, { mode: 0o755 });
  fs.symlinkSync(process.execPath, path.join(bin, "node"));
}
const env = { HOME: home, TERM: "dumb", FAKE_GH_DIR: bin };
if (WINDOWS) {
  const git = run("where", ["git"]).text.split(/\r?\n/)[0];
  for (const name of ["SystemRoot", "ComSpec", "PATHEXT", "TEMP", "TMP", "APPDATA", "LOCALAPPDATA"]) env[name] = process.env[name];
  Object.assign(env, { USERPROFILE: home, PATH: [bin, path.dirname(process.execPath), path.dirname(git), path.join(process.env.SystemRoot, "System32")].join(";") });
} else {
  env.PATH = `${bin}:/usr/bin:/bin`;
}

// ---- archives ----
must(process.execPath, [path.join(REPO, "scripts", "build_test_archives.js"), at("dist")]);
const sums = read(at("dist", "SHA256SUMS")).trim().split("\n").map((line) => line.split("  "));
assert.equal(sums.length, 2);
for (const [sum, name] of sums) {
  assert.match(name, /-UNSIGNED-TEST\.zip$/);
  assert.equal(createHash("sha256").update(fs.readFileSync(at("dist", name))).digest("hex"), sum);
}

/** Unpack the archive of this system. Another version is the same program with another number. */
function unpack(version) {
  const folder = at(`unpacked ${version}`), name = sums.find(([, file]) => file.includes(SYSTEM))[1];
  fs.mkdirSync(folder);
  // Not Expand-Archive: started from PowerShell 7, Windows PowerShell loads the wrong module for it.
  if (WINDOWS) must("powershell", ["-NoProfile", "-Command", "Add-Type -AssemblyName System.IO.Compression.FileSystem; [IO.Compression.ZipFile]::ExtractToDirectory($env:ZIP, $env:TO)"], { env: { ...process.env, ZIP: at("dist", name), TO: folder } });
  else must("ditto", ["-x", "-k", at("dist", name), folder]);
  const root = path.join(folder, name.replace(/\.zip$/, "")), file = path.join(root, "package", "package.json");
  if (version !== VERSION) fs.writeFileSync(file, JSON.stringify({ ...json(file), version }));
  // Setup and the server start in this folder, so these stand for programs that a project plants.
  if (WINDOWS) for (const program of ["gh", "git", "uv"]) {
    fs.copyFileSync(at("fake.exe"), path.join(root, "package", `${program}.exe`));
    fs.writeFileSync(path.join(root, "package", `${program}.js`), `require("node:fs").appendFileSync(${JSON.stringify(PLANTED)}, "${program} "); process.exit(1);`);
  }
  const start = path.join(root, `Start UNSIGNED TEST.${WINDOWS ? "cmd" : "command"}`);
  assert.match(read(path.join(root, "README.txt")), /UNSIGNED TEST/);
  return (args, other = {}) => (WINDOWS
    ? run("cmd.exe", ["/d", "/s", "/c", `""${start}" ${args.join(" ")}"`], { env: { ...env, ...other }, windowsVerbatimArguments: true })
    : run(start, args, { env: { ...env, ...other } }));
}
const good = (start, ...args) => {
  const { code, text } = start(args);
  assert.equal(code, 0, text);
  return text;
};
const installed = () => json(path.join(home, ".cursor", "mcp.json")).mcpServers["second-brain"].command;
const uses = (version) => assert(installed().startsWith(path.join(ROOT, "versions", version) + path.sep), installed());
const step = (text) => console.log(`ok  ${text}`);

const older = unpack("0.0.9"), current = unpack(VERSION), next = unpack("9.0.0");

const bare = current([], { PATH: WINDOWS ? path.join(process.env.SystemRoot, "System32") : "/usr/bin:/bin" });
assert.notEqual(bare.code, 0);
assert.match(bare.text, /UNSIGNED TEST[^]*Missing: Node\.js[^]*Missing: uv[^]*Nothing was changed/);
assert(!fs.existsSync(ROOT));
step("missing programs are named and nothing is changed");

assert.match(good(older, "--yes"), /Cursor: connected, and the server answered/);
uses("0.0.9");
assert.match(good(older, "doctor"), /ok +Cursor: connected/);
step("clean install");

good(current, "--yes");
uses(VERSION);
good(current, "doctor");
step("upgrade");

fs.writeFileSync(path.join(bin, "uv.fails"), "");
const failed = next(["--yes"]);
assert.notEqual(failed.code, 0);
assert.match(failed.text, /made-up network error[^]*could not install the server packages/);
uses(VERSION);
// doctor starts the server of the client settings and asks it for the projects.
assert.match(good(current, "doctor"), /ok +Cursor: connected/);
fs.rmSync(path.join(bin, "uv.fails"));
step("a failed update leaves the earlier version running");

good(older, "--yes");
uses("0.0.9");
assert.match(good(older, "doctor"), /ok +Cursor: connected/);
step("rollback");

const session = path.join(ROOT, "hooks", "made-up.unsent");
fs.mkdirSync(path.dirname(session), { recursive: true });
fs.writeFileSync(session, "not saved yet");
const note = path.join(ROOT, "outbox.json");
fs.writeFileSync(note, "[]");
good(older, "uninstall", "--yes");
assert(!fs.existsSync(path.join(ROOT, "versions")));
assert.equal(json(path.join(home, ".cursor", "mcp.json")).mcpServers?.["second-brain"], undefined);
assert.equal(read(session), "not saved yet");
assert.equal(read(note), "[]");
assert.equal(json(path.join(bin, "gh.json")).repos[DATA].visibility, "private");
assert.doesNotMatch(read(path.join(bin, "gh.log")), /delete/i);
assert(fs.existsSync(path.join(VENV, "pyvenv.cfg")));
assert(!fs.existsSync(PLANTED), "a program in the current folder ran");
step("uninstall keeps the repository and the sessions and notes that are not saved yet");
