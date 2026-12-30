# Release checklist

A maintainer publishes by hand. No workflow publishes, signs or holds a publishing token.

## Before

- [ ] In `CHANGELOG.md`, rename `## [Unreleased]` to `## [VERSION] - YYYY-MM-DD`. The package check fails without it.
- [ ] The version is the same in `package.json`, `server.json` (twice), `pyproject.toml` and `uv.lock`. Run `uv lock` after you change `pyproject.toml`.
- [ ] `README.md` no longer says that the package is not on npm, and its version numbers are current. npm shows this file.
- [ ] The changes are merged to `main`.

## Check

- [ ] Run the **release check** workflow on `main` from the Actions tab, or with `gh workflow run release-check.yml`.
- [ ] Both jobs pass. Compare their checksums, and if they differ, find out why.

## Publish

Publish from a fresh clone of the commit that passed, so that no local file gets into the package.

```sh
git clone https://github.com/seunggabi/second-brain-github.git release
cd release
git checkout COMMIT
uv sync --locked
npm pack --ignore-scripts
uv run --locked python .github/scripts/check_package.py second-brain-github-VERSION.tgz
```

Compare `integrity` with the workflow summary. A different Node.js or npm version can change it. If it differs, find out why before you publish.

```sh
npm login
npm publish second-brain-github-VERSION.tgz
npm view second-brain-github@VERSION dist.integrity
npx second-brain-github@VERSION --version
```

Then list the server in the [MCP Registry](https://github.com/modelcontextprotocol/registry/blob/main/docs/modelcontextprotocol-io/quickstart.mdx) and tag the release.

```sh
mcp-publisher login github
mcp-publisher publish
git tag vVERSION
git push origin vVERSION
gh release create vVERSION second-brain-github-VERSION.tgz --title vVERSION --notes "See CHANGELOG.md."
```

## Recovery

These steps come from the public npm and registry documents. They have not been tried for this package.

A published version number cannot be used again. Fix the problem, raise the version and publish again.

| Problem | Action |
| --- | --- |
| A broken version | `npm deprecate second-brain-github@VERSION "Broken. Use NEW_VERSION."` |
| A secret or private data in the package | Revoke the secret first. Then `npm unpublish second-brain-github@VERSION`. See the [time limit and conditions](https://docs.npmjs.com/policies/unpublish). |
| A wrong registry entry | `mcp-publisher status --status deleted --message "REASON" io.github.seunggabi/second-brain-github VERSION` |
| A user needs the earlier version | `npx second-brain-github@OLD_VERSION` sets the clients back to it. Check the changelog for storage format changes first. |
