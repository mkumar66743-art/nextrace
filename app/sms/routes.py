"""Wiring for SMS alerts: configuration from the environment and the web routes."""

import base64
import hashlib
import logging
import os
from datetime import datetime

from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.city_coordinates import CITY_COORDINATES
from app.extensions import db
from app.incident_types import INCIDENT_TYPES
from app.models import AlertDelivery, CrimeReport
from app.sms import bands
from app.sms.gateway import DemoGateway, gateway_from_env
from app.sms.phone import PhoneCipher, PhoneError, mask
from app.sms.service import DAILY_SMS_CAP, SEVERITIES, SmsAlerts, SmsError

logger = logging.getLogger("nextrace.sms")

STATUS_LABEL = {
    "sent": "sent",
    "demo": "shown in demo (not sent)",
    "failed": "failed",
    "skipped": "skipped (daily limit)",
    "not_configured": "not sent (SMS not configured)",
    "duplicate": "already sent",
}


def _summary(counts: dict) -> str:
    if not counts:
        return "No verified subscribers in that city, so no SMS was due."
    return "SMS: " + ", ".join(f"{n} {STATUS_LABEL.get(k, k)}" for k, n in sorted(counts.items())) + "."


def _service() -> SmsAlerts:
    return current_app.extensions["sms"]


def _require_admin() -> None:
    if not _service().is_admin(current_user):
        abort(404)


