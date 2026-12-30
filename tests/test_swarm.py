"""Offline CLI tests. No agents, accounts, or network connections are required."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "plugins/dynamic-swarm/skills/dynamic-swarm/scripts/swarm.py"


class SwarmCLI(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "test run.sqlite"

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(CLI), str(self.db), *args],
            cwd=self.db.parent, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=20,
        )

    def call(self, *args):
        result = self.invoke(*args)
        self.assertEqual(result.returncode, 0, f"{args}: {result.stderr}")
        return json.loads(result.stdout)

    def reject(self, *args):
        result = self.invoke(*args)
        self.assertEqual(result.returncode, 2, f"{args}: {result.stdout}")
        self.assertIn("swarm:", result.stderr)

    def init(self, host=None, **settings):
        args = ["init", "Verify a release"]
        if host is not None:
            args.extend(["--host-max-agents", str(host)])
        if settings:
            path = self.db.with_suffix(".json")
            path.write_text(json.dumps(settings), encoding="utf-8")
            args.extend(["--settings", str(path)])
        self.call(*args)

    def queue(self, job, *args):
        self.call("queue", job, f"Check {job}", "--result", "Evidence", *args)

    def wave(self, *expected):
        result = self.call("propose", "--json")
        self.assertCountEqual([item["id"] for item in result["selected"]], expected, result)
        self.assertEqual(result["n"], len(expected))
        self.assertEqual(bool(result["wave"]), bool(expected))
        return result["wave"]

    def start(self, wave, job, host=None):
        claim = self.call("claim", wave, job)
        self.call("started", job, host or f"/root/{job}")
        return claim

    def test_host_capacity_no_telemetry_and_backfill(self):
        self.init(host=4)
        for job in ["api", "docs", "tests", "lint"]:
            self.queue(job, "--complexity", "5")
        wave = self.wave("api", "docs", "tests")
        for job in ["api", "docs", "tests"]:
            self.start(wave, job)
        self.wave()
        self.call("settle", "api", "done", "API checks passed")
        self.start(self.wave("lint"), "lint")

    def test_free_slots_are_independent_of_positive_quota(self):
        self.init()
        self.call("limits", "--slots", "5", "--remaining", "1")
        for job in "abcdef":
            self.queue(job, "--complexity", "5")
        wave = self.wave(*"abcde")
        self.start(wave, "a")
        # A percentage-only refresh must not grant five additional seats.
        self.call("limits", "--remaining", "2")
        self.wave(*"bcde")

    def test_zero_blocks_even_existing_wave_until_refreshed(self):
        self.init(host=4)
        self.queue("build")
        wave = self.wave("build")
        self.call("limits", "--remaining", "0")
        self.reject("claim", wave, "build")
        self.call("limits", "--slots", "3")
        self.wave()
        self.call("limits", "--remaining", "90", "--slots", "0")
        self.wave()
        self.call("limits", "--slots", "1")
        self.start(self.wave("build"), "build")

    def test_explicit_worker_and_start_caps(self):
        self.init(host=8, max_agents=2, max_starts=2)
        self.queue("first")
        self.queue("second")
        self.queue("third")
        self.start(self.wave("first"), "first")
        self.call("settle", "first", "done", "Finished")
        self.start(self.wave("second"), "second")
        self.call("settle", "second", "done", "Finished")
        self.wave()

    def test_token_reserve_and_host_limit(self):
        self.init(host=2, max_agents=8, token_budget=3000, reserve_tokens=500)
        self.queue("oversized", "--input-tokens", "2400", "--output-tokens", "50")
        self.queue("small", "--complexity", "1")
        self.queue("next", "--complexity", "1")
        self.start(self.wave("small"), "small")
        self.call("settle", "small", "done", "Checked",
                  "--input-tokens", "10", "--output-tokens", "10")
        self.wave("next")

    def test_no_implicit_cost_or_start_cap(self):
        self.init(host=14)
        jobs = [f"check{i}" for i in range(13)]
        for job in jobs:
            self.queue(job, "--complexity", "5")
        self.wave(*jobs)

    def test_unpriced_work_stops_under_explicit_dollar_budget(self):
        self.init(host=4, usd_budget=1.0)
        self.queue("build")
        self.wave()

    def test_same_scope_cannot_run_concurrently(self):
        self.init(host=4)
        self.queue("build", "--scope", "src")
        self.queue("patch", "--scope", "src")
        self.queue("guide", "--scope", "docs")
        self.queue("validate", "--after", "build")
        wave = self.wave("build", "guide")
        self.call("claim", wave, "build")
        self.wave("guide")
        self.call("started", "build", "/root/build")
        self.call("status", "build", "waiting", "Waiting on build logs")
        self.wave("guide")
        self.call("settle", "build", "done", "Compilation passed")
        self.wave("patch", "guide", "validate")

    def test_failed_gate_holds_dependents_but_allows_independent_work(self):
        self.init(host=4)
        self.queue("unit")
        self.queue("package", "--after", "unit")
        self.queue("integrate", "--serial")
        self.start(self.wave("unit"), "unit")
        self.call("settle", "unit", "failed", "Regression detected")
        self.queue("investigate")
        self.wave("investigate")
        self.reject("finish", "done", "Cannot finish with unresolved tasks")

    def test_writer_deferral_does_not_reserve_unclaimed_scopes(self):
        self.init(host=3)
        self.queue("adapter", "--scope", "api", "--scope", "db")
        self.queue("migration", "--scope", "db", "--scope", "fixtures")
        self.queue("seed", "--scope", "fixtures")
        wave = self.wave("adapter", "seed")
        self.start(wave, "adapter")
        self.start(wave, "seed")
        self.call("settle", "adapter", "done", "Adapter built")
        self.wave()
        self.call("settle", "seed", "done", "Fixtures seeded")
        self.wave("migration")

    def test_rejected_writer_does_not_hide_cheaper_work(self):
        self.init(host=5, token_budget=7400, reserve_tokens=2400)
        for name, total, scopes in [('a', 1000, 'A'), ('b', 2000, 'A'), ('c', 3000, 'X'),
                                     ('d', 1000, 'XY'), ('e', 1000, 'Y')]:
            flags = [arg for label in scopes for arg in ('--scope', label)]
            self.queue(name, '--input-tokens', str(total - 330), '--output-tokens', '0', *flags)
        wave = self.wave('a', 'c', 'e')
        for job in 'eca':
            self.start(wave, job)
        self.wave()

    def test_legacy_pending_wave_replans_without_approval(self):
        self.init()
        for job in "abc":
            self.queue(job, "--complexity", "5")
        old = self.wave(*"abc")
        # Reproduce the pre-v2 journal, including the missing note column.
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                PRAGMA user_version = 0;
                ALTER TABLE tasks RENAME TO original;
                CREATE TABLE tasks(
                    id TEXT PRIMARY KEY, spec TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
                    reservation TEXT, wave TEXT, host TEXT, charge_tokens INTEGER,
                    charge_usd REAL, measured INTEGER
                );
                INSERT INTO tasks SELECT id, spec, state, reservation, wave, host,
                    charge_tokens, charge_usd, measured FROM original;
                DROP TABLE original;
                UPDATE waves SET state = 'proposed';
            """)
        self.reject("claim", old, "a")
        # The old 24k budget with a 2.4k reserve still permits only two of three.
        wave = self.wave("a", "b")
        self.assertEqual(self.invoke("review", wave).returncode, 0)
        self.start(wave, "a")
        self.call("settle", "a", "done", "Recovered")
        self.assertEqual(self.call("state")["tasks"][0]["note"], "Recovered")

    def test_automatic_child_and_followup(self):
        self.init(host=3)
        self.queue("parent")
        self.start(self.wave("parent"), "parent")
        self.queue("child", "--parent", "parent", "--evidence", "Found new endpoint")
        claim = self.start(self.wave("child"), "child", "/root/parent/child")
        self.assertEqual(claim["requester"], "/root/parent")
        self.queue("again", "--target", "parent", "--evidence", "New test report")
        self.call("settle", "child", "done", "Endpoint checked")
        self.wave()
        self.call("settle", "parent", "done", "Initial review complete")
        claim = self.start(self.wave("again"), "again", "/root/parent")
        self.assertEqual(claim["target_host"], "/root/parent")
        self.call("settle", "again", "done", "Report confirmed")
        self.call("finish", "done", "All checks complete")
        self.reject("propose", "--json")

    def test_replan_supersedes_and_claim_is_atomic(self):
        self.init()
        self.queue("publish")
        previous = self.wave("publish")
        current = self.wave("publish")
        self.reject("claim", previous, "publish")
        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = [pool.submit(self.invoke, "claim", current, "publish") for _ in range(2)]
        self.assertCountEqual([f.result().returncode for f in claims], [0, 2])
        self.assertEqual(self.call("state")["tasks"][0]["state"], "claimed")


if __name__ == "__main__":
    unittest.main()
