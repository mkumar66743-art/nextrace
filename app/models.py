"""Account-state schema. This DB holds ONLY users/saved_cities/notifications —
the crime data itself lives in model/artifacts/ and data/processed/, untouched."""

from datetime import datetime, timezone

from flask_login import UserMixin

from app.extensions import db


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=_utcnow)

    saved_cities = db.relationship("SavedCity", backref="user", cascade="all, delete-orphan")
    notifications = db.relationship("Notification", backref="user", cascade="all, delete-orphan")


class SavedCity(db.Model):
    __tablename__ = "saved_cities"
    __table_args__ = (db.UniqueConstraint("user_id", "city", name="uq_saved_cities_user_city"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    city = db.Column(db.String(100), nullable=False)
    # Opaque fingerprint of PredictionService.data_version at last save/ack — drives
    # the "projections updated" notification diff. Not a foreign key: cities live in
    # the artifact files, not this DB.
    saved_at_data_version = db.Column(db.String(32), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=_utcnow)


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    type = db.Column(db.String(32), nullable=False)  # 'welcome' | 'save_confirmation' | 'data_updated'
    message = db.Column(db.String(500), nullable=False)
    city = db.Column(db.String(100), nullable=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=_utcnow, index=True)
