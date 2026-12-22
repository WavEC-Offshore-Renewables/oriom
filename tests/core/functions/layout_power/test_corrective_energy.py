#!/usr/bin/env python3
"""
The tests deliberately use actual power timestamps and explicit metocean
power columns; no APIs, random behaviour or persistent output files are needed.
"""

import unittest
from unittest.mock import patch

import networkx as nx
import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal

from oriom.core.functions.layout_power import corrective_energy

DUMMY_OPERATIONS_STATS = [object()]

# Patch project-level constants only within tests. The production logic and
# function bodies remain real, while the expected columns are explicit.
TEST_COLS_TO_EXCLUDE = ["Shut/Fix", "Shutdown"]
TEST_COLS_TO_FILL = ["Perc_availability", "Loc"]


def make_events(rows):
    """Event fixtures: (datetime, location, action, shutdown, availability)."""
    return pd.DataFrame(
        [
            {
                "Date": pd.Timestamp(date),
                "Loc": location,
                "Shut/Fix": action,
                "Shutdown": shutdown,
                "Perc_availability": availability,
            }
            for date, location, action, shutdown, availability in rows
        ],
        columns=["Date", "Loc", "Shut/Fix", "Shutdown", "Perc_availability"],
    ).astype({"Date": "datetime64[ns]"})


def make_power(tech="wind", start="2025-01-01 08:00", values=(1000, 2000, 3000, 4000, 5000)):
    """Power fixture, already sampled hourly, with datetime as a column."""
    return pd.DataFrame({
        "datetime": pd.date_range(start, periods=len(values), freq="h"),
        f"p_{tech}": list(values),
    })


def make_merged_events():
    """Shut location A at 08:05; recover at 10:05."""
    return make_events([
        ("2025-01-01 08:05", "A", "shut", True, 80),
        ("2025-01-01 10:05", "A", "fix", True, 100),
    ])


