// Makes the unsigned test archives for macOS and Windows from `npm pack`. It signs, uploads and publishes nothing.
// Usage: node scripts/build_test_archives.js [FOLDER]   (default: dist)
const { spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const REPO = path.join(__dirname, "..");
const { name: NAME, version: VERSION, engines } = require("../package.json");
const NODE = engines.node.replace(">=", ""), [MAJOR, MINOR] = NODE.split(".");
const TITLE = `${NAME} ${VERSION} UNSIGNED TEST`;
const NODE_CHECK = `const [a,b]=process.versions.node.split('.').map(Number);process.exit(a>${MAJOR}||a==${MAJOR}&&b>=${MINOR}?0:1)`;
const NODE_HELP = "https://nodejs.org/en/download", UV_HELP = "https://docs.astral.sh/uv/getting-started/installation/";

const MACOS = `#!/bin/sh
# Checks Node.js and uv, then runs the setup of the package. It downloads nothing by itself.
printf '\\033]0;${TITLE}\\007'
echo "${TITLE}"
echo "This build is not signed. Use it for tests only."
cd "$(dirname "$0")/package" || exit 1
missing=
if ! node -e "${NODE_CHECK}" 2>/dev/null; then
  echo "Missing: Node.js ${NODE} or newer. Get it from ${NODE_HELP}"
  missing=1
fi
if ! command -v uv >/dev/null && ! [ -x "$HOME/.local/bin/uv" ]; then
  echo "Missing: uv. Get it from ${UV_HELP}"
  missing=1
fi
if [ -n "$missing" ]; then
  echo "Nothing was changed. Install what is missing, then open this file again."
  exit 1
fi
exec node bin/second-brain-github.js "$@"
`;

// A double-click gives no arguments, and its window closes at the end. So only then it waits for a key.
const WINDOWS = `@echo off
rem Checks Node.js and uv, then runs the setup of the package. It downloads nothing by itself.
setlocal
rem Look for programs on PATH only, not in the current folder.
set "NoDefaultCurrentDirectoryInExePath=1"
title ${TITLE}
echo ${TITLE}
echo This build is not signed. Use it for tests only.
cd /d "%~dp0package" || exit /b 1
set "missing="
node -e "${NODE_CHECK}" >nul 2>nul
if errorlevel 1 (
  echo Missing: Node.js ${NODE} or newer. Get it from ${NODE_HELP}
  set "missing=1"
)
where $PATH:uv >nul 2>nul
if errorlevel 1 if not exist "%USERPROFILE%\\.local\\bin\\uv.exe" (
  echo Missing: uv. Get it from ${UV_HELP}
  set "missing=1"
)
if defined missing (
  echo Nothing was changed. Install what is missing, then open this file again.
  set "code=1"
  goto end
)
node bin\\second-brain-github.js %*
set "code=%errorlevel%"
:end
if "%~1"=="" pause
exit /b %code%
`.replace(/\n/g, "\r\n");

const readme = (system, start, terminal, example) => `${TITLE} (${system})
${system === "Windows" ? "\nWindows is not supported yet. This archive is only for trying it there.\n" : ""}
This is an UNSIGNED TEST build. It is not a release. Use it for tests only.
Nobody signed it, so ${system} will warn you when you open it. That warning is right:
it cannot tell who made this file. Compare the archive with SHA256SUMS from the person
who gave it to you. If you are not sure, do not open it.

You need Node.js ${NODE} or newer, uv, Git, and GitHub CLI with a sign-in (gh auth login).
  Node.js     ${NODE_HELP}
  uv          ${UV_HELP}
  Git         https://git-scm.com/downloads
  GitHub CLI  https://cli.github.com

Start:      open "${start}". It checks Node.js and uv, and then runs the setup.
            It needs no administrator rights.
Update:     unpack the newer archive in another folder and open its start file.
Roll back:  open the start file of the older archive again.

Other commands, in ${terminal} in this folder:
  ${example} doctor
  ${example} dashboard
  ${example} repair
  ${example} uninstall

Uninstall shows what it removes and asks first. It removes the program, its entries in your
AI clients, and the copy of your notes and the search data on this computer. Your private
repository on GitHub, your settings, and sessions and notes that are not saved yet, stay.
`;

const CRC = Array.from({ length: 256 }, (_, n) => {
  for (let k = 0; k < 8; k++) n = n & 1 ? (n >>> 1) ^ 0xedb88320 : n >>> 1;
  return n >>> 0;
});
const crc32 = (data) => (data.reduce((crc, byte) => CRC[(crc ^ byte) & 255] ^ (crc >>> 8), 0xffffffff) ^ 0xffffffff) >>> 0;

/** Entries are stored, not compressed, and all have one date, so that the same files give the same bytes. */
function zip(files) {
  const local = [], central = [];
  let offset = 0;
  for (const { name, data, mode } of files) {
    const file = Buffer.from(name), common = Buffer.alloc(26);
    // Version 2.0, then no flags and no compression, 1980-01-01.
    common.writeUInt16LE(20, 0);
    common.writeUInt16LE(0x21, 8);
    common.writeUInt32LE(crc32(data), 10);
    common.writeUInt32LE(data.length, 14);
    common.writeUInt32LE(data.length, 18);
    common.writeUInt16LE(file.length, 22);
    local.push(Buffer.from("PK\x03\x04"), common, file, data);
    const rest = Buffer.alloc(14);
    // Unix made it (3), so that macOS reads the mode and the start file can be opened.
    rest.writeUInt32LE(((0o100000 | mode) << 16) >>> 0, 6);
    rest.writeUInt32LE(offset, 10);
    central.push(Buffer.from("PK\x01\x02\x14\x03"), common, rest, file);
    offset += 30 + file.length + data.length;
  }
  const directory = Buffer.concat(central), end = Buffer.alloc(22);
  end.write("PK\x05\x06");
  end.writeUInt16LE(files.length, 8);
  end.writeUInt16LE(files.length, 10);
  end.writeUInt32LE(directory.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...local, directory, end]);
}

