from app.safety_index import compute_scores, trend_from_history


def test_compute_scores_ranks_lowest_rate_as_safest():
    rows = [
        {"city": "A", "overall_rate_per_lakh": 10.0},
        {"city": "B", "overall_rate_per_lakh": 50.0},
        {"city": "C", "overall_rate_per_lakh": 100.0},
    ]
    scores = compute_scores(rows)
    assert scores["A"]["score"] == 100
    assert scores["A"]["grade"] == "A"
    assert scores["C"]["score"] == 0
    assert scores["C"]["grade"] == "F"
    assert scores["A"]["score"] > scores["B"]["score"] > scores["C"]["score"]


def test_compute_scores_identical_rates_scores_everyone_safe_not_zero():
    """Regression test: a naive (hi-lo or 1) fallback would score everyone 0/F
    when every city has the same rate — the opposite of what the methodology
    page promises ("lowest rate scores 100")."""
    rows = [
        {"city": "A", "overall_rate_per_lakh": 42.0},
        {"city": "B", "overall_rate_per_lakh": 42.0},
    ]
    scores = compute_scores(rows)
    assert scores["A"]["score"] == scores["B"]["score"] == 100
    assert scores["A"]["grade"] == scores["B"]["grade"] == "A"


def test_trend_from_history_detects_direction():
    assert trend_from_history([{"year": 2022, "cases": 100}, {"year": 2024, "cases": 80}]) == {
        "pct_abs": 20,
        "direction": "down",
        "from_year": 2022,
        "to_year": 2024,
    }
    assert trend_from_history([{"year": 2022, "cases": 100}, {"year": 2024, "cases": 120}])["direction"] == "up"
    assert trend_from_history([{"year": 2022, "cases": 100}, {"year": 2024, "cases": 100}])["direction"] == "flat"


def test_trend_from_history_insufficient_data_returns_none():
    assert trend_from_history([]) is None
    assert trend_from_history([{"year": 2024, "cases": 100}]) is None
    assert trend_from_history([{"year": 2022, "cases": 0}, {"year": 2024, "cases": 50}]) is None
