
import os
import tempfile
import unittest
import pandas as pd

from oriom.inputs.get_geo_location_excel import get_site_from_excel


class TestGeoLocationExcel(unittest.TestCase):

    def setUp(self):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_ctx.cleanup)

        self.base_dir = self.tmp_ctx.name
        self.excel_path = os.path.join(
            self.base_dir,
            "test_form.xlsx",
        )

    def _create_excel(self, data):
        """Create a temporary Excel file with TSA_inputs sheet."""

        df = pd.DataFrame(data)

        with pd.ExcelWriter(
            self.excel_path,
            engine="openpyxl",
        ) as writer:
            df.to_excel(
                writer,
                sheet_name="TSA_inputs",
                index=False,
            )

    def test_reads_latitude_and_longitude(self):
        """Latitude and longitude are correctly extracted."""

        self._create_excel({
            "input": [
                "Site latitude",
                "Site longitude",
                "Other parameter",
            ],
            "units": [
                "degree",
                "degree",
                "m",
            ],
            "value": [
                54.037,
                5.965,
                100,
            ],
        })

        result = get_site_from_excel(self.excel_path)

        self.assertEqual(
            result,
            {
                "latitude": 54.037,
                "longitude": 5.965,
            },
        )

    def test_reads_coordinates_case_insensitive(self):
        """Coordinate labels are matched independently of capitalization."""

        self._create_excel({
            "input": [
                "SITE LATITUDE",
                "site longitude",
            ],
            "units": [
                "degree",
                "degree",
            ],
            "value": [
                54.037,
                5.965,
            ],
        })

        result = get_site_from_excel(self.excel_path)

        self.assertAlmostEqual(result["latitude"], 54.037)
        self.assertAlmostEqual(result["longitude"], 5.965)

    def test_raises_when_latitude_is_missing(self):
        """Missing latitude must raise ValueError."""

        self._create_excel({
            "input": ["Site longitude"],
            "units": ["degree"],
            "value": [5.965],
        })

        with self.assertRaises(ValueError):
            get_site_from_excel(self.excel_path)

    def test_raises_when_longitude_is_missing(self):
        """Missing longitude must raise ValueError."""

        self._create_excel({
            "input": ["Site latitude"],
            "units": ["degree"],
            "value": [54.037],
        })

        with self.assertRaises(ValueError):
            get_site_from_excel(self.excel_path)

    def test_raises_when_coordinate_is_not_numeric(self):
        """Non-numeric coordinate values must raise ValueError."""

        self._create_excel({
            "input": [
                "Site latitude",
                "Site longitude",
            ],
            "units": [
                "degree",
                "degree",
            ],
            "value": [
                "not-a-number",
                5.965,
            ],
        })

        with self.assertRaises(ValueError):
            get_site_from_excel(self.excel_path)

    def test_raises_when_coordinate_is_duplicated(self):
        """A coordinate must occur exactly once."""

        self._create_excel({
            "input": [
                "Site latitude",
                "Site latitude",
                "Site longitude",
            ],
            "units": [
                "degree",
                "degree",
                "degree",
            ],
            "value": [
                54.037,
                54.100,
                5.965,
            ],
        })

        with self.assertRaises(ValueError):
            get_site_from_excel(self.excel_path)

    def test_raises_when_file_does_not_exist(self):
        """A missing Excel file must raise FileNotFoundError."""

        missing_path = os.path.join(
            self.base_dir,
            "missing.xlsx",
        )

        with self.assertRaises(FileNotFoundError):
            get_site_from_excel(missing_path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
