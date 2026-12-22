
import logging
from pathlib import Path

from oriom import runner
from oriom.API.api_forecasts import forecast_csv, ForecastError
from oriom.Inputs_run import prepare_config
from oriom.inputs.get_geo_location_excel import get_site_from_excel

logger = logging.getLogger(__name__)


def main(files: list[str], address_use: list[str]) -> None:
    """Prepare and execute ORIOM simulations."""

    if len(files) != len(address_use):
        raise ValueError("Files and address_use must have the same length")

    for file_name, address in zip(files, address_use):
        # ----------------------------------------------------------
        # PREPARE CONFIGURATION
        # ----------------------------------------------------------
        config = prepare_config(file_name=file_name, address_use=address,)

        # ----------------------------------------------------------
        # METOCEAN FORECAST
        # ----------------------------------------------------------
        if config.ST:
            if not config.DIRS_OVERWRITE_PATH:
                raise ValueError(
                    "Main: If ST O&M is selected, please insert a tmp folder to save and find ST O&M data."
                )
                
            excel_path = (Path(config.EXCEL_FILE_PATH) / config.FORM_NAME)
            site = get_site_from_excel(excel_path)
            
            try:
                weather_csv = forecast_csv(site)
            except ForecastError as exc:
                logger.exception("Unable to retrieve metocean forecast for %s.", file_name)
                raise RuntimeError(f"Forecast unavailable for {file_name}: {exc}") from exc
            
            forecast_path = Path(config.DIRS_OVERWRITE_PATH) / "forecast.csv"
            forecast_path.parent.mkdir(parents=True, exist_ok=True)
            forecast_path.write_text(weather_csv, encoding="utf-8")
            logger.info(f"Metocean forecast saved to {forecast_path}")
            
        # ----------------------------------------------------------
        # EXECUTE SIMULATION
        # ----------------------------------------------------------
        runner.run(config)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    files = ["form_template"]
    address_use = ["."]

    main(files=files,address_use=address_use,)
