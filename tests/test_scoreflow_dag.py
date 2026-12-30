from __future__ import annotations

import unittest

from scoreflow.pipeline.dag import StageSpec, StageStatus, TASKS, run_pipeline, validate_dag


class ScoreFlowDAGTests(unittest.TestCase):
    def test_declared_18_stage_graph_is_acyclic(self):
        levels = validate_dag()
        self.assertEqual(sum(len(level) for level in levels), 18)

    def test_missing_worker_is_skipped_and_dependents_blocked(self):
        tasks = (
            StageSpec("source", (), "source"),
            StageSpec("omr", ("source",), "omr"),
            StageSpec("qa", ("omr",), "qa"),
        )
        result = run_pipeline(
            {"source": lambda ctx: {"status": "PASS", "value": 1}},
            tasks=tasks,
        )
        self.assertEqual(result.status, "REVIEW")
        states = {item.stage_name: item.status for item in result.stages}
        self.assertEqual(states["source"], StageStatus.PASS)
        self.assertEqual(states["omr"], StageStatus.SKIPPED)
        self.assertEqual(states["qa"], StageStatus.BLOCKED)

    def test_review_is_not_promoted_to_pass(self):
        tasks = (StageSpec("review", (), "review"),)
        result = run_pipeline(
            {"review": lambda ctx: {"status": "REVIEW", "reason": "human check"}},
            tasks=tasks,
        )
        self.assertEqual(result.status, "REVIEW")
        self.assertEqual(result.stages[0].status, StageStatus.REVIEW)

    def test_cycle_is_rejected(self):
        tasks = (StageSpec("a", ("b",), "a"), StageSpec("b", ("a",), "b"))
        with self.assertRaises(ValueError):
            validate_dag(tasks)


if __name__ == "__main__":
    unittest.main()
