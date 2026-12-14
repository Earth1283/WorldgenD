from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import run_orion510_suite as suite


class SeriesTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.options = SimpleNamespace(output=Path(scratch.name), device='vda', baseline_root=None,
                                       verify_only=False, timeout=100)
        self.first = next(suite.plan())
        self.jobs = [(self.first, t) for t in list(self.first.trials())[:2]]

    def test_plan_preserves_arm_order_and_trial_identity(self):
        trials = [(b, t) for b in suite.plan() for t in b.trials()]
        self.assertEqual(len({t[0] for _, t in trials}), len(trials))
        self.assertEqual(Counter(b.stage for b, _ in trials), dict(core=68, repeat=4, revision=16, product=48,
                                                                   distance=4, admission=16, versions=16))
        self.assertEqual([t[1] for _, t in trials[:4]], ['base', 'candidate', 'candidate', 'base'])
        windows = [b.window for b, _ in trials if b.stage == 'admission']
        for i in range(4):
            self.assertEqual(sorted(windows[i::4]), [16, 24, 32, 48])

    def test_partial_trial_is_preserved_and_next_trial_runs(self):
        folder = self.options.output / 'release/raw' / self.jobs[0][1][0]
        folder.mkdir(parents=True)
        (folder / 'stdout.log').write_text('incomplete')
        events = StringIO()
        with patch.object(suite, 'run_one') as runner, patch.object(suite, 'validate'), redirect_stdout(StringIO()):
            self.assertEqual(suite.execute(self.options, self.jobs, events), 1)
        self.assertEqual((folder / 'stdout.log').read_text(), 'incomplete')
        runner.assert_called_once()
        self.assertEqual(runner.call_args.args[1], self.jobs[1][1][0])
        self.assertEqual([json.loads(line)['status'] for line in events.getvalue().splitlines() if
                          json.loads(line)['status'] in ('failed', 'completed')], ['failed', 'completed'])

    def test_reuse_requires_consistent_source_settings_and_results(self):
        trial = self.jobs[0][1]
        args = suite.settings(self.options, self.first)
        folder = args.output / trial[0]
        folder.mkdir(parents=True)
        meta = folder / 'row.json'
        row = dict(build='release', finding='#92', tile=5, mode='ab', seed=69, dimension='overworld',
                   version='26.3', heap='16g', workers=7, window=32, label=trial[0], arm='base',
                   scheduler='orion5.9', flags='', chunks=6400, source_sha256='test', device='vda')
        with patch.object(suite, 'run_one') as runner, patch.object(suite, 'audit_result') as audit:
            meta.write_text(json.dumps(row))
            self.assertEqual(suite.run_trial(self.options, self.first, trial, {suite.ROOT: 'test'}), 'reused')
            audit.assert_called_once()
            for field in ('flags', 'source_sha256', 'window', 'device'):
                meta.write_text(json.dumps(dict(row, **{field: 'mismatch'})))
                with self.assertRaisesRegex(RuntimeError, field):
                    suite.run_trial(self.options, self.first, trial, {suite.ROOT: 'test'})
            runner.assert_not_called()

    def test_verify_only_never_launches_a_missing_trial(self):
        self.options.verify_only = True
        with patch.object(suite, 'run_one') as runner, redirect_stdout(StringIO()):
            self.assertEqual(suite.execute(self.options, self.jobs, StringIO()), 1)
            runner.assert_not_called()

    def test_distance_checks_all_four_smaller_drains_and_disk_headroom(self):
        prior = dict(persisted=256000, disk_sectors=1_000_000)
        usage = SimpleNamespace(free=3_000_000_000)
        with patch.object(suite, 'validate', return_value=prior) as read, patch.object(suite.shutil, 'disk_usage', return_value=usage):
            suite.distance_check(self.options, 'test')
            self.assertEqual(read.call_count, 4)
            usage.free = 100
            with self.assertRaisesRegex(RuntimeError, 'room'):
                suite.distance_check(self.options, 'test')
            prior['persisted'] -= 1
            with self.assertRaisesRegex(RuntimeError, 'drain'):
                suite.distance_check(self.options, 'test')


if __name__ == '__main__':
    unittest.main()
