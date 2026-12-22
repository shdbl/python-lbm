import unittest

from python_lbm import Dissipation, LBM, Result, TimeStep
from support import tempdir


class ConfigObjectTests(unittest.TestCase):
    def test_dataclass_and_dict_configure_are_equivalent(self):
        with tempdir() as root:
            workdir = root / "case"
            objects = LBM(workdir=workdir)
            objects.configure(
                time_step=TimeStep(delt=20, intcal=0),
                dissipation=Dissipation(order=2, ddragv=(2,) * 20),
            )
            dictionaries = LBM(workdir=workdir)
            dictionaries.configure(
                time_step={"delt": 20, "intcal": 0},
                dissipation={"order": 2, "ddragv": [2] * 20},
            )
            explicit_defaults = LBM(workdir=workdir)
            explicit_defaults.configure(
                time_step=TimeStep(delt=20, intcal=0).to_dict(),
                dissipation=Dissipation(order=2, ddragv=(2,) * 20).to_dict(),
            )
            self.assertEqual(objects.to_config(), dictionaries.to_config())
            self.assertEqual(objects.to_config(), explicit_defaults.to_config())
            integrate = objects.to_config()["integrate"]
            self.assertEqual(integrate["time_step"], {"delt": 20, "intcal": 0})
            self.assertEqual(integrate["dissipation"],
                             {"order": 2, "ddragv": [2] * 20})

    def test_to_dict_returns_independent_values(self):
        time_step = TimeStep(delt=20)
        self.assertEqual(time_step.to_dict()["delt"], 20)
        dissipation = Dissipation(order=2)
        values = dissipation.to_dict()
        values["ddragv"][0] = 99
        self.assertEqual(dissipation.ddragv[0], 1)

    def test_model_repr_reports_dissipation_changes(self):
        with tempdir() as root:
            model = LBM(workdir=root / "case")
            before = repr(model)
            model.configure(
                dissipation=Dissipation(order=2, ddragv=(2,) * 20))
            after = repr(model)
            self.assertNotEqual(after, before)
            self.assertIn("dissipation=(order=2, ddragv)", after)

    def test_repr_does_not_fail_on_invalid_or_missing_output_metadata(self):
        with tempdir() as root:
            model = LBM(workdir=root / "case")
            model.output(groups="bad")
            self.assertIsInstance(repr(model), str)
        for manifest in (
            {"status": "succeeded"},
            {"status": "succeeded", "outputs": None},
            {"status": "succeeded", "outputs": [{"kind": "netcdf"}]},
        ):
            self.assertIsInstance(repr(Result(manifest)), str)

    def test_result_repr_lists_netcdf_outputs(self):
        with tempdir() as root:
            result = Result({
                "status": "succeeded",
                "outputs": [{"kind": "netcdf", "path": str(root / "a.nc")}],
            })
            self.assertEqual(
                repr(result),
                "Result(status='succeeded', netcdf='a.nc', outputs=1)",
            )


if __name__ == "__main__":
    unittest.main()
