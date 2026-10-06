"""State and national aggregation — the administrative/policy view on top of the
same per-city data used everywhere else on the site. A city-by-city report is the
right unit for a resident; a state-by-state rollup is the right unit for anyone
governing at state or national level. Every number here is a real sum/average of
the same per-city figures shown elsewhere — nothing new is modeled."""

from collections import defaultdict

from app.safety_index import grade_for_score


def compute_state_overview(ranked_rows: list[dict], scores: dict[str, dict], city_state: dict[str, str]) -> list[dict]:
    """Groups the 19 cities by state. Each state's Safety Score is the
    population-weighted mean of its member cities' scores — a state with one huge
    low-score city and one small high-score city correctly reads closer to the big
    city's score, not an unweighted average that would understate its real weight."""
    by_state = defaultdict(list)
    for row in ranked_rows:
        by_state[city_state[row["city"]]].append(row)

    states = []
    for state, rows in by_state.items():
        total_population = sum(r["projected_population_lakhs"] for r in rows)
        total_cases = sum(r["total_predicted_cases"] for r in rows)
        weighted_score_sum = sum(scores[r["city"]]["score"] * r["projected_population_lakhs"] for r in rows)
        avg_score = round(weighted_score_sum / total_population) if total_population else 0
        cities = sorted(
            [{"city": r["city"], **scores[r["city"]]} for r in rows],
            key=lambda c: c["score"],
            reverse=True,
        )
        states.append(
            {
                "state": state,
                "city_count": len(rows),
                "total_population_lakhs": round(total_population, 2),
                "total_cases": round(total_cases, 1),
                "cities": cities,
                **grade_for_score(avg_score),
            }
        )

    states.sort(key=lambda s: s["score"], reverse=True)
    for i, state in enumerate(states, start=1):
        state["rank"] = i
    return states


def compute_national_overview(ranked_rows: list[dict], national_history: list[dict]) -> dict:
    """Aggregates across all 19 cities: totals, the real national category mix
    (summed from each city's own breakdown), and the real 2022-2024 national trend."""
    total_population = sum(r["projected_population_lakhs"] for r in ranked_rows)
    total_cases = sum(r["total_predicted_cases"] for r in ranked_rows)

    category_totals: dict[str, float] = defaultdict(float)
    for row in ranked_rows:
        for entry in row["crime_breakdown"]:
            category_totals[entry["crime_head"]] += entry["predicted_cases"]
    category_breakdown = sorted(
        ({"crime_head": head, "predicted_cases": round(cases, 1)} for head, cases in category_totals.items()),
        key=lambda x: x["predicted_cases"],
        reverse=True,
    )

    return {
        "total_population_lakhs": round(total_population, 2),
        "total_cases": round(total_cases, 1),
        "category_breakdown": category_breakdown,
        "history": national_history,
    }
