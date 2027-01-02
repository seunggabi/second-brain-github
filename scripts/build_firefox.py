"""Make the Firefox package of the folder extension: the same files, with a manifest that Firefox reads."""
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def manifest(chromium):
    """Return the manifest of Chromium, changed only where Firefox differs."""
    changed = dict(chromium)
    # Firefox runs no service worker for an extension.
    changed["background"] = {"scripts": [changed["background"]["service_worker"]]}
    del changed["minimum_chrome_version"]
    # Signing needs the ID. Firefox 140 is the first that shows what data leaves the extension: here, to the dashboard.
    changed["browser_specific_settings"] = {"gecko": {
        "id": "second-brain-clip@seunggabi.github.io", "strict_min_version": "140.0",
        "data_collection_permissions": {"required": ["browsingActivity", "websiteContent"]}}}
    return changed


def build(target):
    """Write the folder firefox and firefox.zip below target, and return both."""
    source, folder, package = ROOT / "extension", Path(target, "firefox"), Path(target, "firefox.zip")
    files = {p.name: p.read_bytes() for p in sorted(source.iterdir()) if not p.name.startswith(".")}
    chromium = json.loads(files["manifest.json"])
    files["manifest.json"] = (json.dumps(manifest(chromium), indent=2) + "\n").encode()
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as out:
        for name, data in files.items():
            folder.joinpath(name).write_bytes(data)
            out.writestr(name, data)
    return folder, package


if __name__ == "__main__":
    for made in build(sys.argv[1] if len(sys.argv) > 1 else ROOT / "dist"):
        print(made)
