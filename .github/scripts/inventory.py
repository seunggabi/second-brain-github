"""List what a release depends on as a CycloneDX bill of materials, with licenses.

Usage: uv run --locked python .github/scripts/inventory.py OUTPUT.json [FILE.tgz]
Run it from the repository root. A missing license is printed for human review and does not fail.
Exit code 1 means that the archive does not match the lockfiles. Publishes nothing.
"""

import ast
import json
import re
import sys
import tarfile
import tomllib
from importlib import metadata
from pathlib import Path

# Read from the model card at this revision. Another revision needs a new look.
MODEL_LICENSE = ("73908c3438cf03b6a01bcb9611d62b23d0726f08", "MIT")
THIRD_PARTY = re.compile(r"(^|/)(node_modules|vendor|\.venv)/|\.(safetensors|whl|so|dylib|dll)$|(^|/)tokenizer\.json$")


def locked_packages(lock, root):
    """Return {name: version} of everything the root package needs to run, on any platform."""
    by_name = {}
    for package in lock["package"]:
        by_name.setdefault(package["name"], []).append(package)
    found, seen, waiting = {}, set(), [(root, ())]
    while waiting:
        name, extras = waiting.pop()
        if (name, extras) in seen:
            continue
        seen.add((name, extras))
        for package in by_name[name]:
            if name != root:
                found.setdefault(name, set()).add(package.get("version", ""))
            wanted = list(package.get("dependencies", []))
            for extra in extras:
                wanted += package.get("optional-dependencies", {}).get(extra, [])
            # The marker of an override that removes a package.
            waiting += [(d["name"], tuple(d.get("extra", ()))) for d in wanted
                        if d.get("marker") != "sys_platform == 'never'"]
    return {name: sorted(versions) for name, versions in sorted(found.items())}


def installed_license(name, version):
    """Return the license the installed package states, or None."""
    try:
        data = metadata.metadata(name)
    except metadata.PackageNotFoundError:
        return None
    if data["Version"] != version:
        return None
    text = data.get("License-Expression")
    classifiers = [c.split(" :: ")[-1] for c in data.get_all("Classifier", []) if c.startswith("License ::")]
    # The free text field sometimes holds the whole license.
    short = (data.get("License") or "").strip()
    return text or " AND ".join(c for c in classifiers if c != "OSI Approved") or \
        (short if short and "\n" not in short and len(short) <= 100 else None)


def model_pin(source):
    """Read the model constants from brain.py without importing it."""
    values = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in ("MODEL", "MODEL_REVISION", "MODEL_SHA256"):
            values[node.targets[0].id] = ast.literal_eval(node.value)
    return values


def component(kind, name, version, license, **extra):
    licenses = [dict(license=dict(name=license))] if license else []
    return dict(type=kind, name=name, version=version, licenses=licenses, **extra)


def inventory(root, license_of=installed_license):
    """Return (bill of materials, names that need a human look at their license)."""
    lock = tomllib.loads((root / "uv.lock").read_text("utf-8"))
    package = json.loads((root / "package.json").read_text("utf-8"))
    project = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["name"]
    found = [component("library", name, version, license_of(name, version), purl=f"pkg:pypi/{name}@{version}")
             for name, versions in locked_packages(lock, project).items() for version in versions]
    found += [component("library", name, version, None, purl=f"pkg:npm/{name}@{version}")
              for name, version in package.get("dependencies", {}).items()]
    pin = model_pin((root / "src/brain.py").read_text("utf-8"))
    checked, license = MODEL_LICENSE
    found.append(component(
        "machine-learning-model", pin["MODEL"], pin["MODEL_REVISION"],
        license if pin["MODEL_REVISION"] == checked else None,
        properties=[dict(name=f"sha256:{name}", value=digest) for name, digest in pin["MODEL_SHA256"].items()]))
    document = dict(bomFormat="CycloneDX", specVersion="1.5", version=1,
                    metadata=dict(component=component("application", package["name"], package["version"],
                                                      package.get("license"))), components=found)
    review = [f"{c['name']} {c['version']}" for c in [document["metadata"]["component"], *found] if not c["licenses"]]
    return document, review


def archive_problems(tarball, root):
    with tarfile.open(tarball) as archive:
        files = {m.name.removeprefix("package/"): archive.extractfile(m).read() for m in archive.getmembers()
                 if m.isfile()}
    problems = [f"{name} in the archive differs from the repository" for name in ("uv.lock", "package.json")
                if files.get(name) != (root / name).read_bytes()]
    return problems + [f"third-party file in the archive: {name}" for name in sorted(files) if THIRD_PARTY.search(name)]


def main(output, tarball=None):
    root = Path.cwd()
    document, review = inventory(root)
    Path(output).write_text(json.dumps(document, indent=2) + "\n", "utf-8")
    for c in document["components"]:
        print(f"{c['name']} {c['version']}: {c['licenses'][0]['license']['name'] if c['licenses'] else '?'}")
    for name in review:
        print(f"REVIEW: no license found for {name}")
    problems = archive_problems(tarball, root) if tarball else []
    for problem in problems:
        print(f"ERROR: {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
