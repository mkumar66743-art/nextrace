"""Turns a city's projection numbers into a plain-language summary. Every value
here is read directly from the prediction result or a simple derived ratio —
nothing is invented or estimated beyond what the model/data already produced."""


def city_summary(result: dict, rank: int, total_cities: int, avg_rate_per_lakh: float) -> dict:
    population = result["projected_population_lakhs"]
    total_cases = result["total_predicted_cases"]
    overall_rate = round(total_cases / population, 2) if population else 0.0

    breakdown = result["crime_breakdown"]  # already sorted descending by predicted_cases
    top = breakdown[0]
    bottom = breakdown[-1]
    top_share_pct = round(top["predicted_cases"] / total_cases * 100) if total_cases else 0

    diff_pct = (
        round(((overall_rate - avg_rate_per_lakh) / avg_rate_per_lakh) * 100)
        if avg_rate_per_lakh
        else 0
    )

    return {
        "overall_rate": overall_rate,
        "avg_rate": round(avg_rate_per_lakh, 2),
        "diff_pct_abs": abs(diff_pct),
        "relative_word": "higher than" if diff_pct > 0 else ("lower than" if diff_pct < 0 else "about the same as"),
        "top_category": top["crime_head"],
        "top_share_pct": top_share_pct,
        "bottom_category": bottom["crime_head"],
        "rank": rank,
        "total_cities": total_cities,
    }
