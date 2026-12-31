const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { VERSIONS, readBytes, refuseDangling, writeAtomic, backup, isObject, readJson, writeJson } = require("./files.js");

const NAME = "second-brain";
const home = (...parts) => path.join(os.homedir(), ...parts);
const claudeDir = process.env.CLAUDE_CONFIG_DIR;
const codexDir = process.env.CODEX_HOME || home(".codex");

function which(command) {
  for (const dir of (process.env.PATH || "").split(path.delimiter).filter(Boolean)) {
    const file = path.resolve(dir, command);
    try {
      fs.accessSync(file, fs.constants.X_OK);
      if (fs.statSync(file).isFile()) return file;
    } catch {}
  }
  return null;
}

function runClient(command, args) {
  const result = spawnSync(command, args, { encoding: "utf8", timeout: 60_000, stdio: ["ignore", "pipe", "pipe"] });
  if (result.error || result.status !== 0) {
    // The client's own message can quote settings that hold secrets, so do not repeat it.
    throw new Error(`"${command} ${args.slice(0, 2).join(" ")}" failed. Run "${command} mcp list" to see the reason.`);
  }
  return result.stdout;
}

function mcpServers(file) {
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

/** Start the server as a client would and read the project list, which needs a working gh. */
function handshake(entry) {
  // Desktop apps start servers with a short PATH, so test with the same one.
  const env = { ...process.env, PATH: "/usr/bin:/bin:/usr/sbin:/sbin", ...entry.env };
  delete env.GH_TOKEN;
  delete env.GITHUB_TOKEN;
  return new Promise((resolve, reject) => {
    const child = spawn(entry.command, entry.args || [], { env, stdio: ["pipe", "pipe", "pipe"] });
    let buffer = "", errors = "";
    const finish = (error) => {
      clearTimeout(timer);
      child.kill();
      error ? reject(error) : resolve();
    };
    const timer = setTimeout(() => finish(new Error("The server did not answer within 60 seconds.")), 60_000);
    const send = (message) => child.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...message }) + "\n");
    child.stdin.on("error", () => {});
    child.stderr.on("data", (data) => (errors = (errors + data).slice(-2000)));
    child.on("error", finish);
    child.on("close", () => finish(new Error(`The server stopped. ${errors.trim().split("\n").pop()}`)));
    child.stdout.on("data", (data) => {
      buffer += data;
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        let message;
        try {
          message = JSON.parse(line);
        } catch {
          return finish(new Error("The server sent an invalid MCP message."));
        }
        if (message.error) return finish(new Error(message.error.message));
        if (message.id === 1) {
          send({ method: "notifications/initialized" });
          send({ id: 2, method: "tools/call", params: { name: "list_projects", arguments: {} } });
        }
        if (message.id === 2) {
          return finish(message.result.isError ? new Error(message.result.content[0].text) : null);
        }
      }
    });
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

// ---- hooks ----

// Lists the hook files that did not exist before setup wrote them. Uninstall removes it with the versions.
const CREATED = path.join(VERSIONS, "created-hooks.json");
const quote = (text) => `'${text.replace(/'/g, `'\\''`)}'`;
const OUR_COMMAND = quote(VERSIONS).slice(0, -1);
const OUR_ENV = "/usr/bin/env BRAIN_REPO=";
const isOurHook = (hook) => isObject(hook) && typeof hook.command === "string"
  && (hook.command.startsWith(OUR_COMMAND) || (hook.command.startsWith(OUR_ENV) && hook.command.includes(` ${OUR_COMMAND}`)));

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
  const found = ourHooks(readHooks(client).hooks).map(([event]) => event);
  return { recall: found.includes(client.events.start), capture: found.includes(client.events.end) };
}

/** Make our hooks match the wanted events and leave every other hook alone. */
function setHooks(name, events, python, script, env) {
  const client = CLIENTS[name];
  const { data, hooks } = readHooks(client);
  const wanted = events.map((event) => {
    // Hooks do not receive the MCP server's env, so the command carries it.
    // -I ignores PYTHONPATH, which could load code from the open project before hook.py starts.
    const command = `${OUR_ENV}${quote(env.BRAIN_REPO)} BRAIN_GH_USER=${quote(env.BRAIN_GH_USER)} `
      + `${quote(python)} -I ${quote(script)} --client ${name} --event ${event}`;
    // Codex allows at most 3 seconds when a session ends.
    const timeout = name === "codex" && event === "end" ? 3 : 30;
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
    (next[event] ||= []).push(name === "cursor" ? hook : { hooks: [{ type: "command", ...hook }] });
  }
  if (name === "cursor") data.version ??= 1;
  data.hooks = next;
  if (!Object.keys(next).length) delete data.hooks;
  const created = readJson(CREATED), file = client.hooks;
  // A file that is there without our hooks was written by someone else, even if we once created one.
  const mine = !fs.existsSync(file) || (created[file] === true && ourHooks(hooks).length > 0);
  const { version, ...rest } = data;
  const empty = !Object.keys(rest).length && (version === undefined || (name === "cursor" && version === 1));
  if (mine && empty && fs.lstatSync(file).isFile()) {
    fs.rmSync(file);
    return true;
  }
  if (mine !== (created[file] === true)) writeJson(CREATED, { ...created, [file]: mine });
  backup(file);
  writeJson(file, data);
  return true;
}

module.exports = { CLIENTS, which, isOurs, masked, sameEntry, handshake, register, unregister, hookState, setHooks };
