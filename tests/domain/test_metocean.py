
import unittest
import os
from copy import deepcopy
from unittest.mock import patch

import pandas as pd

from oriom.domain.Metocean import Metocean


class stat_inputs:
    def __init__(self, start_year, lifetime, month=1):
        self.start_year = {"value": start_year}
        self.start_month = {"value": month}
        self.lifetime = {"value": lifetime}


def _set_datetime_index_only(self, stat_inputs, ST):
    """Replace timestep consistency checks while preserving datetime indexing."""
    self.df_timeseries.set_index("datetime", inplace=True)


class TestMetocean(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.test_file = os.path.join(
            os.getcwd(),
            "tests",
            "test_files",
            "metocean",
            "metocean_1year.csv",
        )

        cls.test_file_hour = os.path.join(
            os.getcwd(),
            "tests",
            "test_files",
            "metocean",
            "metocean_dummy_hourly.csv",
        )

        cls.metocean = Metocean(
            file_=cls.test_file,
            latitude=41.615065,
            longitude=-9.348514,
            stat_inputs=stat_inputs(2011, 1, 12),
        )

    def test_minimal(self):
        metocean = Metocean(
            file_=self.test_file,
            latitude="41.615065",
            longitude="-9.348514",
            stat_inputs=stat_inputs(2011, 1, 12),
        )

        self.assertIsInstance(metocean.latitude, float)
        self.assertIsInstance(metocean.longitude, float)

        self.assertEqual(metocean.latitude, 41.615065)
        self.assertEqual(metocean.longitude, -9.348514)

        self.assertIsInstance(metocean.df_timeseries, pd.DataFrame)

        self.assertEqual(
            metocean.df_timeseries.columns.tolist(),
            ["hs", "tp", "ws", "wd", "ws_hub", "cs", "light", "te"],
        )

        self.assertEqual(
            metocean.df_timeseries.index.name,
            "datetime",
        )

    def test_interpolation(self):
        metocean = deepcopy(self.metocean)
        metocean.interpolate()

        # Index - datetime
        df_index = pd.DataFrame(metocean.df_timeseries.index)

        self.assertEqual(
            int(df_index.diff().mean().values[0]),
            60 * 60 * 10**9,
        )

        # Wave height
        self.assertEqual(metocean.df_timeseries["hs"].iloc[0], 3.55)
        self.assertEqual(metocean.df_timeseries["hs"].iloc[2], 3.49)
        self.assertEqual(metocean.df_timeseries["hs"].iloc[9], 3.32)
        self.assertEqual(metocean.df_timeseries["hs"].iloc[14], 3.39)
        self.assertEqual(metocean.df_timeseries["hs"].iloc[23], 4.3133)

        # Wave period
        self.assertEqual(metocean.df_timeseries["tp"].iloc[6], 13.5)
        self.assertEqual(metocean.df_timeseries["tp"].iloc[10], 13.5)
        self.assertEqual(metocean.df_timeseries["tp"].iloc[20], 12.6867)

        # Wind speed
        self.assertEqual(metocean.df_timeseries["ws"].iloc[9], 10)
        self.assertEqual(metocean.df_timeseries["ws"].iloc[19], 13.7333)

        # Current speed
        self.assertEqual(metocean.df_timeseries["cs"].iloc[-1], 0.0)
        self.assertEqual(metocean.df_timeseries["cs"].iloc[-6], 0.0)
        self.assertEqual(metocean.df_timeseries["cs"].iloc[-16], 0.0)

    @patch.object(
        Metocean,
        "_check_timestep_consistency",
        new=_set_datetime_index_only,
    )
    def test_daylight(self):
        # For the equator
        metocean = Metocean(
            file_=self.test_file_hour,
            latitude=0,
            longitude=0,
            stat_inputs=stat_inputs(2018, 1),
        )

        metocean.get_daylight_timesteps()

        self.assertTrue(metocean.df_timeseries["light"].iloc[0])
        self.assertFalse(metocean.df_timeseries["light"].iloc[7])
        self.assertTrue(metocean.df_timeseries["light"].iloc[-6])

        # For the north pole
        metocean = Metocean(
            file_=self.test_file_hour,
            latitude=77,
            longitude=0,
            stat_inputs=stat_inputs(2018, 1),
        )

        metocean.get_daylight_timesteps()

        self.assertTrue(metocean.df_timeseries["light"].iloc[0])
        self.assertFalse(metocean.df_timeseries["light"].iloc[3])
        self.assertFalse(metocean.df_timeseries["light"].iloc[-4])
        self.assertTrue(metocean.df_timeseries["light"].iloc[-3])

    @patch.object(
        Metocean,
        "_check_timestep_consistency",
        new=_set_datetime_index_only,
    )
    def test_generateTe(self):
        metocean = Metocean(
            file_=self.test_file_hour,
            latitude=0,
            longitude=0,
            stat_inputs=stat_inputs(2018, 1, 2),
        )

        metocean.generateTe()

        self.assertTrue("te" in metocean.df_timeseries.columns)
        self.assertEqual(metocean.df_timeseries["te"].iloc[0], 13.6)

        self.assertAlmostEqual(
            metocean.df_timeseries["tp"].sum() * 0.85,
            metocean.df_timeseries["te"].sum(),
            6,
        )

        metocean.df_timeseries["te"].iloc[0] = 12

        metocean.generateTe()
        self.assertEqual(metocean.df_timeseries["te"].iloc[0], 12)

        metocean.generateTe(overwrite=True)
        self.assertEqual(metocean.df_timeseries["te"].iloc[0], 13.6)

        # Errors
        metocean = Metocean(
            file_=self.test_file_hour,
            latitude=0,
            longitude=0,
            stat_inputs=stat_inputs(2018, 1),
        )

        metocean.df_timeseries.drop(columns=["tp"], inplace=True)

        self.assertRaises(
            TypeError,
            metocean.generateTe,
        )

    def test_errors(self):
        # Input types
        self.assertRaises(
            ValueError,
            Metocean,
            self.test_file,
            "forty",
            -9,
            stat_inputs(2018, 1),
        )

        self.assertRaises(
            ValueError,
            Metocean,
            self.test_file,
            40,
            "nine",
            stat_inputs(2018, 1),
        )

        # Input ranges
        self.assertRaises(
            ValueError,
            Metocean,
            self.test_file,
            91,
            0,
            stat_inputs(2018, 1),
        )

        self.assertRaises(
            ValueError,
            Metocean,
            self.test_file,
            0,
            -181,
            stat_inputs(2018, 1),
        )

        # File path
        self.assertRaises(
            FileNotFoundError,
            Metocean,
            "other_path",
            0,
            0,
            stat_inputs(2018, 1),
        )

        # Wrong timesteps in the timeseries
        test_file_wrong = os.path.join(
            os.getcwd(),
            "tests",
            "test_files",
            "metocean",
            "metocean_dummy_wrong1.csv",
        )

        self.assertRaises(
            ValueError,
            Metocean,
            test_file_wrong,
            0,
            0,
            stat_inputs(2018, 1),
        )

        test_file_wrong = os.path.join(
            os.getcwd(),
            "tests",
            "test_files",
            "metocean",
            "metocean_dummy_wrong2.csv",
        )

        self.assertRaises(
            ValueError,
            Metocean,
            test_file_wrong,
            0,
            0,
            stat_inputs(2018, 1),
        )

    def test_check_timestep_consistency_irregular_steps(self):
        """
        Verify that an irregular timestep series raises the error
        'There is some inconsistency in timesteps'.
        """
        metocean = deepcopy(self.metocean)

        # Series with steps of 1h and 2h -> not regular
        df = pd.DataFrame({
            "datetime": pd.to_datetime([
                "2025-01-01 00:00",
                "2025-01-01 01:00",
                "2025-01-01 03:00",
            ]),
            "hs": [0.0, 0.0, 0.0],
            "ws": [0.0, 0.0, 0.0],
            "tp": [0.0, 0.0, 0.0],
            "wd": [0.0, 0.0, 0.0],
        })

        metocean.df_timeseries = df

        class DummyStatInputs:
            start_year = {"value": 2100}
            lifetime = {"value": 1}
            start_month = {"value": 1}

        with self.assertRaisesRegex(
            ValueError,
            "inconsitency in timesteps",
        ):
            metocean._check_timestep_consistency(
                DummyStatInputs(),
                False,
            )

    def test_check_timestep_consistency_subhourly_steps(self):
        """
        Verify that a timeseries with a mean timestep below 1 hour
        raises the error 'Metocean timestep is lower than 1 hour'.
        """
        metocean = deepcopy(self.metocean)

        # Regular series with a 30-minute timestep
        df = pd.DataFrame({
            "datetime": pd.date_range(
                "2025-01-01 00:00",
                periods=4,
                freq="30min",
            ),
            "hs": [0.0, 0.0, 0.0, 0.0],
            "ws": [0.0, 0.0, 0.0, 0.0],
            "tp": [0.0, 0.0, 0.0, 0.0],
            "wd": [0.0, 0.0, 0.0, 0.0],
        })

        metocean.df_timeseries = df

        class DummyStatInputs:
            start_year = {"value": 2100}
            lifetime = {"value": 1}
            start_month = {"value": 1}

        with self.assertRaisesRegex(
            ValueError,
            "timestep is lower than 1 hour",
        ):
            metocean._check_timestep_consistency(
                DummyStatInputs(),
                False,
            )

    def test_check_timestep_consistency_lifetime_not_included(self):
        """
        Verify that if the project period (start_year..end_year)
        is not included in the timeseries temporal coverage, the
        function raises the appropriate ValueError.
        """
        metocean = deepcopy(self.metocean)

        df = pd.DataFrame({
            "datetime": pd.to_datetime([
                "2020-01-01",
                "2030-01-01",
            ]),
            "hs": [0.0, 0.0],
            "ws": [0.0, 0.0],
            "tp": [0.0, 0.0],
            "wd": [0.0, 0.0],
        })

        metocean.df_timeseries = df

        class DummyStatInputs:
            start_year = {"value": 1990}
            lifetime = {"value": 2}
            start_month = {"value": 1}

        with self.assertRaisesRegex(
            ValueError,
            "lifetime of the project is not included",
        ):
            metocean._check_timestep_consistency(
                DummyStatInputs(),
                False,
            )

    def test_check_timestep_consistency_negative_values(self):
        """
        Verify that negative values in metocean variables
        (ws, hs, tp, wd) raise a ValueError.
        """
        metocean = deepcopy(self.metocean)

        class DummyStatInputs:
            start_year = {"value": 2018}
            lifetime = {"value": 1}
            start_month = {"value": 1}

        for column in ["ws", "hs", "tp", "wd"]:
            with self.subTest(column=column):
                df = metocean.df_timeseries.reset_index().copy()

                # Introduce a negative value
                df[column] = 1.0
                df.loc[0, column] = -1.0

                metocean.df_timeseries = df

                with self.assertRaisesRegex(
                    ValueError,
                    f"Negative values found in '{column}'",
                ):
                    metocean._check_timestep_consistency(
                        DummyStatInputs(),
                        False,
                    )

                # Restore original timeseries
                metocean.df_timeseries = (
                    self.metocean.df_timeseries.copy()
                )


if __name__ == "__main__":
    unittest.main()
