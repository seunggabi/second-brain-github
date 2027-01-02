const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { ROOT, VERSIONS, readBytes, refuseDangling, writeAtomic, backup, isObject, readJson, writeJson } = require("./files.js");

const NAME = "second-brain";
const home = (...parts) => path.join(os.homedir(), ...parts);
const claudeDir = process.env.CLAUDE_CONFIG_DIR;
const codexDir = process.env.CODEX_HOME || home(".codex");

function which(command) {
  for (const dir of (process.env.PATH || "").split(path.delimiter).filter(Boolean)) {
    // Windows starts only an .exe without a shell.
    const file = path.resolve(dir, process.platform === "win32" ? `${command}.exe` : command);
    try {
      // A relative folder on PATH would be a place in the current folder.
      if (process.platform === "win32" && !path.isAbsolute(dir)) continue;
      fs.accessSync(file, fs.constants.X_OK);
      if (fs.statSync(file).isFile()) return file;
    } catch {}
  }
  return null;
}

/** What to start for a program. Windows looks in the current folder before PATH, where a project can hold a gh.exe. */
function program(name) {
  if (process.platform !== "win32" || path.isAbsolute(name)) return name;
  const file = which(name);
  if (!file) throw new Error(`${name} was not found on PATH.`);
  return file;
}

function runClient(command, args, cwd) {
  const result = spawnSync(program(command), args, { cwd, encoding: "utf8", timeout: 60_000, stdio: ["ignore", "pipe", "pipe"] });
  if (result.error || result.status !== 0) {
    // The client's own message can quote settings that hold secrets, so do not repeat it.
    throw new Error(`"${command} ${args.slice(0, 2).join(" ")}" failed. Run "${command} mcp list" to see the reason.`);
  }
  return result.stdout;
}

function mcpServers(file) {
  refuseDangling(file);
  const servers = readJson(file).mcpServers ?? {};
  if (!isObject(servers)) throw new Error(`mcpServers in ${file} must be an object. It was not changed.`);
  return servers;
}

function putJsonEntry(file, entry) {
  const data = readJson(file);
  data.mcpServers = { ...mcpServers(file), [NAME]: entry };
  writeJson(file, data);
}

