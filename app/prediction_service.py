"""Single source of truth for turning a city into a prediction — used by both the
HTML (/predict) and JSON (/api/predict) routes so they can never drift apart.
"""

import json
import pickle
from pathlib import Path

import pandas as pd

from etl.parse import extrapolate_population
from etl.sources import (
    CRIME_HEADS,
    POPULATION_BASE_YEAR,
    TARGET_YEAR,
    URBAN_POP_ANNUAL_GROWTH_RATE,
)

ARTIFACTS_DIR = Path(__file__).resolve().parent.parent / "model" / "artifacts"
PROCESSED_DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "processed" / "training_data.csv"


class ArtifactsNotFoundError(RuntimeError):
    """Raised when model artifacts are missing — the app must fail loudly, not
    silently fall back to a stub, so this is never caught and swallowed."""


class PredictionService:
    def __init__(self, artifacts_dir: Path = ARTIFACTS_DIR):
        model_path = artifacts_dir / "model.pkl"
        mappings_path = artifacts_dir / "label_mappings.json"
        city_meta_path = artifacts_dir / "city_metadata.json"
        metrics_path = artifacts_dir / "model_metrics.json"

        missing = [
            p.name for p in (model_path, mappings_path, city_meta_path, metrics_path) if not p.exists()
        ]
        if missing:
            raise ArtifactsNotFoundError(
                "Missing model artifacts: "
                + ", ".join(missing)
                + ". Run `python etl/run_pipeline.py` then `python model/train.py` first."
            )

        with open(model_path, "rb") as f:
            serialized = pickle.load(f)
        self.model_name = serialized["name"]
        self.model = serialized["model"]
        self.mappings = json.loads(mappings_path.read_text())
        self.city_meta = {
            row["city"]: row["population_2011_lakhs"]
            for row in json.loads(city_meta_path.read_text())
        }
        self.metrics = json.loads(metrics_path.read_text())
        # Drives the in-app "data was refreshed" notification: a stable fingerprint
        # of the currently-live model generation, independent of wall-clock time.
        self.data_version = str(int(metrics_path.stat().st_mtime))
        self._history_df = (
            pd.read_csv(PROCESSED_DATA_PATH) if PROCESSED_DATA_PATH.exists() else None
        )
        self._all_cities_cache: list[dict] | None = None

    @property
    def valid_cities(self) -> list[str]:
        return sorted(self.mappings["city"].keys())

    def _projected_population(self, city: str) -> float:
        base_population = self.city_meta[city]
        return extrapolate_population(
            base_population, POPULATION_BASE_YEAR, TARGET_YEAR, URBAN_POP_ANNUAL_GROWTH_RATE
        )

    def predict_for_city(self, city: str) -> dict:
        if city not in self.mappings["city"]:
            raise ValueError(f"Unknown city: {city!r}")

        population = self._projected_population(city)
        city_code = self.mappings["city"][city]

        feature_rows = pd.DataFrame(
            [
                {
                    "year": TARGET_YEAR,
                    "city_code": city_code,
                    "population_lakhs": population,
                    "crime_head_code": self.mappings["crime_head"][head],
                }
                for head in CRIME_HEADS
            ]
        )
        predicted_rates = self.model.predict(feature_rows)

        breakdown = []
        for head, rate in zip(CRIME_HEADS, predicted_rates):
            rate = max(0.0, float(rate))
            breakdown.append(
                {
                    "crime_head": head,
                    "predicted_rate_per_lakh": round(rate, 2),
                    "predicted_cases": round(rate * population, 1),
                }
            )
        breakdown.sort(key=lambda row: row["predicted_cases"], reverse=True)

        return {
            "city": city,
            "target_year": TARGET_YEAR,
            "projected_population_lakhs": round(population, 2),
            "total_predicted_cases": round(sum(b["predicted_cases"] for b in breakdown), 1),
            "crime_breakdown": breakdown,
        }

    def predict_all_cities(self) -> list[dict]:
        """Every one of the 19 cities' full prediction result, computed once and
        cached for the service's lifetime (same rationale as data_version above —
        the model/data are fixed once loaded, nothing changes until a restart).
        The shared source for every view that needs all cities at once (ranking,
        leaderboard, category breakdown), so none of them re-run model inference
        19x redundantly. Callers must not mutate the returned dicts in place —
        wrap in dict(...) first if adding/overwriting a top-level key."""
        if self._all_cities_cache is None:
            self._all_cities_cache = [self.predict_for_city(city) for city in self.valid_cities]
        return self._all_cities_cache

    def predict_all_cities_totals(self) -> dict:
        """city -> total predicted 2026 cases, for the map view's relative scale."""
        return {row["city"]: row["total_predicted_cases"] for row in self.predict_all_cities()}

    def city_history(self, city: str, crime_head: str | None = None) -> list[dict]:
        """Real NCRB 2022-2024 actuals for a city (optionally one crime head), by year.
        This is measured historical data, not a model output."""
        if self._history_df is None:
            return []
        df = self._history_df[self._history_df["city"] == city]
        if crime_head is not None:
            df = df[df["crime_head"] == crime_head]
        yearly = df.groupby("year")["cases"].sum().round(1)
        return [{"year": int(year), "cases": float(cases)} for year, cases in yearly.items()]

    def average_rate_per_lakh(self, totals: dict[str, float] | None = None) -> float:
        """2026 projected cases per lakh population, averaged across all 19 cities —
        the baseline a single city's rate gets compared against in plain-language summaries.
        Pass an already-computed city->total_cases dict (e.g. from predict_all_cities_totals())
        to avoid re-running model inference for every city a second time."""
        if totals is None:
            totals = self.predict_all_cities_totals()
        total_cases = sum(totals.values())
        total_population = sum(self._projected_population(city) for city in self.valid_cities)
        return round(total_cases / total_population, 2) if total_population else 0.0

    def category_ranking(self, crime_head: str) -> list[dict]:
        """All 19 cities' 2026 projected cases for one crime category, ranked."""
        rows = []
        for result in self.predict_all_cities():
            for entry in result["crime_breakdown"]:
                if entry["crime_head"] == crime_head:
                    rows.append({"city": result["city"], **entry})  # new dict — never mutates the cache
                    break
        rows.sort(key=lambda r: r["predicted_cases"], reverse=True)
        for i, row in enumerate(rows, start=1):
            row["rank"] = i
        return rows
