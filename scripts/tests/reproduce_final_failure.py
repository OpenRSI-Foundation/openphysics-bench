"""Offline reproduction using the repository's own artifact writer; no agents/API/Docker.

Run from the repository root:
  uv run --no-project --python 3.12 --with 'pydantic>=2.11.7,<3' python scripts/tests/reproduce_final_failure.py --expect-fixed
"""
import argparse
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "RSI-Harness/src"), str(ROOT / "RSI-Harness")]

from rsi_harness.models import RunStatus, SubmissionReport, SubmissionStatus
from rsi_harness.runtime.artifacts import RunArtifactWriter
from tests.factories import make_run_plan

lb = None


def exercise(base, failure_status):
    plan = make_run_plan(base)
    plan = plan.model_copy(update={"task": plan.task.model_copy(update={
        "task_id": "kissing-numbers",
        "verifier": plan.task.verifier.model_copy(update={"max_submissions": 1}),
        "agent": plan.task.agent.model_copy(update={"model": "offline-fixture"}),
    })})
    writer = RunArtifactWriter(plan, run_id="offline-resume")
    writer.start()
    # A harness-requested final round can be resumed; an agent-requested one cannot.
    # See tests/runtime/test_resume.py:test_a_final_judge_run_resumes_when_the_agent_saw_no_judged_result.
    writer.record_final_round("agent-1", "harness")
    writer.record_submission(SubmissionReport(
        round_id="agent-1", status=SubmissionStatus.COMPLETED,
        score=20.0, rewards={"valid": 1.0, "milestone": 2.0, "reward": 20.0},
    ))
    writer.finalize(status=RunStatus.COMPLETED)
    writer.reopen(attempt=2)
    writer.record_final_round("agent-2", "harness")
    writer.record_submission(SubmissionReport(
        round_id="agent-2", status=failure_status,
        score=None, rewards={}, error="offline fixture: final submission has no reward",
        timed_out=failure_status == SubmissionStatus.VERIFIER_TIMEOUT,
    ))
    writer.finalize(status=RunStatus.NO_VALID_SUBMISSION, attempts=2)
    final = json.loads((writer.root / "final_result.json").read_text())
    args = argparse.Namespace(paths=[str(writer.root)], task=None, label=None,
                              round="last", site_runs=None)
    runs, skipped = lb.collect(args, {"kissing-numbers"})
    points = runs[0][3]
    result = {
        "final_submission_status": failure_status.value,
        "harness_status": final["status"],
        "harness_best_round": final["best_round"],
        "harness_best_score": final["best_score"],
        "expected_points": 0,
        "actual_leaderboard_points": points,
        "chosen_round": runs[0][5],
        "bug_reproduced": points != 0,
    }
    assert final["status"] == "no_valid_submission"
    assert final["best_score"] is None and final["best_round"] is None
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--expect-fixed", action="store_true")
    parser.add_argument("--scorer", type=Path, default=ROOT / "scripts/leaderboard_points.py")
    args = parser.parse_args()
    global lb
    spec = importlib.util.spec_from_file_location("leaderboard_points", args.scorer)
    lb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lb)
    with tempfile.TemporaryDirectory(prefix="openphysics-offline-audit-") as td:
        results = [exercise(Path(td) / status.value, status) for status in [
            SubmissionStatus.VERIFIER_ERROR,
            SubmissionStatus.VERIFIER_TIMEOUT,
            SubmissionStatus.SUBMISSION_ERROR,
        ]]
    print(json.dumps(results, indent=2))
    if args.expect_fixed:
        assert all(not r["bug_reproduced"] for r in results), "fix did not hold"
    else:
        assert all(r["bug_reproduced"] for r in results), "upstream behavior has changed"


if __name__ == "__main__":
    main()
