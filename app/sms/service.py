"""Subscriptions, one-time codes, report publishing and band-change alerts.

Rules enforced here (not in the UI):
- an SMS only goes to a number whose owner confirmed it with a code;
- an incident alert only goes out for a report saved as verified by an admin;
- one delivery row per (alert, subscriber), unique in the database;
- at most DAILY_SMS_CAP messages per subscriber per UTC day;
- a city's band change alerts once, when the band actually changes.
"""

import logging
import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone
from math import asin, cos, radians, sin, sqrt

from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app.city_coordinates import CITY_COORDINATES
from app.extensions import db
from app.models import AlertDelivery, CityRiskState, CrimeReport, OtpSend, PhoneSubscription
from app.sms import bands, messages
from app.sms.gateway import DemoGateway, SendResult, SmsGateway, UnconfiguredGateway
from app.sms.phone import PhoneCipher, PhoneError, normalize_mobile

logger = logging.getLogger("nextrace.sms")

CODE_TTL = timedelta(minutes=10)
MAX_CODE_ATTEMPTS = 5
RESEND_COOLDOWN = timedelta(seconds=60)
DAILY_CODE_LIMIT = 5  # per account and per number
DAILY_CODE_CEILING = 50  # all accounts together: caps the bill if sign-ups are abused
DAILY_SMS_CAP = 3
SEVERITIES = ("Low", "Medium", "High")
IST_OFFSET = timedelta(hours=5, minutes=30)
MAX_FUTURE_INCIDENT = timedelta(minutes=10)
MAX_KM_FROM_CITY = 75


