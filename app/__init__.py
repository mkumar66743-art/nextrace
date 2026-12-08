import csv
import io
import logging
import os
import re
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, Response, flash, jsonify, redirect, render_template, request, url_for
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import current_user, login_required, login_user, logout_user

from app import analytics, auth_service, crime_map, narrative, notifications_service, saved_cities_service
from app.auth_service import EmailTakenError, InvalidCredentialsError
from app.city_coordinates import CITY_COORDINATES, DEFAULT_CITY
from app.city_regions import CITY_STATE, CITY_ZONE, ZONES
from app.crime_glossary import DEFINITIONS as CRIME_DEFINITIONS
from app.extensions import csrf, db, login_manager
from app.insights import generate_facts
from app.models import User
from app.overview import compute_national_overview, compute_state_overview
from app.pin_codes import city_for_pin_code
from app.prediction_service import ArtifactsNotFoundError, PredictionService
from app.safety_index import GRADE_COLOR, compute_scores, trend_from_history
from app.sms import routes as sms_routes
from etl.sources import CRIME_HEADS

PIN_CODE_RE = re.compile(r"^\d{6}$")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("nextrace")


def create_app(testing: bool = False, db_path: str | None = None) -> Flask:
    app = Flask(__name__)
    load_dotenv()

    secret_key = os.environ.get("NEXTRACE_SECRET_KEY")
    if testing:
        secret_key = secret_key or "testing-secret-key-not-for-production"
    elif not secret_key:
        raise RuntimeError(
            "NEXTRACE_SECRET_KEY is not set. Generate one with "
            "`python -c \"import secrets; print(secrets.token_hex(32))\"` and put it in a local "
            ".env file (never commit it) — see .env.example."
        )
    app.config["SECRET_KEY"] = secret_key
    app.testing = testing

    db_file = db_path or str(Path(__file__).resolve().parent.parent / "data" / "nextrace.db")
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{db_file}"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    # Dev server runs plain HTTP — this must be set true (NEXTRACE_SESSION_COOKIE_SECURE=true)
    # behind TLS in any real deployment, or the session cookie never gets sent.
    app.config["SESSION_COOKIE_SECURE"] = os.environ.get("NEXTRACE_SESSION_COOKIE_SECURE", "false").lower() == "true"

    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "login"
    csrf.init_app(app)

    with app.app_context():
        db.create_all()

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @login_manager.unauthorized_handler
    def handle_unauthorized():
        if request.method != "GET" or request.path.startswith("/api/"):
            return jsonify({"error": "Login required."}), 401
        return redirect(url_for("login", next=request.path))

    # Fail loudly at startup if the model hasn't been trained yet — no silent
    # fallback, no stub predictions.
    try:
        service = PredictionService()
    except ArtifactsNotFoundError as exc:
        logger.error(str(exc))
        raise

    # Same fail-loud discipline for the city->state mapping: every route that
    # reads CITY_STATE[city] (map markers, the state overview, result pages)
    # assumes every valid city has an entry. A silent .get() fallback would turn
    # a missing mapping into a mystery "Unmapped" state instead of a loud error
    # the moment a new city is added to the model without updating city_regions.py.
    missing_states = set(service.valid_cities) - set(CITY_STATE)
    if missing_states:
        raise RuntimeError(
            f"app/city_regions.py is missing a state for: {', '.join(sorted(missing_states))}. "
            "Every city in the trained model must have a CITY_STATE entry."
        )

    # In-memory storage is a deliberate choice for usage analytics, not an oversight:
    # that log is ephemeral/best-effort. Account state (users/saved cities/notifications)
    # is the one thing that needs to survive a restart, which is what the DB above is for.
    # Known limitation, accepted rather than fixed with new infra (no Redis in this
    # project's design): this same in-memory limiter now also throttles /login and
    # /signup. Under gunicorn's multi-worker mode (see Dockerfile), each worker keeps
    # its own counter, so the effective brute-force ceiling is limit × worker count,
    # not the configured per-route limit. Run single-worker if that ceiling matters,
    # or move to a Redis-backed storage_uri if this ever needs to hold under scale.
    limiter = Limiter(get_remote_address, app=app, default_limits=[], storage_uri="memory://")

    @app.context_processor
    def inject_current_year():
        return {"current_year": date.today().year}

    @app.context_processor
    def inject_notification_count():
        if current_user.is_authenticated:
            return {"unread_notification_count": notifications_service.unread_count(current_user)}
        return {"unread_notification_count": 0}

    @app.context_processor
    def inject_bot_data():
        """Site-wide lookup data for the Disha helper widget in base.html — the
        same city list and category definitions used elsewhere, so it never
        answers from anything but the real data already on the site."""
        return {
            "bot_cities": service.valid_cities,
            "bot_crime_heads": CRIME_HEADS,
            "bot_crime_definitions": CRIME_DEFINITIONS,
        }

    def _ranked_city_projections() -> list[dict]:
        """All 19 cities with their 2026 projection, ranked by total predicted cases.
        Built from PredictionService.predict_all_cities() — cached at the service
        layer and shared with category_ranking(), so this never re-runs model
        inference. Returns fresh top-level dict copies (safe to add/overwrite a key,
        e.g. explorer() adding 'safety') without touching the shared cache; nested
        fields like 'crime_breakdown' are still shared — don't mutate those in place."""
        rows = [dict(r) for r in service.predict_all_cities()]
        rows.sort(key=lambda r: r["total_predicted_cases"], reverse=True)
        for i, row in enumerate(rows, start=1):
            row["rank"] = i
            row["overall_rate_per_lakh"] = (
                round(row["total_predicted_cases"] / row["projected_population_lakhs"], 2)
                if row["projected_population_lakhs"]
                else 0
            )
        return rows

    def _homepage_context() -> dict:
        """Everything the homepage needs beyond the search form: the leaderboard,
        the safety-score map, and the real-data 'Did you know' facts. Shared by
        the homepage itself and /predict's validation-error re-render, so a typo'd
        pin code never blanks out the rest of the homepage."""
        ranked_rows = _ranked_city_projections()
        scores = compute_scores(ranked_rows)
        trends = {r["city"]: trend_from_history(service.city_history(r["city"])) for r in ranked_rows}
        by_score = sorted(ranked_rows, key=lambda r: scores[r["city"]]["score"], reverse=True)
        map_cities = [
            {
                "city": r["city"],
                "lat": CITY_COORDINATES[r["city"]][0],
                "lon": CITY_COORDINATES[r["city"]][1],
                "state": CITY_STATE[r["city"]],
                "score": scores[r["city"]]["score"],
                "grade": scores[r["city"]]["grade"],
                "color": scores[r["city"]]["color"],
                "is_hotspot": scores[r["city"]]["grade"] in ("D", "F"),
            }
            for r in ranked_rows
        ]

        # Real events only, same discipline as the notifications feature: a city
        # only appears here if its actual 2022-2024 NCRB-reported cases rose —
        # never a projection, never invented. Sorted by the size of that real rise.
        rising = [
            {"city": r["city"], "state": CITY_STATE[r["city"]], "trend": trends[r["city"]], **scores[r["city"]]}
            for r in ranked_rows
            if trends[r["city"]] and trends[r["city"]]["direction"] == "up"
        ]
        rising.sort(key=lambda r: r["trend"]["pct_abs"], reverse=True)

        # Per-category map data: the same real NCRB-derived rate used in each
        # city's "Category breakdown" section, just regrouped by crime head so the
        # homepage map can recolor by one specific crime instead of the overall
        # Safety Score. Scored relative to *that category only* (compute_scores
        # rescales 100=lowest rate of the 19 for this crime, not the blended score).
        category_map = {}
        for head in CRIME_HEADS:
            cat_rows = service.category_ranking(head)
            cat_scores = compute_scores(
                [{"city": r["city"], "overall_rate_per_lakh": r["predicted_rate_per_lakh"]} for r in cat_rows]
            )
            category_map[head] = [
                {
                    "city": r["city"],
                    "lat": CITY_COORDINATES[r["city"]][0],
                    "lon": CITY_COORDINATES[r["city"]][1],
                    "state": CITY_STATE[r["city"]],
                    "rate_per_lakh": r["predicted_rate_per_lakh"],
                    "cases": r["predicted_cases"],
                    "rank": r["rank"],
                    "score": cat_scores[r["city"]]["score"],
                    "grade": cat_scores[r["city"]]["grade"],
                    "color": cat_scores[r["city"]]["color"],
                    "is_hotspot": cat_scores[r["city"]]["grade"] in ("D", "F"),
                }
                for r in cat_rows
            ]

        return {
            "leaderboard": {
                "safest": [{"city": r["city"], **scores[r["city"]]} for r in by_score[:3]],
                "highest_concern": [{"city": r["city"], **scores[r["city"]]} for r in reversed(by_score[-3:])],
            },
            "map_cities": map_cities,
            "city_coords": CITY_COORDINATES,
            "facts": generate_facts(ranked_rows, scores, trends),
            "grade_colors": GRADE_COLOR,
            "early_warning": rising[:5],
            "crime_heads": CRIME_HEADS,
            "category_map": category_map,
        }

    @app.get("/")
    def index():
        analytics.record_event("page_view")
        dashboard_rows = saved_cities_service.dashboard_rows(current_user, service) if current_user.is_authenticated else None

        return render_template(
            "index.html",
            cities=service.valid_cities,
            default_city=DEFAULT_CITY if DEFAULT_CITY in service.valid_cities else service.valid_cities[0],
            active_page="home",
            dashboard_rows=dashboard_rows,
            **_homepage_context(),
        )

    @app.get("/about")
    def about():
        return render_template("about.html", usage=analytics.summary(), active_page="about")

    @app.get("/methodology")
    def methodology():
        return render_template("methodology.html", active_page="methodology")

    @app.get("/glossary")
    def glossary():
        return render_template(
            "glossary.html", crime_heads=CRIME_HEADS, definitions=CRIME_DEFINITIONS, active_page="glossary"
        )

    @app.get("/overview")
    def overview():
        """The administrative/policy view: cities rolled up by state, plus a real
        national total and trend — the unit a state or national stakeholder
        actually governs, as opposed to the single-city report everyone else uses."""
        ranked_rows = _ranked_city_projections()
        scores = compute_scores(ranked_rows)
        states = compute_state_overview(ranked_rows, scores, CITY_STATE)

        # Only include a year in the national total if every tracked city actually
        # has a real row for it — a city with a data gap for one year would
        # otherwise silently shrink that year's total into what looks like a
        # genuine decline, which is exactly the kind of thing that must never be
        # silently wrong on a page built for policy review.
        national_history_by_year: dict[int, float] = {}
        cities_covered_by_year: dict[int, int] = {}
        for city in service.valid_cities:
            for entry in service.city_history(city):
                national_history_by_year[entry["year"]] = national_history_by_year.get(entry["year"], 0.0) + entry["cases"]
                cities_covered_by_year[entry["year"]] = cities_covered_by_year.get(entry["year"], 0) + 1
        total_cities = len(service.valid_cities)
        national_history = sorted(
            [
                {"year": year, "cases": round(cases, 1)}
                for year, cases in national_history_by_year.items()
                if cities_covered_by_year[year] == total_cities
            ],
            key=lambda r: r["year"],
        )

        national = compute_national_overview(ranked_rows, national_history)

        return render_template(
            "overview.html",
            states=states,
            national=national,
            national_trend=trend_from_history(national_history),
            active_page="overview",
        )

    @app.get("/explorer")
    def explorer():
        rows = _ranked_city_projections()
        scores = compute_scores(rows)
        for row in rows:
            row["safety"] = scores[row["city"]]
            row["state"] = CITY_STATE[row["city"]]
        return render_template(
            "explorer.html",
            rows=rows,
            crime_heads=CRIME_HEADS,
            active_page="explorer",
        )

    @app.get("/explorer.csv")
    def explorer_csv():
        rows = _ranked_city_projections()
        scores = compute_scores(rows)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["rank", "city", "projected_population_lakhs", "total_predicted_cases_2026", "overall_rate_per_lakh", "safety_score", "safety_grade"])
        for row in rows:
            writer.writerow([
                row["rank"],
                row["city"],
                row["projected_population_lakhs"],
                row["total_predicted_cases"],
                row["overall_rate_per_lakh"],
                scores[row["city"]]["score"],
                scores[row["city"]]["grade"],
            ])
        return Response(
            buffer.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=nextrace_city_projections_2026.csv"},
        )

    def _validate_request(form_or_args) -> tuple[str | None, str | None]:
        """Returns (city, error_message). error_message is None iff valid.

        A pin code, when given, is authoritative: it must be a real 6-digit code
        that falls in one of the 19 tracked cities' postal prefixes, and the city
        it resolves to is used regardless of whatever the city dropdown says —
        that's the whole point of typing one in. It never silently falls back to
        the dropdown on a bad pin code, since that's exactly the "any 6 digits
        gets you through" behavior this is meant to replace."""
        city = (form_or_args.get("city") or "").strip()
        pin_code = (form_or_args.get("pin_code") or "").strip()

        if pin_code:
            if not PIN_CODE_RE.match(pin_code):
                return None, "Pin code must be 6 digits."
            pin_city = city_for_pin_code(pin_code)
            if pin_city is None:
                return None, (
                    "That pin code isn't in one of the 19 tracked NCRB metro areas. "
                    "Clear the pin code field and pick your city from the list instead."
                )
            return pin_city, None

        if city not in service.mappings["city"]:
            return None, f"Please select a valid city from the list of {len(service.valid_cities)} NCRB metro cities."
        return city, None

    def _render_city_result(city: str):
        """Shared by the form POST and the shareable GET route so a city's result
        page is computed exactly once, in one place."""
        result = service.predict_for_city(city)
        analytics.record_event("prediction", city=city)
        logger.info("Prediction served for city=%s", city)

        ranked_rows = _ranked_city_projections()
        rank = next(r["rank"] for r in ranked_rows if r["city"] == city)
        all_totals = {r["city"]: r["total_predicted_cases"] for r in ranked_rows}
        scores = compute_scores(ranked_rows)

        map_markers = [
            {
                "city": r["city"],
                "lat": CITY_COORDINATES[r["city"]][0],
                "lon": CITY_COORDINATES[r["city"]][1],
                "total_predicted_cases": r["total_predicted_cases"],
                "is_selected": r["city"] == city,
                "zone": CITY_ZONE[r["city"]],
                "state": CITY_STATE[r["city"]],
                "is_hotspot": scores[r["city"]]["grade"] in ("D", "F"),
            }
            for r in ranked_rows
        ]

        is_saved = (
            current_user.is_authenticated and city in saved_cities_service.saved_city_names(current_user)
        )

        summary = narrative.city_summary(
            result, rank, len(service.valid_cities), service.average_rate_per_lakh(all_totals)
        )

        history = service.city_history(city)
        # One real 2022-2024 trend per crime category, not just the citywide total —
        # powers the category selector on the Trends tab without any extra requests.
        category_history = {head: service.city_history(city, crime_head=head) for head in CRIME_HEADS}

        # Discovery tool: the 3 cities whose Safety Score is closest to this one's —
        # "if you're interested in X, you might also want to compare it against..."
        similar_cities = sorted(
            (r for r in ranked_rows if r["city"] != city),
            key=lambda r: abs(scores[r["city"]]["score"] - scores[city]["score"]),
        )[:3]
        similar_cities = [
            {"city": r["city"], "state": CITY_STATE[r["city"]], **scores[r["city"]]} for r in similar_cities
        ]

        return render_template(
            "result.html",
            result=result,
            rank=rank,
            total_cities=len(service.valid_cities),
            map_markers=map_markers,
            zones=ZONES,
            history=history,
            category_history=category_history,
            is_saved=is_saved,
            summary=summary,
            safety=scores[city],
            trend=trend_from_history(history),
            state=CITY_STATE[city],
            other_cities=[c for c in service.valid_cities if c != city],
            definitions=CRIME_DEFINITIONS,
            similar_cities=similar_cities,
        )

    @app.route("/predict", methods=["POST"])
    @limiter.limit("20/minute")
    def predict():
        city, error = _validate_request(request.form)
        if error:
            logger.info("Rejected /predict request: %s", error)
            return render_template(
                "index.html",
                cities=service.valid_cities,
                default_city=DEFAULT_CITY,
                error=error,
                active_page="home",
                **_homepage_context(),
            ), 400
        return _render_city_result(city)

    @app.get("/city/<city>")
    @limiter.limit("20/minute")
    def city_detail(city):
        """The shareable, bookmarkable, linkable form of a city's result — real
        public sites don't hide their content behind a POST-only form. Every
        internal link (leaderboard, Explorer, Compare, search engines) should
        point here; the homepage form still POSTs to /predict for its own submit."""
        if city not in service.mappings["city"]:
            return render_template("404.html"), 404
        return _render_city_result(city)

    @app.get("/compare")
    def compare():
        requested = request.args.getlist("city") + [
            c.strip() for c in (request.args.get("cities") or "").split(",") if c.strip()
        ]
        seen = set()
        valid = []
        for c in requested:
            if c in service.mappings["city"] and c not in seen:
                seen.add(c)
                valid.append(c)
        selected = valid[:4]
        truncated = len(valid) - len(selected)

        ranked_rows = _ranked_city_projections()
        scores = compute_scores(ranked_rows)

        rows = []
        for city in selected:
            result = service.predict_for_city(city)
            rows.append(
                {
                    "city": city,
                    "total_predicted_cases": result["total_predicted_cases"],
                    "projected_population_lakhs": result["projected_population_lakhs"],
                    "history": service.city_history(city),
                    "crime_breakdown": result["crime_breakdown"],
                    "safety": scores[city],
                }
            )

        return render_template(
            "compare.html",
            cities=service.valid_cities,
            selected=selected,
            rows=rows,
            truncated=truncated,
            crime_heads=CRIME_HEADS,
            active_page="compare",
        )

    @app.get("/categories/<path:crime_head>")
    def category_detail(crime_head):
        if crime_head not in CRIME_HEADS:
            return render_template("404.html"), 404
        return render_template(
            "category.html",
            crime_head=crime_head,
            crime_heads=CRIME_HEADS,
            rows=service.category_ranking(crime_head),
            active_page="categories",
        )

    @app.route("/api/predict", methods=["GET", "POST"])
    @limiter.limit("20/minute")
    def api_predict():
        source = request.args if request.method == "GET" else (request.get_json(silent=True) or request.form)
        city, error = _validate_request(source)
        if error:
            return jsonify({"error": error}), 400

        result = service.predict_for_city(city)
        analytics.record_event("prediction", city=city)
        logger.info("API prediction served for city=%s", city)
        return jsonify(result)

    # These two predate accounts and are the existing public, anonymous, no-token
    # API surface — CSRFProtect is enabled globally below for the new authenticated
    # forms, so these must be explicitly exempted or every existing caller breaks.
    csrf.exempt(predict)
    csrf.exempt(api_predict)

    @app.route("/signup", methods=["GET", "POST"])
    @limiter.limit("5/minute")
    def signup():
        if current_user.is_authenticated:
            return redirect(url_for("index"))
        if request.method == "GET":
            return render_template("signup.html", active_page="signup")

        try:
            user = auth_service.register_user(request.form.get("email", ""), request.form.get("password", ""))
        except EmailTakenError as exc:
            return render_template("signup.html", active_page="signup", error=str(exc)), 409
        except InvalidCredentialsError as exc:
            return render_template("signup.html", active_page="signup", error=str(exc)), 400

        login_user(user)
        notifications_service.notify_welcome(user)
        logger.info("New account created")
        return redirect(url_for("index"))

    @app.route("/login", methods=["GET", "POST"])
    @limiter.limit("10/minute")
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("index"))
        if request.method == "GET":
            return render_template("login.html", active_page="login")

        user = auth_service.authenticate(request.form.get("email", ""), request.form.get("password", ""))
        if user is None:
            return render_template(
                "login.html", active_page="login", error="Invalid email or password."
            ), 400

        login_user(user)
        notifications_service.sync_data_version_notifications(user, service.data_version)
        return redirect(url_for("index"))

    @app.post("/logout")
    @login_required
    def logout():
        logout_user()
        return redirect(url_for("index"))

    @app.post("/cities/<city>/save")
    @login_required
    def save_city(city):
        if city not in service.mappings["city"]:
            return render_template("404.html"), 404
        saved_cities_service.save_city(current_user, city, service.data_version)
        flash(f"{city} saved to your dashboard.", "success")
        return redirect(url_for("index"))

    @app.post("/cities/<city>/unsave")
    @login_required
    def unsave_city(city):
        if city not in service.mappings["city"]:
            return render_template("404.html"), 404
        saved_cities_service.unsave_city(current_user, city)
        flash(f"{city} removed from your dashboard.", "success")
        return redirect(url_for("index"))

    @app.get("/notifications")
    @login_required
    def notifications():
        return render_template(
            "notifications.html",
            notifications=notifications_service.list_for(current_user),
            active_page="notifications",
        )

    @app.post("/notifications/mark-read")
    @login_required
    def mark_notifications_read():
        notifications_service.mark_all_read(current_user)
        return ("", 204)

    @app.errorhandler(429)
    def rate_limited(_exc):
        # /api/predict (used by the Compare widget and Disha) is also hit by
        # fetch() calls that need a parseable body, not an HTML error page.
        if request.path.startswith("/api/"):
            return jsonify({"error": "Too many requests. Try again in a minute."}), 429
        return render_template("429.html"), 429

    @app.errorhandler(404)
    def not_found(_exc):
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def server_error(exc):
        logger.error("Unhandled server error: %s", exc, exc_info=True)
        return render_template("500.html"), 500

    google_maps_key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    sms_routes.init_app(app, limiter, service.valid_cities, google_maps_key)
    crime_map.init_app(app, google_maps_key)

    return app
