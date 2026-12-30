"""Exercise the offline panel helper using invented data only."""

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1] / "plugins/screen-cv/skills/screen-cv"
SCRIPT = SKILL / "scripts/panel.py"
spec = importlib.util.spec_from_file_location("panel", SCRIPT)
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)


class PanelTests(unittest.TestCase):
    def setUp(self):
        guide = (SKILL / "references/panel-tools.md").read_text(encoding="utf-8")
        self.manifest, self.example = map(json.loads, re.findall(r"```json\n(.*?)\n```", guide, re.S))
        self.tickets = panel.prepare(self.manifest)["tickets"]

    def ballot(self, ticket, vote="ADVANCE"):
        return dict(self.example[0], ticket=ticket["ticket"], vote=vote)

    def test_counterbalance(self):
        for count in (1, 2, 9, 10):
            reviewers = [f"r{i}" for i in range(count)]
            orders = panel.assignments("abc", reviewers)
            self.assertEqual(orders, panel.assignments("abc", reviewers[::-1]))
            values = list(orders.values())
            self.assertLessEqual(abs(values.count("AB") - values.count("BA")), 1)
        with self.assertRaisesRegex(ValueError, "duplicate reviewer"):
            panel.assignments("abc", ["r1", "R1"])

    def test_documented_example_and_unavailability(self):
        rows = [self.ballot(self.tickets[0]), dict(self.example[1], ticket=self.tickets[2]["ticket"])]
        report = panel.summarize(self.manifest, rows)
        totals = list(report["arms"].values())
        self.assertEqual(sum(a["missing"] for a in totals), 2)
        self.assertEqual(sum(a["unavailable"] for a in totals), 1)
        self.assertEqual(sum(a["decline"] for a in totals), 0)
        self.assertEqual(report["paired_A_to_B"]["all"]["incomplete"], 2)

    def test_flip_direction_and_order(self):
        rows = [self.ballot(t, "ADVANCE" if t["slot"] == 2 else "DECLINE") for t in self.tickets]
        report = panel.summarize(self.manifest, rows[::-1])
        groups = report["paired_A_to_B"]
        self.assertEqual(groups["AB"]["decline_to_advance"], 1)
        self.assertEqual(groups["BA"]["advance_to_decline"], 1)
        self.assertEqual(groups["all"]["complete"], 2)
        self.assertTrue(report["arms"]["A"]["tied"])
        self.assertEqual(report["arms"]["B"]["decision"], "DECLINE")
        self.assertEqual(report["arms"]["A"]["minimum_completed_vote_switches_to_reverse"], 1)
        same = panel.summarize(self.manifest, [self.ballot(t) for t in self.tickets])
        self.assertEqual(same["paired_A_to_B"]["all"]["advance_to_advance"], 2)

    def test_single_missing_and_tie_sensitivity(self):
        self.manifest.update(phase="screen", arms={"A": "a" * 64}, reviewers=["r1", "r2", "r3", "r4"])
        tickets = panel.prepare(self.manifest)["tickets"]
        rows = [self.ballot(tickets[0]), self.ballot(tickets[1], "DECLINE"),
                dict(self.example[1], ticket=tickets[2]["ticket"])]
        rep = panel.summarize(self.manifest, rows)
        self.assertNotIn("paired_A_to_B", rep)
        arm = rep["arms"]["A"]
        self.assertEqual((arm["planned"], arm["completed"], arm["missing"], arm["unavailable"]), (4, 2, 1, 1))
        self.assertEqual(arm["outcomes_if_all_missing_vote"], ["ADVANCE", "DECLINE"])
        self.assertEqual(arm["minimum_completed_vote_switches_to_reverse"], 1)
        rows.append(self.ballot(tickets[3], "ADVANCE"))
        arm = panel.summarize(self.manifest, rows)["arms"]["A"]
        self.assertEqual(arm["outcomes_if_all_missing_vote"], ["ADVANCE"])
        self.assertEqual(arm["outcomes_if_all_nonvoters_vote"], ["ADVANCE", "DECLINE"])
        empty = panel.summarize(self.manifest, [])["arms"]["A"]
        self.assertEqual(empty["decision"], "UNASSESSABLE")
        self.assertIsNone(empty["minimum_completed_vote_switches_to_reverse"])

    def test_sensitivity_against_enumeration(self):
        from collections import Counter
        for completed in range(1, 12):
            for yes in range(completed + 1):
                counts = Counter(ADVANCE=yes, DECLINE=completed - yes, missing=3)
                arm = panel.summarize_arm(counts)
                switches = [abs(v - yes) for v in range(completed + 1)
                            if panel.outcome(v, completed) != arm["decision"]]
                self.assertEqual(arm["minimum_completed_vote_switches_to_reverse"], min(switches))
                possible = {panel.outcome(yes + n, completed + 3) for n in range(4)}
                self.assertEqual(set(arm["outcomes_if_all_missing_vote"]), possible)

    def test_reject_invalid_returns_and_scope(self):
        original = self.ballot(self.tickets[0])
        bad = [dict(original, arm="A"), dict(original, blinded=False), dict(original, vote="maybe"),
               dict(original, cv_evidence=" "), dict(original, job_evidence=None), dict(original, rationale=""),
               dict(original, counterargument=""), dict(original, ticket="wrong"),
               dict(self.example[1], vote="DECLINE"), self.ballot(self.tickets[1])]
        for row in bad:
            with self.subTest(row=row), self.assertRaises(ValueError):
                panel.summarize(self.manifest, [row])
        with self.assertRaisesRegex(ValueError, "duplicate ballot"):
            panel.summarize(self.manifest, [original, original])
        for field, value in (("role", "other"), ("run", "other"), ("seed", "other"), ("posting", "a"*64),
                             ("arms", {"A": "b"*64, "B": "c"*64}), ("rubric", "c"*64)):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "unrecognized ticket"):
                panel.summarize(dict(self.manifest, **{field: value}), [original])
        manifest = copy.deepcopy(self.manifest)
        manifest["arms"]["B"] = manifest["arms"]["A"]
        with self.assertRaisesRegex(ValueError, "distinct hashes"):
            panel.prepare(manifest)

    def test_cli_exact_bytes_and_validation_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test input.json"
            path.write_bytes(b'{"run": 0, "run": 1}\r\n')
            def cli(*args):
                return subprocess.run([sys.executable, "-B", str(SCRIPT), *map(str, args)],
                                      capture_output=True, text=True, check=False, timeout=15)
            result = cli("hash", path)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout)[0]["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            result = cli("prepare", path)
            self.assertEqual(result.returncode, 2)
            self.assertIn("duplicate JSON key", result.stderr)
            self.assertEqual(result.stdout, "")
            path.write_text(json.dumps(self.manifest), encoding="utf-8")
            self.assertEqual(json.loads(cli("prepare", path).stdout)["tickets"], self.tickets)
            ballots = Path(tmp) / "ballots.json"
            ballots.write_text("[]", encoding="utf-8")
            self.assertEqual(json.loads(cli("summarize", path, ballots).stdout)["arms"]["A"]["missing"], 2)


if __name__ == "__main__":
    unittest.main()
