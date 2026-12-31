const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const ROOT = path.join(os.homedir(), ".second-brain-github");
const VERSIONS = path.join(ROOT, "versions") + path.sep;

function readBytes(file) {
  try {
    return fs.readFileSync(file);
  } catch (error) {
    if (error.code === "ENOENT") return null;
    throw error;
  }
}

// A link to a missing file reads as no file, and a write would put a new file in place of the link.
function refuseDangling(file) {
  if (fs.existsSync(file) || !fs.lstatSync(file, { throwIfNoEntry: false })?.isSymbolicLink()) return;
  throw new Error(`${file} is a link to a file that does not exist. It was not changed. Create that file or remove the link, then run this again.`);
}

function writeAtomic(file, content, mode = 0o600) {
  refuseDangling(file);
  // Renaming over a symlink would replace a linked dotfile, so write to the file it points to.
  const target = fs.existsSync(file) ? fs.realpathSync(file) : file;
  if (fs.existsSync(target)) mode = fs.statSync(target).mode & 0o777;
  fs.mkdirSync(path.dirname(target), { recursive: true, mode: 0o700 });
  const temporary = `${target}.second-brain-${process.pid}.tmp`;
  try {
    fs.writeFileSync(temporary, content, { mode, flag: "wx" });
    fs.chmodSync(temporary, mode);
    fs.renameSync(temporary, target);
  } finally {
    fs.rmSync(temporary, { force: true });
  }
}

function backup(file) {
  if (!fs.existsSync(file)) return null;
  const copy = `${file}.second-brain-backup-${new Date().toISOString().replace(/\D/g, "")}`;
  fs.copyFileSync(file, copy, fs.constants.COPYFILE_EXCL);
  return copy;
}

const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);

function readJson(file) {
  const text = (readBytes(file) || "").toString();
  if (!text.trim()) return {};
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error(`${file} is not valid JSON. It was not changed. Fix it and run this again.`);
  }
  if (!isObject(data)) throw new Error(`${file} must contain a JSON object. It was not changed.`);
  return data;
}

function writeJson(file, data) {
  const indent = /^[ \t]+(?=")/m.exec((readBytes(file) || "").toString());
  writeAtomic(file, JSON.stringify(data, null, indent ? indent[0] : 2) + "\n");
}

module.exports = { ROOT, VERSIONS, readBytes, refuseDangling, writeAtomic, backup, isObject, readJson, writeJson };