/** Return the lines of our TOML tables as the user wrote them. */
function tomlEntry(text) {
  let inside = false;
  const lines = text.split("\n").filter((line) => {
    const header = /^\s*\[+([^\]]+)/.exec(line);
    if (header) inside = /^\s*mcp_servers\s*\.\s*["']?second-brain["']?\s*(\.|$)/.test(header[1]);
    return inside;
  });
  // Comments right before the next table belong to that table.
  while (lines.length && /^\s*(#|$)/.test(lines.at(-1))) lines.pop();
  return lines.join("\n");
}

function commandLine(entry) {
  return ["--", entry.command, ...(entry.args || [])];
}

function envFlags(flag, entry) {
  return Object.entries(entry.env || {}).flatMap(([key, value]) => [flag, `${key}=${value}`]);
}

// For clients that have no command to change their settings.
const jsonFile = {
  read() {
    return mcpServers(this.file)[NAME];
  },
  write(entry) {
    putJsonEntry(this.file, entry);
  },
  restore(previous) {
    putJsonEntry(this.file, previous);
  },
  remove() {
    const data = readJson(this.file);
    delete data.mcpServers[NAME];
    writeJson(this.file, data);
  },
};

const CLIENTS = {
  claude: {
    label: "Claude Code",
    file: claudeDir ? path.join(claudeDir, ".claude.json") : home(".claude.json"),
    hooks: path.join(claudeDir || home(".claude"), "settings.json"),
    events: { start: "SessionStart", stop: "Stop", end: "SessionEnd" },
    detected: () => Boolean(which("claude")),
    read() {
      return mcpServers(this.file)[NAME];
    },
    write(entry) {
      // "claude mcp add" refuses to replace an existing entry.
      if (this.read()) this.remove();
      runClient("claude", ["mcp", "add", "--scope", "user", NAME, ...envFlags("-e", entry), ...commandLine(entry)]);
    },
    remove() {
      runClient("claude", ["mcp", "remove", "--scope", "user", NAME]);
    },
    // The commands of both clients cannot recreate every kind of entry, so put back the original text.
    restore(previous) {
      putJsonEntry(this.file, previous);
    },
  },
  codex: {
    label: "Codex",
    file: path.join(codexDir, "config.toml"),
    hooks: path.join(codexDir, "hooks.json"),
    events: { start: "SessionStart", stop: "Stop", end: "SessionEnd" },
    detected: () => Boolean(which("codex")),
    read() {
      refuseDangling(this.file);
      const found = JSON.parse(runClient("codex", ["mcp", "list", "--json"])).find((server) => server.name === NAME);
      return found && found.transport;
    },
    write(entry) {
      runClient("codex", ["mcp", "add", NAME, ...envFlags("--env", entry), ...commandLine(entry)]);
    },
    remove() {
      runClient("codex", ["mcp", "remove", NAME]);
    },
    restore(previous, original) {
      this.remove();
      const text = readBytes(this.file).toString();
      writeAtomic(this.file, `${text.trimEnd()}\n\n${tomlEntry(original.toString())}\n`);
    },
  },
  cursor: {
    ...jsonFile,
    label: "Cursor",
    file: home(".cursor", "mcp.json"),
    hooks: home(".cursor", "hooks.json"),
    events: { start: "sessionStart", stop: "stop", end: "sessionEnd" },
    detected: () => fs.existsSync(home(".cursor")) || Boolean(which("cursor") || which("cursor-agent")),
    write(entry) {
      putJsonEntry(this.file, { type: "stdio", ...entry });
    },
  },
  // This app has no hooks, so it has no recall or capture.
  "claude-desktop": {
    ...jsonFile,
    label: "Claude Desktop",
    file: home("Library", "Application Support", "Claude", "claude_desktop_config.json"),
    detected: () => process.platform === "darwin"
      && ["/Applications", home("Applications")].some((dir) => fs.existsSync(path.join(dir, "Claude.app"))),
  },
};

const isOurs = (entry) => Boolean(entry && typeof entry.command === "string" && entry.command.startsWith(VERSIONS));

/** Describe an entry that someone else wrote without printing values that may be secret. */
function masked(entry) {
  const isFile = (text) => path.isAbsolute(text) && fs.existsSync(text);
  const hidden = (key, value) => {
    if (typeof value !== "string") return "***";
    if (key === "command") return isFile(value) || !/\s/.test(value) ? value : `${value.trim().split(/\s+/)[0]} ***`;
    if (key === "type") return value;
    if (key === "url") return URL.canParse?.(value) ? `${new URL(value).protocol}//${new URL(value).host}/***` : "***";
    return "***";
  };
  return Object.fromEntries(Object.entries(entry).filter(([, value]) => value !== null).map(([key, value]) => {
    if (Array.isArray(value)) {
      return [key, value.map((arg) => (key === "args" && (/^--[a-z][a-z-]*$/.test(arg) || isFile(String(arg))) ? arg : "***"))];
    }
    if (!isObject(value)) return [key, hidden(key, value)];
    return [key, Object.fromEntries(Object.entries(value).map(([name, item]) =>
      [name, key === "env" && ["BRAIN_REPO", "BRAIN_GH_USER"].includes(name) ? item : "***"]))];
  }));
}

function sameEntry(a, b) {
  const key = (e) => JSON.stringify([e.command, e.args || [], Object.entries(e.env || {}).sort()]);
  return Boolean(a && b) && key(a) === key(b);
}

/** Say why the settings of a client are not the wanted ones, without printing values that may be secret. */
function difference(entry, wanted) {
  const { command } = masked(entry), again = "Run setup to update it.";
  if (typeof entry.command !== "string") return `its server is not one that setup makes. ${again}`;
  if (path.isAbsolute(entry.command) && !fs.existsSync(entry.command)) return `missing program: ${command} does not exist. ${again}`;
  if (entry.command !== wanted.command && JSON.stringify(entry.args) === JSON.stringify(wanted.args)) {
    return `wrong Python: it starts the server with ${command}. ${again}`;
  }
  const names = ["BRAIN_REPO", "BRAIN_GH_USER"].filter((name) => entry.env?.[name] !== wanted.env[name]);
  return `old settings: ${names.length ? `${names.join(" and ")} changed` : "the server or its options changed"}. ${again}`;
}

const redact = (text) => text.replace(/\b(gh[a-z]_|github_pat_)\w+/g, "***").replace(/\/\/[^/\s@]+@/g, "//***@");

/** Start the server as a client would, list its tools and read the project list, which needs a working gh. */
function serverEnvironment(entry) {
  // Desktop apps start servers with a short PATH, so test with the same one.
  const env = { ...process.env, ...(process.platform === "win32" ? {} : { PATH: "/usr/bin:/bin:/usr/sbin:/sbin" }), ...entry.env };
  delete env.GH_TOKEN;
  delete env.GITHUB_TOKEN;
  return env;
}

/** Start the server of an entry as its client does, and give talk() a way to call its tools. */
async function withServer(entry, talk) {
  const child = spawn(entry.command, entry.args || [], { env: serverEnvironment(entry), stdio: ["pipe", "pipe", "ignore"] });
  const waiting = new Map();
  let last = 0, buffer = "", ended = null;
  const end = (reason) => {
    ended ??= new Error(reason);
    for (const { reject } of waiting.values()) reject(ended);
    waiting.clear();
  };
  child.on("error", (error) => end(redact(error.message)));
  child.on("close", () => end("the server stopped."));
  child.stdin.on("error", () => {});
  child.stdout.setEncoding("utf8");
  child.stdout.on("data", (data) => {
    const lines = (buffer += data).split("\n");
    buffer = lines.pop();
    for (const line of lines) {
      let message;
      try {
        message = JSON.parse(line);
      } catch {
        return end("the server sent an invalid MCP message.");
      }
      const call = waiting.get(message.id);
      waiting.delete(message.id);
      if (message.error) call?.reject(new Error(redact(message.error.message)));
      else call?.resolve(message.result);
    }
  });
  const send = (message) => child.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...message }) + "\n");
  const request = (method, params) => new Promise((resolve, reject) => {
    if (ended) return reject(ended);
    const id = ++last, timer = setTimeout(() => {
      waiting.delete(id);
      reject(new Error("no answer within 60 seconds."));
    }, 60_000);
    const settle = (action) => (value) => (clearTimeout(timer), action(value));
    waiting.set(id, { resolve: settle(resolve), reject: settle(reject) });
    send({ id, method, params });
  });
  try {
    await request("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "second-brain-setup", version: "1" } });
    send({ method: "notifications/initialized" });
    return await talk(async (name, args) => {
      const result = await request("tools/call", { name, arguments: args });
      if (result.isError) throw new Error(redact(result.content[0].text));
      return JSON.parse(result.content[0].text);
    });
  } finally {
    child.kill();
  }
}

function handshake(entry) {
  const env = serverEnvironment(entry);
  return new Promise((resolve, reject) => {
    const child = spawn(entry.command, entry.args || [], { env, stdio: ["pipe", "pipe", "pipe"] });
    let buffer = "", errors = "", step = "start";
    const finish = (problem, help) => {
      clearTimeout(timer);
      child.kill();
      problem ? reject(new Error(redact(`${step} failed: ${problem} ${help}`))) : resolve();
    };
    const setupAgain = "Run setup again.";
    const timer = setTimeout(() => finish("no answer within 60 seconds.", "Check your connection, then try again."), 60_000);
    const send = (message) => child.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...message }) + "\n");
    child.stdin.on("error", () => {});
    child.stderr.on("data", (data) => (errors = (errors + data).slice(-2000)));
    child.on("error", (error) => finish(["ENOENT", "EACCES"].includes(error.code)
      ? `missing program: ${entry.command} cannot be run.` : error.message, setupAgain));
    child.on("close", () => {
      const last = errors.trim().split("\n").pop();
      finish(/^(ModuleNotFoundError|ImportError|SyntaxError)\b|No module named/.test(last)
        ? `wrong Python: ${entry.command} lacks what the server needs. ${last}.` : `the server stopped. ${last}`, setupAgain);
    });
    child.stdout.on("data", (data) => {
      buffer += data;
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        let message;
        try {
          message = JSON.parse(line);
        } catch {
          return finish("the server sent an invalid MCP message.", setupAgain);
        }
        if (message.error) return finish(message.error.message, setupAgain);
        if (message.id === 1) {
          step = "tools/list";
          send({ method: "notifications/initialized" });
          send({ id: 2, method: "tools/list" });
        }
        if (message.id === 2) {
          step = "repository check";
          send({ id: 3, method: "tools/call", params: { name: "list_projects", arguments: {} } });
        }
        if (message.id === 3) {
          return finish(message.result.isError && message.result.content[0].text,
            `Run gh auth status and check that ${entry.env?.BRAIN_GH_USER} can read ${entry.env?.BRAIN_REPO}.`);
        }
      }
    });
    child.on("spawn", () => (step = "initialize"));
    send({ id: 1, method: "initialize", params: {
      protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "second-brain-setup", version: "1" } } });
  });
}

