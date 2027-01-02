// A support report built from an allowlist: every value is a flag, a version number or a word written here.
// Never copy text from a file, a repository or an error message into it.
const fs = require("node:fs");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const { ROOT, readBytes } = require("./files.js");

const CLIENT_NAMES = ["claude", "codex", "cursor", "claude-desktop", "gemini", "copilot", "devin", "opencode"];
const EVENTS = ["start", "stop", "end", "save", "unsent"];
const ERRORS = ["RuntimeError", "ValueError", "OSError", "FileNotFoundError", "PermissionError", "TimeoutExpired",
  "KeyError", "TypeError", "AttributeError", "UnicodeDecodeError", "JSONDecodeError", "Conflict", "Unconfirmed",
  "NotFound", "Deadline", "ImportError", "ModuleNotFoundError"];

const version = (command, args = ["--version"]) => {
  if (!command) return "missing";
  const result = spawnSync(command, args, { encoding: "utf8", timeout: 20_000 });
  return result.status === 0 ? /\d+\.\d+(\.\d+)?/.exec(result.stdout)?.[0] || "unknown" : "missing";
};

/** Count the failures in hooks.log by client, event and error type. Nothing else of a line is read. */
function hookErrors() {
  const counts = {};
  let log = "";
  try {
    log = String(readBytes(path.join(ROOT, "hooks.log")) || "");
  } catch {
    // A folder or a file that cannot be read has no lines to count.
  }
  for (const line of log.split("\n")) {
    const [, client, event, type] = line.split(" ");
    if (!CLIENT_NAMES.includes(client) || !EVENTS.includes(event) || !ERRORS.includes(type)) continue;
    const key = `${client} ${event} ${type}`;
    counts[key] = (counts[key] || 0) + 1;
  }
  return counts;
}

/** Name the kind of a failed repository check. The message itself names the repository. */
function category(error) {
  if (/private repository/.test(error.message)) return "not-private";
  if (/cannot write/.test(error.message)) return "no-write-access";
  if (/not found|HTTP 404/i.test(error.message)) return "not-found";
  if (/HTTP 401|no token|not signed in/i.test(error.message)) return "sign-in";
  return "request-failed";
}

module.exports = { version, hookErrors, category, CLIENT_NAMES };
