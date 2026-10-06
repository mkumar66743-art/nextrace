"""Trains RandomForest + XGBoost on the real NCRB-derived training panel, compares
them on a held-out test split, and serializes the winning model for the app.

Usage: python model/train.py
"""

import json
import pickle
import sys
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.inspection import permutation_importance
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"
ARTIFACTS_DIR = ROOT / "model" / "artifacts"

FEATURE_COLUMNS = ["year", "city_code", "population_lakhs", "crime_head_code"]
TARGET_COLUMN = "crime_rate_per_lakh"
RANDOM_STATE = 42

MODEL_FACTORIES = {
    "random_forest": lambda: RandomForestRegressor(
        n_estimators=300, max_depth=8, random_state=RANDOM_STATE
    ),
    "gradient_boosting": lambda: HistGradientBoostingRegressor(
        max_depth=4, learning_rate=0.05, max_iter=300, random_state=RANDOM_STATE
    ),
}


def load_feature_frame() -> pd.DataFrame:
    data = pd.read_csv(PROCESSED_DIR / "training_data.csv")
    mappings = json.loads((ARTIFACTS_DIR / "label_mappings.json").read_text())
    data["city_code"] = data["city"].map(mappings["city"])
    data["crime_head_code"] = data["crime_head"].map(mappings["crime_head"])
    return data


def evaluate(model, X_test, y_test) -> dict:
    predictions = model.predict(X_test)
    return {
        "r2": float(r2_score(y_test, predictions)),
        "mae": float(mean_absolute_error(y_test, predictions)),
        "rmse": float(np.sqrt(mean_squared_error(y_test, predictions))),
    }


def run() -> None:
    data = load_feature_frame()
    X = data[FEATURE_COLUMNS]
    y = data[TARGET_COLUMN]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=RANDOM_STATE
    )

    metrics = {}
    fitted = {}
    for name, factory in MODEL_FACTORIES.items():
        model = factory()
        model.fit(X_train, y_train)
        metrics[name] = evaluate(model, X_test, y_test)
        fitted[name] = model
        print(f"{name}: {metrics[name]}")

    # Best test R^2 wins; ties favor random_forest for interpretability.
    best_name = max(
        metrics,
        key=lambda name: (metrics[name]["r2"], name == "random_forest"),
    )
    print(f"Selected serving model: {best_name}")

    # Feature importance via permutation on the held-out test set, using the
    # model fit only on the training split — works uniformly for any estimator
    # (RandomForest's own feature_importances_ doesn't exist on
    # HistGradientBoostingRegressor) and avoids leakage since these rows were
    # never seen during that model's training.
    importance_result = permutation_importance(
        fitted[best_name], X_test, y_test, n_repeats=30, random_state=RANDOM_STATE
    )
    feature_importance = dict(
        zip(FEATURE_COLUMNS, [float(v) for v in importance_result.importances_mean])
    )

    # Refit the winning architecture on the FULL dataset for serving — metrics
    # above (held-out test split) are what's reported to the user as model
    # quality evidence; the serving model itself uses all available real data.
    serving_model = MODEL_FACTORIES[best_name]()
    serving_model.fit(X, y)

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(ARTIFACTS_DIR / "model.pkl", "wb") as f:
        pickle.dump({"name": best_name, "model": serving_model}, f)

    (ARTIFACTS_DIR / "model_metrics.json").write_text(
        json.dumps(
            {
                "selected_model": best_name,
                "test_set_metrics": metrics,
                "feature_importance": feature_importance,
                "train_rows": len(X_train),
                "test_rows": len(X_test),
                "serving_model_trained_on": "full dataset (all real NCRB-derived rows)",
            },
            indent=2,
        )
    )
    print("Saved model.pkl and model_metrics.json")


if __name__ == "__main__":
    run()
