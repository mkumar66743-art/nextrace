"""Privacy-respecting usage analytics: no accounts, no personal data, no database —
just an append-only local log of event type + city, aggregated on read.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

LOG_PATH = Path(__file__).resolve().parent.parent / "data" / "analytics.log"
_lock = Lock()


def record_event(event_type: str, city: str | None = None) -> None:
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "event": event_type,
        "city": city,
    }
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        with open(LOG_PATH, "a") as f:
            f.write(json.dumps(entry) + "\n")


def summary() -> dict:
    if not LOG_PATH.exists():
        return {"total_page_views": 0, "total_predictions": 0, "predictions_by_city": {}}

    page_views = 0
    predictions = 0
    by_city: dict[str, int] = {}
    with open(LOG_PATH) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            entry = json.loads(line)
            if entry["event"] == "page_view":
                page_views += 1
            elif entry["event"] == "prediction":
                predictions += 1
                city = entry.get("city")
                if city:
                    by_city[city] = by_city.get(city, 0) + 1
    return {
        "total_page_views": page_views,
        "total_predictions": predictions,
        "predictions_by_city": dict(sorted(by_city.items(), key=lambda kv: -kv[1])),
    }
