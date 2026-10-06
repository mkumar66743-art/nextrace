"""Fetches the real NCRB source XLSX files if not already present locally."""

import requests

from etl.sources import (
    CITY_TOTALS_FILE,
    CITY_TOTALS_URL,
    CRIME_HEAD_NATIONAL_FILE,
    CRIME_HEAD_NATIONAL_URL,
    RAW_DIR,
)


def _fetch(url: str, dest) -> None:
    if dest.exists():
        print(f"  [skip] {dest.name} already present")
        return
    print(f"  [fetch] {dest.name} <- {url}")
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    dest.write_bytes(response.content)


def ensure_raw_data() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    _fetch(CITY_TOTALS_URL, CITY_TOTALS_FILE)
    _fetch(CRIME_HEAD_NATIONAL_URL, CRIME_HEAD_NATIONAL_FILE)


if __name__ == "__main__":
    ensure_raw_data()
