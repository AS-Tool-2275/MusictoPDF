"""Regression checks for the opt-in Multi-Agent DAG Streamlit route."""
import unittest
from pathlib import Path

from scoreflow_agents.pipeline import FINAL_TASK, SCORE_FLOW_TASKS, TASK_DEPENDENCIES, _validate_terminal_connectivity


ROOT = Path(__file__).resolve().parents[1]


class ScoreFlowAgentUiWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "scoreflow_ui.py").read_text(encoding="utf-8")

    def test_declared_pipeline_has_all_eighteen_stages_connected_to_release_gate(self):
        self.assertEqual(len(SCORE_FLOW_TASKS), 18)
        self.assertIn("independent_validator", SCORE_FLOW_TASKS)
        self.assertIn("musicxml_integrity_qa", SCORE_FLOW_TASKS)
        _validate_terminal_connectivity(TASK_DEPENDENCIES, FINAL_TASK)

    def test_production_legacy_pipeline_remains_the_default(self):
        self.assertIn('"Production – Legacy ổn định", "Multi-Agent DAG (Preview)"', self.source)
        self.assertIn('index=0,', self.source)
        self.assertIn('elif run and uploaded:', self.source)

    def test_dag_preview_is_gated_to_supported_inputs_and_engraving_contract(self):
        for required_guard in (
            'if profile != "2027":',
            'if renderer not in {"auto", "verovio"}',
            'if manual_merge_pairs:',
            'if is_dag_mxl:',
            'if not is_dag_musicxml and source_meter is None:',
        ):
            self.assertIn(required_guard, self.source)

    def test_scanned_source_requires_reference_xml_for_release(self):
        self.assertIn("dag_reference_musicxml = st.file_uploader(", self.source)
        self.assertIn('"source_music_content_confirmed": False', self.source)
        self.assertIn('"confirmed_source_musicxml_path": (', self.source)
        self.assertNotIn("dag_source_attested", self.source)
        self.assertIn("Không có file đối chứng thì kết quả chỉ là Preview/REVIEW.", self.source)
        self.assertIn("lyrics/note mapping=", self.source)
        self.assertIn("protected semantics=", self.source)
        self.assertIn("chord/direction semantics=", self.source)

    def test_agent_checkpoint_is_isolated_per_streamlit_session(self):
        self.assertIn("CHECKPOINT_SESSION_KEY", self.source)
        self.assertIn("session_id = uuid4().hex", self.source)
        self.assertIn('f"session-{session_id}.json"', self.source)
        self.assertNotIn('"latest.json"', self.source)

    def test_dag_uses_real_runtime_handlers_and_persistent_checkpoint(self):
        self.assertIn("build_runtime_handlers(omr_runner=_recognize_with_source_notation)", self.source)
        self.assertIn("build_scoreflow_orchestrator(handlers, max_workers=4)", self.source)
        self.assertIn('os.environ.get("SCOREFLOW_AGENT_CHECKPOINT"', self.source)
        self.assertIn("checkpoint_path=checkpoint_path", self.source)

    def test_unconfirmed_omr_never_gets_a_release_pdf_label(self):
        self.assertIn(
            '"⬇️ Tải PDF – Release PASS" if result.status.value == "PASS" else "⬇️ Tải PDF Preview – cần review"',
            self.source,
        )
        self.assertIn("independent_validator", self.source)


if __name__ == "__main__":
    unittest.main()
