import unittest

from support import tempdir

from python_lbm import performance


class PerformanceTests(unittest.TestCase):
    def test_hardware_info_contract(self):
        info = performance.hardware_info()
        self.assertGreater(info["cpu_count_logical"], 0)
        self.assertIn("numpy", info["dependencies"])
        self.assertIn("scipy", info["dependencies"])
        self.assertIn("psutil", info["dependencies"])
        self.assertEqual(set(info["threads"]), set(performance.THREAD_KEYS))
        self.assertIn("python_version", info["runtime"])
        if info["memory_total_bytes"] is not None:
            self.assertGreater(info["memory_total_bytes"], 0)

    def test_measure_protocol(self):
        result = performance.measure(lambda: sum(range(1000)), 5, rounds=3)
        self.assertEqual(result["rounds"], 3)
        self.assertEqual(result["repeats"], 5)
        self.assertGreaterEqual(result["median_seconds"], 0)
        self.assertLessEqual(result["min_seconds"], result["median_seconds"])
        self.assertLessEqual(result["median_seconds"], result["max_seconds"])

    def test_spectral_benchmark_keys(self):
        result = performance.spectral_benchmark(repeats=1, rounds=2)
        self.assertEqual(set(result), {"scalar_analysis", "scalar_synthesis",
                                       "wind_analysis", "wind_synthesis",
                                       "gradient", "laplacian"})
        for value in result.values():
            self.assertGreater(value["median_seconds"], 0)

    def test_integration_and_diagnostics_smoke(self):
        result = performance.integration_benchmark(
            repeats=1, rounds=1, diagnostic_repeats=1, diagnostic_rounds=1)
        self.assertEqual(set(result), {"tendency", "step", "diagnostics"})
        for value in result.values():
            self.assertGreater(value["median_seconds"], 0)

    def test_io_benchmark_keys_and_sizes(self):
        with tempdir() as folder:
            result = performance.io_benchmark(folder)
        expected = {"read_basic", "read_forcing", "write_daily_npz",
                    "read_daily_npz", "write_grids_1day", "read_grids_1day",
                    "pressure_export_1day", "netcdf_export_1day"}
        self.assertTrue(expected <= set(result))
        for key in expected:
            self.assertGreater(result[key]["median_seconds"], 0)
        self.assertGreater(result["sizes_bytes"]["daily_npz"], 0)
        self.assertGreater(result["sizes_bytes"]["grids_1day"], 0)

    def test_thread_environment(self):
        env = performance._thread_env(1)
        for key in performance.THREAD_KEYS:
            self.assertEqual(env[key], "1")


if __name__ == "__main__":
    unittest.main()
