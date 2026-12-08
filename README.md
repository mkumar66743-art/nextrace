# NexTrace

Predictive crime analytics for India's 19 NCRB-designated metropolitan cities, built on real
National Crime Records Bureau (NCRB) historical data. Projects 2026 crime-type case counts per
city and explains the model's reasoning (permutation feature importance, published eval metrics
comparing RandomForest vs. gradient boosting).

**This is an awareness and analytics tool, not a safety or emergency app.** For
real emergencies in Bengaluru, use the official Suraksha app / dial 112. See the in-app
disclosure page (`/about`) for full details on data sources and limitations.

## Run it (one command)

Needs Python **3.11+** and internet on the first run.

```bash
python3 run.py              # Windows: py run.py
```

That creates `.venv`, installs requirements, writes `.env` with locally generated keys, builds the
data, trains the model and starts the server (the URL is printed; usually http://127.0.0.1:5000).

```bash
python3 run.py --admin you@example.com   # who may add verified crime reports (sign up with this email)
python3 run.py --demo                    # add clearly labelled sample incidents to the crime map
python3 run.py --clear-demo              # remove them
python3 run.py --test                    # run the tests
python3 run.py --setup                   # set up without starting
python3 run.py --port 8000               # choose the port
```

## Optional services (edit `.env`, then restart)

| Feature | Settings | Without it |
|---|---|---|
| SMS alerts | `TEXTBEE_API_KEY` (free, needs an Android phone), or the three `TWILIO_*` values (paid) | no codes or alerts are sent |
| Google Maps | `GOOGLE_MAPS_API_KEY` (Maps JavaScript API enabled) | map uses OpenStreetMap |

## Free real SMS (textbee)

1. Make an account at [textbee.dev](https://textbee.dev).
2. On an Android phone with a SIM, install the app from [textbee.dev/download](https://textbee.dev/download),
   connect it to your account and allow SMS.
3. In the textbee dashboard, create an API key.
4. Put it in `.env` as `TEXTBEE_API_KEY=...`, then restart `python3 run.py`.

Keep that phone on and online. The free plan allows 50 messages a day and 300 a month. Texts come from
your own number and use your SIM's SMS allowance (a long alert counts as several SMS). Recipient numbers
and message text pass through textbee's servers.

## Crime map and SMS alerts

- `/map`: one marker per verified incident, filters, area statistics and hotspot areas. Crimes
  against women and children are shown at an approximate position to protect victims.
- `/alerts`: a logged-in user confirms a mobile number with a one-time code and chooses a city.
- `/admin/reports`: the admin enters verified incidents. Saving one puts it on the map and sends
  one SMS to each verified subscriber in that city (at most 3 per number per day).
- RED / YELLOW / GREEN is each city's measured NCRB 2024 rate: 600+ / 300-599 / under 300 reported
  cases per lakh residents. It does not use the 2026 projection. "Recheck risk levels" on the admin
  page sends an alert when a city's level has changed.
- The project has no historical incident records: the map starts empty until reports are added.
- Limits: no STOP-reply handling or delivery receipts ("sent" means the SMS service accepted it).
  A free Twilio trial cannot send this app's message text. To India, Twilio's international route
  needs no DLT registration but replaces the sender with a random short number; the domestic route
  needs DLT registration.

## Setup by hand

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then set NEXTRACE_SECRET_KEY and NEXTRACE_PHONE_KEY
python etl/pincodes.py
python etl/run_pipeline.py
python model/train.py
flask --app app run              # or: gunicorn --bind 0.0.0.0:8000 app.wsgi:app
```

## Setup (Docker)

```bash
python3 run.py --setup           # builds the data and model the image copies in
docker build -t nextrace .
docker run --env-file .env -p 8000:8000 nextrace
```

`.env` and the user database are left out of the image. Mount `/app/data` if accounts must
survive a new container.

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
