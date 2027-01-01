# Release checklist

A maintainer publishes by hand. No workflow publishes, signs or holds a publishing token.

## Before

- [ ] In `CHANGELOG.md`, rename `## [Unreleased]` to `## [VERSION] - YYYY-MM-DD`. The package check fails without it.
- [ ] Write one line that sums up the version directly under that heading, and leave an empty line after it. The dashboard shows it once after an update, and a test fails without it.
- [ ] The version is the same in `package.json`, `server.json` (twice), `pyproject.toml` and `uv.lock`. Run `uv lock` after you change `pyproject.toml`.
- [ ] `README.md` no longer says that the package is not on npm, and its version numbers are current. npm shows this file.
- [ ] The commands under **Install and update** in `src/index.html` are those of `README.md`.
- [ ] If the pinned uv version in `lib/cli.js` changes, its installer checksum changes with it. [How to check it](#the-uv-installer).
- [ ] The changes are merged to `main`.
- [ ] Two-factor authentication is on for your npm account. npm requires it to publish.

## Check

- [ ] Run the **release check** workflow on `main` from the Actions tab, or with `gh workflow run release-check.yml`.
- [ ] Both jobs pass. Compare their checksums, and if they differ, find out why.

## Dependencies and licenses

```sh
uv run --locked python .github/scripts/inventory.py sbom.json second-brain-github-VERSION.tgz
```

It writes a CycloneDX bill of materials of the Python packages for every platform, the npm packages and the search model, and it fails when the archive differs from the lockfile or holds third-party files.

- **Check by hand every `REVIEW` line** and every license that is not MIT, BSD, Apache-2.0 or PSF. A package that is not installed on this computer has no license here.
- **The package redistributes no third-party code and no model file.** uv, pip and the model download fetch them from their publishers, so their notices travel with them. If the archive ever holds a third-party file, add its license and notices first.
- **The search model is MIT** according to its model card at the pinned revision. A new revision prints `REVIEW` until you read the card again and update `MODEL_LICENSE`.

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
cd "$(mktemp -d)"
npx --yes second-brain-github@VERSION --version
cd -
```

`npx` runs from a new temporary folder because it fails inside the clone, which has the same package name.

After the first release, open the package settings on npmjs.com and choose **Require two-factor authentication and disallow tokens**.

A publish from your computer has no provenance. npm creates provenance only for packages published from GitHub Actions or GitLab.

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
| A secret or private data in the package | Revoke the secret first. Then `npm unpublish second-brain-github@VERSION`. If the [unpublish conditions](https://docs.npmjs.com/policies/unpublish) are not met, run `npm deprecate` on that version instead. |
| A wrong registry entry | `mcp-publisher status --status deleted --message "REASON" io.github.seunggabi/second-brain-github VERSION` |
| A user needs the earlier version | `npx second-brain-github@OLD_VERSION` sets the clients back to it. Check the changelog for storage format changes first. |

## The uv installer

Setup runs the uv installer only if its SHA-256 is the one in `lib/cli.js`. For a new uv version, compare the checksum of the downloaded file with the one that GitHub shows for the release file, and check that Astral's release workflow built it:

```sh
curl -LsSf -o uv-installer.sh https://github.com/astral-sh/uv/releases/download/VERSION/uv-installer.sh
shasum -a 256 uv-installer.sh
gh api repos/astral-sh/uv/releases/tags/VERSION --jq '.assets[] | select(.name == "uv-installer.sh") | .digest'
gh attestation verify uv-installer.sh --repo astral-sh/uv
```
