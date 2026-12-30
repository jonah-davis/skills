"""Exercise the real parser and transaction boundaries with one ledger per test."""

from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / 'plugins/dynamic-swarm/skills/dynamic-swarm/scripts'
with patch.object(sys, 'path', [str(SCRIPTS), *sys.path]):
    import swarm


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / 'run.db'
        self.call('init', 'Check release')

    def call(self, *args, error=None):
        out, err = StringIO(), StringIO()
        with patch.object(sys, 'argv', ['swarm.py', str(self.db), *args]), \
                redirect_stdout(out), redirect_stderr(err):
            code = swarm.main()
        if error is not None:
            self.assertEqual(code, 2, args)
            self.assertIn(error, err.getvalue())
        else:
            self.assertEqual(code, 0, err.getvalue())
            return json.loads(out.getvalue())

    def settings(self, **config):
        path = self.db.with_suffix('.json')
        path.write_text(json.dumps(config), encoding='utf8')
        self.call('configure', str(path))

    def queue(self, key, *args):
        self.call('queue', key, 'Check ' + key, '--result', 'Evidence', *args)

    def propose(self, *expected):
        result = self.call('propose', '--json')
        self.assertCountEqual([r['id'] for r in result['selected']], expected)
        return result

    def test_build_test_release_gates_and_verified_recovery(self):
        self.queue('build')
        self.queue('tests', '--after', 'build')
        self.queue('release', '--after', 'tests')
        self.call('resolve', 'tests', 'done', 'Too early', error='Requires completed tasks')
        self.propose('build')
        self.call('resolve', 'build', 'failed', 'Compiler error')
        self.call('resolve', 'tests', 'done', 'Still too early', error='Requires completed tasks')
        self.propose()
        self.queue('retry')
        self.call('resolve', 'retry', 'done', 'Compiler exit 0')
        self.propose()
        self.call('recover', 'build', 'retry', '   ', error='nonempty')
        self.call('recover', 'build', 'retry', 'Fixed syntax error')
        self.propose('tests')
        self.call('resolve', 'tests', 'done', 'Unit tests passed')
        self.propose('release')
        self.call('resolve', 'release', 'done', 'Artifacts verified')
        self.call('finish', 'done', 'Verified revision')
        state = self.call('state')
        self.assertEqual(state['result'], 'Verified revision')
        build = state['tasks'][0]
        self.assertEqual(build['state'], 'failed')
        self.assertEqual(build['note'], 'Compiler error')
        self.assertEqual(build['recovery']['replacement'], 'retry')

    def test_no_silent_success_or_reused_replacement(self):
        self.queue('old')
        self.call('resolve', 'old', 'done', 'Previous test')
        for outcome in ('blocked', 'cancelled', 'failed'):
            self.queue(outcome)
            self.call('resolve', outcome, outcome, 'Unsuccessful')
            self.call('finish', 'done', 'Incomplete', error=outcome)
        self.call('recover', 'failed', 'failed', 'Circular', error='successful replacement')
        self.call('recover', 'failed', 'old', 'Stale', error='after the unsuccessful attempt')
        self.queue('retry')
        self.call('resolve', 'retry', 'done', 'Verified retry')
        self.call('recover', 'failed', 'retry', 'New evidence')
        self.call('recover', 'blocked', 'retry', 'Same evidence', error='already covers')
        self.call('finish', 'failed', 'Work remains')

    def test_recovery_cannot_bypass_original_dependencies_or_write_scope(self):
        self.queue('gate')
        self.queue('build', '--after', 'gate', '--scope', 'src')
        self.call('resolve', 'build', 'blocked', 'Gate pending')
        self.queue('early', '--scope', 'src')
        self.call('resolve', 'early', 'done', 'Too early')
        self.call('recover', 'build', 'early', 'Bypass', error='Requires completed tasks')
        self.call('resolve', 'gate', 'done', 'Ready')
        self.call('recover', 'build', 'early', 'Bypass', error='original dependencies')
        self.queue('unscoped')
        self.call('resolve', 'unscoped', 'done', 'No scope')
        self.call('recover', 'build', 'unscoped', 'Bypass', error='original write scopes')

    def test_uncertain_dispatch_holds_scope_and_cost_but_allows_independent_work(self):
        self.settings(input_usd_per_million=1, output_usd_per_million=2)
        self.queue('build', '--scope', 'src')
        self.queue('local', '--serial', '--scope', 'src')
        self.queue('docs')
        wave = self.propose('build', 'docs')['wave']
        claim = self.call('claim', wave, 'build')
        self.call('claim', wave, 'build', error='Already claimed')
        self.call('queue', 'alias', 'Check build', '--scope', 'src', '--result', 'Evidence',
                  error='already pending')
        self.assertEqual(self.propose('docs')['pending_dispatch'], ['build'])
        state = self.call('state')
        self.assertEqual(state['pending_dispatch'], ['build'])
        self.assertEqual(state['tasks'][0]['reservation'], claim['reservation'])
        self.assertEqual(state['usage']['reserved_usd'], claim['reservation']['usd'])
        self.assertEqual(state['usage']['admissions'], 1)
        self.assertEqual(state['usage']['confirmed_turns'], 0)
        for action in [None, ('started', 'build', '/root/build'), ('status', 'build', 'waiting', 'Logs')]:
            if action:
                self.call(*action)
            self.call('resolve', 'local', 'done', 'Conflict', error='Write scope')
        self.call('settle', 'build', 'done', 'Checked', '--input-tokens', '100', '--output-tokens', '25')
        self.call('resolve', 'local', 'done', 'Clear')
        state = self.call('state')
        self.assertEqual(state['pending_dispatch'], [])
        self.assertEqual(state['usage']['reserved_usd'], 0)
        self.assertEqual(state['usage']['confirmed_turns'], 1)
        self.assertEqual(state['tasks'][0]['charge_tokens'], 125)
        self.assertEqual(state['usage']['worker_estimated_usd'], 0.00015)

    def test_unstarted_requires_reconciliation(self):
        self.queue('worker')
        self.call('claim', self.propose('worker')['wave'], 'worker')
        self.call('unstarted', 'worker', 'Host rejected')
        self.call('started', 'worker', '/root/worker', error='claimed')
        self.call('finish', 'done', 'Incomplete', error='worker')
        self.assertEqual(self.call('state')['tasks'][0]['charge_tokens'], 0)

    def test_slot_update_cannot_refresh_quota_and_vice_versa(self):
        old = '2001-01-01T00:00:00+00:00'
        with patch.object(swarm, 'now', return_value=old):
            self.call('limits', '--remaining', '10')
        usage = self.call('limits', '--slots', '2')['usage']
        self.assertEqual(usage['as_of'], old)
        self.assertEqual(self.propose()['limits']['usage_state'], 'stale')
        update = self.call('limits', '--remaining', '40')['usage']
        self.assertEqual(update['slots_as_of'], usage['slots_as_of'])
        self.assertEqual(self.propose()['limits']['usage_state'], 'fresh')

    def test_late_dollar_budget_needs_cumulative_usage(self):
        self.call('root-usage', '10', '--usd', '0.01')
        self.assertIsNone(self.call('root-usage', '20')['root_usd'])
        self.settings(usd_budget=1, input_usd_per_million=1, output_usd_per_million=2)
        self.queue('build')
        self.assertIn('root-usage', self.propose()['deferred']['build'])
        self.assertIsNone(self.call('state')['usage']['coordinator_reported_usd'])
        self.call('root-usage', '20', '--usd', '0', error='cumulative')
        self.call('root-usage', '20', '--usd', '0.02')
        self.propose('build')

    def test_v2_migration_does_not_assume_old_usage_is_free(self):
        self.queue('check')
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                PRAGMA user_version=2;
                ALTER TABLE run RENAME TO old_run;
                CREATE TABLE run AS SELECT goal, config, finished, 100 AS root_tokens,
                    0.0 AS root_usd FROM old_run;
                DROP TABLE old_run;
            """)
        self.settings(usd_budget=1, input_usd_per_million=1, output_usd_per_million=2)
        self.assertIn('root-usage', self.propose()['deferred']['check'])
        self.call('root-usage', '100', '--usd', '0.01')
        self.propose('check')

    def test_invalid_init_can_retry_same_path(self):
        self.db = self.db.with_name('retry.db')
        self.call('init', 'Test', '--host-max-agents', '0', error='host_max_agents')
        self.assertFalse(self.db.exists())
        self.call('init', 'Test', '--host-max-agents', '3')
        self.assertEqual(self.call('state')['goal'], 'Test')

    def test_repriced_wave_needs_a_new_claim_even_if_total_unchanged(self):
        self.settings(input_usd_per_million=1, output_usd_per_million=2)
        self.queue('check', '--input-tokens', '50', '--output-tokens', '220')
        wave = self.propose('check')['wave']
        self.settings(input_usd_per_million=2, output_usd_per_million=1)
        self.call('claim', wave, 'check', error='Admission changed')
        self.call('claim', self.propose('check')['wave'], 'check')
        self.assertEqual(self.call('state')['usage']['admissions'], 1)


if __name__ == '__main__':
    unittest.main()
