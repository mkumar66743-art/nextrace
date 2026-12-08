"""Crime map: the public page, its JSON feed, area statistics and opt-in sample data.

Only verified reports exist in crime_reports, so everything stored there is shown.
Exact points of sensitive crimes are rounded to about 1 km to protect victims.
"""

from collections import Counter
from datetime import datetime, time, timedelta

import click
from flask import jsonify, render_template, request

from app.city_coordinates import CITY_COORDINATES
from app.extensions import db
from app.incident_types import INCIDENT_TYPES, SENSITIVE_TYPES
from app.models import CrimeReport
from app.sms import bands
from app.sms.service import SEVERITIES

HOTSPOT_MIN_INCIDENTS = 3
MAX_RESULTS = 2000


def _parse_date(value: str | None):
    try:
        return datetime.strptime(value or "", "%Y-%m-%d").date()
    except ValueError:
        return None


def query_incidents(args) -> list[CrimeReport]:
    query = CrimeReport.query
    if args.get("type") in INCIDENT_TYPES:
        query = query.filter(CrimeReport.crime_type == args["type"])
    if args.get("city") in CITY_COORDINATES:
        query = query.filter(CrimeReport.city == args["city"])
    if args.get("severity") in SEVERITIES:
        query = query.filter(CrimeReport.severity == args["severity"])
    search = (args.get("q") or "").strip()[:100]
    if search:
        query = query.filter(
            db.or_(
                CrimeReport.area.icontains(search, autoescape=True),
                CrimeReport.city.icontains(search, autoescape=True),
            )
        )
    start, end = _parse_date(args.get("from")), _parse_date(args.get("to"))
    if start:
        query = query.filter(CrimeReport.incident_at >= datetime.combine(start, time.min))
    if end:
        query = query.filter(CrimeReport.incident_at <= datetime.combine(end, time.max))
    return query.order_by(CrimeReport.incident_at.desc()).limit(MAX_RESULTS).all()


def serialize(report: CrimeReport, city_bands: dict) -> dict:
    approximate = report.crime_type in SENSITIVE_TYPES
    lat, lng = report.latitude, report.longitude
    if approximate:
        lat, lng = round(lat, 2), round(lng, 2)
    return {
        "id": report.id,
        "type": report.crime_type,
        "severity": report.severity,
        "status": city_bands.get(report.city, {}).get("band"),
        "city": report.city,
        "area": report.area,
        "description": report.description,
        "when": report.incident_at.strftime("%d %b %Y, %H:%M IST"),
        "lat": lat,
        "lng": lng,
        "approximate": approximate,
        "sample": report.is_sample,
    }


def area_statistics(incidents: list[dict], city_bands: dict) -> list[dict]:
    groups: dict[tuple[str, str], list[dict]] = {}
    for item in incidents:
        groups.setdefault((item["city"], item["area"].lower()), []).append(item)
    areas = []
    for (city, _), items in groups.items():
        areas.append(
            {
                "city": city,
                "area": items[0]["area"],
                "count": len(items),
                "high": sum(1 for i in items if i["severity"] == "High"),
                "top_type": Counter(i["type"] for i in items).most_common(1)[0][0],
                "lat": sum(i["lat"] for i in items) / len(items),
                "lng": sum(i["lng"] for i in items) / len(items),
                "status": city_bands.get(city, {}).get("band"),
                "hotspot": len(items) >= HOTSPOT_MIN_INCIDENTS,
            }
        )
    areas.sort(key=lambda a: (-a["count"], -a["high"], a["area"]))
    return areas


# ---- opt-in sample data --------------------------------------------------------

_SAMPLES = [
    # city, area, lat, lng, type, severity, days ago, hour
    ("Bengaluru", "Koramangala", 12.9352, 77.6245, "Theft", "Low", 2, 19),
    ("Bengaluru", "Koramangala", 12.9341, 77.6190, "Burglary", "Medium", 6, 2),
    ("Bengaluru", "Koramangala", 12.9373, 77.6270, "Robbery & Dacoity", "High", 11, 22),
    ("Bengaluru", "Indiranagar", 12.9784, 77.6408, "Cheating & Fraud", "Low", 4, 13),
    ("Bengaluru", "Whitefield", 12.9698, 77.7500, "Assault", "Medium", 9, 21),
    ("Delhi", "Connaught Place", 28.6315, 77.2167, "Theft", "Low", 1, 17),
    ("Delhi", "Karol Bagh", 28.6514, 77.1907, "Robbery & Dacoity", "High", 3, 23),
    ("Delhi", "Karol Bagh", 28.6529, 77.1889, "Assault", "Medium", 8, 20),
    ("Delhi", "Karol Bagh", 28.6500, 77.1932, "Murder", "High", 15, 1),
    ("Mumbai", "Andheri", 19.1197, 72.8464, "Theft", "Low", 5, 9),
    ("Mumbai", "Bandra", 19.0596, 72.8295, "Burglary", "Medium", 12, 3),
    ("Jaipur", "Malviya Nagar", 26.8539, 75.8136, "Kidnapping & Abduction", "High", 7, 18),
    ("Pune", "Shivajinagar", 18.5314, 73.8446, "Riots", "Medium", 10, 16),
    ("Chennai", "T. Nagar", 13.0418, 80.2341, "Theft", "Low", 14, 12),
]


def seed_samples() -> int:
    """Adds clearly labelled demo incidents. They never trigger SMS."""
    if CrimeReport.query.filter_by(is_sample=True).first():
        return 0
    today = datetime.now().replace(minute=0, second=0, microsecond=0)
    for city, area, lat, lng, crime_type, severity, days, hour in _SAMPLES:
        db.session.add(
            CrimeReport(
                city=city, area=area, latitude=lat, longitude=lng, crime_type=crime_type, severity=severity,
                incident_at=(today - timedelta(days=days)).replace(hour=hour),
                description="SAMPLE DATA for demonstration. This is not a real incident.",
                source_note="sample data", is_sample=True,
            )
        )
    db.session.commit()
    return len(_SAMPLES)


def clear_samples() -> int:
    removed = CrimeReport.query.filter_by(is_sample=True).delete()
    db.session.commit()
    return removed


def init_app(app, google_maps_key: str) -> None:
    @app.get("/map")
    def crime_map():
        has_samples = CrimeReport.query.filter_by(is_sample=True).first() is not None
        return render_template(
            "crime_map.html", active_page="map", cities=sorted(CITY_COORDINATES), crime_types=INCIDENT_TYPES,
            severities=SEVERITIES, google_maps_key=google_maps_key, has_samples=has_samples,
        )

    @app.get("/api/incidents")
    def api_incidents():
        city_bands = bands.city_bands()
        incidents = [serialize(r, city_bands) for r in query_incidents(request.args)]
        return jsonify(
            {
                "incidents": incidents,
                "areas": area_statistics(incidents, city_bands),
                "by_severity": {s: sum(1 for i in incidents if i["severity"] == s) for s in SEVERITIES},
                "truncated": len(incidents) >= MAX_RESULTS,
            }
        )

    @app.cli.command("seed-sample-incidents")
    def seed_command():
        click.echo(f"Added {seed_samples()} sample incidents (0 means they were already there).")

    @app.cli.command("clear-sample-incidents")
    def clear_command():
        click.echo(f"Removed {clear_samples()} sample incidents.")
