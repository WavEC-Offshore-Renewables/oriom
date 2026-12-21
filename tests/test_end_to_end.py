import os
import unittest
import warnings
import importlib
import importlib.util
import random

from pathlib import Path
from contextlib import ExitStack
from unittest.mock import patch
from unittest import skip

import numpy as np
import pandas as pd

from pandas.testing import assert_frame_equal

from oriom import runner
import oriom.main as main


# ------------------------------------------------------------------
# TEST SETTINGS
# ------------------------------------------------------------------

warnings.simplefilter("ignore")
warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=DeprecationWarning)

pd.options.mode.chained_assignment = None


try:
    check_files_spec = importlib.util.find_spec(
        "oriom.core.functions.private.check_files"
    )
except ModuleNotFoundError:
    check_files_spec = None


# ------------------------------------------------------------------
# TEST CLASS
# ------------------------------------------------------------------

class TestMainEndToEnd(unittest.TestCase):

    # ------------------------------------------------------------------
    # COMMON UTILITIES
    # ------------------------------------------------------------------

    @staticmethod
    def _repo_root() -> Path:
        return Path(__file__).resolve().parents[1]

    @staticmethod
    def _read_csv_normalized(path: Path) -> pd.DataFrame:
        """Read CSV and remove automatically generated index columns."""

        df = pd.read_csv(path)

        unnamed_cols = [
            column
            for column in df.columns
            if str(column).startswith("Unnamed")
        ]

        if unnamed_cols:
            df = df.drop(columns=unnamed_cols)

        return df

    def _assert_csv_dirs_equal(
        self,
        expected_dir: Path,
        actual_dir: Path,
    ) -> None:
        """Compare all CSV files in two directories."""

        expected_files = sorted(expected_dir.glob("*.csv"))
        actual_files = sorted(actual_dir.glob("*.csv"))

        self.assertTrue(
            expected_files,
            f"No expected CSV files found in: {expected_dir}",
        )

        self.assertTrue(
            actual_files,
            f"No actual CSV files found in: {actual_dir}",
        )

        expected_names = {path.name for path in expected_files}
        actual_names = {path.name for path in actual_files}

        self.assertSetEqual(
            actual_names,
            expected_names,
            (
                "CSV file set mismatch.\n"
                f"Expected: {sorted(expected_names)}\n"
                f"Actual: {sorted(actual_names)}"
            ),
        )

        for expected_path in expected_files:

            actual_path = actual_dir / expected_path.name

            df_expected = self._read_csv_normalized(expected_path)
            df_actual = self._read_csv_normalized(actual_path)

            if expected_path.name == "kpi_yearly_final.csv":

                df_expected = (
                    df_expected
                    .sort_values("vessel_id", na_position="first")
                    .reset_index(drop=True)
                )

                df_actual = (
                    df_actual
                    .sort_values("vessel_id", na_position="first")
                    .reset_index(drop=True)
                )

            try:
                assert_frame_equal(
                    df_actual,
                    df_expected,
                    check_dtype=False,
                    check_exact=False,
                    rtol=1e-10,
                    atol=1e-12,
                )

            except AssertionError as exc:
                raise AssertionError(
                    f"\nError in file {expected_path.name}"
                ) from exc

    @staticmethod
    def _seed_random() -> None:
        """Set deterministic random seeds."""

        random.seed(0)
        np.random.seed(0)

    # ------------------------------------------------------------------
    # CONFIGURATION
    # ------------------------------------------------------------------

    def _patch_test_config(
        self,
        config_overrides: dict,
    ):
        """
        Call the real prepare_config() and then apply
        test-specific configuration values.

        This allows the current main.main() interface to remain
        unchanged: main only receives files and address_use.
        """

        original_prepare_config = main.prepare_config

        def prepare_test_config(
            file_name: str,
            address_use: str,
        ):

            config = original_prepare_config(
                file_name=file_name,
                address_use=address_use,
            )

            for attribute, value in config_overrides.items():

                if not hasattr(config, attribute):
                    raise AttributeError(
                        f"ConfigRun has no attribute '{attribute}'."
                    )

                setattr(config, attribute, value)

            return config

        return patch(
            "oriom.main.prepare_config",
            side_effect=prepare_test_config,
        )

    # ------------------------------------------------------------------
    # RUNNER RESULT CAPTURE
    # ------------------------------------------------------------------

    def _patch_runner_capture(self):
        """
        Capture the result returned by runner.run().

        The original runner.run() is still executed normally.
        This is necessary because the current main() returns None.
        """

        original_runner_run = runner.run
        captured_results = []

        def run_and_capture(config, *args, **kwargs):

            result = original_runner_run(
                config,
                *args,
                **kwargs,
            )

            captured_results.append(result)

            return result

        patcher = patch(
            "oriom.main.runner.run",
            side_effect=run_and_capture,
        )

        return patcher, captured_results

    # ------------------------------------------------------------------
    # INPUTS PATCH
    # ------------------------------------------------------------------

    @staticmethod
    def _patch_failure_input(
        failure_input_dir: Path,
    ):
        """
        Override failureevent_file after the original Inputs
        constructor has completed.
        """

        original_inputs_init = runner.Inputs.__init__

        def patched_inputs_init(
            inputs_instance,
            *args,
            **kwargs,
        ):

            original_inputs_init(
                inputs_instance,
                *args,
                **kwargs,
            )

            try:
                inputs_instance.general.failureevent_file["value"] = (
                    str(failure_input_dir)
                )

            except (AttributeError, KeyError, TypeError) as exc:

                raise AssertionError(
                    "Cannot override "
                    "inputs.general.failureevent_file['value']."
                ) from exc

        return patch.object(
            runner.Inputs,
            "__init__",
            new=patched_inputs_init,
        )

    # ------------------------------------------------------------------
    # LOCATION PATCH
    # ------------------------------------------------------------------

    @staticmethod
    def _patch_choose_loc(values: list[int]):

        return patch(
            "oriom.core.functions.layout_power.aux_layout_power_func.choose_loc",
            side_effect=values,
        )

    # ------------------------------------------------------------------
    # STANDARD E2E TEST
    # ------------------------------------------------------------------

    def test_main_end_to_end_outputs_match_golden_csvs(self):
        """
        Execute the complete ORIOM workflow through main.main()
        and compare generated CSV files against golden outputs.
        """

        repo_root = self._repo_root()

        excel_dir = (
            repo_root
            / "tests"
            / "test_files"
            / "test_end_to_end"
        )

        failure_input_dir = excel_dir / "repo_public"

        if check_files_spec:

            print(
                "\n\n***\n"
                "Private repository detected. "
                "Using private golden outputs.\n"
                "***\n"
            )

            expected_result0_dir = (
                excel_dir / "repo_private" / "result_0"
            )

        else:

            print(
                "\n\n***\n"
                "Public repository detected. "
                "Using public golden outputs.\n"
                "***\n"
            )

            expected_result0_dir = (
                excel_dir / "repo_public" / "result_0"
            )

        self.assertTrue(
            excel_dir.is_dir(),
            f"Excel directory not found: {excel_dir}",
        )

        self.assertTrue(
            (excel_dir / "form_test.xlsx").is_file(),
            "Missing form_test.xlsx",
        )

        self.assertTrue(
            expected_result0_dir.is_dir(),
            f"Golden directory not found: {expected_result0_dir}",
        )

        self._seed_random()

        # Keep the same configuration used by the original E2E test.
        config_overrides = {
            "STATISTICAL_CHART": True,
            "DIFF_DISTANCE": True,
            "DIFF_KM_DISTANCE": 5,
            "KM_MOTHER_VESSEL": 5,
            "VESSEL_DIST_REDUCED_LIST": ["ctv", "sv"],
            "FUEL_TO_ADD": {},
            "MOBILISATION_TO_ADD": {},
            "ENERGY_AVAILABILITY_CALCULATION": True,
            "ENERGY_STATISTICAL_CALCULATION": False,
            "PROJECT_NAME": "test_E2E",
            "BASEFILES_FROM_EXCEL": False,
            "SOURCE_PATH_SHAREPOINT": "",
            "TIME_FAIL_OP_IMMEDIATELY": 0.02,
            "ST": False,
            "DIRS_OVERWRITE_PATH": "",
        }

        choose_loc_values = [
            2, 5, 4, 6, 3, 4, 3, 2, 4
        ]

        runner_patcher, captured_results = (
            self._patch_runner_capture()
        )

        with ExitStack() as stack:

            # Apply test-specific configuration.
            stack.enter_context(
                self._patch_test_config(config_overrides)
            )

            # Override failure input directory.
            stack.enter_context(
                self._patch_failure_input(failure_input_dir)
            )

            # Make location selection deterministic.
            stack.enter_context(
                self._patch_choose_loc(choose_loc_values)
            )

            # Capture runner.run() return value.
            stack.enter_context(runner_patcher)

            # Execute the actual main workflow.
            result = main.main(
                files=["form_test"],
                address_use=[str(excel_dir)],
            )

        # main.main() currently returns None.
        self.assertIsNone(result)

        # runner.run() must have been executed exactly once.
        self.assertEqual(
            len(captured_results),
            1,
            "Expected exactly one runner execution.",
        )

        dirs = captured_results[0]

        self.assertIsNotNone(
            dirs,
            "runner.run() did not return a simulation directory object.",
        )

        actual_result0_dir = (
            Path(dirs.result_dir) / "result_0"
        )

        self.assertTrue(
            actual_result0_dir.is_dir(),
            f"Actual result directory not found: {actual_result0_dir}",
        )

        self._assert_csv_dirs_equal(
            expected_dir=expected_result0_dir,
            actual_dir=actual_result0_dir,
        )

    # ------------------------------------------------------------------
    # SHORT-TERM O&M E2E TEST
    # ------------------------------------------------------------------

    @skip("ST E2E test currently disabled.")
    def test_ST_main_end_to_end_outputs_match_golden_csvs(self):
        """
        Execute the Short-Term O&M workflow through main.main().

        Use a local forecast CSV when ORIOM_ST_FORECAST_CSV is set.
        """

        repo_root = self._repo_root()

        excel_dir = (
            repo_root
            / "tests"
            / "test_files"
            / "test_end_to_end"
        )

        failure_input_dir = excel_dir / "repo_public"

        self.assertTrue(
            excel_dir.is_dir(),
            f"Excel directory not found: {excel_dir}",
        )

        self.assertTrue(
            (excel_dir / "form_test.xlsx").is_file(),
            "Missing form_test.xlsx",
        )

        self._seed_random()

        config_overrides = {
            "STATISTICAL_CHART": True,
            "DIFF_DISTANCE": True,
            "DIFF_KM_DISTANCE": 5,
            "KM_MOTHER_VESSEL": 5,
            "VESSEL_DIST_REDUCED_LIST": ["ctv", "sv"],
            "FUEL_TO_ADD": {},
            "MOBILISATION_TO_ADD": {},
            "ENERGY_AVAILABILITY_CALCULATION": True,
            "ENERGY_STATISTICAL_CALCULATION": False,
            "PROJECT_NAME": "test_E2E",
            "BASEFILES_FROM_EXCEL": False,
            "SOURCE_PATH_SHAREPOINT": "",
            "TIME_FAIL_OP_IMMEDIATELY": 0.02,
            "ST": True,
            "DIRS_OVERWRITE_PATH": os.environ.get(
                "ORIOM_ST_INPUT_DIR",
                "ST_test_user_data",
            ),
        }

        choose_loc_values = [2, 5, 4]

        runner_patcher, captured_results = (
            self._patch_runner_capture()
        )

        with ExitStack() as stack:

            stack.enter_context(
                self._patch_test_config(config_overrides)
            )

            stack.enter_context(
                self._patch_failure_input(failure_input_dir)
            )

            stack.enter_context(
                self._patch_choose_loc(choose_loc_values)
            )

            stack.enter_context(runner_patcher)

            # ----------------------------------------------------------
            # OPTIONAL LOCAL FORECAST
            # ----------------------------------------------------------

            forecast_setting = os.environ.get(
                "ORIOM_ST_FORECAST_CSV"
            )

            if forecast_setting:

                forecast_path = (
                    Path(forecast_setting)
                    .expanduser()
                    .resolve()
                )

                self.assertTrue(
                    forecast_path.is_file(),
                    (
                        "ST forecast fixture does not exist: "
                        f"{forecast_path}"
                    ),
                )

                forecast_df = pd.read_csv(
                    forecast_path,
                    index_col=0,
                )

                forecast_df.index = pd.to_datetime(
                    forecast_df.index,
                    errors="coerce",
                )

                self.assertFalse(
                    forecast_df.empty
                    or forecast_df.index.isna().any(),
                    (
                        "ORIOM_ST_FORECAST_CSV must contain "
                        "a valid datetime index."
                    ),
                )

                class LocalForecastManager:

                    def __init__(
                        self,
                        forecast_user_data,
                        save_dir,
                    ):
                        self.timeseries_file = str(forecast_path)
                        self.forecast_df = forecast_df

                patched_modules = []

                for module_name in (
                    "oriom.core.functions.private.user_inputs",
                    "oriom.inputs.user_inputs",
                ):

                    try:
                        module = importlib.import_module(
                            module_name
                        )

                    except ImportError:
                        continue

                    if hasattr(module, "Forecast_manager"):

                        stack.enter_context(
                            patch.object(
                                module,
                                "Forecast_manager",
                                LocalForecastManager,
                            )
                        )

                        patched_modules.append(module_name)

                self.assertTrue(
                    patched_modules,
                    (
                        "Cannot locate Forecast_manager "
                        "to patch the local ST forecast."
                    ),
                )

            # ----------------------------------------------------------
            # EXECUTE MAIN
            # ----------------------------------------------------------

            result = main.main(
                files=["form_test"],
                address_use=[str(excel_dir)],
            )

        self.assertIsNone(result)

        self.assertEqual(
            len(captured_results),
            1,
            "Expected exactly one ST runner execution.",
        )

        dirs = captured_results[0]

        self.assertIsNotNone(dirs)

        actual_result0_dir = (
            Path(dirs.result_dir) / "result_0"
        )

        self.assertTrue(
            actual_result0_dir.is_dir(),
            f"ST result directory not found: {actual_result0_dir}",
        )

        # --------------------------------------------------------------
        # FIND ST GOLDEN DIRECTORY
        # --------------------------------------------------------------

        golden_setting = os.environ.get(
            "ORIOM_ST_GOLDEN_DIR"
        )

        if golden_setting:

            expected_st_dir = (
                Path(golden_setting)
                .expanduser()
                .resolve()
            )

            self.assertTrue(
                expected_st_dir.is_dir(),
                (
                    "ST golden directory does not exist: "
                    f"{expected_st_dir}"
                ),
            )

        else:

            baseline_variant = (
                "repo_private"
                if check_files_spec
                else "repo_public"
            )

            candidates = [
                excel_dir
                / baseline_variant
                / "ST_result_0",

                excel_dir
                / baseline_variant
                / "result_0_ST",

                excel_dir
                / "ST_test_user_data"
                / "result_0",
            ]

            expected_st_dir = next(
                (
                    folder
                    for folder in candidates
                    if folder.is_dir()
                    and any(folder.glob("*.csv"))
                ),
                None,
            )

        # --------------------------------------------------------------
        # COMPARE OR VALIDATE ST OUTPUTS
        # --------------------------------------------------------------

        if expected_st_dir is not None:

            self._assert_csv_dirs_equal(
                expected_dir=expected_st_dir,
                actual_dir=actual_result0_dir,
            )

        else:

            csv_files = sorted(
                actual_result0_dir.glob("*.csv")
            )

            self.assertTrue(
                csv_files,
                (
                    "ST simulation generated no CSV files "
                    f"in {actual_result0_dir}"
                ),
            )

            self.assertIn(
                "kpi_yearly_final.csv",
                {path.name for path in csv_files},
                "Missing kpi_yearly_final.csv in ST output.",
            )

            for csv_path in csv_files:

                with self.subTest(csv=csv_path.name):

                    df = self._read_csv_normalized(csv_path)

                    self.assertGreater(
                        len(df.columns),
                        0,
                        f"CSV has no columns: {csv_path}",
                    )

            print(
                "ST simulation completed. "
                "CSV structure verified, but no ST golden "
                "directory was found for numerical comparison."
            )


# ------------------------------------------------------------------
# TEST EXECUTION
# ------------------------------------------------------------------

if __name__ == "__main__":
    unittest.main(verbosity=2)
