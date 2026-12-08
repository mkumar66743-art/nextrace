"""Builds the exact PIN code -> city lookup used by the search form's pin code
field, from India Post's real PIN code directory (every post office in India,
with its PIN, city, district, and state).

Source: India Post's public PIN code directory, as published on data.gov.in's
"All India Pincode Directory" dataset and re-hosted (unmodified data, same
columns) on GitHub since data.gov.in's own site blocks direct automated
fetches (HTTP 403) without an API key — the same reason this project already
re-hosts its NCRB tables via data.opencity.in's CKAN mirror rather than
ncrb.gov.in directly (see sources.py).

This replaces the old 3-digit-prefix heuristic (e.g. "560" -> Bengaluru for
*any* 6-digit code starting with 560, including ones that were never real PIN
codes) with an exact match against real, individually-issued PIN codes only.

Run directly to regenerate data/processed/pincode_directory.json:
    python etl/pincodes.py
"""

import csv
import json
from pathlib import Path

import requests

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
PROCESSED_DIR = Path(__file__).resolve().parent.parent / "data" / "processed"

PINCODE_CSV_URL = "https://raw.githubusercontent.com/kishorek/India-Codes/master/csv/pincodes.csv"
PINCODE_CSV_FILE = RAW_DIR / "india_post_pincode_directory.csv"
OUTPUT_FILE = PROCESSED_DIR / "pincode_directory.json"

# Real India Post PIN codes are assigned per post office, not evenly across a
# city's full numeric range — a 3-digit prefix match alone would accept codes
# that were never actually issued. Matched against this dataset's "City" field
# (case-insensitive), which mostly uses modern names already (Kolkata, Mumbai)
# but needs explicit variants for a few: Bengaluru is listed as "Bangalore";
# Kochi's urban core is listed under "Ernakulam" (the district/city name used
# for central Kochi in this directory) with a handful of rows also tagged
# "Kochi" directly; Delhi needs its zone districts combined via DistrictsName
# since "City" there is inconsistently "New Delhi" across all five zones.
CITY_MATCH_VALUES = {
    "Ahmedabad": {"ahmedabad"},
    "Bengaluru": {"bangalore"},
    "Chennai": {"chennai"},
    "Coimbatore": {"coimbatore"},
    "Ghaziabad": {"ghaziabad"},
    "Hyderabad": {"hyderabad"},
    "Indore": {"indore"},
    "Jaipur": {"jaipur"},
    "Kanpur": {"kanpur"},
    "Kochi": {"ernakulam", "kochi", "cochin"},
    "Kolkata": {"kolkata", "calcutta"},
    "Kozhikode": {"kozhikode", "calicut"},
    "Lucknow": {"lucknow"},
    "Mumbai": {"mumbai", "bombay"},
    "Nagpur": {"nagpur"},
    "Patna": {"patna"},
    "Pune": {"pune"},
    "Surat": {"surat"},
}
# Delhi: matched on DistrictsName (its 5 NCT zone districts), not City, since
# the City field is "New Delhi" too inconsistently across those zones.
DELHI_DISTRICTS = {"new delhi", "central delhi", "north delhi", "south delhi", "west delhi", "east delhi"}


def download() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if PINCODE_CSV_FILE.exists():
        return
    print(f"Downloading {PINCODE_CSV_URL} ...")
    # requests (certifi CA bundle) instead of urllib: stdlib urllib fails TLS on
    # python.org Python installs that never ran "Install Certificates".
    response = requests.get(PINCODE_CSV_URL, timeout=60)
    response.raise_for_status()
    PINCODE_CSV_FILE.write_bytes(response.content)


def build() -> dict[str, str]:
    """Returns pincode (str) -> city (one of the 19 tracked cities). A pincode
    genuinely shared by two post offices in the same city collapses fine; one
    that somehow matched two *different* tracked cities is kept out entirely
    rather than guessing, since that would be a data quality problem, not a
    real ambiguity — this has not happened against the current source file."""
    pincode_to_cities: dict[str, set[str]] = {}

    with open(PINCODE_CSV_FILE, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            pin = row["Pincode"].strip()
            if len(pin) != 6 or not pin.isdigit():
                continue
            city_field = row["City"].strip().lower()
            district_field = row["DistrictsName"].strip().lower()

            matched_city = None
            if district_field in DELHI_DISTRICTS:
                matched_city = "Delhi"
            else:
                for city, aliases in CITY_MATCH_VALUES.items():
                    if city_field in aliases:
                        matched_city = city
                        break
            if matched_city is None:
                continue
            pincode_to_cities.setdefault(pin, set()).add(matched_city)

    conflicts = {p: c for p, c in pincode_to_cities.items() if len(c) > 1}
    if conflicts:
        print(f"Dropping {len(conflicts)} pincode(s) that matched more than one tracked city: {conflicts}")

    return {p: next(iter(c)) for p, c in pincode_to_cities.items() if len(c) == 1}


def run_pipeline() -> None:
    download()
    mapping = build()

    from collections import Counter

    counts = Counter(mapping.values())
    print("Real PIN codes found per tracked city:")
    for city in sorted(counts):
        print(f"  {city}: {counts[city]}")
    missing = (set(CITY_MATCH_VALUES) | {"Delhi"}) - set(counts)
    if missing:
        raise RuntimeError(f"No PIN codes matched for: {missing} — check CITY_MATCH_VALUES against the source data.")

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(json.dumps(mapping, indent=0, sort_keys=True))
    print(f"Wrote {len(mapping)} real pincodes -> {OUTPUT_FILE}")


if __name__ == "__main__":
    run_pipeline()
