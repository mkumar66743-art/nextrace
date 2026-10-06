"""Real, data-derived one-line facts for the homepage 'Did you know' banner.
Every fact is computed directly from numbers already shown elsewhere on the site
(the safety score ranking, real year-over-year NCRB trends) — nothing invented."""


def generate_facts(ranked_rows: list[dict], scores: dict[str, dict], trends: dict[str, dict | None]) -> list[str]:
    if not ranked_rows:
        return []

    facts = []

    safest = max(ranked_rows, key=lambda r: scores[r["city"]]["score"])
    facts.append(
        f"{safest['city']} has the lowest projected crime rate (relative Safety Score "
        f"{scores[safest['city']]['score']}/100) among India's 19 tracked metros for 2026."
    )

    highest = min(ranked_rows, key=lambda r: scores[r["city"]]["score"])
    facts.append(
        f"{highest['city']} currently has the highest projected case rate per lakh "
        f"among these 19 cities — see its full breakdown for why."
    )

    improving = [(city, t) for city, t in trends.items() if t and t["direction"] == "down"]
    if improving:
        city, t = max(improving, key=lambda item: item[1]["pct_abs"])
        facts.append(
            f"Real NCRB data: reported cases in {city} fell {t['pct_abs']}% from "
            f"{t['from_year']} to {t['to_year']} — the largest measured decline of any tracked city."
        )

    worsening = [(city, t) for city, t in trends.items() if t and t["direction"] == "up"]
    if worsening:
        city, t = max(worsening, key=lambda item: item[1]["pct_abs"])
        facts.append(
            f"Real NCRB data: reported cases in {city} rose {t['pct_abs']}% from "
            f"{t['from_year']} to {t['to_year']} — the largest measured increase of any tracked city."
        )

    total_population = sum(r["projected_population_lakhs"] for r in ranked_rows)
    facts.append(
        f"These 19 NCRB metros are projected to be home to over "
        f"{total_population:,.0f} lakh people by 2026."
    )

    return facts
