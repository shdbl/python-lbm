"""Keep the manual's public interface tables and downloads in sync."""
import unittest
from pathlib import Path
import python_lbm

DOCS = Path(__file__).resolve().parents[1] / "docs"


class ManualTests(unittest.TestCase):
    def test_public_names(self):
        table = (DOCS / "reference/api/python_lbm.md").read_text(encoding="utf8")
        for name in python_lbm.__all__:
            self.assertIn(f"| `{name}` |", table)
        overview = (DOCS / "reference/api/model.md").read_text(encoding="utf8")
        for cls in (python_lbm.LBM, python_lbm.Result):
            for name in vars(cls):
                if not name.startswith("_"):
                    self.assertIn(f"| `{name}", overview)

    def test_example_scripts(self):
        for name in ("first_map", "winter", "experiments", "backgrounds", "climate", "forcings", "stages", "manage"):
            script = DOCS / f"tutorials/examples/{name}.py"
            compile(script.read_bytes(), str(script), "exec")
