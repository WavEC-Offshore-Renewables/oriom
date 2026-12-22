
import logging
import requests

logger = logging.getLogger(__name__)

MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
WIND_URL = "https://api.open-meteo.com/v1/forecast"
WAVE_MODEL = "ecmwf_wam025"

# Enable deterministic weather data for testing.
SHORT_TERM_TEST_WEATHER = False
# Wave height (m), wind speed (m/s), wind direction (degrees) and current speed (m/s)
TEST_WEATHER = (1.0, 5.0, 0.0, 0.2)

FORECAST_HOURS = 72
TIMEOUT_SECONDS = 30
KMH_PER_MS = 3.6

WAVE_VARIABLES = "wave_height,wave_peak_period"
CURRENT_VARIABLES = "ocean_current_velocity"
WIND_VARIABLES = (
    "wind_speed_10m,"
    "wind_speed_120m,"
    "wind_direction_10m,"
    "wind_direction_120m"
)


class ForecastError(Exception):
    """Open-Meteo could not be reached or returned unusable data."""


def _test_weather_enabled() -> bool:
    """Check whether deterministic weather data is enabled."""
    return SHORT_TERM_TEST_WEATHER

def validate_site(site: dict) -> None:
    """Validate the site coordinates."""
    if not isinstance(site, dict):
        raise ForecastError(
            "Site must be a dictionary containing latitude and longitude."
        )

    for coordinate in ("latitude", "longitude"):
        if coordinate not in site:
            raise ForecastError(
                f"Missing '{coordinate}' in site dictionary."
            )

        try:
            value = float(site[coordinate])
        except (TypeError, ValueError) as exc:
            raise ForecastError(
                f"Invalid site coordinate '{coordinate}': "
                f"{site[coordinate]}"
            ) from exc

        if coordinate == "latitude" and not -90 <= value <= 90:
            raise ForecastError(
                f"Latitude out of range: {value}"
            )

        if coordinate == "longitude" and not -180 <= value <= 180:
            raise ForecastError(
                f"Longitude out of range: {value}"
            )


def fetch_hourly(
    url: str,
    site: dict,
    variables: str,
    **extra,
) -> dict:
    """Fetch hourly forecast data from Open-Meteo."""

    params = {
        "latitude": float(site["latitude"]),
        "longitude": float(site["longitude"]),
        "hourly": variables,
        "forecast_hours": FORECAST_HOURS,
        "timezone": "UTC",
        **extra,
    }
    try:
        response = requests.get(url, params=params, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        data = response.json()

    except requests.RequestException as exc:
        raise ForecastError(
            f"Open-Meteo request failed: {exc}"
        ) from exc

    except ValueError as exc:
        raise ForecastError(
            "Open-Meteo returned invalid JSON."
        ) from exc

    hourly = data.get("hourly")
    if not isinstance(hourly, dict):
        raise ForecastError(
            "Open-Meteo answered without hourly data: "
            f"{str(data)[:200]}"
        )

    required_variables = ["time", *variables.split(",")]
    missing_variables = [variable for variable in required_variables if variable not in hourly]
    if missing_variables:
        raise ForecastError(
            "Open-Meteo response is missing variables: "
            f"{missing_variables}"
        )

    return hourly


def forecast_csv(site: dict) -> str:
    """
    Return the next ´´FORECAST_HOURS´´ hours at the given site
    as ORIOM-compatible weather CSV text.

    Parameters
    ----------
    site : dict
        Dictionary containing latitude and longitude.

        Example:
        {
            "latitude": 54.037,
            "longitude": 5.965,
        }

    Returns
    -------
    str
        CSV text with columns:
        datetime,hs,tp,ws,wd,cs
    """

    validate_site(site)

    waves = fetch_hourly(
        MARINE_URL,
        site,
        WAVE_VARIABLES,
        models=WAVE_MODEL,
    )

    currents = fetch_hourly(
        MARINE_URL,
        site,
        CURRENT_VARIABLES,
    )

    wind = fetch_hourly(
        WIND_URL,
        site,
        WIND_VARIABLES,
        wind_speed_unit="ms",
    )

    # Check that all three forecasts cover the same timestamps.
    if not (waves["time"] == currents["time"] == wind["time"]):
        raise ForecastError(
            "Wave, current and wind forecasts cover different hours."
        )

    # Check that all arrays have the same length.
    forecast_lengths = {
        len(waves["time"]),
        len(waves["wave_height"]),
        len(waves["wave_peak_period"]),
        len(currents["ocean_current_velocity"]),
        len(wind["wind_speed_10m"]),
        len(wind["wind_direction_10m"]),
    }

    if len(forecast_lengths) != 1:
        raise ForecastError(
            "Open-Meteo returned arrays with different lengths."
        )

    rows = zip(
        waves["time"],
        waves["wave_height"],
        waves["wave_peak_period"],
        wind["wind_speed_10m"],
        wind["wind_direction_10m"],
        currents["ocean_current_velocity"],
    )

    lines = ["datetime,hs,tp,ws,wd,cs"]

    for time, hs, tp, ws, wd, cs_kmh in rows:
        values = (hs, tp, ws, wd, cs_kmh)
        if any(value is None for value in values):
            raise ForecastError(
                f"Open-Meteo has missing values for {time}."
            )

        # Convert current velocity from km/h to m/s.
        cs = round(float(cs_kmh) / KMH_PER_MS, 3)
        if _test_weather_enabled():
            hs, ws, wd, cs = TEST_WEATHER
            
        lines.append(
            f"{time.replace('T', ' ')}:00,"
            f"{hs},{tp},{ws},{wd},{cs}"
        )

    return "\n".join(lines) + "\n"
