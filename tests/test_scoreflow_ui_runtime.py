import ast
import unittest
from pathlib import Path


class StreamlitRuntimeImportTests(unittest.TestCase):
    def test_scoreflow_ui_imports_shutil_in_its_own_runpy_module(self):
        source_path = Path(__file__).resolve().parents[1] / "scoreflow_ui.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"))
        imported_modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported_modules.add(node.module.split(".")[0])
        self.assertIn(
            "shutil",
            imported_modules,
            "scoreflow_ui.py runs as its own runpy module and must import shutil itself.",
        )


    def test_streamlit_bootstrap_preloads_the_current_chord_ocr_api(self):
        source_path = Path(__file__).resolve().parents[1] / "streamlit_app.py"
        source = source_path.read_text(encoding="utf-8")
        self.assertIn("load_runtime_module(", source)
        self.assertIn('package_root / "source_preprocessor.py"', source)
        self.assertIn('"detect_staff_bands"', source)
        self.assertIn('package_root / "chord_ocr.py"', source)
        self.assertLess(
            source.index('package_root / "source_preprocessor.py"'),
            source.index('package_root / "chord_ocr.py"'),
            "source_preprocessor must be registered before chord_ocr imports it.",
        )
        self.assertIn('"recover_chords_from_source"', source)
        self.assertIn('"normalize_musicxml_chord_display"', source)
        self.assertIn('sys.modules.pop(module_name, None)', source)

    def test_streamlit_bootstrap_bundles_unified_layout_controller(self):
        source_path = Path(__file__).resolve().parents[1] / "streamlit_app.py"
        source = source_path.read_text(encoding="utf-8")
        self.assertIn('SCORE_LAYOUT_CONTROLLER = ROOT / "scoreflow_layout_controller.py"', source)
        self.assertIn('package_root / "scoreflow_layout_controller.py"', source)
        self.assertIn('"scoreflow_layout_controller"', source)

    def test_runtime_loader_replaces_a_stale_cached_module(self):
        import sys
        import tempfile
        import types

        from runtime_imports import load_runtime_module

        module_name = "_scoreflow_runtime_loader_test"
        previous = sys.modules.get(module_name)
        stale = types.ModuleType(module_name)
        stale.stale_marker = True
        sys.modules[module_name] = stale
        try:
            with tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "fresh_module.py"
                source.write_text(
                    "fresh_marker = True\ndef required_api():\n    return 'ok'\n",
                    encoding="utf-8",
                )
                loaded = load_runtime_module(
                    module_name,
                    source,
                    required_symbols=("required_api",),
                )
                self.assertIsNot(loaded, stale)
                self.assertEqual(Path(loaded.__file__).resolve(), source.resolve())
                self.assertEqual(loaded.required_api(), "ok")
                self.assertIs(sys.modules[module_name], loaded)
        finally:
            sys.modules.pop(module_name, None)
            if previous is not None:
                sys.modules[module_name] = previous

    def test_runtime_loader_rejects_missing_runtime_api(self):
        import sys
        import tempfile

        from runtime_imports import load_runtime_module

        module_name = "_scoreflow_runtime_missing_api_test"
        previous = sys.modules.pop(module_name, None)
        try:
            with tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "incomplete_module.py"
                source.write_text("present = True\n", encoding="utf-8")
                with self.assertRaisesRegex(ImportError, "required_api"):
                    load_runtime_module(
                        module_name,
                        source,
                        required_symbols=("required_api",),
                    )
                self.assertNotIn(module_name, sys.modules)
        finally:
            sys.modules.pop(module_name, None)
            if previous is not None:
                sys.modules[module_name] = previous


    def test_pdf_and_image_omr_fails_closed_without_confirmed_source_meter(self):
        source_path = Path(__file__).resolve().parents[1] / "scoreflow_ui.py"
        source = source_path.read_text(encoding="utf-8")
        self.assertIn(
            "or (not is_musicxml and source_meter is None)",
            source,
            "PDF/image OMR must be disabled until the source time signature is selected.",
        )
        self.assertIn(
            "ScoreFlow không được phép dùng giá trị mặc định này như nhịp đã xác minh.",
            source,
            "The processing path must independently reject an unconfirmed meter.",
        )
        self.assertIn(
            '"not_applicable_musicxml_or_blocked"',
            source,
            "Process logs must not label an unconfirmed default as verified 4/4.",
        )
        self.assertIn(
            "if source_meter_label in meter_labels[1:]",
            source,
            "Only actual numeric meter options may be parsed.",
        )
        self.assertNotIn(
            'source_meter_label.startswith("Chưa xác nhận")',
            source,
            "Placeholder parsing must not depend on outdated display text.",
        )



if __name__ == "__main__":
    unittest.main()
