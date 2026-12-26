import ast
import json
import math
import re
import unittest
from contextlib import nullcontext
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI_SOURCE = ROOT / "scoreflow_ui.py"


def _load_ui_symbols(*names):
    tree = ast.parse(UI_SOURCE.read_text(encoding="utf-8"))
    wanted = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names
    ]
    found = {node.name for node in wanted}
    if found != set(names):
        raise AssertionError(f"Missing UI symbols: {sorted(set(names) - found)}")
    namespace = {"json": json, "math": math, "nullcontext": nullcontext, "re": re}
    module = ast.Module(body=wanted, type_ignores=[])
    exec(compile(module, str(UI_SOURCE), "exec"), namespace)
    return namespace


class FakeStreamlit:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))
        return record


class ScoreFlowProcessLogTests(unittest.TestCase):
    def test_measure_pair_parser_accepts_adjacent_pairs_and_whitespace(self):
        parser = _load_ui_symbols("_parse_measure_pairs")["_parse_measure_pairs"]
        self.assertEqual(
            parser("4+5, 12 + 13"),
            [("4", "5"), ("12", "13")],
        )

    def test_measure_pair_parser_rejects_non_adjacent_pairs(self):
        parser = _load_ui_symbols("_parse_measure_pairs")["_parse_measure_pairs"]
        with self.assertRaisesRegex(ValueError, "liền kề"):
            parser("4+6")

    def test_measure_pair_parser_rejects_overlapping_pairs(self):
        parser = _load_ui_symbols("_parse_measure_pairs")["_parse_measure_pairs"]
        with self.assertRaisesRegex(ValueError, "nhiều cặp"):
            parser("4+5, 5+6")

    def test_measure_pair_parser_rejects_malformed_pair(self):
        parser = _load_ui_symbols("_parse_measure_pairs")["_parse_measure_pairs"]
        with self.assertRaisesRegex(ValueError, "không hợp lệ"):
            parser("four+five")

    def test_transient_streamlit_output_is_captured_not_rendered(self):
        symbols = _load_ui_symbols("_ProcessLogProgress", "_ProcessLogStreamlit")
        lines = []
        fake_ui = FakeStreamlit()

        class FakePlaceholder:
            def __init__(self):
                self.snapshots = []

            def text(self, value):
                self.snapshots.append(value)

        placeholder = FakePlaceholder()
        proxy = symbols["_ProcessLogStreamlit"](fake_ui, lines, placeholder)

        with proxy.spinner("Đang nhận diện OMR"):
            proxy.info("Source Analyzer PASS")
            with proxy.expander("Chi tiết QA", expanded=True):
                proxy.json({"status": "PASS", "notes": 108})
                proxy.text("Renderer completed")

        progress = proxy.progress(0.0, text="Trang 1/2")
        progress.progress(1.0, text="OMR hoàn tất")

        self.assertEqual(fake_ui.calls, [])
        self.assertTrue(any("[RUN] Đang nhận diện OMR" in line for line in lines))
        self.assertTrue(any("[INFO] Source Analyzer PASS" in line for line in lines))
        self.assertTrue(any('"notes": 108' in line for line in lines))
        self.assertTrue(any("[PROGRESS] OMR hoàn tất" in line for line in lines))
        self.assertTrue(placeholder.snapshots)
        self.assertIn("[PROGRESS] OMR hoàn tất", placeholder.snapshots[-1])

    def test_2027_layout_cap_matches_presentation_mode(self):
        helper = _load_ui_symbols("_target_systems_per_page")["_target_systems_per_page"]
        self.assertEqual(helper("2027", "balanced", 8), 4)
        self.assertEqual(helper("2027", "arranger", 8), 4)
        self.assertEqual(helper("2027", "projection", 8), 3)
        self.assertEqual(helper("2026", "projection", 8), 3)

    def test_standard_layout_respects_slider_and_clamps_bounds(self):
        helper = _load_ui_symbols("_target_systems_per_page")["_target_systems_per_page"]
        self.assertEqual(helper("standard", "balanced", 7), 7)
        self.assertEqual(helper("standard", "balanced", 1), 2)
        self.assertEqual(helper("standard", "balanced", 12), 10)

    def test_safe_report_count_rejects_malformed_values(self):
        parse_count = _load_ui_symbols("_safe_nonnegative_report_count")["_safe_nonnegative_report_count"]
        self.assertIsNone(parse_count(None))
        self.assertEqual(parse_count("0"), 0)
        self.assertEqual(parse_count(3), 3)
        self.assertIsNone(parse_count(True))
        self.assertIsNone(parse_count("unknown"))
        self.assertIsNone(parse_count(-1))
        self.assertIsNone(parse_count(1.5))
        self.assertIsNone(parse_count(float("nan")))
        self.assertIsNone(parse_count(float("inf")))

    def test_omr_uncertainty_is_a_release_blocker(self):
        source = UI_SOURCE.read_text(encoding="utf-8")
        self.assertIn("Source Analyzer chưa PASS", source)
        self.assertIn("OMR còn ô nhịp có timing cần review", source)
        self.assertIn('_safe_nonnegative_report_count(omr_report.get("timing_review_count"))', source)
        self.assertIn('_safe_nonnegative_report_count(omr_report.get("clef_inferred_count"))', source)
        self.assertIn('_safe_nonnegative_report_count(omr_report.get("duration_fallback_count"))', source)
        self.assertIn('_safe_nonnegative_report_count(omr_report.get("warning_count"))', source)
        self.assertIn("OMR phải suy luận khóa nhạc", source)
        self.assertIn("OMR có duration fallback", source)
        self.assertIn("Score Reader còn cảnh báo nhận diện", source)

    def test_command_toggle_is_removed_and_process_log_is_the_run_output(self):
        source = UI_SOURCE.read_text(encoding="utf-8")
        self.assertNotIn("show_command", source)
        self.assertNotIn("Hiện lệnh xử lý", source)
        self.assertIn("with _capture_process_ui(process_log, process_log_placeholder):", source)
        self.assertIn('with st.expander("Process log", expanded=True):', source)


if __name__ == "__main__":
    unittest.main()
