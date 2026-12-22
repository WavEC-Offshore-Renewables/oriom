
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

import oriom.main as main_module


class TestMain(unittest.TestCase):

    @patch("oriom.main.runner.run")
    @patch("oriom.main.prepare_config")
    def test_main_runs_all_configurations(
        self,
        m_prepare_config,
        m_runner_run,
    ):
        """Main prepares and executes every configuration."""

        config_1 = Mock()
        config_1.ST = False

        config_2 = Mock()
        config_2.ST = False

        m_prepare_config.side_effect = [config_1, config_2]

        files = ["FormA.xlsx", "FormB.xlsx"]
        addresses = [".", "."]

        main_module.main(
            files=files,
            address_use=addresses,
        )

        self.assertEqual(m_prepare_config.call_count, 2)

        m_prepare_config.assert_any_call(
            file_name="FormA.xlsx",
            address_use=".",
        )
        m_prepare_config.assert_any_call(
            file_name="FormB.xlsx",
            address_use=".",
        )

        self.assertEqual(m_runner_run.call_count, 2)
        m_runner_run.assert_any_call(config_1)
        m_runner_run.assert_any_call(config_2)

    def test_main_raises_when_lists_have_different_lengths(self):
        """Files and address_use must have the same length."""

        with self.assertRaises(ValueError):
            main_module.main(
                files=["FormA.xlsx", "FormB.xlsx"],
                address_use=["."],
            )

    @patch("oriom.main.runner.run")
    @patch("oriom.main.forecast_csv")
    @patch("oriom.main.get_site_from_excel")
    @patch("oriom.main.prepare_config")
    def test_main_calls_forecast_for_st_configuration(
        self,
        m_prepare_config,
        m_get_site_from_excel,
        m_forecast_csv,
        m_runner_run,
    ):
        """The weather forecast is requested and saved for ST configurations."""

        with tempfile.TemporaryDirectory() as tmp_dir:

            config = Mock()
            config.ST = True
            config.EXCEL_FILE_PATH = "input"
            config.FORM_NAME = "FormA.xlsx"
            config.DIRS_OVERWRITE_PATH = tmp_dir

            m_prepare_config.return_value = config

            site = {
                "latitude": 54.037,
                "longitude": 5.965,
            }

            forecast_content = "datetime,hs,tp,ws,wd,cs\n"

            m_get_site_from_excel.return_value = site
            m_forecast_csv.return_value = forecast_content

            main_module.main(
                files=["FormA.xlsx"],
                address_use=["."],
            )

            m_prepare_config.assert_called_once_with(
                file_name="FormA.xlsx",
                address_use=".",
            )

            m_get_site_from_excel.assert_called_once()
            m_forecast_csv.assert_called_once_with(site)
            m_runner_run.assert_called_once_with(config)

            # Check that forecast.csv was saved in the temporary directory.
            forecast_path = os.path.join(tmp_dir, "forecast.csv")

            self.assertTrue(os.path.isfile(forecast_path))

            with open(forecast_path, "r", encoding="utf-8") as file:
                saved_content = file.read()

            self.assertEqual(saved_content, forecast_content)

    @patch("oriom.main.runner.run")
    @patch("oriom.main.forecast_csv")
    @patch("oriom.main.get_site_from_excel")
    @patch("oriom.main.prepare_config")
    def test_main_does_not_call_forecast_for_lt_configuration(
        self,
        m_prepare_config,
        m_get_site_from_excel,
        m_forecast_csv,
        m_runner_run,
    ):
        """The weather forecast is not requested for LT configurations."""

        config = Mock()
        config.ST = False

        m_prepare_config.return_value = config

        main_module.main(
            files=["FormA.xlsx"],
            address_use=["."],
        )

        m_get_site_from_excel.assert_not_called()
        m_forecast_csv.assert_not_called()
        m_runner_run.assert_called_once_with(config)


if __name__ == "__main__":
    unittest.main(verbosity=2)