class SmsError(ValueError):
    """Message is shown to the user as-is."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    d_lat, d_lon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    return 6371 * 2 * asin(sqrt(a))


class SmsAlerts:
    def __init__(self, gateway: SmsGateway, cipher: PhoneCipher | None, cities, crime_types, admins, *, now=utcnow):
        self.gateway = gateway
        self.cipher = cipher
        self.cities = set(cities)
        self.crime_types = set(crime_types)
        self.admins = set(admins)
        self._now = now

    @property
    def enabled(self) -> bool:
        return self.cipher is not None

    @property
    def live(self) -> bool:
        return not isinstance(self.gateway, UnconfiguredGateway)

    @property
    def demo(self) -> bool:
        return isinstance(self.gateway, DemoGateway)

    def is_admin(self, user) -> bool:
        return bool(user is not None and getattr(user, "is_authenticated", False) and user.email.lower() in self.admins)

    def subscription_for(self, user) -> PhoneSubscription | None:
        return PhoneSubscription.query.filter_by(user_id=user.id).first()

    def sends_today(self, sub: PhoneSubscription) -> int:
        start = datetime.combine(self._now().date(), datetime.min.time())
        return AlertDelivery.query.filter(
            AlertDelivery.subscription_id == sub.id,
            AlertDelivery.status.in_(("sent", "demo", "pending")),
            AlertDelivery.created_at >= start,
        ).count()

    # ---- subscriptions -----------------------------------------------------

    def request_code(self, user, raw_phone: str, city: str, consent: bool) -> PhoneSubscription:
        if not self.enabled:
            raise SmsError("SMS alerts are not set up on this server (NEXTRACE_PHONE_KEY is missing).")
        if not consent:
            raise SmsError("Tick the box to agree to receive crime alerts by SMS.")
        if city not in self.cities:
            raise SmsError("Choose one of the listed cities.")
        e164 = normalize_mobile(raw_phone)
        index = self.cipher.index(e164)
        other = PhoneSubscription.query.filter(
            PhoneSubscription.phone_idx == index, PhoneSubscription.user_id != user.id
        ).first()
        if other is not None and other.verified_at is not None:
            raise SmsError("That number is already registered to another account.")
        current = self.subscription_for(user)
        if current is not None and current.verified_at is not None and current.phone_idx == index:
            raise SmsError("That number is already verified.")

        self._claim_code_slot(user.id, index)  # committed before sending, so every attempt counts
        code = f"{secrets.randbelow(1_000_000):06d}"
        result = self._send(e164, messages.code_message(code))
        if not result.ok:
            raise SmsError(f"We couldn't send the code. {result.error}")

        now = self._now()
        if other is not None:  # an unconfirmed claim: only the phone's owner can read the new code
            db.session.delete(other)
            db.session.flush()
        sub = self.subscription_for(user)
        if sub is None:
            sub = PhoneSubscription(user_id=user.id, created_at=now)
            db.session.add(sub)
        sub.phone_enc = self.cipher.encrypt(e164)
        sub.phone_idx = index
        sub.city = city
        sub.enabled = False
        sub.verified_at = None
        sub.code_hash = generate_password_hash(code)
        sub.code_expires_at = now + CODE_TTL
        sub.code_attempts = 0
        db.session.commit()
        return sub

    def _claim_code_slot(self, user_id: int, index: str) -> None:
        """Records the send first, then checks limits against earlier records, so two
        parallel requests cannot both pass."""
        now = self._now()
        slot = OtpSend(user_id=user_id, phone_idx=index, created_at=now)
        db.session.add(slot)
        db.session.commit()
        slot_id = slot.id
        day_start = datetime.combine(now.date(), datetime.min.time())
        mine = db.or_(OtpSend.user_id == user_id, OtpSend.phone_idx == index)
        earlier = OtpSend.query.filter(OtpSend.id < slot_id)
        problem = None
        if earlier.filter(mine, OtpSend.created_at > now - RESEND_COOLDOWN).count():
            problem = "Please wait a minute before requesting another code."
        elif earlier.filter(mine, OtpSend.created_at >= day_start).count() >= DAILY_CODE_LIMIT:
            problem = "Too many codes requested today. Try again tomorrow."
        elif earlier.filter(OtpSend.created_at >= day_start).count() >= DAILY_CODE_CEILING:
            problem = "Code sending is paused for today. Try again tomorrow."
        if problem:
            OtpSend.query.filter(OtpSend.id == slot_id).delete()
            db.session.commit()
            raise SmsError(problem)

    def resend_code(self, user) -> PhoneSubscription:
        if not self.enabled:
            raise SmsError("SMS alerts are not set up on this server (NEXTRACE_PHONE_KEY is missing).")
        sub = self.subscription_for(user)
        if sub is None:
            raise SmsError("Enter your number first.")
        if sub.verified_at is not None:
            raise SmsError("Your number is already verified.")
        try:
            phone = self.cipher.decrypt(sub.phone_enc)
        except Exception:
            raise SmsError("Your saved number can't be read any more. Delete it and enter it again.")
        return self.request_code(user, phone, sub.city, True)

    def verify_code(self, user, code: str) -> PhoneSubscription:
        sub = self.subscription_for(user)
        if sub is None or sub.code_hash is None:
            raise SmsError("No code is waiting. Request a new one.")
        now = self._now()
        if now > sub.code_expires_at:
            raise SmsError("That code has expired. Request a new one.")
        if sub.code_attempts >= MAX_CODE_ATTEMPTS:
            raise SmsError("Too many wrong codes. Request a new one.")
        if not check_password_hash(sub.code_hash, (code or "").strip()):
            sub.code_attempts += 1
            db.session.commit()
            left = MAX_CODE_ATTEMPTS - sub.code_attempts
            if left <= 0:
                raise SmsError("Too many wrong codes. Request a new one.")
            raise SmsError(f"That code is wrong. {left} attempt{'s' if left != 1 else ''} left.")
        sub.verified_at = now
        sub.enabled = True
        sub.code_hash = None
        sub.code_expires_at = None
        sub.code_attempts = 0
        db.session.commit()
        return sub

    def set_enabled(self, user, enabled: bool) -> PhoneSubscription:
        sub = self._verified(user)
        sub.enabled = enabled
        db.session.commit()
        return sub

    def change_city(self, user, city: str) -> PhoneSubscription:
        sub = self._verified(user)
        if city not in self.cities:
            raise SmsError("Choose one of the listed cities.")
        sub.city = city
        db.session.commit()
        return sub

    def delete(self, user) -> None:
        """Erases the number. Delivery history stays, unlinked from any phone number."""
        sub = self.subscription_for(user)
        if sub is not None:
            db.session.delete(sub)
            db.session.commit()

    def _verified(self, user) -> PhoneSubscription:
        sub = self.subscription_for(user)
        if sub is None or sub.verified_at is None:
            raise SmsError("Verify your number first.")
        return sub

    # ---- sending -----------------------------------------------------------

    def _send(self, to: str, body: str) -> SendResult:
        try:
            return self.gateway.send(to, body)
        except Exception as exc:  # the gateway must never take the request down
            return SendResult(ok=False, error=f"unexpected error ({type(exc).__name__})")

    def _verified_subscribers(self, city: str) -> list[PhoneSubscription]:
        return PhoneSubscription.query.filter(
            PhoneSubscription.city == city,
            PhoneSubscription.enabled.is_(True),
            PhoneSubscription.verified_at.isnot(None),
        ).all()

    def _deliver(self, sub: PhoneSubscription, *, dedupe_key: str, kind: str, city: str, band: str,
                 report_id: int | None, text: str) -> str:
        """Commits a 'pending' row before sending, so the database is never locked during
        the network call and a sent SMS is never forgotten."""
        if AlertDelivery.query.filter_by(dedupe_key=dedupe_key).first() is not None:
            return "duplicate"
        over_cap = self.sends_today(sub) >= DAILY_SMS_CAP
        try:
            phone = None if over_cap else self.cipher.decrypt(sub.phone_enc)
        except Exception:
            phone = None
        row = AlertDelivery(
            subscription_id=sub.id, report_id=report_id, kind=kind, city=city, band=band,
            dedupe_key=dedupe_key, status="pending", created_at=self._now(),
        )
        db.session.add(row)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return "duplicate"
        row_id = row.id
        db.session.commit()  # end the read transaction opened by reading row.id

        values = {}
        if over_cap:
            values = {"status": "skipped", "error": f"daily limit of {DAILY_SMS_CAP} reached for this number"}
        elif phone is None:
            values = {"status": "failed", "error": "stored number could not be read"}
        else:
            result = self._send(phone, text)
            if result.ok:
                values = {"status": "demo" if result.demo else "sent", "provider_id": result.provider_id}
            elif result.not_configured:
                values = {"status": "not_configured", "error": result.error}
            else:
                values = {"status": "failed", "error": (result.error or "unknown error")[:300]}
        AlertDelivery.query.filter(AlertDelivery.id == row_id).update(values)
        db.session.commit()
        return values["status"]

    def _alert_city(self, city: str, **delivery) -> dict:
        """Sends to each eligible subscriber, re-reading every one just before sending:
        someone who deleted, disabled or moved meanwhile is skipped, and one failure does
        not stop the rest."""
        key_prefix = delivery.pop("key_prefix")
        counts: Counter = Counter()
        for sub_id in [s.id for s in self._verified_subscribers(city)]:
            sub = db.session.get(PhoneSubscription, sub_id, populate_existing=True)
            if sub is None or not sub.enabled or sub.verified_at is None or sub.city != city:
                continue
            try:
                counts[self._deliver(sub, dedupe_key=f"{key_prefix}:{sub_id}", city=city, **delivery)] += 1
            except Exception:
                db.session.rollback()
                logger.exception("Alert delivery failed for subscription %s", sub_id)
                counts["failed"] += 1
        return dict(counts)

    # ---- reports and risk --------------------------------------------------

    def create_report(self, *, city: str, area: str, latitude: float, longitude: float, crime_type: str,
                      severity: str, description: str, incident_at: datetime,
                      source_note: str) -> tuple[CrimeReport, dict]:
        if city not in self.cities:
            raise SmsError("Choose one of the listed cities.")
        if crime_type not in self.crime_types:
            raise SmsError("Choose one of the listed crime types.")
        if severity not in SEVERITIES:
            raise SmsError("Choose a severity: Low, Medium or High.")
        area = " ".join((area or "").split())
        if not 2 <= len(area) <= 120:
            raise SmsError("Enter the area or locality name (2 to 120 characters).")
        centre = CITY_COORDINATES[city]
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180) or distance_km(
            latitude, longitude, *centre
        ) > MAX_KM_FROM_CITY:
            raise SmsError(f"That map point is not within {MAX_KM_FROM_CITY} km of {city}. Check the location.")
        description = " ".join((description or "").split())
        if not 10 <= len(description) <= 1000:
            raise SmsError("Description must be 10 to 1000 characters.")
        source_note = " ".join((source_note or "").split())
        if not 3 <= len(source_note) <= 300:
            raise SmsError("Add a source note (3 to 300 characters) so the report can be verified later.")
        if incident_at > self._now() + IST_OFFSET + MAX_FUTURE_INCIDENT:
            raise SmsError("The incident time can't be in the future.")

        if CrimeReport.query.filter(
            CrimeReport.city == city,
            CrimeReport.crime_type == crime_type,
            CrimeReport.incident_at == incident_at,
            db.func.lower(CrimeReport.area) == area.lower(),
        ).first():
            raise SmsError("This incident is already recorded (same type, area and time). No SMS was sent again.")

        report = CrimeReport(
            city=city, area=area, latitude=latitude, longitude=longitude, crime_type=crime_type,
            severity=severity, description=description, incident_at=incident_at, source_note=source_note, created_at=self._now(),
        )
        db.session.add(report)
        try:
            db.session.commit()
        except IntegrityError:  # a double submit that got past the check above
            db.session.rollback()
            raise SmsError("This incident is already recorded (same type, area and time). No SMS was sent again.")
        return report, self.publish_report(report)

    def publish_report(self, report: CrimeReport) -> dict:
        """Sends one alert per verified subscriber in the report's city."""
        if report.is_sample:
            return {}
        band = bands.city_bands()[report.city]["band"]
        text = messages.incident_message(
            band=band, area=report.area, city=report.city, crime_type=report.crime_type,
            severity=report.severity, description=report.description,
            when_ist=report.incident_at.strftime("%d %b %Y %H:%M"),
        )
        return self._alert_city(
            report.city, key_prefix=f"report:{report.id}", kind="incident", band=band,
            report_id=report.id, text=text,
        )

    def recheck_risk(self) -> list[dict]:
        """Stores each city's band. A city whose band differs from the stored one gets
        a band-change alert. The first run only stores bands and sends nothing."""
        now = self._now()
        changes = []
        for city, info in sorted(bands.city_bands().items()):
            state = db.session.get(CityRiskState, city)
            if state is None:
                db.session.add(CityRiskState(city=city, band=info["band"], updated_at=now))
                db.session.commit()
                continue
            if state.band == info["band"]:
                continue
            old, new = state.band, info["band"]
            # Keyed on when the old band was stored, so a rerun or double click cannot text twice.
            since = state.updated_at.isoformat()
            counts = self._alert_city(
                city, key_prefix=f"band:{city}:{old}->{new}:{since}", kind="band_change", band=new,
                report_id=None, text=messages.band_change_message(city=city, band=new, rate=info["rate"]),
            )
            state = db.session.get(CityRiskState, city)
            state.band = new
            state.updated_at = now
            db.session.commit()
            changes.append({"city": city, "from": old, "to": new, "counts": counts})
        return changes
