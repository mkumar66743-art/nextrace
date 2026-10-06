"""Exact PIN code -> city lookup for the search form's pin code field, built
from India Post's real PIN code directory (see etl/pincodes.py for how
data/processed/pincode_directory.json is generated and sourced).

This is an exact match against real, individually-issued PIN codes — not a
3-digit-prefix heuristic. A 6-digit number that merely starts with the right
digits but was never actually assigned (e.g. 560999) is correctly rejected,
the same way typing a real but wrong postal code would be."""

import json
from functools import lru_cache
from pathlib import Path

PINCODE_DIRECTORY_PATH = Path(__file__).resolve().parent.parent / "data" / "processed" / "pincode_directory.json"


@lru_cache(maxsize=1)
def _pincode_to_city() -> dict[str, str]:
    if not PINCODE_DIRECTORY_PATH.exists():
        raise RuntimeError(
            f"Missing {PINCODE_DIRECTORY_PATH}. Run `python etl/pincodes.py` first."
        )
    return json.loads(PINCODE_DIRECTORY_PATH.read_text())


def city_for_pin_code(pin_code: str) -> str | None:
    """Returns the tracked city for a real 6-digit India Post pin code, or
    None if it isn't a pin code this project recognizes for one of the 19
    tracked cities. Caller is responsible for confirming it's 6 digits first."""
    return _pincode_to_city().get(pin_code)
