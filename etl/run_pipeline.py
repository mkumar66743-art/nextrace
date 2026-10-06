"""End-to-end ETL entry point: fetch real NCRB data, build the training dataset.

Usage: python etl/run_pipeline.py  (or python -m etl.run_pipeline)
"""

import json
import sys
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from etl.download import ensure_raw_data
from etl.parse import build_label_mappings, build_training_rows, compute_crime_head_shares, parse_city_totals
from etl.sources import (
    CITY_TOTALS_FILE,
    CITY_TOTALS_SHEET,
    CRIME_HEAD_NATIONAL_FILE,
    CRIME_HEAD_NATIONAL_SHEET,
    CRIME_HEADS,
    PROCESSED_DIR,
    URBAN_POP_ANNUAL_GROWTH_RATE,
    POPULATION_BASE_YEAR,
    YEARS,
)

ARTIFACTS_DIR = PROCESSED_DIR.parent.parent / "model" / "artifacts"


def run() -> pd.DataFrame:
    print("1/4 Fetching real NCRB source files...")
    ensure_raw_data()

    print("2/4 Parsing city totals + national crime-head shares...")
    city_raw = pd.read_excel(CITY_TOTALS_FILE, sheet_name=CITY_TOTALS_SHEET, header=None)
    city_totals = parse_city_totals(city_raw)

    head_raw = pd.read_excel(
        CRIME_HEAD_NATIONAL_FILE, sheet_name=CRIME_HEAD_NATIONAL_SHEET, header=None
    )
    shares = compute_crime_head_shares(head_raw, YEARS)

    print("3/4 Building training rows...")
    training_data = build_training_rows(
        city_totals, shares, YEARS, URBAN_POP_ANNUAL_GROWTH_RATE, POPULATION_BASE_YEAR
    )

    print("4/4 Writing processed dataset + label mappings...")
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    training_data.to_csv(PROCESSED_DIR / "training_data.csv", index=False)

    mappings = build_label_mappings(city_totals["city"].tolist(), CRIME_HEADS)
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS_DIR / "label_mappings.json").write_text(json.dumps(mappings, indent=2))

    # City metadata (2011 population base) the app needs at prediction time.
    city_meta = city_totals[["city", "population_2011_lakhs"]].to_dict(orient="records")
    (ARTIFACTS_DIR / "city_metadata.json").write_text(json.dumps(city_meta, indent=2))

    print(f"Done: {len(training_data)} rows, {city_totals['city'].nunique()} cities, "
          f"{len(CRIME_HEADS)} crime heads, years {YEARS}.")
    return training_data


if __name__ == "__main__":
    run()
