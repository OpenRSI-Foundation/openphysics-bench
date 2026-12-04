"""Regression tests for run-status handling, using only the standard library.

Run: python3 -m unittest discover -s scripts/tests -v
"""
import argparse
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "leaderboard_points.py"
spec = importlib.util.spec_from_file_location("leaderboard_points", SCRIPT)
leaderboard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(leaderboard)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


class RunStatusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.task = Path(self.temp.name) / "run-1" / "kissing-numbers"

    def final(self, status, best_round=None):
        write_json(self.task / "final_result.json", {
            "status": status, "best_round": best_round, "model": "test-model",
        })

    def completed(self, number, points):
        write_json(self.task / f"submissions/agent-{number}/report.json", {
            "status": "completed", "submitted_at": number,
            "metrics": {"reward": points, "valid": 1, "milestone": 2},
        })

    def collect(self, which="last"):
        args = argparse.Namespace(paths=[str(self.task)], round=which,
                                  task=None, label=None, site_runs=None)
        return leaderboard.collect(args, {"kissing-numbers"})

    def test_final_failure_does_not_reuse_an_earlier_score(self):
        self.completed(1, 20)
        self.final("no_valid_submission")
        for status in ("verifier_error", "verifier_timeout", "submission_error"):
            with self.subTest(status=status):
                write_json(self.task / "submissions/agent-2/report.json", {
                    "status": status, "submitted_at": 2, "metrics": {},
                })
                runs, skipped = self.collect()
                self.assertEqual(runs[0][3], 0)
                self.assertEqual(skipped, [])

    def test_no_valid_verdict_overrides_stale_best_round(self):
        self.completed(1, 20)
        self.final("no_valid_submission", "agent-1")
        for which in ("last", "best"):
            with self.subTest(which=which):
                self.assertEqual(self.collect(which)[0][0][3], 0)

    def test_no_valid_verdict_overrides_reward_file_fallback(self):
        self.final("no_valid_submission")
        write_json(self.task / "verifier/agent-1/reward.json", {
            "reward": 20, "valid": 1, "milestone": 2,
        })
        self.assertEqual(self.collect()[0][0][3], 0)

    def test_no_valid_run_without_round_files_counts_as_zero(self):
        self.final("no_valid_submission")
        runs, skipped = self.collect()
        self.assertEqual(runs[0][3], 0)
        self.assertEqual(skipped, [])

    def test_completed_run_keeps_last_and_best_selection(self):
        self.completed(1, 20)
        self.completed(2, 10)
        self.final("completed", "agent-1")
        self.assertEqual(self.collect("last")[0][0][3], 10)
        self.assertEqual(self.collect("best")[0][0][3], 20)

    def test_failed_and_cancelled_runs_stay_excluded(self):
        self.completed(1, 20)
        for status in ("failed", "cancelled"):
            with self.subTest(status=status):
                self.final(status, "agent-1")
                runs, skipped = self.collect()
                self.assertEqual(runs, [])
                self.assertEqual(len(skipped), 1)


if __name__ == "__main__":
    unittest.main()
