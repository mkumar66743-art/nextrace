from app.extensions import db
from app.models import SavedCity
from app.notifications_service import notify_save_confirmation


def save_city(user, city: str, data_version: str) -> bool:
    """Returns True if a new save happened, False if it was already saved
    (idempotent — no duplicate row, no duplicate notification)."""
    existing = SavedCity.query.filter_by(user_id=user.id, city=city).first()
    if existing is not None:
        return False
    db.session.add(SavedCity(user_id=user.id, city=city, saved_at_data_version=data_version))
    db.session.commit()
    notify_save_confirmation(user, city)
    return True


def unsave_city(user, city: str) -> bool:
    existing = SavedCity.query.filter_by(user_id=user.id, city=city).first()
    if existing is None:
        return False
    db.session.delete(existing)
    db.session.commit()
    return True


def saved_city_names(user) -> list[str]:
    return [row.city for row in SavedCity.query.filter_by(user_id=user.id).all()]


def dashboard_rows(user, prediction_service) -> list[dict]:
    """Each saved city's latest real trend + 2026 projection, for the personalized
    home dashboard."""
    rows = []
    for city in saved_city_names(user):
        result = prediction_service.predict_for_city(city)
        rows.append(
            {
                "city": city,
                "total_predicted_cases": result["total_predicted_cases"],
                "projected_population_lakhs": result["projected_population_lakhs"],
                "history": prediction_service.city_history(city),
            }
        )
    return rows
