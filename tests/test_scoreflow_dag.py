from __future__ import annotations

import unittest

from scoreflow.pipeline.dag import StageSpec, StageStatus, TASKS, run_pipeline, validate_dag


class ScoreFlowDAGTests(unittest.TestCase):
    def test_declared_19_stage_graph_is_acyclic(self):
        levels = validate_dag()
        self.assertEqual(sum(len(level) for level in levels), 19)

    def test_text_and_chord_recognition_are_independent_of_omr(self):
        specs = {item.name: item for item in TASKS}
        self.assertEqual(specs["lyrics_ocr"].dependencies, ("source_preprocess",))
        self.assertEqual(specs["chord_ocr"].dependencies, ("source_preprocess",))
        self.assertNotIn("omr", specs["lyrics_ocr"].dependencies)
        self.assertNotIn("omr", specs["chord_ocr"].dependencies)
        self.assertIn("reconciliation", specs)
        self.assertEqual(
            set(specs["reconciliation"].dependencies),
            {
                "omr_rest_reconciliation",
                "section_lyric_normalization",
                "source_metadata_apply",
                "typography_resolution",
            },
        )

    def test_lyric_and_chord_workers_still_run_when_omr_worker_is_missing(self):
        observed = []

        def source(_ctx):
            return {"status": "PASS", "page_count": 1}

        def lyric(ctx):
            observed.append(("lyrics", tuple(ctx.dependencies)))
            return {"status": "REVIEW", "span_count": 2}

        def chord(ctx):
            observed.append(("chords", tuple(ctx.dependencies)))
            return {"status": "REVIEW", "span_count": 1}

        result = run_pipeline(
            {
                "source_preprocess": source,
                "lyrics_ocr": lyric,
                "chord_ocr": chord,
            }
        )
        states = {item.stage_name: item.status for item in result.stages}
        self.assertEqual(states["omr"], StageStatus.SKIPPED)
        self.assertEqual(states["lyrics_ocr"], StageStatus.REVIEW)
        self.assertEqual(states["chord_ocr"], StageStatus.REVIEW)
        self.assertEqual(
            set(observed),
            {
                ("lyrics", ("source_preprocess",)),
                ("chords", ("source_preprocess",)),
            },
        )
        self.assertEqual(result.status, "REVIEW")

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
