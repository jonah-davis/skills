import contextlib
import io
import json
from pathlib import Path
import py_compile
import sys
import tempfile
import unittest
from unittest.mock import patch

import hub


class HubTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.sandbox = Path(temporary.name).resolve()
        self.root = self.sandbox / "hub"
        self.plugins = self.root / "plugins"
        self.plugins.mkdir(parents=True)
        self.home = self.sandbox / "home"
        self.home.mkdir()
        self.target = self.sandbox / "custom target" / "skills"
        self.name = "sample-skill"
        self.description = "A sample skill."
        for mock in (
            patch.multiple(hub, ROOT=self.root, PLUGINS=self.plugins),
            patch.object(Path, "home", return_value=self.home),
            patch.dict(hub.os.environ, {"HERMES_HOME": str(self.home / ".hermes")}),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        self.skill = self.write_skill(hub.source(self.name))
        metadata = self.plugins / self.name / "plugin.json"
        metadata.write_bytes(hub.encode({"name": self.name, "version": "1.2.3"}))

    def tearDown(self):
        self.assertEqual(list(self.home.iterdir()), [])

    def write_skill(self, folder):
        folder.mkdir(parents=True)
        skill = folder / "SKILL.md"
        skill.write_bytes(
            f"---\nname: {folder.name}\ndescription: {self.description}\n---\nRun the sample.\n".encode()
        )
        return skill

    def run_hub(self, *args):
        output = io.StringIO()
        with patch.object(sys, "argv", ["hub.py", *map(str, args)]), contextlib.redirect_stdout(output):
            hub.main()
        return output.getvalue()

    def install(self, *args):
        return self.run_hub("install", "--target", self.target, "--only", self.name, *args)

    def test_build_and_check_cover_catalog_and_claude_manifests(self):
        with self.assertRaisesRegex(ValueError, "Stale generated files"):
            self.run_hub("check")
        self.assertFalse((self.root / "catalog.json").exists())
        self.run_hub("build")
        self.run_hub("check")

        catalog_path = self.root / "catalog.json"
        catalog = json.loads(catalog_path.read_bytes())
        row, = catalog["skills"]
        self.assertEqual(catalog["repository"], hub.REPO)
        self.assertEqual(row["path"], f"plugins/{self.name}/skills/{self.name}")
        self.assertEqual(row["version"], "1.2.3")
        marketplace_path = self.root / ".claude-plugin/marketplace.json"
        marketplace = json.loads(marketplace_path.read_bytes())
        self.assertEqual(marketplace["plugins"], [{
            "name": self.name, "source": f"./plugins/{self.name}", "description": self.description,
        }])
        manifest_path = self.plugins / self.name / ".claude-plugin/plugin.json"
        self.assertEqual(json.loads(manifest_path.read_bytes()), {
            "name": self.name, "version": "1.2.3", "description": self.description,
        })
        codex_path = self.root / ".agents/plugins/marketplace.json"
        codex = json.loads(codex_path.read_bytes())
        self.assertEqual(codex["plugins"][0]["source"], {
            "source": "local", "path": f"./plugins/{self.name}",
        })

        for path in (catalog_path, marketplace_path, manifest_path, codex_path):
            with self.subTest(path=path):
                expected = path.read_bytes()
                path.write_bytes(b"{}\n")
                with self.assertRaisesRegex(ValueError, path.name.replace(".", r"\.")):
                    self.run_hub("check")
                self.assertEqual(path.read_bytes(), b"{}\n")
                self.run_hub("build")
                self.assertEqual(path.read_bytes(), expected)

        self.skill.write_bytes(self.skill.read_bytes() + b"New instructions.\n")
        with self.assertRaisesRegex(ValueError, r"catalog\.json"):
            self.run_hub("check")
        self.run_hub("build")
        self.assertNotEqual(json.loads(catalog_path.read_bytes())["skills"][0]["sha256"], row["sha256"])

    def test_install_preview_apply_and_idempotence_at_custom_target(self):
        reference = self.skill.parent / "references" / "usage.md"
        reference.parent.mkdir()
        reference.write_bytes(b"Usage\n")
        self.run_hub("build")

        self.assertIn("would create", self.install())
        self.assertFalse(self.target.parent.exists())
        self.assertIn("created", self.install("--apply"))
        installed = self.target / self.name
        receipt = self.target / ".skill-hub" / f"{self.name}.json"
        self.assertEqual(hub.files(installed), hub.files(self.skill.parent))
        self.assertEqual(json.loads(receipt.read_bytes()), {
            "repo": hub.REPO, "sha256": hub.collect()[0]["sha256"],
        })
        with patch.object(hub, "put", side_effect=AssertionError("Unexpected package write")):
            self.assertIn("identical", self.install("--apply"))

    def test_managed_update_replaces_package_and_receipt(self):
        old_reference = self.skill.parent / "old.md"
        old_reference.write_bytes(b"Old instructions\n")
        self.run_hub("build")
        self.install("--apply")
        installed = self.target / self.name
        receipt = self.target / ".skill-hub" / f"{self.name}.json"
        old_receipt = receipt.read_bytes()

        old_reference.unlink()
        self.skill.write_bytes(self.skill.read_bytes() + b"New instructions.\n")
        self.run_hub("build")
        self.assertIn("would update", self.install())
        self.assertEqual(receipt.read_bytes(), old_receipt)
        self.assertTrue((installed / "old.md").exists())
        self.assertIn("updated", self.install("--apply"))
        self.assertEqual(hub.files(installed), hub.files(self.skill.parent))
        self.assertEqual(json.loads(receipt.read_bytes())["sha256"], hub.collect()[0]["sha256"])

    def test_update_preserves_locally_modified_package(self):
        self.run_hub("build")
        self.install("--apply")
        installed = self.target / self.name / "SKILL.md"
        receipt = self.target / ".skill-hub" / f"{self.name}.json"
        old_receipt = receipt.read_bytes()
        local_edit = installed.read_bytes() + b"Local instructions.\n"
        installed.write_bytes(local_edit)

        self.skill.write_bytes(self.skill.read_bytes() + b"Upstream instructions.\n")
        self.run_hub("build")
        with self.assertRaisesRegex(ValueError, "Conflict"):
            self.install("--apply")
        self.assertEqual(installed.read_bytes(), local_edit)
        self.assertEqual(receipt.read_bytes(), old_receipt)

    def test_failed_receipt_write_restores_managed_install(self):
        self.run_hub("build")
        self.install("--apply")
        installed = self.target / self.name
        receipt = self.target / ".skill-hub" / f"{self.name}.json"
        old_package = hub.files(installed)
        old_receipt = receipt.read_bytes()

        self.skill.write_bytes(self.skill.read_bytes() + b"New instructions.\n")
        self.run_hub("build")
        original_replace = hub.os.replace

        def fail_receipt_replace(source, destination, *args, **kwargs):
            if Path(destination) == receipt:
                raise OSError("receipt write failed")
            return original_replace(source, destination, *args, **kwargs)

        with patch.object(hub.os, "replace", side_effect=fail_receipt_replace):
            with self.assertRaisesRegex(ValueError, "receipt write failed"):
                self.install("--apply")
        self.assertEqual(hub.files(installed), old_package)
        self.assertEqual(receipt.read_bytes(), old_receipt)
        self.assertIn("updated", self.install("--apply"))

    def test_python_bytecode_cache_does_not_change_installed_package(self):
        script = self.skill.parent / "example.py"
        script.write_bytes(b"answer = 42\n")
        self.run_hub("build")
        artifact = Path(py_compile.compile(str(script), doraise=True))

        self.assertTrue(artifact.is_file())
        self.run_hub("check")
        self.install("--apply")
        self.assertEqual((self.target / self.name / script.name).read_bytes(), script.read_bytes())
        self.assertFalse((self.target / self.name / "__pycache__").exists())

    def test_add_requires_digest_for_the_current_source(self):
        self.run_hub("build")
        folder = self.sandbox / "new-skill"
        skill = self.write_skill(folder)
        script = folder / "helper.py"
        script.write_bytes(b"raise RuntimeError('Only copy this file')\n")
        destination = self.plugins / folder.name
        preview = json.loads(self.run_hub("add", folder))
        self.assertEqual(preview["name"], folder.name)
        self.assertEqual(preview["files"], ["SKILL.md", "helper.py"])
        self.assertRegex(preview["sha256"], r"^[0-9a-f]{64}$")
        self.assertFalse(destination.exists())

        skill.write_bytes(skill.read_bytes() + b"New instructions.\n")
        with self.assertRaisesRegex(ValueError, "Review digest mismatch"):
            self.run_hub("add", folder, "--reviewed-sha256", preview["sha256"])
        self.assertFalse(destination.exists())
        revised = json.loads(self.run_hub("add", folder))
        self.run_hub("add", folder, "--reviewed-sha256", revised["sha256"])
        self.assertEqual(hub.files(hub.source(folder.name)), hub.files(folder))
        self.run_hub("check")

    def test_add_rejects_secret_like_text(self):
        folder = self.sandbox / "new-skill"
        self.write_skill(folder)
        (folder / "notes.txt").write_bytes(b"example: " + b"ghp_" + b"a" * 32 + b"\n")
        with self.assertRaisesRegex(ValueError, "possible credential"):
            self.run_hub("add", folder)
        self.assertFalse((self.plugins / folder.name).exists())

    def test_reparse_point_flag_rejected(self):
        from types import SimpleNamespace
        import stat
        flagged = SimpleNamespace(st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with patch.object(Path, "is_symlink", return_value=False), patch.object(Path, "lstat", return_value=flagged):
            self.assertTrue(hub.linked(self.skill))

    def test_source_rejects_symlink(self):
        outside = self.sandbox / "outside.md"
        outside.write_bytes(b"Outside the source\n")
        try:
            (self.skill.parent / "link.md").symlink_to(outside)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Symlink creation unavailable: {exc}")
        with self.assertRaisesRegex(ValueError, "Link or reparse point"):
            self.run_hub("build")
        self.assertFalse((self.root / "catalog.json").exists())


if __name__ == "__main__":
    unittest.main()
