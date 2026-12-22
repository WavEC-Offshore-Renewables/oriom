
from pathlib import Path
import pandas as pd


def get_site_from_excel(excel_path: str | Path) -> dict:
    """
    Read site latitude and longitude from the TSA_inputs sheet.

    Expected columns:
        input | units | value
    """

    excel_path = Path(excel_path)
    if not excel_path.is_file():
        raise FileNotFoundError(f"Excel input file not found: {excel_path}")

    df = pd.read_excel(excel_path, sheet_name="TSA_inputs")

    required_columns = {"input", "value"}

    missing_columns = required_columns - set(df.columns)

    if missing_columns:
        raise ValueError(
            "TSA_inputs is missing columns: "
            f"{sorted(missing_columns)}"
        )

    # Normalize input labels.
    df["input"] = (
        df["input"]
        .astype(str)
        .str.strip()
        .str.casefold()
    )

    coordinates = {"latitude": "site latitude", "longitude": "site longitude"}

    site = {}

    for coordinate, input_label in coordinates.items():
        matches = df.loc[df["input"] == input_label, "value"]
        if len(matches) != 1:
            raise ValueError(
                f"Expected exactly one '{input_label}' "
                f"entry in TSA_inputs, found {len(matches)}."
            )

        value = pd.to_numeric(matches.iloc[0], errors="coerce")
        if pd.isna(value):
            raise ValueError(f"Invalid value for '{input_label}'.")

        site[coordinate] = float(value)

    latitude = site["latitude"]
    longitude = site["longitude"]

    if not -90 <= latitude <= 90:
        raise ValueError(f"Invalid latitude: {latitude}")

    if not -180 <= longitude <= 180:
        raise ValueError(f"Invalid longitude: {longitude}")

    return site
