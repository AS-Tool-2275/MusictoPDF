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


if __name__ == "__main__":
    unittest.main()
