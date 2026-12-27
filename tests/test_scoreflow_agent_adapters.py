import tempfile
import unittest
from pathlib import Path

from scoreflow_agents import AgentContext
from scoreflow_agents.adapters import build_runtime_handlers
from scoreflow_agents.pipeline import SCORE_FLOW_TASKS, build_scoreflow_orchestrator


class RuntimeAdapterTests(unittest.TestCase):
    def test_factory_exposes_exactly_the_declared_pipeline_stages(self):
        handlers = build_runtime_handlers(omr_runner=lambda *args, **kwargs: {})
        self.assertEqual(set(handlers), set(SCORE_FLOW_TASKS))
        orchestrator = build_scoreflow_orchestrator(handlers)
        self.assertEqual(set(orchestrator.tasks), set(SCORE_FLOW_TASKS))

    def test_factory_does_not_require_omr_until_an_omr_stage_runs(self):
        handlers = build_runtime_handlers(omr_runner=None)
        self.assertTrue(callable(handlers["omr"]))

    def test_runtime_inputs_are_explicit(self):
        handlers = build_runtime_handlers(omr_runner=lambda *args, **kwargs: {})
        self.assertTrue(callable(handlers["layout"]))
        self.assertTrue(callable(handlers["independent_validator"]))

    def test_musicxml_input_skips_image_omr_stages_without_importing_streamlit(self):
        handlers = build_runtime_handlers(omr_runner=None)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.musicxml"
            source.write_text(
                '<?xml version="1.0"?><score-partwise version="4.0"/>',
                encoding="utf-8",
            )
            config = {"scoreflow": {
                "source_paths": [str(source)],
                "workdir": directory,
                "input_kind": "musicxml",
            }}
            context = AgentContext(
                run_id="adapter-test", task_name="source_metadata",
                inputs=config, dependencies={},
            )
            self.assertEqual(handlers["source_metadata"](context)["status"], "SKIPPED")
            self.assertEqual(handlers["source_preprocess"](context)["status"], "SKIPPED")
            omr_result = handlers["omr"](context)
            self.assertEqual(omr_result["status"], "SKIPPED")
            self.assertTrue(Path(omr_result["artifacts"]["musicxml"]).is_file())
            lyrics_context = AgentContext(
                run_id="adapter-test", task_name="lyrics_ocr",
                inputs=config, dependencies={"omr": omr_result},
            )
            lyrics_result = handlers["lyrics_ocr"](lyrics_context)
            self.assertEqual(lyrics_result["status"], "SKIPPED")
            rest_context = AgentContext(
                run_id="adapter-test", task_name="omr_rest_reconciliation",
                inputs=config,
                dependencies={"lyrics_ocr": lyrics_result, "omr": omr_result},
            )
            self.assertEqual(
                handlers["omr_rest_reconciliation"](rest_context)["status"],
                "SKIPPED",
            )

    def test_mxl_is_rejected_even_when_input_kind_says_musicxml(self):
        handlers = build_runtime_handlers(omr_runner=None)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.mxl"
            source.write_bytes(b"PK\\x03\\x04")
            context = AgentContext(
                run_id="adapter-test", task_name="source_metadata",
                inputs={"scoreflow": {
                    "source_paths": [str(source)],
                    "workdir": directory,
                    "input_kind": "musicxml",
                }},
                dependencies={},
            )
            with self.assertRaisesRegex(ValueError, "Compressed .mxl"):
                handlers["source_metadata"](context)


if __name__ == "__main__":
    unittest.main()
