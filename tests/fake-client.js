// Stand-ins for "claude mcp" and "codex mcp", used when the real commands are not installed.
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const [client, , action, ...args] = process.argv.slice(2);
const fail = (text) => {
  console.error(text);
  process.exit(1);
};
const split = args.indexOf("--");
const [command, ...rest] = split < 0 ? [] : args.slice(split + 1);
const options = split < 0 ? args : args.slice(0, split);
const env = Object.fromEntries(options.flatMap((item, i) =>
  (["-e", "--env"].includes(options[i - 1]) ? [[item.slice(0, item.indexOf("=")), item.slice(item.indexOf("=") + 1)]] : [])));
if (action === "add" && !command) fail("a command is required");

if (client === "claude") {
  const file = path.join(process.env.CLAUDE_CONFIG_DIR || os.homedir(), ".claude.json");
  const data = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")) : {};
  const servers = (data.mcpServers ||= {});
  if (!options.includes("user")) fail("expected the user scope");
  if (action === "add") {
    if (servers["second-brain"]) fail("already exists");
    servers["second-brain"] = { type: "stdio", command, args: rest, env };
  } else if (!delete servers["second-brain"]) fail("not found");
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(data, null, 2));
} else {
  const file = path.join(process.env.CODEX_HOME, "config.toml");
  const text = fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "";
  // Reads only the small part of TOML that the tests use.
  const tables = {}, kept = [];
  let table = "";
  for (const line of text.split("\n")) {
    const header = /^\[([^[\]]+)\]\s*(?:#.*)?$/.exec(line), pair = /^([\w-]+) = (.+?)(?:\s+#.*)?$/.exec(line);
    if (header) table = header[1];
    else if (pair) {
      try {
        (tables[table] ||= {})[pair[1]] = JSON.parse(pair[2].startsWith("{") ? pair[2].replace(/([\w-]+) =/g, '"$1":') : pair[2]);
      } catch {
        fail(`TOML parse error: ${line}`);
      }
    } else if (line.trim() && !line.startsWith("#")) fail(`TOML parse error: ${line}`);
    if (line.startsWith("#") || !/^mcp_servers\.second-brain(\.|$)/.test(table)) kept.push(line);
  }
  if (typeof (tables[""]?.model ?? "") !== "string") fail(`invalid type: ${text}`);
  if (action === "list") {
    console.log(JSON.stringify(Object.keys(tables).filter((name) => /^mcp_servers\.[^.]+$/.test(name)).map((name) => {
      const more = Object.fromEntries(["env", "http_headers"].filter((key) => tables[`${name}.${key}`])
        .map((key) => [key, tables[`${name}.${key}`]]));
      return { name: name.slice(12), transport: { ...tables[name], ...more } };
    })));
  } else {
    let next = kept.join("\n");
    if (action === "add") {
      next += `${next && !next.endsWith("\n") ? "\n" : ""}\n[mcp_servers.second-brain]\ncommand = ${JSON.stringify(command)}\nargs = ${JSON.stringify(rest)}\n`
        + `\n[mcp_servers.second-brain.env]\n${Object.entries(env).map(([key, value]) => `${key} = ${JSON.stringify(value)}\n`).join("")}`;
    } else next = next.replace(/\n\n$/, "\n");
    fs.writeFileSync(file, next);
  }
}
