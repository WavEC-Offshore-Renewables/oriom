
import os
import unittest
from unittest.mock import Mock, patch

from oriom.API import api_forecasts


class TestApiForecasts(unittest.TestCase):

    def setUp(self):
        self.site = {
            "latitude": 54.037,
            "longitude": 5.965,
        }

        self.times = [
            "2026-12-21T00:00",
            "2026-12-21T01:00",
        ]

        self.waves = {
            "hourly": {
                "time": self.times,
                "wave_height": [1.2, 1.3],
                "wave_peak_period": [8.0, 8.2],
            }
        }

        self.currents = {
            "hourly": {
                "time": self.times,
                "ocean_current_velocity": [3.6, 7.2],
            }
        }

        self.wind = {
            "hourly": {
                "time": self.times,
                "wind_speed_10m": [5.0, 6.0],
                "wind_speed_120m": [8.0, 9.0],
                "wind_direction_10m": [180, 190],
                "wind_direction_120m": [185, 195],
            }
        }

    def _mock_response(self, data, status_code=200):
        """Create a mock HTTP response."""

        response = Mock()
        response.status_code = status_code
        response.text = str(data)
        response.json.return_value = data

        if status_code >= 400:
            response.raise_for_status.side_effect = (
                api_forecasts.requests.HTTPError(
                    f"HTTP {status_code}"
                )
            )

        return response

    def _mock_api_requests(self):
        """Return mocked responses for waves, currents and wind."""

        return [
            self._mock_response(self.waves),
            self._mock_response(self.currents),
            self._mock_response(self.wind),
        ]

    @patch("oriom.API.api_forecasts.requests.get")
    @patch("oriom.API.api_forecasts._test_weather_enabled", return_value=False)
    def test_forecast_csv_returns_expected_data(
        self,
        m_test_weather,
        m_get,
    ):
        """Forecast data is converted into ORIOM CSV format."""

        m_get.side_effect = self._mock_api_requests()

        result = api_forecasts.forecast_csv(self.site)

        expected = (
            "datetime,hs,tp,ws,wd,cs\n"
            "2026-12-21 00:00:00,1.2,8.0,5.0,180,1.0\n"
            "2026-12-21 01:00:00,1.3,8.2,6.0,190,2.0\n"
        )

        self.assertEqual(result, expected)
        self.assertEqual(m_get.call_count, 3)

    @patch("oriom.API.api_forecasts.requests.get")
    @patch("oriom.API.api_forecasts._test_weather_enabled", return_value=False)
    def test_forecast_csv_passes_site_coordinates(
        self,
        m_test_weather,
        m_get,
    ):
        """All API requests use the supplied site coordinates."""

        m_get.side_effect = self._mock_api_requests()

        api_forecasts.forecast_csv(self.site)

        for call in m_get.call_args_list:
            params = call.kwargs["params"]

            self.assertEqual(
                params["latitude"],
                self.site["latitude"],
            )
            self.assertEqual(
                params["longitude"],
                self.site["longitude"],
            )

    @patch("oriom.API.api_forecasts.requests.get")
    @patch("oriom.API.api_forecasts._test_weather_enabled", return_value=False)
    def test_forecast_csv_raises_when_timestamps_differ(
        self,
        m_test_weather,
        m_get,
    ):
        """Different timestamps between APIs must raise ForecastError."""

        currents = {
            "hourly": {
                "time": [
                    "2026-12-21T01:00",
                    "2026-12-21T02:00",
                ],
                "ocean_current_velocity": [3.6, 7.2],
            }
        }

        m_get.side_effect = [
            self._mock_response(self.waves),
            self._mock_response(currents),
            self._mock_response(self.wind),
        ]

        with self.assertRaises(api_forecasts.ForecastError):
            api_forecasts.forecast_csv(self.site)

    @patch("oriom.API.api_forecasts.requests.get")
    def test_forecast_csv_raises_when_request_fails(self, m_get):
        """Connection errors must be converted into ForecastError."""

        m_get.side_effect = api_forecasts.requests.ConnectionError(
            "Connection failed"
        )

        with self.assertRaises(api_forecasts.ForecastError):
            api_forecasts.forecast_csv(self.site)

    @patch("oriom.API.api_forecasts.requests.get")
    def test_forecast_csv_raises_when_http_status_is_invalid(self, m_get):
        """HTTP errors must be converted into ForecastError."""

        response = self._mock_response(
            data={},
            status_code=500,
        )
        m_get.return_value = response

        with self.assertRaises(api_forecasts.ForecastError):
            api_forecasts.forecast_csv(self.site)

    @patch("oriom.API.api_forecasts.requests.get")
    def test_forecast_csv_raises_when_hourly_data_is_missing(self, m_get):
        """An API response without hourly data must raise ForecastError."""

        m_get.return_value = self._mock_response({})

        with self.assertRaises(api_forecasts.ForecastError):
            api_forecasts.forecast_csv(self.site)

    @patch("oriom.API.api_forecasts.requests.get")
    @patch("oriom.API.api_forecasts._test_weather_enabled", return_value=False)
    def test_forecast_csv_raises_when_value_is_missing(
        self,
        m_test_weather,
        m_get,
    ):
        """Missing values must raise ForecastError."""

        waves = {
            "hourly": {
                "time": self.times,
                "wave_height": [None, 1.3],
                "wave_peak_period": [8.0, 8.2],
            }
        }

        m_get.side_effect = [
            self._mock_response(waves),
            self._mock_response(self.currents),
            self._mock_response(self.wind),
        ]

        with self.assertRaises(api_forecasts.ForecastError):
            api_forecasts.forecast_csv(self.site)

    @patch("oriom.API.api_forecasts.requests.get")
    @patch("oriom.API.api_forecasts._test_weather_enabled", return_value=True)
    def test_forecast_csv_uses_test_weather(
        self,
        m_test_weather,
        m_get,
    ):
        """Test weather replaces hs, ws, wd and cs, but not tp."""

        m_get.side_effect = self._mock_api_requests()

        result = api_forecasts.forecast_csv(self.site)

        expected = (
            "datetime,hs,tp,ws,wd,cs\n"
            "2026-12-21 00:00:00,1.0,8.0,5.0,0.0,0.2\n"
            "2026-12-21 01:00:00,1.0,8.2,5.0,0.0,0.2\n"
        )

        self.assertEqual(result, expected)

    @patch.dict(os.environ, {"SHORT_TERM_TEST_WEATHER": "false"})
    def test_test_weather_disabled_from_environment(self):
        """Test weather can be disabled through an environment variable."""

        self.assertFalse(
            api_forecasts._test_weather_enabled()
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
