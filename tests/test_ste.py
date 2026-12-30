import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = (Path(__file__).resolve().parents[1] / "plugins/asd-ste100-writing"
          / "skills/asd-ste100-writing/scripts/ste_check.py")


class SteTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        (self.directory / "dictionary-approved.md").write_text(
            "ZORB (n) = fixture\nTWO BLOBS = fixture\n", encoding="utf-8")
        (self.directory / "dictionary-unapproved.md").write_text(
            "zorb (v) -> fixture\nsplog (v) -> fixture\n", encoding="utf-8")

    def invoke(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), str(self.directory), *args],
                              capture_output=True, text=True)

    def test_lookup(self):
        run = self.invoke("lookup", "two blobs", "missing")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("TWO BLOBS = fixture", run.stdout)
        self.assertIn("No matching entry", run.stdout)

    def test_check(self):
        path = self.directory / "draft.md"
        path.write_text("Zorb two blobs. Splog red orb. " + " ".join(["zorb"] * 16),
                        encoding="utf-8")
        run = self.invoke("check", str(path), "--tn", "red orb")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("splog x1", run.stdout)
        self.assertIn("  red orb\n", run.stdout)
        self.assertIn("zorb (v) ->", run.stdout)
        self.assertIn("16 words", run.stdout)
        self.assertNotIn("blobs x1", run.stdout)

    def test_invalid_list(self):
        (self.directory / "dictionary-approved.md").write_text("# empty", encoding="utf-8")
        run = self.invoke("lookup", "zorb")
        self.assertEqual(run.returncode, 2)
        self.assertIn("No recognizable approved entries", run.stderr)
