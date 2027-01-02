"""Check the npm tarball before a release.

Usage: uv run --locked python .github/scripts/check_package.py FILE.tgz
Run it from the repository root. Exit code 1 lists every problem. Publishes nothing.
"""

import base64
import hashlib
import json
import re
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

ALLOWED = re.compile(r"package\.json|(README|CHANGELOG)\.md|LICENSE|pyproject\.toml|uv\.lock|src/((?!test_|check_)[^/]+\.(py|html)|(?:korean|spanish)\.json|push_seal\.cjs|push_worker\.js)|(bin|lib)/[^/]+\.js")
REQUIRED = {"package.json", "README.md", "CHANGELOG.md", "LICENSE", "src/index.html", "src/clip.html", "src/explorer.html", "src/phone_copy.html", "src/korean.json", "src/spanish.json", "pyproject.toml", "uv.lock"}
# Documentation placeholders such as /Users/YOU are not machine paths.
PRIVATE = {
    "a home directory path": re.compile(rb"/(?:Users|home)/(?!(?:YOU|you)\b)[A-Za-z0-9._-]+"),
    "a token": re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{50}|npm_[A-Za-z0-9]{36})"),
    "a private key": re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----\s+[A-Za-z0-9+/]{40}"),
}


def check_files(files, tracked):
    """files maps tarball paths to bytes. tracked holds the paths Git knows."""
    problems = []
    for name, content in sorted(files.items()):
        if not ALLOWED.fullmatch(name):
            problems.append(f"unexpected file: {name}")
        if name not in tracked:
            problems.append(f"not tracked by Git: {name}")
        problems += [f"{name} contains {label}" for label, pattern in PRIVATE.items() if pattern.search(content)]
    modules = {name for name in tracked if re.fullmatch(r"src/[^/]+\.(py|html)", name)}
    scripts = {name for name in tracked if re.fullmatch(r"(bin|lib)/[^/]+\.js", name)}
    problems += [f"missing file: {name}" for name in sorted((REQUIRED | modules | scripts) - set(files))]
    return problems


def check_versions(root):
    package = json.loads((root / "package.json").read_text())
    server = json.loads((root / "server.json").read_text())
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    locked = tomllib.loads((root / "uv.lock").read_text())["package"]
    version = package["version"]
    found = {"pyproject.toml": project["version"], "server.json": server["version"]}
    found |= {"uv.lock": entry["version"] for entry in locked if entry["name"] == project["name"]}
    found |= {f"server.json packages[{index}]": entry["version"] for index, entry in enumerate(server["packages"])}
    problems = [f"{where} has version {other}, package.json has {version}"
                for where, other in found.items() if other != version]
    if package.get("mcpName") != server["name"]:
        problems.append("package.json mcpName differs from server.json name")
    if any(entry["identifier"] != package["name"] for entry in server["packages"]):
        problems.append("server.json identifier differs from the package name")
    changelog = (root / "CHANGELOG.md").read_text()
    if not re.search(rf"^## \[{re.escape(version)}\] - \d{{4}}-\d\d-\d\d$", changelog, re.MULTILINE):
        problems.append(f"CHANGELOG.md has no '## [{version}] - YYYY-MM-DD' heading with the day of the release")
    return problems


def main(tarball):
    root = Path.cwd()
    with tarfile.open(tarball) as archive:
        files = {member.name.removeprefix("package/"): archive.extractfile(member).read() if member.isfile() else b""
                 for member in archive.getmembers()}
    listed = subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout
    problems = check_files(files, set(listed.split("\0"))) + check_versions(root)
    data = Path(tarball).read_bytes()
    print(f"{Path(tarball).name}: {len(files)} files, {len(data)} bytes")
    print(f"sha256    {hashlib.sha256(data).hexdigest()}")
    print(f"integrity sha512-{base64.b64encode(hashlib.sha512(data).digest()).decode()}")
    for problem in problems:
        print(f"ERROR: {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