class TestEnergyCalculation(unittest.TestCase):
    """Two historical tests retained and adapted to the new responsibility split."""

    def setUp(self):
        patches = [
            patch.object(corrective_energy, "COLS_TO_EXCLUDE", TEST_COLS_TO_EXCLUDE),
            patch.object(corrective_energy, "COLS_TO_FILL", TEST_COLS_TO_FILL),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_energy_calculation_sums_between_rows_and_repeats_last(self):
        """Regression: hourly losses are evaluated by manage, never merge.

        The old interval-sum/repeat behaviour has been removed. The same test
        now checks the exact power-loss series and that merge alone does not
        expose Power_loss_kW.
        """
        events = make_merged_events()
        power = make_power(values=(10, 10, 10, 10, 10))
        merged = corrective_energy.merge_timeseries(events.copy(deep=True), power, False)
        self.assertNotIn("Power_loss_kW", merged.columns)
        actual = corrective_energy.manage_energy_calculation(
            df_tech=events,
            series_power=pd.Series({1: 999}),
            STATISTIC_ENERGY=False,
            metocean_timeseries=power,
            tech1="wind",
            ST=False
        )
        self.assertEqual(actual["Power_loss_kW"].tolist(), [2.0, 2.0, 0.0, 0.0, 0.0])
        self.assertEqual(actual["Perc_availability"].tolist(), [80, 80, 100, 100, 100])

    def test_energy_calculation_multiple_intervals(self):
        """Out-of-order log events yield sorted, correctly calculated losses."""
        events = make_events([
            ("2025-01-01 10:05", "A", "fix", True, 100),
            ("2025-01-01 08:05", "A", "shut", True, 50),
        ])
        power = make_power(values=(10, 20, 30, 40, 50))
        actual = corrective_energy.manage_energy_calculation(
            df_tech=events,
            series_power=pd.Series({1: 999}),
            STATISTIC_ENERGY=False,
            metocean_timeseries=power,
            tech1="wind",
            ST = False
        )
        self.assertEqual(actual["Power_loss_kW"].tolist(), [5.0, 10.0, 0.0, 0.0, 0.0])
        self.assertEqual(actual.index.tolist(), list(range(5)))
        self.assertTrue(actual["datetime"].is_monotonic_increasing)


class TestCounterLoc(unittest.TestCase):
    """Specific state-machine tests for shutdown and recovery by location."""

    def test_multiple_shutdowns_accumulate_and_fixes_remove_only_target(self):
        events = make_events([
            ("2025-01-01 08:05", "A", "shut", True, 80),
            ("2025-01-01 09:05", "B", "shut", True, 50),
            ("2025-01-01 10:05", "A", "fix", True, 75),
            ("2025-01-01 11:05", "B", "fix", True, 100),
        ])
        actual = corrective_energy.counter_Loc(events)
        self.assertEqual(actual["Loc"].tolist(), [["A"], ["A", "B"], ["B"], []])
        self.assertEqual(actual["Perc_availability"].tolist(), [80, 50, 75, 100])

    def test_same_hour_keeps_last_event_but_retains_all_active_locations(self):
        events = make_events([
            ("2025-01-01 08:05", "A", "shut", True, 75),
            ("2025-01-01 08:20", "B", "shut", True, 50),
            ("2025-01-01 09:05", "A", "fix", True, 75),
        ])
        actual = corrective_energy.counter_Loc(events)
        self.assertEqual(len(actual), 2)
        self.assertEqual(actual["Loc"].tolist(), [["A", "B"], ["B"]])
        self.assertEqual(actual["Perc_availability"].tolist(), [50, 75])
        self.assertEqual(actual["datetime"].tolist(), [
            pd.Timestamp("2025-01-01 08:00"), pd.Timestamp("2025-01-01 09:00")
        ])

    def test_events_are_sorted_by_rounded_hour(self):
        events = make_events([
            ("2025-01-01 10:05", "A", "fix", True, 100),
            ("2025-01-01 08:05", "A", "shut", True, 80),
            ("2025-01-01 09:05", "B", "shut", True, 55),
        ])
        actual = corrective_energy.counter_Loc(events)
        self.assertEqual(actual["Loc"].tolist(), [["A"], ["A", "B"], ["B"]])
        self.assertTrue(actual["datetime"].is_monotonic_increasing)
        self.assertEqual(actual.index.tolist(), [0, 1, 2])

    def test_rounding_before_and_after_half_hour(self):
        events = make_events([
            ("2025-01-01 08:29", "A", "shut", True, 80),
            ("2025-01-01 08:31", "B", "shut", True, 50),
        ])
        actual = corrective_energy.counter_Loc(events)
        self.assertEqual(actual["datetime"].tolist(), [
            pd.Timestamp("2025-01-01 08:00"), pd.Timestamp("2025-01-01 09:00")
        ])
        self.assertEqual(actual["Loc"].tolist(), [["A"], ["A", "B"]])

    def test_shutdown_false_ignores_both_shut_and_fix_actions(self):
        events = make_events([
            ("2025-01-01 08:05", "A", "shut", True, 80),
            ("2025-01-01 09:05", "A", "fix", False, 80),
            ("2025-01-01 10:05", "B", "shut", False, 80),
        ])
        actual = corrective_energy.counter_Loc(events)
        self.assertEqual(actual["Loc"].tolist(), [["A"], ["A"], ["A"]])

    def test_case_insensitive_actions(self):
        events = make_events([
            ("2025-01-01 08:05", "A", "ShUt", True, 60),
            ("2025-01-01 09:05", "A", "FiX", True, 100),
        ])
        self.assertEqual(corrective_energy.counter_Loc(events)["Loc"].tolist(), [["A"], []])

    def test_duplicate_shut_does_not_duplicate_location(self):
        events = make_events([
            ("2025-01-01 08:05", "A", "shut", True, 80),
            ("2025-01-01 09:05", "A", "shut", True, 80),
        ])
        self.assertEqual(corrective_energy.counter_Loc(events)["Loc"].tolist(), [["A"], ["A"]])

    def test_fix_of_inactive_location_has_no_effect(self):
        events = make_events([
            ("2025-01-01 08:05", "A", "shut", True, 80),
            ("2025-01-01 09:05", "B", "fix", True, 80),
        ])
        self.assertEqual(corrective_energy.counter_Loc(events)["Loc"].tolist(), [["A"], ["A"]])

    def test_missing_location_is_not_added(self):
        events = make_events([
            ("2025-01-01 08:05", None, "shut", True, 80),
            ("2025-01-01 09:05", np.nan, "shut", True, 80),
            ("2025-01-01 10:05", "A", "shut", True, 70),
        ])
        self.assertEqual(corrective_energy.counter_Loc(events)["Loc"].tolist(), [[], [], ["A"]])

    def test_unsupported_action_leaves_current_state_unchanged(self):
        events = make_events([
            ("2025-01-01 08:05", "A", "shut", True, 80),
            ("2025-01-01 09:05", "A", "inspection", True, 80),
        ])
        self.assertEqual(corrective_energy.counter_Loc(events)["Loc"].tolist(), [["A"], ["A"]])

    def test_snapshots_are_independent_lists(self):
        events = make_events([
            ("2025-01-01 08:05", "A", "shut", True, 80),
            ("2025-01-01 09:05", "B", "shut", True, 50),
        ])
        actual = corrective_energy.counter_Loc(events)
        actual["Loc"].iloc[0].append("X")
        self.assertEqual(actual["Loc"].iloc[1], ["A", "B"])

    def test_date_column_removed_but_other_event_columns_retained(self):
        events = make_events([("2025-01-01 08:05", "A", "shut", True, 70)])
        events["id"] = "failure_1"
        actual = corrective_energy.counter_Loc(events)
        self.assertNotIn("Date", actual.columns)
        self.assertIn("datetime", actual.columns)
        self.assertEqual(actual["id"].tolist(), ["failure_1"])

    def test_original_dataframe_receives_datetime_column(self):
        """Document the actual current in-place side effect of the implementation."""
        events = make_events([("2025-01-01 08:05", "A", "shut", True, 80)])
        corrective_energy.counter_Loc(events)
        self.assertIn("datetime", events.columns)
        self.assertEqual(events["Loc"].tolist(), ["A"])
        self.assertEqual(events["Date"].iloc[0], pd.Timestamp("2025-01-01 08:05"))

    def test_missing_date_or_action_columns_raise_key_error(self):
        valid = make_events([("2025-01-01 08:05", "A", "shut", True, 80)])
        for column in ("Date", "Loc", "Shut/Fix", "Shutdown"):
            with self.subTest(missing_column=column):
                with self.assertRaises(KeyError):
                    corrective_energy.counter_Loc(valid.drop(columns=[column]).copy())

    def test_empty_event_table_produces_empty_table_with_datetime(self):
        events = make_events([])
        actual = corrective_energy.counter_Loc(events)
        self.assertTrue(actual.empty)
        self.assertIn("datetime", actual.columns)
        self.assertNotIn("Date", actual.columns)


class TestMergeTimeseries(unittest.TestCase):
    """Merge-only semantics; calculation of Power_loss_kW belongs to manage."""

    def setUp(self):
        for p in (
            patch.object(corrective_energy, "COLS_TO_EXCLUDE", TEST_COLS_TO_EXCLUDE),
            patch.object(corrective_energy, "COLS_TO_FILL", TEST_COLS_TO_FILL),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_merges_and_forward_fills_availability_and_location_states(self):
        power = make_power()
        actual = corrective_energy.merge_timeseries(make_merged_events(), power, False)
        self.assertEqual(actual["Perc_availability"].tolist(), [80, 80, 100, 100, 100])
        self.assertEqual(actual["Loc"].tolist(), [["A"], ["A"], [], [], []])
        self.assertEqual(actual["p_wind"].tolist(), [1000, 2000, 3000, 4000, 5000])
        self.assertNotIn("Power_loss_kW", actual.columns)

    def test_wave_branch_uses_p_wave_not_p_wind(self):
        """The tech-specific power column is left untouched for manage to use."""
        power = make_power(tech="wave", values=(100, 200, 300))
        actual = corrective_energy.merge_timeseries(make_merged_events(), power, False)
        self.assertEqual(actual["p_wave"].tolist(), [100, 200, 300])
        self.assertNotIn("p_wind", actual.columns)
        self.assertNotIn("Power_loss_kW", actual.columns)

    def test_same_hour_events_do_not_duplicate_power_rows(self):
        events = make_events([
            ("2025-01-01 08:05", "A", "shut", True, 80),
            ("2025-01-01 08:20", "B", "shut", True, 60),
            ("2025-01-01 10:05", "A", "fix", True, 80),
        ])
        actual = corrective_energy.merge_timeseries(events, make_power(), False)
        self.assertEqual(len(actual), 5)
        self.assertEqual(actual["Perc_availability"].tolist(), [60, 60, 80, 80, 80])
        self.assertEqual(actual["Loc"].tolist(), [["A", "B"], ["A", "B"], ["B"], ["B"], ["B"]])
        self.assertNotIn("Power_loss_kW", actual.columns)

    def test_no_forward_fill_before_first_event(self):
        events = make_events([("2025-01-01 09:05", "A", "shut", True, 70)])
        actual = corrective_energy.merge_timeseries(events, make_power(), False)
        self.assertTrue(pd.isna(actual["Perc_availability"].iloc[0]))
        self.assertEqual(actual["Perc_availability"].iloc[1:].tolist(), [70] * 4)
        self.assertEqual(actual["Loc"].iloc[1:].tolist(), [["A"]] * 4)
        self.assertNotIn("Power_loss_kW", actual.columns)

    def test_no_event_data_does_not_assume_full_availability(self):
        actual = corrective_energy.merge_timeseries(make_events([]), make_power(), False)
        self.assertEqual(len(actual), 5)
        self.assertTrue(actual["Perc_availability"].isna().all())
        self.assertNotIn("Power_loss_kW", actual.columns)

    def test_events_outside_power_window_do_not_create_rows(self):
        events = make_events([
            ("2025-01-01 07:05", "A", "shut", True, 60),
            ("2025-01-01 20:05", "A", "fix", True, 100),
        ])
        actual = corrective_energy.merge_timeseries(events, make_power(), False)
        self.assertEqual(len(actual), 5)
        self.assertTrue(actual["Perc_availability"].isna().all())
        self.assertNotIn("Power_loss_kW", actual.columns)

    def test_left_join_preserves_all_original_power_samples(self):
        power = make_power().iloc[::-1].reset_index(drop=True)
        before = power.copy(deep=True)
        actual = corrective_energy.merge_timeseries(make_merged_events(), power, False)
        self.assertEqual(len(actual), len(power))
        self.assertTrue(actual["datetime"].is_monotonic_increasing)
        self.assertEqual(actual.index.tolist(), [0, 1, 2, 3, 4])
        self.assertEqual(actual["p_wind"].tolist(), [1000, 2000, 3000, 4000, 5000])
        assert_frame_equal(power, before)

    def test_intermediate_event_fields_are_excluded(self):
        actual = corrective_energy.merge_timeseries(make_merged_events(), make_power(), False)
        self.assertNotIn("Shut/Fix", actual.columns)
        self.assertNotIn("Shutdown", actual.columns)
        self.assertNotIn("Date", actual.columns)
        self.assertIn("Loc", actual.columns)

    def test_zero_availability_loses_all_power(self):
        """The availability state is zero; actual kW loss is tested in manage."""
        events = make_events([("2025-01-01 08:05", "A", "shut", True, 0)])
        power = make_power(values=(200, 300))
        merged = corrective_energy.merge_timeseries(events, power, False)
        self.assertEqual(merged["Perc_availability"].tolist(), [0, 0])
        self.assertEqual(merged["p_wind"].tolist(), [200, 300])
        self.assertNotIn("Power_loss_kW", merged.columns)

    def test_full_availability_loses_no_power(self):
        events = make_events([("2025-01-01 08:05", "A", "fix", True, 100)])
        merged = corrective_energy.merge_timeseries(events, make_power(), False)
        self.assertEqual(merged["Perc_availability"].tolist(), [100] * 5)
        self.assertNotIn("Power_loss_kW", merged.columns)

    def test_missing_technology_power_column_raises_key_error(self):
        """Power columns are validated by manage, not by merge_timeseries."""
        merged = corrective_energy.merge_timeseries(make_merged_events(), make_power("wind"), False)
        self.assertIn("p_wind", merged)
        self.assertNotIn("p_wave", merged)
        with self.assertRaises(KeyError):
            corrective_energy.manage_energy_calculation(
                make_merged_events(), pd.Series({1: 999}), False,
                make_power("wind"), "wave", False
            )

    def test_missing_forward_fill_column_raises_key_error(self):
        with patch.object(corrective_energy, "COLS_TO_FILL", ["nonexistent_column"]):
            with self.assertRaises(KeyError):
                corrective_energy.merge_timeseries(make_merged_events(), make_power(), False)

    def test_power_dataframe_is_not_modified(self):
        power = make_power()
        before = power.copy(deep=True)
        corrective_energy.merge_timeseries(make_merged_events(), power, False)
        assert_frame_equal(power, before)

    def test_rounded_event_timestamps_match_hourly_power_samples(self):
        events = make_events([
            ("2025-01-01 08:29", "A", "shut", True, 75),
            ("2025-01-01 09:31", "A", "fix", True, 100),
        ])
        power = make_power(values=(100, 200, 300, 400))
        merged = corrective_energy.merge_timeseries(events, power, False)
        self.assertEqual(merged["Perc_availability"].tolist(), [75, 75, 100, 100])
        self.assertEqual(merged["Loc"].tolist(), [["A"], ["A"], [], []])

    def test_merge_accepts_multiple_technology_power_columns(self):
        power = make_power()
        power["p_wave"] = [10, 20, 30, 40, 50]
        merged = corrective_energy.merge_timeseries(make_merged_events(), power, False)
        self.assertEqual(merged["p_wind"].tolist(), power["p_wind"].tolist())
        self.assertEqual(merged["p_wave"].tolist(), power["p_wave"].tolist())
        self.assertNotIn("Power_loss_kW", merged.columns)

    def test_merge_preserves_all_metocean_fields(self):
        power = make_power()
        power["Hs"] = [0.5, 0.6, 0.8, 1.0, 1.2]
        merged = corrective_energy.merge_timeseries(make_merged_events(), power, False)
        self.assertEqual(merged["Hs"].tolist(), power["Hs"].tolist())

    def test_merge_calls_counter_loc_once(self):
        with patch.object(corrective_energy, "counter_Loc", wraps=corrective_energy.counter_Loc) as counter:
            actual = corrective_energy.merge_timeseries(make_merged_events(), make_power(), False)
        counter.assert_called_once()
        self.assertEqual(len(actual), 5)

    def test_multiple_calls_have_independent_outputs(self):
        first = corrective_energy.merge_timeseries(make_merged_events(), make_power(), False)
        second = corrective_energy.merge_timeseries(make_merged_events(), make_power(), False)
        first.at[0, "Loc"].append("EXTRA")
        self.assertEqual(second.at[0, "Loc"], ["A"])


class TestManageEnergyCalculation(unittest.TestCase):
    """The actual power-loss calculation now lives exclusively in this function."""

    def setUp(self):
        for p in (
            patch.object(corrective_energy, "COLS_TO_EXCLUDE", TEST_COLS_TO_EXCLUDE),
            patch.object(corrective_energy, "COLS_TO_FILL", TEST_COLS_TO_FILL),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_non_statistical_wind_uses_hourly_power(self):
        actual = corrective_energy.manage_energy_calculation(
            make_merged_events(), pd.Series({1: 100000}), False,
            make_power(), "wind", False
        )
        self.assertEqual(actual["Power_loss_kW"].tolist(), [200, 400, 0, 0, 0])
        self.assertEqual(actual["Perc_availability"].tolist(), [80, 80, 100, 100, 100])

    def test_non_statistical_wave_uses_wave_power(self):
        actual = corrective_energy.manage_energy_calculation(
            make_merged_events(), pd.Series({1: 100000}), False,
            make_power("wave", values=(10, 20, 30)), "wave", False
        )
        self.assertEqual(actual["Power_loss_kW"].tolist(), [2, 4, 0])

    def test_statistical_monthly_power_mapped_by_month(self):
        events = make_events([
            ("2025-01-31 23:05", "A", "shut", True, 80),
            ("2025-02-01 00:05", "A", "shut", True, 50),
        ])
        power = make_power(start="2025-01-31 23:00", values=(10, 20, 30))
        actual = corrective_energy.manage_energy_calculation(
            events, pd.Series({1: 1000, 2: 2000}), True, power, "wind", False
        )
        self.assertEqual(actual["Power_loss_kW"].tolist(), [200, 1000, 1000])
        self.assertEqual(actual["Perc_availability"].tolist(), [80, 50, 50])
        self.assertEqual(actual["p_wind"].tolist(), [10, 20, 30])

    def test_statistical_branch_uses_monthly_power_not_hourly_power(self):
        events = make_events([("2025-01-01 08:05", "A", "shut", True, 40)])
        actual = corrective_energy.manage_energy_calculation(
            events, pd.Series({1: 3000}), True,
            make_power(values=(100, 200)), "wind", False
        )
        self.assertEqual(actual["Power_loss_kW"].tolist(), [1800, 1800])

    def test_statistical_missing_month_yields_nan_not_implicit_zero(self):
        events = make_events([("2025-02-01 08:05", "A", "shut", True, 60)])
        power = make_power(start="2025-02-01 08:00", values=(100, 200))
        actual = corrective_energy.manage_energy_calculation(
            events, pd.Series({1: 1000}), True, power, "wind", False
        )
        self.assertTrue(actual["Power_loss_kW"].isna().all())

    def test_statistical_branch_does_not_require_tech_specific_power_column(self):
        events = make_events([("2025-01-01 08:05", "A", "shut", True, 50)])
        only_datetime = make_power()[["datetime"]].copy()
        actual = corrective_energy.manage_energy_calculation(
            events, pd.Series({1: 800}), True, only_datetime, "wave", False
        )
        self.assertEqual(actual["Power_loss_kW"].tolist(), [400] * 5)

    def test_non_statistical_branch_requires_correct_power_column(self):
        with self.assertRaises(KeyError):
            corrective_energy.manage_energy_calculation(
                make_merged_events(), pd.Series({1: 100}), False,
                make_power(), "wave", False
            )

    def test_before_first_event_loss_is_nan(self):
        events = make_events([("2025-01-01 09:05", "A", "shut", True, 50)])
        actual = corrective_energy.manage_energy_calculation(
            events, pd.Series({1: 1000}), False, make_power(), "wind", False
        )
        self.assertTrue(pd.isna(actual["Power_loss_kW"].iloc[0]))
        self.assertEqual(actual["Power_loss_kW"].iloc[1:].tolist(), [1000, 1500, 2000, 2500])

    def test_zero_availability_gives_full_power_loss(self):
        events = make_events([("2025-01-01 08:05", "A", "shut", True, 0)])
        actual = corrective_energy.manage_energy_calculation(
            events, pd.Series({1: 900}), False,
            make_power(values=(200, 300)), "wind", False
        )
        self.assertEqual(actual["Power_loss_kW"].tolist(), [200, 300])

    def test_full_availability_gives_zero_loss(self):
        events = make_events([("2025-01-01 08:05", "A", "fix", True, 100)])
        actual = corrective_energy.manage_energy_calculation(
            events, pd.Series({1: 900}), False,
            make_power(values=(200, 300)), "wind", False
        )
        self.assertEqual(actual["Power_loss_kW"].tolist(), [0, 0])

    def test_events_sorted_inplace_and_merged_rows_reset(self):
        events = make_events([
            ("2025-01-01 10:05", "A", "fix", True, 100),
            ("2025-01-01 08:05", "A", "shut", True, 60),
        ])
        result = corrective_energy.manage_energy_calculation(
            events, pd.Series({1: 1500}), False, make_power(), "wind", False
        )
        self.assertTrue(events["Date"].is_monotonic_increasing)
        self.assertEqual(events.index.tolist(), [0, 1])
        self.assertEqual(result.index.tolist(), list(range(5)))
        self.assertEqual(result["Power_loss_kW"].tolist(), [400, 800, 0, 0, 0])

    def test_merge_called_without_obsolete_tech_argument(self):
        with patch.object(corrective_energy, "merge_timeseries", wraps=corrective_energy.merge_timeseries) as mocked:
            result = corrective_energy.manage_energy_calculation(
                make_merged_events(), pd.Series({1: 1000}), False, make_power(), "wind", False
            )
        mocked.assert_called_once()
        self.assertEqual(len(mocked.call_args.args), 3)
        self.assertEqual(len(result), 5)

    def test_non_statistical_branch_ignores_monthly_power_values(self):
        first = corrective_energy.manage_energy_calculation(
            make_merged_events(), pd.Series({1: 1}), False, make_power(), "wind", False
        )
        second = corrective_energy.manage_energy_calculation(
            make_merged_events(), pd.Series({1: 100000}), False, make_power(), "wind", False
        )
        self.assertEqual(first["Power_loss_kW"].tolist(), second["Power_loss_kW"].tolist())

    def test_missing_event_loss_is_nan_for_both_modes(self):
        events = make_events([("2025-01-01 09:05", "A", "shut", True, 70)])
        for mode in (False, True):
            with self.subTest(statistical=mode):
                actual = corrective_energy.manage_energy_calculation(
                    events.copy(deep=True), pd.Series({1: 1000}), mode,
                    make_power(values=(100, 200)), "wind", False
                )
                self.assertTrue(pd.isna(actual["Power_loss_kW"].iloc[0]))
                self.assertEqual(actual["Power_loss_kW"].iloc[1], 60 if not mode else 300)


class TestCorrectiveLayoutBasicChecks(unittest.TestCase):
    """Preserved original validation tests for corrective_layout."""

    def setUp(self):
        self.log_events = pd.DataFrame({
            "Date": pd.to_datetime(["2025-01-01 00:00:00"]),
            "event": ["failure"],
        })

    def _invoke(self, **kwargs):
        return corrective_energy.corrective_layout(
            log_events=self.log_events,
            start_year=2025,
            start_month=1,
            n_lifetime=1,
            operations_corrective_stat=DUMMY_OPERATIONS_STATS,
            find_element_class=lambda *args, **kw: None,
            **kwargs,
        )

    def test_error_when_wtg_devices_but_no_graph(self):
        with self.assertRaisesRegex(ValueError, "n_device_wtg defined and graph missing"):
            self._invoke(n_device_wtg=10, G_wind=None)

    def test_error_when_wec_devices_but_no_graph(self):
        with self.assertRaisesRegex(ValueError, "n_device_wec defined and graph missing"):
            self._invoke(n_device_wec=5, G_wave=None)

    def test_error_when_pv_devices_but_no_graph(self):
        with self.assertRaisesRegex(ValueError, "n_device_pv defined and graph missing"):
            self._invoke(n_device_pv=100, G_pv=None)

    def test_returns_empty_dfs_when_no_devices_defined(self):
        """Updated API returns (power-loss dfs, raw percentage dfs)."""
        actual, raw = self._invoke()
        self.assertEqual(set(actual), {"wind", "wave", "pv"})
        self.assertEqual(set(raw), {"wind", "wave", "pv"})
        self.assertTrue(all(df.empty for df in actual.values()))
        self.assertTrue(all(df.empty for df in raw.values()))

    @patch("oriom.core.functions.layout_power.corrective_energy.return_percentage")
    def test_log_events_filter_excludes_inspections_and_mobilisations(self, mock_return_percentage):
        log = pd.DataFrame({
            "Date": pd.date_range("2025-01-01", periods=6, freq="h"),
            "event": [
                "failure", "inspection_site", "mobilisation",
                "mobilisation_merged", "inspection_port", "failure",
            ],
        })
        mock_return_percentage.return_value = pd.DataFrame({
            "Date": pd.to_datetime(["2025-01-01 00:00", "2025-01-01 05:00"]),
            "Perc_availability": [100.0, 100.0],
        })
        graph = nx.DiGraph()
        graph.add_node(1)
        # The filter is independent of the statistical branch's known bug.
        with patch.object(corrective_energy, "manage_energy_calculation", return_value=pd.DataFrame()):
            actual, raw = corrective_energy.corrective_layout(
                log_events=log,
                start_year=2025,
                start_month=1,
                n_lifetime=1,
                operations_corrective_stat=DUMMY_OPERATIONS_STATS,
                find_element_class=lambda *args, **kwargs: None,
                n_device_wtg=10,
                G_wind=graph,
                dict_power_wind={1: 1000.0},
                STATISTIC_ENERGY=True,
            )
        passed_log = mock_return_percentage.call_args.kwargs["log_events"]
        self.assertEqual(passed_log["event"].tolist(), ["failure", "failure"])
        self.assertTrue(actual["wind"].empty)
        self.assertEqual(len(raw["wind"]), 2)


@patch.object(corrective_energy, "COLS_TO_FILL", TEST_COLS_TO_FILL)
@patch.object(corrective_energy, "COLS_TO_EXCLUDE", TEST_COLS_TO_EXCLUDE)
class TestCorrectiveLayoutWind(unittest.TestCase):
    """Preserved wind regression tests using the real energy calculations."""

    def setUp(self):
        self.log_events = pd.DataFrame({
            "Date": pd.to_datetime(["2025-01-01 08:05", "2025-01-01 09:05"]),
            "event": ["failure", "repair"],
        })
        self.G_wind = nx.DiGraph()
        self.G_wind.add_node(1)

    @patch("oriom.core.functions.layout_power.corrective_energy.return_percentage")
    def test_wind_statistic_energy_uses_monthly_power_and_percentage(self, mock_return_percentage):
        """Statistical O&M now returns a DataFrame and its exact monthly losses."""
        mock_return_percentage.return_value = make_events([
            ("2025-01-01 08:05", "A", "fix", True, 100),
            ("2025-01-01 09:05", "A", "shut", True, 50),
        ])
        actual, raw = corrective_energy.corrective_layout(
            log_events=self.log_events,
            start_year=2025,
            start_month=1,
            n_lifetime=1,
            operations_corrective_stat=DUMMY_OPERATIONS_STATS,
            find_element_class=lambda *args, **kwargs: None,
            n_device_wtg=10,
            G_wind=self.G_wind,
            dict_power_wind={1: 1000.0},
            metocean_timeseries=make_power(values=(75, 900)),
            STATISTIC_ENERGY=True,
        )
        self.assertEqual(actual["wind"]["Power_loss_kW"].tolist(), [0.0, 500.0])
        self.assertEqual(actual["wind"]["Perc_availability"].tolist(), [100.0, 50.0])
        self.assertTrue(actual["wave"].empty)
        self.assertTrue(actual["pv"].empty)
        self.assertEqual(len(raw["wind"]), 2)
        mock_return_percentage.assert_called_once()
        self.assertEqual(mock_return_percentage.call_args.kwargs["tech"], "wind")

    @patch("oriom.core.functions.layout_power.corrective_energy.return_percentage")
    def test_wind_non_statistic_energy_uses_metocean_timeseries(self, mock_return_percentage):
        mock_return_percentage.return_value = make_merged_events()
        actual, raw = corrective_energy.corrective_layout(
            log_events=self.log_events,
            start_year=2025,
            start_month=1,
            n_lifetime=1,
            operations_corrective_stat=DUMMY_OPERATIONS_STATS,
            find_element_class=lambda *args, **kwargs: None,
            n_device_wtg=5,
            G_wind=self.G_wind,
            dict_power_wind={1: 500.0},
            metocean_timeseries=make_power(),
            STATISTIC_ENERGY=False,
        )
        self.assertEqual(actual["wind"]["Power_loss_kW"].tolist(), [200, 400, 0, 0, 0])
        self.assertEqual(actual["wind"]["Loc"].tolist(), [["A"], ["A"], [], [], []])
        self.assertEqual(len(raw["wind"]), 2)
        self.assertTrue(actual["wave"].empty)
        self.assertTrue(actual["pv"].empty)


@patch.object(corrective_energy, "COLS_TO_FILL", TEST_COLS_TO_FILL)
@patch.object(corrective_energy, "COLS_TO_EXCLUDE", TEST_COLS_TO_EXCLUDE)
class TestCorrectiveLayoutWave(unittest.TestCase):
    """Preserved wave regression tests using the new two-stage calculation."""

    def setUp(self):
        self.log_events = pd.DataFrame({
            "Date": pd.to_datetime(["2025-01-01 08:05", "2025-01-01 09:05"]),
            "event": ["failure", "repair"],
        })
        self.G_wave = nx.DiGraph()
        self.G_wave.add_node(1)

    @patch("oriom.core.functions.layout_power.corrective_energy.return_percentage")
    def test_wave_non_statistic_energy_uses_metocean_timeseries(self, mock_return_percentage):
        mock_return_percentage.return_value = make_merged_events()
        actual, raw = corrective_energy.corrective_layout(
            log_events=self.log_events,
            start_year=2025,
            start_month=1,
            n_lifetime=1,
            operations_corrective_stat=DUMMY_OPERATIONS_STATS,
            find_element_class=lambda *args, **kwargs: None,
            n_device_wec=5,
            G_wave=self.G_wave,
            dict_power_wave={1: 500.0},
            metocean_timeseries=make_power(tech="wave", values=(10, 20, 30, 40, 50)),
            STATISTIC_ENERGY=False,
        )
        self.assertEqual(actual["wave"]["Power_loss_kW"].tolist(), [2, 4, 0, 0, 0])
        self.assertEqual(actual["wave"]["Perc_availability"].tolist(), [80, 80, 100, 100, 100])
        self.assertEqual(len(raw["wave"]), 2)
        self.assertTrue(actual["wind"].empty)
        self.assertTrue(actual["pv"].empty)

    @patch("oriom.core.functions.layout_power.corrective_energy.return_percentage")
    def test_wave_statistic_energy_uses_monthly_power(self, mock_return_percentage):
        mock_return_percentage.return_value = make_events([
            ("2025-01-01 08:05", "A", "shut", True, 90),
            ("2025-01-01 09:05", "A", "shut", True, 50),
        ])
        actual, raw = corrective_energy.corrective_layout(
            log_events=self.log_events,
            start_year=2025,
            start_month=1,
            n_lifetime=1,
            operations_corrective_stat=DUMMY_OPERATIONS_STATS,
            find_element_class=lambda *args, **kwargs: None,
            n_device_wec=10,
            G_wave=self.G_wave,
            dict_power_wave={1: 2000.0},
            metocean_timeseries=make_power(tech="wave", values=(111, 222)),
            STATISTIC_ENERGY=True,
        )
        self.assertEqual(actual["wave"]["Power_loss_kW"].tolist(), [200.0, 1000.0])
        self.assertEqual(actual["wave"]["Perc_availability"].tolist(), [90, 50])
        self.assertEqual(len(raw["wave"]), 2)
        self.assertTrue(actual["wind"].empty)
        self.assertTrue(actual["pv"].empty)


class TestCorrectiveLayoutMultipleTechnologies(unittest.TestCase):
    """Ensure wind and wave are independent when calculated in the same call."""

    @patch.object(corrective_energy, "COLS_TO_FILL", TEST_COLS_TO_FILL)
    @patch.object(corrective_energy, "COLS_TO_EXCLUDE", TEST_COLS_TO_EXCLUDE)
    @patch("oriom.core.functions.layout_power.corrective_energy.return_percentage")
    def test_combined_wind_wave_produce_independent_losses(self, mock_return_percentage):
        def make_branch(*args, **kwargs):
            if kwargs["tech"] == "wind":
                return make_events([("2025-01-01 08:05", "A", "shut", True, 80)])
            if kwargs["tech"] == "wave":
                return make_events([("2025-01-01 08:05", "B", "shut", True, 50)])
            raise AssertionError(f"Unknown technology: {kwargs['tech']}")

        mock_return_percentage.side_effect = make_branch
        power = make_power(values=(1000, 2000))
        power["p_wave"] = [200, 400]
        graph = nx.DiGraph()
        graph.add_node(1)
        actual, raw = corrective_energy.corrective_layout(
            log_events=pd.DataFrame({
                "Date": pd.to_datetime(["2025-01-01 08:00"]),
                "event": ["failure"],
            }),
            start_year=2025,
            start_month=1,
            n_lifetime=1,
            operations_corrective_stat=DUMMY_OPERATIONS_STATS,
            find_element_class=lambda *args, **kwargs: None,
            n_device_wtg=1,
            n_device_wec=1,
            G_wind=graph,
            G_wave=graph,
            dict_power_wind={1: 12345},
            dict_power_wave={1: 12345},
            metocean_timeseries=power,
            STATISTIC_ENERGY=False,
        )
        self.assertEqual(actual["wind"]["Power_loss_kW"].tolist(), [200, 400])
        self.assertEqual(actual["wave"]["Power_loss_kW"].tolist(), [100, 200])
        self.assertEqual(actual["wind"]["Loc"].tolist(), [["A"], ["A"]])
        self.assertEqual(actual["wave"]["Loc"].tolist(), [["B"], ["B"]])
        self.assertEqual(len(raw["wind"]), 1)
        self.assertEqual(len(raw["wave"]), 1)
        self.assertTrue(actual["pv"].empty)
        self.assertEqual(mock_return_percentage.call_count, 2)


class TestCorrectiveLayoutPV(unittest.TestCase):
    """Preserved PV regression with the new tuple return value."""

    @patch("oriom.core.functions.layout_power.corrective_energy.calculate_energy_loss_pv")
    @patch("oriom.core.functions.layout_power.corrective_energy.aux_functions.convert_stringtime")
    @patch("oriom.core.functions.layout_power.corrective_energy.return_percentage")
    def test_pv_branch_calls_calculate_energy_loss_and_sets_power_loss(
        self, mock_return_percentage, mock_convert_stringtime, mock_calc_energy_loss_pv
    ):
        log_events = pd.DataFrame({
            "Date": pd.to_datetime(["2025-01-10", "2025-01-20"]),
            "event": ["failure", "repair"],
        })
        mock_return_percentage.return_value = pd.DataFrame({
            "Date": ["2025-01-10 00:00:00", "2025-01-20 00:00:00"],
            "Perc_availability": [100.0, 80.0],
        })

        def fake_convert_stringtime(df, dt_column):
            df[dt_column] = pd.to_datetime(df[dt_column])
            return df

        mock_convert_stringtime.side_effect = fake_convert_stringtime
        mock_calc_energy_loss_pv.return_value = 50.0
        dict_power_pv = pd.DataFrame({month: {h: 50.0 for h in range(24)} for month in range(1, 13)})
        graph = nx.DiGraph()
        graph.add_node(1)
        actual, raw = corrective_energy.corrective_layout(
            log_events=log_events,
            start_year=2025,
            start_month=1,
            n_lifetime=1,
            operations_corrective_stat=DUMMY_OPERATIONS_STATS,
            find_element_class=lambda *args, **kwargs: None,
            n_device_pv=20,
            G_pv=graph,
            dict_power_pv=dict_power_pv,
            degradation_rate=0.5,
            n_strings_per_inv=1,
            n_modules_per_strings=1,
            max_failure_module=1,
        )
        self.assertTrue(actual["wind"].empty)
        self.assertTrue(actual["wave"].empty)
        self.assertEqual(actual["pv"]["Power_loss_kW"].tolist(), [50.0, 50.0])
        self.assertEqual(mock_calc_energy_loss_pv.call_count, 2)
        mock_convert_stringtime.assert_called_once()
        self.assertIn("Date", mock_convert_stringtime.call_args.kwargs["df"].columns)
        self.assertIs(raw["pv"], actual["pv"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
