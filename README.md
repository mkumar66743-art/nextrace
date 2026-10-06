# NexTrace

Predictive crime analytics for India's 19 NCRB-designated metropolitan cities, built on real
National Crime Records Bureau (NCRB) historical data. Projects 2026 crime-type case counts per
city and explains the model's reasoning (permutation feature importance, published eval metrics
comparing RandomForest vs. gradient boosting).

**This is a historical-data awareness and analytics tool, not a safety or emergency app.** For
real emergencies in Bengaluru, use the official Suraksha app / dial 112. See the in-app
disclosure page (`/about`) for full details on data sources and limitations.

## Requirements

- Python **3.9+** (tested on 3.14) — no OS-level/native dependencies (no OpenMP, no compiled
  PDF libraries); every dependency is a pure-Python or widely-wheeled package, by design, so
  `pip install` is the only setup step needed on any OS.
- No database, no external services, no API keys — runs fully locally.

## Setup (any laptop — macOS / Linux / Windows)

```bash
git clone <this repo>
cd nextrace
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python etl/run_pipeline.py       # fetches real NCRB data, builds the training dataset
python model/train.py            # trains RandomForest + gradient boosting, picks the best

flask --app app run              # dev server:      http://127.0.0.1:5000
# or, production-like local run:
gunicorn --bind 0.0.0.0:8000 app.wsgi:app
```

Run the tests any time with:
```bash
pytest
```

## Setup (Docker)

```bash
docker build -t nextrace .
docker run -p 8000:8000 nextrace
```

The ETL + training step currently needs to be run once to produce `model/artifacts/` before
building the image (see above), since those artifacts are not committed to the repo.

## Project layout

- `etl/` — downloads official NCRB data and builds the real city/year/crime-type training panel
  (`sources.py` constants, `parse.py` pure/tested transforms, `download.py`, `run_pipeline.py`).
- `model/` — trains RandomForest + gradient boosting, compares them on a held-out split,
  serializes the winning model, its eval metrics, and permutation feature importance.
- `app/` — the Flask app: `prediction_service.py` (shared by the HTML and JSON routes),
  `analytics.py` (lightweight local usage logging), routes in `__init__.py`, templates, static
  assets (Chart.js charts, Leaflet map, glassmorphism UI).
- `tests/` — ETL unit tests (`test_etl_parse.py`) and Flask route integration tests
  (`test_app_routes.py`).
- `data/` — `raw/` (fetched source files, not committed) and `processed/` (the cleaned training
  dataset, not committed — regenerate with `etl/run_pipeline.py`).

## Data sources

Real NCRB ("Crime in India 2024" report) statistics, city totals + national crime-head mix, plus
a real India urban population growth rate (World Bank/UN) — see `/about` in the running app for
exact citations, years covered, and known limitations (modeled city-level crime-type split,
uniform population growth assumption, no live data feed, no demographic fairness pipeline).
