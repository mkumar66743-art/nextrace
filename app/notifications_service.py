"""In-app notifications, fired only on real events — never a simulated/fake stream.
Three kinds: 'welcome' (signup), 'save_confirmation' (save a city), 'data_updated'
(a saved city's projection generation changed since it was last acknowledged)."""

from app.extensions import db
from app.models import Notification, SavedCity


def notify_welcome(user) -> None:
    db.session.add(
        Notification(user_id=user.id, type="welcome", message="Welcome to NexTrace — save a city to build your dashboard.")
    )
    db.session.commit()


def notify_save_confirmation(user, city: str) -> None:
    db.session.add(
        Notification(
            user_id=user.id,
            type="save_confirmation",
            city=city,
            message=f"{city} saved to your dashboard.",
        )
    )
    db.session.commit()


def sync_data_version_notifications(user, current_data_version: str) -> int:
    """Called on login. For each saved city whose stored data_version is stale,
    fires one 'data_updated' notification and advances the stored version so it
    doesn't repeat next login. Returns how many notifications were created."""
    stale = SavedCity.query.filter(
        SavedCity.user_id == user.id,
        SavedCity.saved_at_data_version != current_data_version,
    ).all()
    for saved in stale:
        db.session.add(
            Notification(
                user_id=user.id,
                type="data_updated",
                city=saved.city,
                message=f"Projections for {saved.city} were updated with newer data.",
            )
        )
        saved.saved_at_data_version = current_data_version
    if stale:
        db.session.commit()
    return len(stale)


def list_for(user) -> list[Notification]:
    return Notification.query.filter_by(user_id=user.id).order_by(Notification.created_at.desc()).all()


def unread_count(user) -> int:
    return Notification.query.filter_by(user_id=user.id, is_read=False).count()


def mark_all_read(user) -> None:
    Notification.query.filter_by(user_id=user.id, is_read=False).update({"is_read": True})
    db.session.commit()