function packed() {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "second-brain-pack-"));
  const run = (command, args, options) => {
    const result = spawnSync(command, args, { encoding: "utf8", ...options });
    if (result.error || result.status) throw new Error(`${command} failed: ${result.error?.message || result.stderr}`);
  };
  try {
    // npm is a .cmd file on Windows, which needs a shell. The folder goes in the environment, so no shell reads it.
    run("npm", ["pack", "--ignore-scripts"], { cwd: REPO, shell: process.platform === "win32", env: { ...process.env, npm_config_pack_destination: folder } });
    run("tar", ["-xzf", `${NAME}-${VERSION}.tgz`], { cwd: folder });
    const walk = (dir) => fs.readdirSync(path.join(folder, dir), { withFileTypes: true }).flatMap((item) =>
      (item.isDirectory() ? walk(`${dir}/${item.name}`) : { name: `${dir}/${item.name}`, data: fs.readFileSync(path.join(folder, dir, item.name)) }));
    return walk("package");
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
}

function build(target) {
  const files = packed(), sums = [];
  fs.mkdirSync(target, { recursive: true });
  for (const [system, label, start, text, terminal, example] of [
    ["macos", "macOS", "Start UNSIGNED TEST.command", MACOS, "Terminal", '"./Start UNSIGNED TEST.command"'],
    ["windows", "Windows", "Start UNSIGNED TEST.cmd", WINDOWS, "Command Prompt", '".\\Start UNSIGNED TEST.cmd"'],
  ]) {
    const root = `${NAME}-${VERSION}-${system}-UNSIGNED-TEST`;
    const guide = readme(label, start, terminal, example);
    const all = [...files, { name: start, data: Buffer.from(text), mode: 0o755 },
      { name: "README.txt", data: Buffer.from(system === "windows" ? guide.replace(/\n/g, "\r\n") : guide) }]
      .map(({ name, data, mode = 0o644 }) => ({ name: `${root}/${name}`, data, mode })).sort((a, b) => (a.name < b.name ? -1 : 1));
    const archive = zip(all);
    fs.writeFileSync(path.join(target, `${root}.zip`), archive);
    sums.push(`${createHash("sha256").update(archive).digest("hex")}  ${root}.zip\n`);
  }
  fs.writeFileSync(path.join(target, "SHA256SUMS"), sums.join(""));
  return sums.join("");
}

process.stdout.write(build(path.resolve(process.argv[2] || "dist")));
