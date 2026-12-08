"""Risk bands from measured NCRB 2024 data (not the 2026 projection).

Rate = 2024 total reported cases / projected 2024 population (lakhs), from the same
training table the city history uses. Thresholds are cases per lakh residents.
"""

from functools import lru_cache
from pathlib import Path

import pandas as pd

TRAINING_DATA = Path(__file__).resolve().parents[2] / "data" / "processed" / "training_data.csv"
RED_MIN_PER_LAKH = 600.0
YELLOW_MIN_PER_LAKH = 300.0
BASIS = "NCRB 2024 reported cases per lakh residents"


def band_for_rate(rate_per_lakh: float) -> str:
    if rate_per_lakh >= RED_MIN_PER_LAKH:
        return "RED"
    if rate_per_lakh >= YELLOW_MIN_PER_LAKH:
        return "YELLOW"
    return "GREEN"


def compute_city_bands(training_csv: Path = TRAINING_DATA) -> dict[str, dict]:
    """city -> {"rate": cases per lakh (1 dp), "band": RED|YELLOW|GREEN}."""
    df = pd.read_csv(training_csv)
    df = df[df["year"] == 2024]
    grouped = df.groupby("city").agg(cases=("cases", "sum"), population=("population_lakhs", "first"))
    out = {}
    for city, row in grouped.iterrows():
        rate = float(row["cases"]) / float(row["population"])
        out[str(city)] = {"rate": round(rate, 1), "band": band_for_rate(rate)}
    return out


@lru_cache(maxsize=1)
def city_bands() -> dict[str, dict]:
    """Cached for the process lifetime; the underlying data only changes on restart."""
    return compute_city_bands()