/** Write the entry, start the server from the stored settings and undo the change if it does not work. */
async function register(client, entry) {
  const previous = client.read();
  if (sameEntry(previous, entry)) {
    await handshake(previous);
    return false;
  }
  // Before any write, because the undo below would delete the link.
  refuseDangling(client.file);
  const original = readBytes(client.file);
  const copy = backup(client.file);
  let written = null;
  try {
    client.write(entry);
    written = readBytes(client.file);
    await handshake(client.read());
    return true;
  } catch (error) {
    const saved = copy ? ` Backup: ${copy}` : "";
    try {
      const current = readBytes(client.file);
      // A running client may have saved its own settings meanwhile. Then undo only this entry.
      if (written && !written.equals(current || Buffer.alloc(0))) {
        previous ? client.restore(previous, original) : client.remove();
        if (JSON.stringify(client.read()) !== JSON.stringify(previous)) throw new Error("the entry differs");
      } else if (original) {
        writeAtomic(client.file, original);
      } else {
        fs.rmSync(client.file, { force: true });
      }
    } catch {
      throw new Error(`${error.message}\n  The previous ${client.label} entry could not be restored. Check ${client.file}.${saved}`);
    }
    throw new Error(`${error.message}\n  The previous ${client.label} settings were restored.${saved}`);
  }
}

