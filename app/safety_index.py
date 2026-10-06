"""A relative City Safety Index — the one number meant for a general visitor, not
an analyst. Built entirely from the same real projected-rate numbers already shown
elsewhere on the site; this module just rescales them into a 0-100 score and an
A-F grade that's easy to scan, plus a real year-over-year trend from measured
NCRB data. Explicitly relative to these 19 metros only — never framed as an
absolute or real-time safety measure (see the disclaimers already on every page)."""

GRADE_BANDS = [(90, "A"), (75, "B"), (60, "C"), (40, "D"), (0, "F")]

GRADE_COLOR = {
    "A": "#0f7a3d",
    "B": "#3a8f5a",
    "C": "#c99a1f",
    "D": "#c96a1f",
    "F": "#b3261e",
}


def _grade_for(score: int) -> str:
    for threshold, grade in GRADE_BANDS:
        if score >= threshold:
            return grade
    return "F"


def grade_for_score(score: int) -> dict:
    """Public entry point for grading an already-computed score (e.g. a state-level
    average built from several cities' scores) without re-deriving it from a rate."""
    grade = _grade_for(score)
    return {"score": score, "grade": grade, "color": GRADE_COLOR[grade]}


def compute_scores(ranked_rows: list[dict]) -> dict[str, dict]:
    """ranked_rows: each needs 'city' and 'overall_rate_per_lakh' (lower rate = safer).
    Returns city -> {score, grade, color} — a relative index across just this set of
    cities, rescaled so the lowest rate here scores 100 and the highest scores near 0."""
    rates = [r["overall_rate_per_lakh"] for r in ranked_rows]
    lo, hi = min(rates), max(rates)
    if hi == lo:
        # Every city has an identical rate: nothing to rank, so nobody is "less safe"
        # than anyone else — everyone gets the ceiling score, not a divide-by-zero
        # fallback that would otherwise score everyone 0/F.
        return {row["city"]: {"score": 100, "grade": "A", "color": GRADE_COLOR["A"]} for row in ranked_rows}
    span = hi - lo
    out = {}
    for row in ranked_rows:
        score = round(100 * (hi - row["overall_rate_per_lakh"]) / span)
        grade = _grade_for(score)
        out[row["city"]] = {"score": score, "grade": grade, "color": GRADE_COLOR[grade]}
    return out


def trend_from_history(history: list[dict]) -> dict | None:
    """history: city_history() output, sorted by year. Returns the real year-over-year
    change in reported cases, or None if there isn't enough real data to compare."""
    if len(history) < 2:
        return None
    first, last = history[0]["cases"], history[-1]["cases"]
    if not first:
        return None
    pct = round((last - first) / first * 100)
    if pct > 0:
        direction = "up"
    elif pct < 0:
        direction = "down"
    else:
        direction = "flat"
    return {
        "pct_abs": abs(pct),
        "direction": direction,
        "from_year": history[0]["year"],
        "to_year": history[-1]["year"],
    }
