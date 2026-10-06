import pandas as pd
import pytest

from etl.parse import (
    build_label_mappings,
    build_training_rows,
    compute_crime_head_shares,
    extrapolate_population,
    normalize_city_name,
    parse_city_totals,
)
from etl.sources import CRIME_HEADS


def test_normalize_city_name_strips_state_suffix():
    assert normalize_city_name("Ahmedabad (Gujarat)") == "Ahmedabad"


def test_normalize_city_name_handles_delhi_city():
    assert normalize_city_name("Delhi City") == "Delhi"


def _city_totals_fixture() -> pd.DataFrame:
    rows = [
        ["TABLE 1B.1 - fixture", None, None, None, None, None, None, None, None, None],
        ["SL", "City", 2022, 2023, "2024 IPC", "2024 BNS", "2024 Total", "Pop", "Rate", "CSR"],
        [1, "TestCity A (StateX)", 100, 110, 60, 40, 100, 10.0, 500, 50],
        [2, "Delhi City", 200, 210, 120, 90, 210, 20.0, 1000, 40],
        [None, "TOTAL CITIES", 300, 320, 180, 130, 310, 30.0, 750, 45],
    ]
    return pd.DataFrame(rows)


def test_parse_city_totals_excludes_total_row_and_sums_2024_ipc_bns():
    result = parse_city_totals(_city_totals_fixture())
    assert list(result["city"]) == ["TestCity A", "Delhi"]
    assert list(result["total_cases_2024"]) == [100, 210]
    assert list(result["total_cases_2022"]) == [100, 200]
    assert list(result["population_2011_lakhs"]) == [10.0, 20.0]


def _crime_head_fixture() -> pd.DataFrame:
    # columns: 0=SL, 1=Crime Head, 2=2022 cases, 3=2022 rate, 4=2023 cases,
    # 5=2023 rate, 6=2024 IPC, 7=2024 BNS, 8=2024 total, 9=2024 rate, 10=% share
    rows = [
        ["1", "Rape", 10, None, 11, None, 6, 5, 11, None, None],
        ["6", "Sexual Harassment", 20, None, 21, None, 12, 9, 21, None, None],
        ["6A", "at Office Premises", 2, None, 2, None, 1, 1, 2, None, None],
        ["23", "Murder", 100, None, 105, None, 50, 45, 95, None, None],
        ["34", "Kidnapping and Abduction", 40, None, 42, None, 20, 18, 38, None, None],
        ["44", "Robbery", 30, None, 31, None, 15, 14, 29, None, None],
        ["45", "Dacoity", 5, None, 6, None, 3, 2, 5, None, None],
        ["51", "Burglary", 25, None, 26, None, 12, 11, 23, None, None],
        ["41", "Theft", 200, None, 210, None, 100, 95, 195, None, None],
        [
            None,
            "Offences against Public Tranquillity (Total of Sl. 36-40)",
            50,
            None,
            52,
            None,
            25,
            20,
            45,
            None,
            None,
        ],
        ["53", "Forgery, Cheating & Fraud", 60, None, 63, None, 30, 28, 58, None, None],
        ["52", "Counterfeiting", 3, None, 3, None, 1, 1, 2, None, None],
        ["49", "Criminal Breach of Trust", 15, None, 16, None, 8, 6, 14, None, None],
        [None, "Total Cognizable BNS/IPC crimes", 600, None, 630, None, 586, 0, 586, None, None],
    ]
    return pd.DataFrame(rows)


def test_compute_crime_head_shares_sums_components_and_fills_residual():
    shares = compute_crime_head_shares(_crime_head_fixture(), [2022, 2023, 2024])

    assert set(shares.index) == set(CRIME_HEADS)
    # women & children = SL1 + SL6 (SL6A excluded as a sub-row of SL6)
    assert shares.loc["Crimes Against Women & Children", 2022] == pytest.approx(30 / 600)
    assert shares.loc["Robbery & Dacoity", 2022] == pytest.approx((30 + 5) / 600)
    assert shares.loc["Cheating & Fraud", 2024] == pytest.approx((58 + 2) / 586)
    # residual "Other" = grand total - sum of the 9 named heads, never negative
    named_2022 = 30 + 100 + 40 + 35 + 25 + 200 + 50 + 63 + 15
    assert shares.loc["Other IPC/BNS Crimes", 2022] == pytest.approx((600 - named_2022) / 600)
    assert (shares >= 0).all().all()
    # every year's shares sum to exactly 1 (grand total is fully accounted for)
    assert shares.sum(axis=0).apply(lambda s: pytest.approx(1.0) == s).all()


def test_compute_crime_head_shares_raises_if_named_rows_exceed_grand_total():
    bad = _crime_head_fixture()
    bad.loc[bad[1] == "Theft", 2] = 10_000_000  # blow past the grand total
    with pytest.raises(ValueError):
        compute_crime_head_shares(bad, [2022])


def test_extrapolate_population_compounds_correctly():
    result = extrapolate_population(100.0, 2011, 2013, 0.10)
    assert result == pytest.approx(100 * 1.10 * 1.10)


def test_extrapolate_population_same_year_is_identity():
    assert extrapolate_population(50.0, 2020, 2020, 0.05) == pytest.approx(50.0)


def test_build_training_rows_crime_rate_matches_cases_over_population():
    city_totals = pd.DataFrame(
        [{"city": "TestCity", "population_2011_lakhs": 10.0, "total_cases_2022": 1000}]
    )
    shares = pd.DataFrame({2022: {h: 1 / len(CRIME_HEADS) for h in CRIME_HEADS}})
    rows = build_training_rows(city_totals, shares, [2022], growth_rate=0.0, population_base_year=2011)

    assert len(rows) == len(CRIME_HEADS)
    assert (rows["population_lakhs"] == 10.0).all()  # zero growth rate => unchanged
    pd.testing.assert_series_equal(
        rows["crime_rate_per_lakh"],
        rows["cases"] / rows["population_lakhs"],
        check_names=False,
    )


def test_build_label_mappings_is_deterministic_and_zero_indexed():
    mappings = build_label_mappings(["Mumbai", "Delhi", "Delhi"], ["Theft", "Murder"])
    assert mappings["city"] == {"Delhi": 0, "Mumbai": 1}
    assert mappings["crime_head"] == {"Murder": 0, "Theft": 1}
