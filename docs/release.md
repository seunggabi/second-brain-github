# Release checklist

A maintainer publishes by hand. No workflow publishes, signs or holds a publishing token.

## Before

On the branch of the release:

- [ ] In `CHANGELOG.md`, the heading is `## [VERSION] - YYYY-MM-DD` with the day on which you publish. Until then it has no date. The package check fails without the date.
- [ ] One line directly under that heading sums up the version, with an empty line after it. The dashboard shows it once after an update, and a test fails without it.
- [ ] The version is the same in `package.json`, `server.json` (twice), `pyproject.toml` and `uv.lock`. Run `uv lock` after you change `pyproject.toml`.
- [ ] `README.md` no longer says that the package is not on npm, and its version numbers are current. npm shows this file.
- [ ] The commands under **Install and update** in `src/index.html` are those of `README.md`.
- [ ] If the pinned uv version in `lib/cli.js` changes, its installer checksum changes with it. [How to check it](#the-uv-installer).
- [ ] The release check passes on the branch: `gh workflow run release-check.yml --ref BRANCH`.

On npm:

- [ ] Two-factor authentication is on for your npm account. npm requires it to publish.
- [ ] Before the first version, `npm view second-brain-github` answers `E404`. If it shows a package, somebody else has the name: **stop, and do not merge**, because every command in the documents would run their program.

**Merge only when you can publish right away.** With the first version, `README.md` and the program begin to tell people to run `npx second-brain-github@latest`, and until you publish, anybody can take that name.

## Check

- [ ] The changes are merged to `main`.
- [ ] Run the **release check** workflow on `main` from the Actions tab, or with `gh workflow run release-check.yml`.
- [ ] Both jobs pass. Compare their checksums, and if they differ, find out why.

## Build the package

Use a fresh clone of the commit that passed, so that no local file gets into the package. The sections below continue in this folder.

```sh
git clone https://github.com/seunggabi/second-brain-github.git release
cd release
git checkout COMMIT
uv sync --locked
npm pack --ignore-scripts
uv run --locked python .github/scripts/check_package.py second-brain-github-VERSION.tgz
```

Compare `integrity` with the workflow summary. A different Node.js or npm version can change it. If it differs, find out why before you publish.

## Dependencies and licenses

```sh
uv run --locked python .github/scripts/inventory.py sbom.json second-brain-github-VERSION.tgz
```

It writes a CycloneDX bill of materials of the Python packages for every platform, the npm packages and the search model, and it fails when the archive differs from the lockfile or holds third-party files.

- **Check by hand every `REVIEW` line** and every license that is not MIT, BSD, Apache-2.0 or PSF. A package that is not installed on this computer has no license here.
- **The package redistributes no third-party code and no model file.** uv, pip and the model download fetch them from their publishers, so their notices travel with them. If the archive ever holds a third-party file, add its license and notices first.
- **The search model is MIT** according to its model card at the pinned revision. A new revision prints `REVIEW` until you read the card again and update `MODEL_LICENSE`.

## Publish

**This cannot be taken back completely.** A version number can be used only once, also after you remove the version. Publish the file that you checked, in a terminal, because npm asks for the second factor.

```sh
npm login
npm whoami
npm publish second-brain-github-VERSION.tgz
```

## After

1. Check what npm has. `integrity` is the one of the package check, and `latest` names the new version.

   ```sh
   npm view second-brain-github@VERSION dist.integrity
   npm view second-brain-github dist-tags
   ```

2. Run it as a user would. Use a new folder, because `npx` can fail inside the clone, which has the same package name. `--dry-run` changes nothing. GitHub CLI finds no sign-in in an empty home folder, so to try the whole setup from nothing, use another user of the computer or another computer.

   ```sh
   cd "$(mktemp -d)"
   npx --yes second-brain-github@latest --version
   npx --yes second-brain-github@latest --dry-run
   cd -
   ```

3. After the first version, open the package settings on npmjs.com and choose **Require two-factor authentication and disallow tokens**. A publish from your computer has no provenance. npm creates provenance only for packages published from GitHub Actions or GitLab.
4. Tag the commit and create the GitHub release. Dashboards with **Tell me about newer versions** on ask for the newest GitHub release, so create it only after the first two steps.

   ```sh
   git tag vVERSION COMMIT
   git push origin vVERSION
   gh release create vVERSION second-brain-github-VERSION.tgz --verify-tag --title vVERSION --notes "See CHANGELOG.md."
   ```

5. List the server in the [MCP Registry](https://github.com/modelcontextprotocol/registry/blob/main/docs/modelcontextprotocol-io/quickstart.mdx). It looks for the package on npm.

   ```sh
   mcp-publisher login github
   mcp-publisher publish
   ```

## Recovery

These steps come from the public npm and registry documents. They have not been tried for this package.

The commands in the documents name `@latest`, so what counts is which version `latest` names.

- **There is an earlier good version:** point `latest` at it first, then warn about the broken one.

  ```sh
  npm dist-tag add second-brain-github@OLD_VERSION latest
  npm deprecate second-brain-github@VERSION "Broken. Use OLD_VERSION."
  ```

- **It was the first version:** there is nothing to point back to. Run `npm deprecate second-brain-github@VERSION "Broken. Wait for the next version."`, fix the problem and publish the next number. Put a note at the top of `README.md` on `main` until then.
- **Then, in both cases:** edit the GitHub release with `gh release edit vVERSION --prerelease`, so that no dashboard offers the version. Publish the fix under a new number.

| Problem | Action |
| --- | --- |
| A secret or private data in the package | Revoke the secret first. Then `npm unpublish second-brain-github@VERSION`, which cannot be undone. npm [allows it](https://docs.npmjs.com/policies/unpublish) within 72 hours if no other package depends on this one, and later only with few downloads and one maintainer. Otherwise run `npm deprecate` on that version. Delete the file from the GitHub release too. If you remove the only version, npm takes no new one for 24 hours. |
| A wrong registry entry | `mcp-publisher status --status deleted --message "REASON" io.github.seunggabi/second-brain-github VERSION` |
| A user needs the earlier version | `npx second-brain-github@OLD_VERSION` sets the clients back to it. Check the changelog for storage format changes first. |

## Unsigned test archives

**These are not releases.** They let somebody try the program on macOS or Windows with a double-click. Never attach them to a GitHub release. The file names, the start file and its window title say UNSIGNED TEST.

```sh
node scripts/build_test_archives.js
cd dist
shasum -a 256 -c SHA256SUMS
```

On Windows, compare the output of `Get-FileHash FILE.zip` in PowerShell with `SHA256SUMS`.

- `dist/` gets one ZIP for macOS, one for Windows and `SHA256SUMS`. Git ignores the folder. Two builds on one computer gave the same bytes. Other systems and versions of npm were not compared.
- Each ZIP holds the files of `npm pack`, a `README.txt` and a start file. The start file checks Node.js and uv, names what is missing, and runs the setup of the package. It downloads nothing by itself. Setup then lets uv download Python and the server packages.
- macOS and Windows warn about these files, because nobody signed them. That is right. Do not tell people to turn the warning off.
- `node tests/check_archives.js` unpacks the archive of this system and tries install, upgrade, a failed update, rollback and uninstall in a new home folder, with fakes of GitHub CLI and uv. The older and the newer version in it are the same program with another number. CI runs it on macOS and Windows.
- On Windows, setup finds only programs that are an `.exe`. Claude Code or Codex installed by npm is not found there, and Claude Desktop is not connected. Recall and capture were not tried.

## Signing and notarization

**Only the owner does this, by hand, and never for the test archives.** It needs paid certificates, and no workflow holds one. None of these steps has been tried for this project.

A ZIP with a start script cannot carry a ticket of Apple, and SignTool is made for programs, installers and some scripts. So a signed release first needs a disk image (`.dmg`) for macOS and an installer (`.msi` or `.exe`) for Windows. This repository builds neither yet.

On macOS, with a **Developer ID Application** certificate of the [Apple Developer Program](https://developer.apple.com/developer-id/):

```sh
codesign --sign "Developer ID Application: NAME (TEAM_ID)" --timestamp FILE.dmg
xcrun notarytool store-credentials PROFILE
xcrun notarytool submit FILE.dmg --keychain-profile PROFILE --wait
xcrun stapler staple FILE.dmg
```

Sign every program inside first, with `--options runtime`. Apple describes this in [Notarizing macOS software before distribution](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution) and [Customizing the notarization workflow](https://developer.apple.com/documentation/security/customizing-the-notarization-workflow).

On Windows, with a code signing certificate and the Windows SDK:

```bat
signtool sign /a /fd SHA256 /tr TIMESTAMP_SERVER /td SHA256 FILE.msi
signtool verify /pa FILE.msi
```

Microsoft describes this in [SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool). A signed file can still get a warning from [SmartScreen](https://learn.microsoft.com/en-us/windows/security/operating-system-security/virus-and-threat-protection/microsoft-defender-smartscreen/) while few people have downloaded it.

Write the checksums after signing and stapling, because both change the file.

## The uv installer

Setup runs the uv installer only if its SHA-256 is the one in `lib/cli.js`. For a new uv version, compare the checksum of the downloaded file with the one that GitHub shows for the release file, and check that Astral's release workflow built it:

```sh
curl -LsSf -o uv-installer.sh https://github.com/astral-sh/uv/releases/download/VERSION/uv-installer.sh
shasum -a 256 uv-installer.sh
gh api repos/astral-sh/uv/releases/tags/VERSION --jq '.assets[] | select(.name == "uv-installer.sh") | .digest'
gh attestation verify uv-installer.sh --repo astral-sh/uv
```
