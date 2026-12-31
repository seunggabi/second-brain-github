// A stand-in for GitHub CLI. It keeps its state in gh.json next to the link that started it.
const fs = require("node:fs");
const path = require("node:path");

const dir = process.env.FAKE_GH_DIR;
const file = path.join(dir, "gh.json");
const state = JSON.parse(fs.readFileSync(file, "utf8"));
const args = process.argv.slice(2);
fs.appendFileSync(path.join(dir, "gh.log"), JSON.stringify(args) + "\n");

const token = (login) => `gho_SENTINEL_${login}`;
const print = (data) => console.log(JSON.stringify(data));
const fail = (text) => {
  console.error(text);
  process.exit(1);
};
const option = (name) => args[args.indexOf(name) + 1];

if (args[0] === "auth" && args[1] === "status") {
  if (!state.accounts.length) fail("You are not logged into any GitHub hosts.");
  console.log("github.com");
  state.accounts.forEach((login, i) =>
    console.log(`  ${state.expired === login ? "X Failed to log in" : "✓ Logged in"} to github.com account ${login} (keyring)\n  - Active account: ${i === 0}`));
} else if (args[0] === "auth" && args[1] === "token") {
  if (!state.accounts.includes(option("--user"))) fail("no oauth token found");
  console.log(token(option("--user")));
} else {
  const login = state.accounts.find((name) => process.env.GH_TOKEN === token(name));
  if (!login) fail("HTTP 401: Bad credentials");
  if (args[0] === "repo" && args[1] === "create") {
    if (!args.includes("--private") || !args.includes("--add-readme")) fail("unexpected create options");
    state.repos[args[2]] = { visibility: "private", files: ["README.md"] };
    fs.writeFileSync(file, JSON.stringify(state));
  } else if (args.includes("graphql")) {
    const { variables } = JSON.parse(fs.readFileSync(0, "utf8"));
    const repo = state.repos[`${variables.owner}/${variables.name}`];
    if (!repo) {
      print({ data: { repository: null }, errors: [{ type: "NOT_FOUND", path: ["repository"] }] });
      fail("gh: Could not resolve to a Repository");
    }
    print({ data: { repository: {
      visibility: repo.visibility.toUpperCase(), defaultBranchRef: { name: "main", target: { oid: "a".repeat(40) } } } } });
  } else {
    const [, owner, name, rest] = /^repos\/([^/]+)\/([^/]+)(.*)$/.exec(args.find((arg) => arg.startsWith("repos/")));
    const repo = state.repos[`${owner}/${name}`];
    if (!repo) fail("gh: Not Found (HTTP 404)");
    if (rest === "") {
      if (args.includes("-i")) console.log(`HTTP/2.0 200 OK\nX-Oauth-Scopes: ${repo.scopes ?? "gist, repo"}\n`);
      print({ full_name: `${owner}/${name}`, visibility: repo.visibility, archived: Boolean(repo.archived),
        default_branch: "main", permissions: { push: true } });
    } else if (rest === "/rules/branches/main") {
      print(repo.rules || []);
    } else if (rest === "/branches/main") {
      print({ protected: Boolean(repo.protected) });
    } else if (rest === "/contents/README.md" && args.includes("PUT")) {
      repo.files = ["README.md"];
      fs.writeFileSync(file, JSON.stringify(state));
      print({});
    } else if (rest === "/contents/") {
      repo.files.length ? print(repo.files.map((item) => ({ name: item }))) : fail("gh: This repository is empty. (HTTP 404)");
    } else if (rest.startsWith("/git/trees/")) {
      print({ tree: [] });
    } else {
      fail(`unexpected request ${args.join(" ")}`);
    }
  }
}