def init_app(app, limiter, cities, google_maps_key: str) -> None:
    key = os.environ.get("NEXTRACE_PHONE_KEY", "").strip()
    gateway = gateway_from_env(os.environ, testing=app.testing)
    cipher = None
    if key:
        try:
            cipher = PhoneCipher(key, pepper=key)
            if isinstance(gateway, DemoGateway):
                # A demo code is shown on screen, so it proves nothing about owning the number.
                # A separate key keeps demo sign-ups unreadable (never texted) in real mode.
                demo_key = base64.urlsafe_b64encode(hashlib.sha256(f"demo:{key}".encode()).digest()).decode()
                cipher = PhoneCipher(demo_key, pepper=demo_key)
        except ValueError:
            logger.error("NEXTRACE_PHONE_KEY is not a valid Fernet key; SMS sign-up is disabled.")
    admins = {e.strip().lower() for e in os.environ.get("NEXTRACE_ADMIN_EMAILS", "").split(",") if e.strip()}
    app.extensions["sms"] = SmsAlerts(gateway, cipher, cities, INCIDENT_TYPES, admins)

    @app.context_processor
    def inject_admin_flag():
        return {"is_admin": _service().is_admin(current_user)}

    def back():
        return redirect(url_for("sms_alerts"))

    def attempt(action, success: str):
        try:
            action()
        except (SmsError, PhoneError) as exc:
            db.session.rollback()
            flash(str(exc), "error")
        else:
            flash(success, "success")
        return back()

    @app.get("/alerts")
    @login_required
    def sms_alerts():
        svc = _service()
        sub = svc.subscription_for(current_user)
        masked, history, sent_today, inbox = None, [], 0, []
        if sub is not None:
            if svc.enabled:
                try:
                    number = svc.cipher.decrypt(sub.phone_enc)
                    masked = mask(number)
                    if svc.demo:
                        inbox = svc.gateway.inbox(number)
                except Exception:
                    masked = "unreadable (the phone key changed)"
            history = (
                AlertDelivery.query.filter_by(subscription_id=sub.id)
                .order_by(AlertDelivery.created_at.desc()).limit(10).all()
            )
            sent_today = svc.sends_today(sub)
        city_bands = bands.city_bands()
        return render_template(
            "alerts.html", active_page="alerts", svc=svc, sub=sub, masked=masked, history=history, inbox=inbox,
            sent_today=sent_today, daily_cap=DAILY_SMS_CAP, cities=sorted(svc.cities),
            band=city_bands.get(sub.city) if sub else None, status_label=STATUS_LABEL,
        )

    @app.post("/alerts/phone")
    @login_required
    @limiter.limit("5/minute")
    def sms_request_code():
        number = f"{request.form.get('country_code', '').strip()}{request.form.get('phone', '').strip()}"
        if request.form.get("phone", "").strip().startswith("+"):
            number = request.form.get("phone", "")
        return attempt(
            lambda: _service().request_code(
                current_user, number, request.form.get("city", ""), request.form.get("consent") == "on"
            ),
            "Demo mode: your 6-digit code is in the Demo phone below." if _service().demo
            else "We sent a 6-digit code to your phone. Enter it below.",
        )

    @app.post("/alerts/resend")
    @login_required
    @limiter.limit("3/minute")
    def sms_resend_code():
        return attempt(
            lambda: _service().resend_code(current_user),
            "Demo mode: the new code is in the Demo phone below." if _service().demo else "A new code is on its way.",
        )

    @app.post("/alerts/verify")
    @login_required
    @limiter.limit("10/minute")
    def sms_verify_code():
        return attempt(
            lambda: _service().verify_code(current_user, request.form.get("code", "")),
            "Number verified. SMS alerts are on.",
        )

    @app.post("/alerts/toggle")
    @login_required
    def sms_toggle():
        on = request.form.get("enabled") == "1"
        return attempt(
            lambda: _service().set_enabled(current_user, on), f"SMS alerts turned {'on' if on else 'off'}."
        )

    @app.post("/alerts/city")
    @login_required
    def sms_change_city():
        city = request.form.get("city", "")
        return attempt(lambda: _service().change_city(current_user, city), f"Alerts now cover {city}.")

    @app.post("/alerts/delete")
    @login_required
    def sms_delete():
        return attempt(lambda: _service().delete(current_user), "Your number was deleted. No more SMS will be sent.")

    def admin_page(form=None, status: int = 200):
        reports = CrimeReport.query.order_by(CrimeReport.created_at.desc()).limit(50).all()
        sent = {}
        for row in AlertDelivery.query.filter(AlertDelivery.report_id.in_([r.id for r in reports])).all():
            sent.setdefault(row.report_id, {}).setdefault(row.status, 0)
            sent[row.report_id][row.status] += 1
        svc = _service()
        return render_template(
            "admin_reports.html", active_page="admin", reports=reports, sent=sent, cities=sorted(svc.cities),
            crime_types=INCIDENT_TYPES, severities=SEVERITIES, city_bands=bands.city_bands(),
            city_coords=CITY_COORDINATES, form=form or {}, sms_live=svc.live, sms_demo=svc.demo,
            status_label=STATUS_LABEL,
            google_maps_key=google_maps_key,
        ), status

    @app.get("/admin/reports")
    @login_required
    def admin_reports():
        _require_admin()
        return admin_page()

    @app.post("/admin/reports")
    @login_required
    def admin_create_report():
        _require_admin()
        form = request.form
        try:
            try:
                latitude, longitude = float(form.get("latitude", "")), float(form.get("longitude", ""))
            except ValueError:
                raise SmsError("Click the map to set the exact location (latitude and longitude).")
            try:
                incident_at = datetime.strptime(form.get("incident_at", ""), "%Y-%m-%dT%H:%M")
            except ValueError:
                raise SmsError("Enter the date and time of the incident.")
            if form.get("verified") != "on":
                raise SmsError("Tick the box to confirm you have verified this report.")
            _, counts = _service().create_report(
                city=form.get("city", ""), area=form.get("area", ""), latitude=latitude, longitude=longitude,
                crime_type=form.get("crime_type", ""), severity=form.get("severity", ""),
                description=form.get("description", ""), incident_at=incident_at,
                source_note=form.get("source_note", ""),
            )
        except SmsError as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return admin_page(form=form, status=400)
        flash(f"Verified report saved and added to the crime map. {_summary(counts)}", "success")
        return redirect(url_for("admin_reports"))

    @app.post("/admin/reports/<int:report_id>/delete")
    @login_required
    def admin_delete_report(report_id: int):
        _require_admin()
        report = db.session.get(CrimeReport, report_id)
        if report is None:
            abort(404)
        db.session.delete(report)
        db.session.commit()
        flash("Report removed from the map. SMS already sent cannot be recalled.", "success")
        return redirect(url_for("admin_reports"))

    @app.post("/admin/risk/recheck")
    @login_required
    def admin_recheck_risk():
        _require_admin()
        changes = _service().recheck_risk()
        if not changes:
            flash("Risk levels checked. No city changed, so no SMS was sent.", "success")
        for change in changes:
            flash(f"{change['city']}: {change['from']} → {change['to']}. {_summary(change['counts'])}", "success")
        return redirect(url_for("admin_reports"))
