"""Pure data-transform functions for the NexTrace ETL pipeline.

Kept dependency-light (pandas only) and side-effect-free so they're directly unit
testable against small fixture DataFrames shaped like the real NCRB tables.
"""

import re

import pandas as pd

from etl.sources import (
    CRIME_HEAD_SOURCE_ROWS,
    CRIME_HEADS,
    GRAND_TOTAL_ROW_LABEL,
    WOMEN_CHILDREN_HEAD,
    WOMEN_CHILDREN_SL_RANGE,
)

_CITY_SUFFIX_RE = re.compile(r"\s*\([^)]*\)\s*$")


def normalize_city_name(raw_name: str) -> str:
    """'Ahmedabad (Gujarat)' -> 'Ahmedabad'; 'Delhi City' -> 'Delhi'."""
    name = _CITY_SUFFIX_RE.sub("", str(raw_name)).strip()
    if name == "Delhi City":
        name = "Delhi"
    return name


def parse_city_totals(raw: pd.DataFrame) -> pd.DataFrame:
    """Parse the raw Table 1B.1 sheet (header=None) into a tidy per-city frame.

    Expected raw layout (0-indexed columns): 0=SL, 1=City, 2=2022 total,
    3=2023 total, 4=2024 IPC, 5=2024 BNS, 6=2024 Total, 7=Population (lakhs, 2011),
    8=Rate(2024), 9=Chargesheet rate(2024). Header occupies row 1; data starts row 2;
    the trailing "TOTAL CITIES" row (non-numeric SL) is excluded.
    """
    data = raw.iloc[2:].copy()
    data = data[pd.to_numeric(data[0], errors="coerce").notna()]

    out = pd.DataFrame(
        {
            "city": data[1].map(normalize_city_name),
            "population_2011_lakhs": pd.to_numeric(data[7], errors="coerce"),
            "total_cases_2022": pd.to_numeric(data[2], errors="coerce"),
            "total_cases_2023": pd.to_numeric(data[3], errors="coerce"),
            "total_cases_2024": pd.to_numeric(data[4], errors="coerce")
            + pd.to_numeric(data[5], errors="coerce"),
        }
    )
    return out.reset_index(drop=True)


def _to_float(value) -> float:
    """NCRB tables use '-' for Nil; coerce that (and any other non-numeric) to 0.0.

    Note: plain `x or 0` is wrong here — `float('nan') or 0` evaluates to `nan`
    because NaN is truthy in Python, so NaN would silently propagate instead of
    being treated as Nil.
    """
    numeric = pd.to_numeric(value, errors="coerce")
    return 0.0 if pd.isna(numeric) else float(numeric)


def _extract_row_value(raw: pd.DataFrame, sl_code, label: str, year: int) -> float:
    """Find a Table 1.2 row by SL code and/or exact Crime Head label, return its
    value for the given year (2024 = IPC+BNS combined; 2022/2023 = Cases column)."""
    sl_col = raw[0].astype(str).str.strip()
    label_col = raw[1].astype(str).str.strip()
    mask = label_col == label
    if sl_code is not None:
        mask &= sl_col == str(sl_code)
    rows = raw[mask]
    if rows.empty:
        raise ValueError(f"Crime head row not found: sl={sl_code!r} label={label!r}")
    row = rows.iloc[0]
    if year == 2022:
        return _to_float(row[2])
    if year == 2023:
        return _to_float(row[4])
    if year == 2024:
        return _to_float(row[6]) + _to_float(row[7])
    raise ValueError(f"Unsupported year: {year}")


def _sum_integer_sl_range(raw: pd.DataFrame, start: int, end: int, year: int) -> float:
    """Sum rows whose SL code is a plain integer in [start, end] (inclusive),
    skipping lettered sub-breakdown rows (e.g. '6A') to avoid double-counting
    against their already-included parent row (e.g. '6')."""
    sl_col = raw[0].astype(str).str.strip()
    valid_codes = {str(n) for n in range(start, end + 1)}
    rows = raw[sl_col.isin(valid_codes)]
    if year == 2022:
        return float(rows[2].map(_to_float).sum())
    if year == 2023:
        return float(rows[4].map(_to_float).sum())
    if year == 2024:
        return float(rows[6].map(_to_float).sum() + rows[7].map(_to_float).sum())
    raise ValueError(f"Unsupported year: {year}")


def compute_crime_head_shares(raw: pd.DataFrame, years: list[int]) -> pd.DataFrame:
    """Return a DataFrame indexed by CRIME_HEADS with one share column per year.

    Each named head's value is the sum of its real source rows; "Other IPC/BNS
    Crimes" is the residual (grand total minus the sum of all named heads) so every
    cognizable case is accounted for — none silently dropped.
    """
    shares = {}
    for year in years:
        grand_total = _extract_row_value(raw, None, GRAND_TOTAL_ROW_LABEL, year)
        named_values = {
            WOMEN_CHILDREN_HEAD: _sum_integer_sl_range(
                raw, *WOMEN_CHILDREN_SL_RANGE, year
            )
        }
        for head, source_rows in CRIME_HEAD_SOURCE_ROWS.items():
            named_values[head] = sum(
                _extract_row_value(raw, sl, label, year) for sl, label in source_rows
            )
        named_total = sum(named_values.values())
        other = grand_total - named_total
        if other < 0:
            raise ValueError(
                f"Named crime-head rows ({named_total}) exceed the grand total "
                f"({grand_total}) for {year} — source-row mapping is wrong."
            )
        named_values["Other IPC/BNS Crimes"] = other
        shares[year] = {
            head: named_values[head] / grand_total for head in CRIME_HEADS
        }
    return pd.DataFrame(shares)[years]


def extrapolate_population(
    population_base: float, base_year: int, target_year: int, annual_growth_rate: float
) -> float:
    """Compound population growth from a real base-year figure to a target year."""
    years_elapsed = target_year - base_year
    return population_base * (1.0 + annual_growth_rate) ** years_elapsed


def build_training_rows(
    city_totals: pd.DataFrame,
    crime_head_shares: pd.DataFrame,
    years: list[int],
    growth_rate: float,
    population_base_year: int,
) -> pd.DataFrame:
    """Cross city x year x crime_head into model-ready rows with real-data-derived
    case estimates and crime rates."""
    rows = []
    for _, city_row in city_totals.iterrows():
        for year in years:
            population = extrapolate_population(
                city_row["population_2011_lakhs"], population_base_year, year, growth_rate
            )
            total_cases = city_row[f"total_cases_{year}"]
            for head in CRIME_HEADS:
                share = crime_head_shares.loc[head, year]
                cases = total_cases * share
                rows.append(
                    {
                        "city": city_row["city"],
                        "year": year,
                        "population_lakhs": population,
                        "crime_head": head,
                        "cases": cases,
                        "crime_rate_per_lakh": cases / population,
                    }
                )
    return pd.DataFrame(rows)


def build_label_mappings(cities: list[str], crime_heads: list[str]) -> dict:
    """Deterministic, alphabetically-sorted code mappings (equivalent to a fitted
    sklearn LabelEncoder) persisted as the single source of truth for the app."""
    return {
        "city": {name: idx for idx, name in enumerate(sorted(set(cities)))},
        "crime_head": {name: idx for idx, name in enumerate(sorted(set(crime_heads)))},
    }
