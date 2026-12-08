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


# ---- SMS crime alerts -------------------------------------------------------
# New tables only. db.create_all() creates them on startup and never alters the
# existing tables above. Datetimes are naive UTC throughout.


class CrimeReport(db.Model):
    """An admin-entered incident. Only a report saved as verified ever alerts anyone."""

    __tablename__ = "crime_reports"
    __table_args__ = {"sqlite_autoincrement": True}  # ids are never reused; alert dedupe depends on it

    id = db.Column(db.Integer, primary_key=True)
    city = db.Column(db.String(100), nullable=False, index=True)
    crime_type = db.Column(db.String(100), nullable=False)
    area = db.Column(db.String(120), nullable=False)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    description = db.Column(db.Text, nullable=False)
    severity = db.Column(db.String(16), nullable=False)  # Low | Medium | High
    incident_at = db.Column(db.DateTime, nullable=False)  # India time (IST), as entered
    is_sample = db.Column(db.Boolean, nullable=False, default=False)  # demo data, never alerted
    source_note = db.Column(db.String(300), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=_utcnow)


# The same incident cannot be stored (and so alerted) twice, even by a double submit.
db.Index(
    "uq_crime_reports_incident",
    CrimeReport.city,
    CrimeReport.crime_type,
    CrimeReport.incident_at,
    db.func.lower(CrimeReport.area),
    unique=True,
)


class PhoneSubscription(db.Model):
    """One per user. The phone number is stored encrypted; phone_idx is a keyed HMAC
    so the same number cannot be registered on two accounts."""

    __tablename__ = "phone_subscriptions"
    __table_args__ = {"sqlite_autoincrement": True}

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    phone_enc = db.Column(db.String(400), nullable=False)
    phone_idx = db.Column(db.String(64), nullable=False, unique=True)
    city = db.Column(db.String(100), nullable=False)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    verified_at = db.Column(db.DateTime, nullable=True)
    # One-time code state (hash only, never the code itself).
    code_hash = db.Column(db.String(255), nullable=True)
    code_expires_at = db.Column(db.DateTime, nullable=True)
    code_attempts = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=_utcnow)


class OtpSend(db.Model):
    """One row per code sent. Kept apart from the subscription so that deleting a number
    does not reset the cooldown or daily limits."""

    __tablename__ = "otp_sends"
    __table_args__ = {"sqlite_autoincrement": True}

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False, index=True)
    phone_idx = db.Column(db.String(64), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, index=True)


class AlertDelivery(db.Model):
    """One row per attempted SMS. dedupe_key is unique, so the same alert can never be
    queued twice for the same subscriber."""

    __tablename__ = "alert_deliveries"

    id = db.Column(db.Integer, primary_key=True)
    subscription_id = db.Column(
        db.Integer, db.ForeignKey("phone_subscriptions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    report_id = db.Column(db.Integer, db.ForeignKey("crime_reports.id", ondelete="SET NULL"), nullable=True)
    kind = db.Column(db.String(16), nullable=False)  # incident | band_change
    city = db.Column(db.String(100), nullable=False)
    band = db.Column(db.String(8), nullable=False)
    dedupe_key = db.Column(db.String(200), nullable=False, unique=True)
    status = db.Column(db.String(16), nullable=False)  # sent | failed | skipped | not_configured
    provider_id = db.Column(db.String(64), nullable=True)
    error = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=_utcnow, index=True)


class CityRiskState(db.Model):
    """Last band each city was alerted at, so band changes alert once."""

    __tablename__ = "city_risk_state"

    city = db.Column(db.String(100), primary_key=True)
    band = db.Column(db.String(8), nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=_utcnow)
