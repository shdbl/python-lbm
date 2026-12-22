import json
import subprocess
import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
HEAVY_MODULES = ("xarray", "scipy", "netCDF4", "cftime", "psutil", "yaml")


class LazyImportTests(unittest.TestCase):
    def _run_python(self, lines):
        code = "; ".join(lines)
        result = subprocess.run(
            [sys.executable, "-W", "error", "-c", code],
            cwd=PROJECT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        return result.stdout.strip()

    def test_import_python_lbm_does_not_load_heavy_dependencies(self):
        loaded = json.loads(self._run_python([
            "import json, sys, python_lbm",
            f"heavy = {HEAVY_MODULES!r}",
            "loaded = [m for m in heavy if m in sys.modules or any(k.startswith(m + '.') for k in sys.modules)]",
            "print(json.dumps(loaded))",
        ]))
        self.assertEqual(loaded, [])

    def test_cli_help_does_not_load_heavy_dependencies(self):
        code = chr(10).join([
            "import contextlib, io, json, runpy, sys",
            "sys.argv = ['python_lbm', '--help']",
            "with contextlib.redirect_stdout(io.StringIO()):",
            "    try:",
            "        runpy.run_module('python_lbm', run_name='__main__')",
            "    except SystemExit as exc:",
            "        assert exc.code == 0",
            f"heavy = {HEAVY_MODULES!r} + ('numpy',)",
            "loaded = [m for m in heavy if m in sys.modules or any(k.startswith(m + '.') for k in sys.modules)]",
            "print(json.dumps(loaded))",
        ])
        result = subprocess.run(
            [sys.executable, "-W", "error", "-c", code],
            cwd=PROJECT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        loaded = json.loads(result.stdout.strip())
        self.assertEqual(loaded, [])

    def test_lazy_exports_match_underlying_modules_and_all(self):
        code = chr(10).join([
            "import importlib, python_lbm",
            "expected_sources = {",
            "    'Experiment': ('python_lbm.experiment', 'Experiment'),",
            "    'GridError': ('python_lbm._regrid', 'GridError'),",
            "    'LBM': ('python_lbm.model', 'LBM'),",
            "    'Result': ('python_lbm.model', 'Result'),",
            "    'TARGET_LAT': ('python_lbm._regrid', 'TARGET_LAT'),",
            "    'TARGET_LON': ('python_lbm._regrid', 'TARGET_LON'),",
            "    'load_batch': ('python_lbm.batch', 'load_batch'),",
            "    'load_experiment': ('python_lbm.experiment', 'load_experiment'),",
            "    'prepare_era5_basic': ('python_lbm.era5', 'prepare_era5_basic'),",
            "    'prepare_heating': ('python_lbm.era5', 'prepare_heating'),",
            "    'regrid': ('python_lbm._regrid', 'regrid'),",
            "    'regrid_field': ('python_lbm._regrid', 'regrid'),",
            "    'run_batch': ('python_lbm.batch', 'run_batch'),",
            "    'run_experiment': ('python_lbm.experiment', 'run_experiment'),",
            "    'write_pattern': ('python_lbm.era5', 'write_pattern'),",
            "    'write_provenance': ('python_lbm.era5', 'write_provenance'),",
            "    'BasicCoordinates': ('python_lbm.basic_io', 'BasicCoordinates'),",
            "    'BasicState': ('python_lbm.basic_io', 'BasicState'),",
            "    'BasicStateError': ('python_lbm.basic_io', 'BasicStateError'),",
            "    'Dissipation': ('python_lbm.config', 'Dissipation'),",
            "    'TimeStep': ('python_lbm.config', 'TimeStep'),",
            "    'convert_basic': ('python_lbm.basic_io', 'convert_basic'),",
            "    'data_dir': ('python_lbm.data', 'data_dir'),",
            "    'data_file': ('python_lbm.data', 'data_file'),",
            "    'data_provenance': ('python_lbm.data', 'data_provenance'),",
            "    'inspect_basic': ('python_lbm.basic_io', 'inspect_basic'),",
            "    'read_basic': ('python_lbm.basic_io', 'read_basic'),",
            "    'validate_basic': ('python_lbm.basic_io', 'validate_basic'),",
            "    'verify_data': ('python_lbm.data', 'verify_data'),",
            "    'write_basic_gtool': ('python_lbm.basic_io', 'write_basic_gtool'),",
            "    'write_basic_netcdf': ('python_lbm.basic_io', 'write_basic_netcdf'),",
            "}",
            "assert sorted(python_lbm.__all__) == sorted(expected_sources)",
            "for name, (mod_name, attr_name) in expected_sources.items():",
            "    assert name in dir(python_lbm)",
            "    val = getattr(python_lbm, name)",
            "    target = getattr(importlib.import_module(mod_name), attr_name)",
            "    assert val is target, (name, val, target)",
            "try:",
            "    _ = python_lbm.non_existent_symbol_xyz",
            "    raise AssertionError('expected AttributeError')",
            "except AttributeError:",
            "    pass",
        ])
        self._run_python([code])

    def test_regrid_import_order(self):
        self._run_python([
            "import python_lbm",
            "from python_lbm import prepare_heating",
            "assert callable(python_lbm.regrid)",
            "assert python_lbm.regrid is python_lbm.regrid_field",
            "from python_lbm.regrid import regrid",
            "assert callable(python_lbm.regrid)",
            "assert regrid is python_lbm.regrid_field",
        ])

    def test_load_experiment_does_not_load_heavy_dependencies(self):
        loaded = json.loads(self._run_python([
            "import json, sys, python_lbm",
            "exp = python_lbm.load_experiment({'integrate': {'out': 'out', 'days': 1}})",
            "assert exp['integrate']['days'] == 1",
            f"heavy = {HEAVY_MODULES!r}",
            "loaded = [m for m in heavy if m in sys.modules or any(k.startswith(m + '.') for k in sys.modules)]",
            "print(json.dumps(loaded))",
        ]))
        self.assertEqual(loaded, [])

    def test_cold_start_timing_under_threshold(self):
        import statistics
        import time

        def median_ms(args):
            samples = []
            for _ in range(3):
                t0 = time.perf_counter()
                res = subprocess.run(
                    [sys.executable, *args],
                    cwd=PROJECT,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.assertEqual(res.returncode, 0)
                samples.append((time.perf_counter() - t0) * 1000.0)
            return statistics.median(samples)

        import_ms = median_ms(["-c", "import python_lbm"])
        help_ms = median_ms(["-m", "python_lbm", "--help"])
        self.assertLess(import_ms, 500.0)
        self.assertLess(help_ms, 500.0)


if __name__ == "__main__":
    unittest.main()
