"""Notes are matched with the versions that the manifests declare."""
import json

import brain
import manifests
from tests.test_hook import HookTest


class VersionsTest(HookTest):
    def module(self, path, react, locked=None):
        folder = self.project / path
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "package.json").write_text(json.dumps(dict(dependencies={"react": react}, scripts=dict(postinstall="touch ran"))))
        if locked:
            (folder / "package-lock.json").write_text(json.dumps(dict(packages={"node_modules/react": dict(version=locked)})))

    def setUp(self):
        super().setUp()
        self.module("apps/web", "^18.0.0", "18.2.0")
        self.module("apps/old", "^17.0.0")
        self.old = brain.remember("react: render with ReactDOM.render", project="acme", tags=["version:react@17"])["id"]
        self.plain = brain.remember("react needs a key in lists", project="acme")["id"]

    def notes(self):
        return {n["id"]: n for n in manifests.command(str(self.project))["notes"]}

    def verdicts(self):
        return {m["module"]: (m["verdict"], m["locked"]) for m in self.notes()[self.old]["modules"]}

    def test_two_versions_a_missing_lock_and_a_change(self):
        self.assertEqual(self.verdicts(), {"apps/web": ("differs", "18.2.0"), "apps/old": ("fits", None)})
        self.assertIn("apps/web", self.notes()[self.old]["warning"])
        self.assertIn("version:react@NUMBER", self.notes()[self.plain]["suggestion"])
        self.module("apps/web", "^17.0.0", "17.0.2")
        self.assertNotIn("warning", self.notes()[self.old])
        self.assertFalse(list(self.project.rglob("ran")))

    def test_a_token_in_a_url_is_dropped_before_the_cut(self):
        token = "ghp_" + "a1B2" * 20
        self.module("apps/web", f"git+https://user:{token}@host.example/react.git")
        said = str(manifests.command(str(self.project)))
        self.assertIn("git+https://host.example", said)
        self.assertNotIn("ghp_", said)

    def test_correct_and_disable(self):
        brain.update(self.plain, tags=["version:none"])
        self.assertNotIn(self.plain, self.notes())

    def test_links_and_left_out_folders_are_not_read(self):
        outside = self.home / "outside"
        outside.mkdir()
        (outside / "package.json").write_text(json.dumps(dict(dependencies={"react": "1.0.0"})))
        (self.project / "linked").symlink_to(outside)
        self.config(json.dumps(dict(exclude=[str(self.project / "apps" / "web")])))
        self.assertEqual(set(self.verdicts()), {"apps/old"})
        (self.project / "package.json").symlink_to(outside / "package.json")
        with self.assertRaisesRegex(ValueError, "link"):
            manifests.command(str(self.project))

    def test_a_damaged_manifest_stops(self):
        (self.project / "pyproject.toml").write_text("[broken")
        with self.assertRaisesRegex(ValueError, "cannot be read"):
            manifests.command(str(self.project))