function unregister(client) {
  if (!isOurs(client.read())) return false;
  backup(client.file);
  client.remove();
  return true;
}

// ---- registrations in other places ----

const real = (file) => {
  try {
    return fs.realpathSync(file);
  } catch {
    return path.resolve(file);
  }
};

/** Tell whether an entry starts this server, or a client would take it for ours by its name. */
const isBrain = (name, entry) => isObject(entry) && (name === NAME || Boolean(entry.env?.BRAIN_REPO)
  || [entry.command, ...(Array.isArray(entry.args) ? entry.args : [])].some((part) =>
    typeof part === "string" && path.isAbsolute(part) && real(part).startsWith(real(VERSIONS) + path.sep)));

/** Do two entries use the same notes with the same account? */
const sameNotes = (a, b) => ["BRAIN_REPO", "BRAIN_GH_USER"].every((key) => a.env?.[key] === b.env?.[key]);

/**
 * List every registration of this server in the settings of the current profile and in the known project folders.
 * Returns { found, unread }. An item without remove() has to be changed by hand.
 */
function registrations() {
  const found = [], unread = [], seen = new Set(), copied = new Set();
  // One copy for each file, from before the first change.
  const copyOnce = (file) => {
    if (!copied.has(file)) backup(file);
    copied.add(file);
  };
  const attempt = (file, action) => {
    try {
      action();
    } catch {
      // The reason can quote settings that hold secrets.
      unread.push(file);
    }
  };
  const servers = (client, file, project, at = (data) => data) => {
    for (const [name, entry] of Object.entries(at(readJson(file))?.mcpServers ?? {})) {
      if (!isBrain(name, entry)) continue;
      found.push({ client, file, project, name, entry, remove() {
        const data = readJson(file);
        delete at(data).mcpServers[name];
        copyOnce(file);
        writeJson(file, data);
      } });
    }
  };
  // A home that is a link, or a project folder that is the home, leads to the same file twice.
  const once = (file, action) => {
    if (!fs.existsSync(file) || seen.has(real(file))) return;
    seen.add(real(file));
    attempt(file, action);
  };
  const projects = new Set([process.cwd()]);
  for (const [client, { file }] of Object.entries(CLIENTS)) {
    if (client === "codex") continue;
    once(file, () => {
      servers(client, file, null);
      if (client !== "claude") return;
      for (const dir of Object.keys(readJson(file).projects ?? {})) {
        projects.add(dir);
        servers(client, file, dir, (data) => data.projects[dir]);
      }
    });
  }
  const codex = CLIENTS.codex;
  if (codex.detected()) {
    once(codex.file, () => {
      for (const { name, transport } of JSON.parse(runClient("codex", ["mcp", "list", "--json"], os.homedir()))) {
        if (!isBrain(name, transport)) continue;
        found.push({ client: "codex", file: codex.file, project: null, name, entry: transport, remove() {
          copyOnce(codex.file);
          runClient("codex", ["mcp", "remove", name], os.homedir());
        } });
      }
    });
  }
  for (const dir of projects) {
    once(path.join(dir, ".mcp.json"), () => servers("claude", path.join(dir, ".mcp.json"), dir));
    once(path.join(dir, ".cursor", "mcp.json"), () => servers("cursor", path.join(dir, ".cursor", "mcp.json"), dir));
    const toml = path.join(dir, ".codex", "config.toml");
    once(toml, () => {
      // Codex has no command for the settings of a project, so these are only reported.
      for (const [, name] of readBytes(toml).toString().matchAll(/^\s*\[\s*mcp_servers\s*\.\s*["']?([\w-]+)["']?\s*\]/gm)) {
        if (name === NAME) found.push({ client: "codex", file: toml, project: dir, name, entry: {} });
      }
    });
  }
  return { found, unread };
}

// ---- hooks ----

// Clients that get only hooks: setup does not add our server to them. recall and capture list the events of each part, and without capture
// there is recall only.
const HOOK_ONLY = {
  gemini: { label: "Gemini CLI", hooks: home(".gemini", "settings.json"), events: { start: "SessionStart" }, timeout: 30_000 },
  copilot: { label: "VS Code Copilot", events: { start: "sessionStart" }, flat: true,
    hooks: path.join(process.env.COPILOT_HOME || home(".copilot"), "hooks", "second-brain.json") },
  devin: { label: "Devin", hooks: home(".config", "devin", "config.json"), recall: ["start", "compact", "again"], capture: ["prompt", "end"],
    events: { start: "SessionStart", compact: "PostCompaction", again: "UserPromptSubmit", prompt: "UserPromptSubmit", end: "SessionEnd" } },
  // OpenCode has no command hooks, so the file is a small plugin that starts hook.py.
  opencode: { label: "OpenCode", capture: ["end"], plugin: true,
    hooks: path.join(process.env.XDG_CONFIG_HOME || home(".config"), "opencode", "plugins", "second-brain.js") },
};

const quote = (text) => `'${text.replace(/'/g, `'\\''`)}'`;
const OUR_ENV = "/usr/bin/env BRAIN_REPO=";
// The user or a formatter may have written our command with other quotes.
const unquoted = (text) => text.replace(/\\\r?\n/g, " ").replace(/["'\\]/g, "");
// Only what runs our hook.py counts. The user may have put variables or another program in front of it.
// Without the quotes a path of Windows has lost its backslashes too.
const OURS = new RegExp(unquoted(VERSIONS).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
  + String.raw`[^/\s]+${unquoted(path.sep)}hook\.py\s[^;|&\n]*--client\s`);
const isOurHook = (hook) => isObject(hook) && typeof hook.command === "string" && OURS.test(unquoted(hook.command));
// shortcut: looks for the signs of a second command, a comment or a printed text. A sign inside a value counts too, and then only a notice is too much.
const holdsMore = ({ command }) => /[;&|\n#<>`]|\$\(|^\s*(echo|printf)\s/.test(unquoted(command).replaceAll(unquoted(VERSIONS), ""));

/** Tell whether a settings file holds our hook, also one that cannot be read as JSON. The folder name alone can be the user's own entry. */
function holdsHook(name, file) {
  if (HOOK_ONLY[name]?.plugin) return Object.values(hookState(HOOK_ONLY[name])).includes(true);
  try {
    return flatten(readHooks({ hooks: file }).hooks).some(({ hook }) => isOurHook(hook));
  } catch {
    const code = (readBytes(file) || "").toString().replace(/("(?:\\.|[^"\\])*")|\/\/.*|\/\*[^]*?\*\//g, "$1");
    return code.includes("hook.py") && unquoted(code).includes(`--client ${name}`);
  }
}

function readHooks(client) {
  const data = readJson(client.hooks);
  const hooks = data.hooks ?? {};
  if (!isObject(hooks) || !Object.values(hooks).every(Array.isArray)) {
    throw new Error(`hooks in ${client.hooks} has an unknown shape. It was not changed.`);
  }
  return { data, hooks };
}

const flatten = (hooks) => Object.entries(hooks).flatMap(([event, items]) =>
  items.flatMap((item) => (Array.isArray(item?.hooks) ? item.hooks : [item])).map((hook) => ({ event, hook })));

const ourHooks = (hooks) => flatten(hooks).filter(({ hook }) => isOurHook(hook))
  .map(({ event, hook }) => [event, hook.command, hook.timeout, hook.additionalContextLimit ?? null]).sort();

function hookState(client) {
  if (!client.hooks) return { recall: false, capture: false };
  if (client.plugin) return pluginState(client.hooks);
  const found = ourHooks(readHooks(client).hooks).map(([event]) => event);
  return { recall: found.includes(client.events.start), capture: found.includes(client.events.end) };
}

const PLUGIN = path.join(__dirname, "opencode-plugin.js");
const isOurPlugin = (file) => (readBytes(file) || "").toString().startsWith("// Written by second-brain-github setup.");

/** Tell which parts our plugin has. A plugin of an older version names none and only recalls. */
function pluginState(file) {
  if (!isOurPlugin(file)) return { recall: false, capture: false };
  const events = /^const EVENTS = (.*)$/m.exec(readBytes(file).toString())?.[1] ?? '["start"]';
  return { recall: events.includes('"start"'), capture: events.includes('"end"') };
}

function setPlugin(file, events, python, script, env) {
  const before = readBytes(file);
  if (before && !isOurPlugin(file)) throw new Error(`${file} was not made by setup. It was not changed.`);
  if (!events.length) {
    if (before) fs.rmSync(file);
    return Boolean(before);
  }
  const command = ["/usr/bin/env", `BRAIN_REPO=${env.BRAIN_REPO}`, `BRAIN_GH_USER=${env.BRAIN_GH_USER}`,
    python, "-I", script, "--client", "opencode", "--event"];
  const text = fs.readFileSync(PLUGIN, "utf8").replace("__COMMAND__", () => JSON.stringify(command))
    .replace("__EVENTS__", () => JSON.stringify(events));
  if (before && before.toString() === text) return false;
  writeAtomic(file, text);
  return true;
}

/** Return the text from before our first change, or null if setup made this file. Setup keeps a copy of every file that was there. */
function original(file) {
  const dir = path.dirname(file), copies = `${path.basename(file)}.second-brain-backup-`;
  return fs.readdirSync(dir).filter((name) => name.startsWith(copies)).sort().map((name) => readBytes(path.join(dir, name)).toString())
    .findLast((text) => !text.includes(path.basename(ROOT))) ?? null;
}

/** Make our hooks match the wanted events and leave every other hook alone. */
function setHooks(name, events, python, script, env) {
  const client = CLIENTS[name] || HOOK_ONLY[name];
  if (client.plugin) return setPlugin(client.hooks, events, python, script, env);
  const flat = client.flat || name === "cursor";
  const { data, hooks } = readHooks(client);
  const wanted = events.map((event) => {
    // Hooks do not receive the MCP server's env, so the command carries it.
    // -I ignores PYTHONPATH, which could load code from the open project before hook.py starts.
    const command = `${OUR_ENV}${quote(env.BRAIN_REPO)} BRAIN_GH_USER=${quote(env.BRAIN_GH_USER)} `
      + `${quote(python)} -I ${quote(script)} --client ${name} --event ${event}`;
    // Codex allows at most 3 seconds when a session ends.
    const timeout = name === "codex" && event === "end" ? 3 : client.timeout ?? 30;
    // Codex writes long hook output to a temporary file unless the limit is 0. hook.py caps its own output.
    return [client.events[event], command, timeout, name === "codex" && event === "start" ? 0 : null];
  }).sort();
  if (JSON.stringify(ourHooks(hooks)) === JSON.stringify(wanted)) return false;
  refuseDangling(client.hooks);
  const next = {};
  for (const [event, items] of Object.entries(hooks)) {
    const kept = items.flatMap((item) => {
      if (isOurHook(item)) return [];
      if (!Array.isArray(item?.hooks) || !item.hooks.some(isOurHook)) return [item];
      const others = item.hooks.filter((hook) => !isOurHook(hook));
      return others.length ? [{ ...item, hooks: others }] : [];
    });
    if (kept.length || !items.length) next[event] = kept;
  }
  for (const [event, command, timeout, limit] of wanted) {
    const hook = { command, timeout, ...(limit === null ? {} : { additionalContextLimit: limit }) };
    const typed = { type: "command", ...hook };
    (next[event] ||= []).push(name === "cursor" ? hook : flat ? typed : { hooks: [typed] });
  }
  if (flat) data.version ??= 1;
  data.hooks = next;
  if (!Object.keys(next).length) delete data.hooks;
  // "version" is what setup adds to an empty file of a flat format.
  const empty = Object.keys(data).every((key) => key === "version" && flat);
  const more = flatten(hooks).filter(({ hook }) => isOurHook(hook) && holdsMore(hook)).length;
  // Never show the command, which can hold secrets.
  const tell = (copy) => more && console.log(`${client.label}: ${more} ${more === 1 ? "hook" : "hooks"} held more than our command and `
    + `${more === 1 ? "was" : "were"} replaced or removed. The file from before is ${copy}`);
  if (empty) {
    const first = original(client.hooks);
    if (first === null && !fs.lstatSync(client.hooks).isSymbolicLink()) {
      const copy = more ? backup(client.hooks) : null;
      fs.rmSync(client.hooks);
      tell(copy);
      return true;
    }
    if (first !== null && !first.includes('"version"')) delete data.version;
  }
  const copy = backup(client.hooks);
  writeJson(client.hooks, data);
  tell(copy);
  return true;
}

module.exports = { CLIENTS, HOOK_ONLY, which, program, isOurs, masked, sameEntry, difference, handshake, withServer, register, unregister, registrations, sameNotes, hookState, holdsHook, setHooks };
