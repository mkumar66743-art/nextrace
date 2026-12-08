"""SMS crime alerts and the public crime map.

No test touches the network: the gateway is a FakeGateway (or requests.post is
replaced), and the phone key is generated per test.
"""

import re
from datetime import datetime, timedelta

import pytest
import requests
from sqlalchemy.exc import IntegrityError

from app import create_app, crime_map
from app.extensions import db
from app.models import AlertDelivery, CityRiskState, CrimeReport, OtpSend, PhoneSubscription, User
from app.sms import bands, messages
from app.sms.gateway import (
    FakeGateway,
    SendResult,
    TwilioGateway,
    DemoGateway,
    UnconfiguredGateway,
    gateway_from_env,
)
from app.sms.phone import PhoneCipher, PhoneError, generate_fernet_key, normalize_mobile
from app.sms.service import (
    CODE_TTL,
    DAILY_CODE_CEILING,
    DAILY_CODE_LIMIT,
    DAILY_SMS_CAP,
    MAX_CODE_ATTEMPTS,
    SmsError,
)

NOW = datetime(2026, 3, 10, 6, 0)  # naive UTC, which is 11:30 IST
ADMIN = "admin@example.com"
PHONE = "+919876543210"
OTHER_PHONES = ["+919812345678", "+919812345679", "+919812345680", "+919812345681"]
SECRET_NOTE = "FIR 4411 SECRET-SOURCE-NOTE"
CSRF_RE = re.compile(r'name="csrf-token" content="([^"]+)"')


class Clock:
    def __init__(self, start):
        self.value = start

    def __call__(self):
        return self.value

    def advance(self, **delta):
        self.value += timedelta(**delta)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise requests.ConnectionError("a test tried to use the network")

    monkeypatch.setattr(requests, "post", refuse)


@pytest.fixture()
def clock():
    return Clock(NOW)


@pytest.fixture()
def svc(app, clock):
    """The app's SMS service with test doubles. No app context is held, so it is safe with `client`."""
    service = app.extensions["sms"]
    service.gateway = FakeGateway()
    service.cipher = PhoneCipher(generate_fernet_key(), pepper="t")
    service.admins = {ADMIN}
    service._now = clock
    return service


@pytest.fixture()
def sms(app, svc):
    """The same service inside an app context, for tests that call it directly."""
    with app.app_context():
        yield svc


# ---- helpers -------------------------------------------------------------------


def make_user(email="alice@example.com"):
    user = User.query.filter_by(email=email).first()
    if user is None:
        user = User(email=email, password_hash="unused-in-these-tests")
        db.session.add(user)
        db.session.commit()
    return user


def last_code(service):
    return re.search(r"\b(\d{6})\b", service.gateway.sent[-1][1]).group(1)


def wrong_code(service):
    return f"{(int(last_code(service)) + 1) % 1_000_000:06d}"


def subscribe(service, email="alice@example.com", phone=PHONE, city="Delhi"):
    user = make_user(email)
    service.request_code(user, phone, city, True)
    service.verify_code(user, last_code(service))
    return user


def alerts(service):
    """SMS that were crime alerts, leaving out one-time codes."""
    return [(to, body) for to, body in service.gateway.sent if not body.startswith("NexTrace code:")]


def report_fields(**overrides):
    fields = {
        "city": "Delhi",
        "area": "Karol Bagh",
        "latitude": 28.6514,
        "longitude": 77.1907,
        "crime_type": "Theft",
        "severity": "High",
        "description": "Phone snatched near the metro station exit.",
        "incident_at": datetime(2026, 3, 10, 9, 15),
        "source_note": SECRET_NOTE,
    }
    fields.update(overrides)
    return fields


def store_report(**overrides):
    """Inserts a report directly, without publishing any alert."""
    report = CrimeReport(**report_fields(**overrides))
    db.session.add(report)
    db.session.commit()
    return report


def login(app, client, email="alice@example.com"):
    with app.app_context():
        user_id = make_user(email).id
    with client.session_transaction() as session:
        session["_user_id"] = str(user_id)
        session["_fresh"] = True


def flashed(client):
    with client.session_transaction() as session:
        return " | ".join(message for _, message in session.get("_flashes", []))


def admin_form(**overrides):
    form = {
        "city": "Delhi",
        "area": "Karol Bagh",
        "latitude": "28.6514",
        "longitude": "77.1907",
        "crime_type": "Theft",
        "severity": "High",
        "description": "Phone snatched near the metro station exit.",
        "incident_at": "2026-03-10T09:15",
        "source_note": SECRET_NOTE,
        "verified": "on",
    }
    form.update(overrides)
    return form


# ---- phone numbers -------------------------------------------------------------


@pytest.mark.parametrize("raw", ["+919876543210", "+91 98765 43210", "+91-98765-43210", " +91 (98765) 43210 "])
def test_valid_mobile_is_normalised_to_e164(raw):
    assert normalize_mobile(raw) == PHONE


@pytest.mark.parametrize(
    "raw, message",
    [
        ("9876543210", "country code"),
        ("919876543210", "country code"),
        ("", "country code"),
        (None, "country code"),
        ("+91 12345", "valid"),
        ("+999999999999", "valid"),
        ("+912226221234", "landline"),
    ],
)
def test_bad_numbers_are_refused_with_a_reason(raw, message):
    with pytest.raises(PhoneError, match=message):
        normalize_mobile(raw)


@pytest.mark.parametrize(
    "phone, city, consent, error",
    [
        ("+912226221234", "Delhi", True, PhoneError),
        (PHONE, "Delhi", False, SmsError),
        (PHONE, "Atlantis", True, SmsError),
    ],
)
def test_refused_sign_up_sends_and_stores_nothing(sms, phone, city, consent, error):
    with pytest.raises(error):
        sms.request_code(make_user(), phone, city, consent)
    assert sms.gateway.sent == []
    assert PhoneSubscription.query.count() == 0


def test_number_and_code_are_never_stored_in_plain_text(sms, tmp_path):
    sub = sms.request_code(make_user(), PHONE, "Delhi", True)
    code = last_code(sms)

    assert sms.gateway.sent[-1][0] == PHONE
    assert "9876543210" not in sub.phone_enc
    assert "9876543210" not in sub.phone_idx
    assert sms.cipher.decrypt(sub.phone_enc) == PHONE
    assert code not in sub.code_hash
    raw_db = (tmp_path / "test.db").read_bytes()
    assert b"alice@example.com" in raw_db  # proves this is the database the app wrote
    assert b"9876543210" not in raw_db


def test_verified_number_cannot_be_registered_on_a_second_account(sms, clock):
    first = subscribe(sms)
    sms.set_enabled(first, False)  # still the owner while alerts are switched off
    second = make_user("bob@example.com")
    clock.advance(minutes=5)
    sent_before = len(sms.gateway.sent)

    with pytest.raises(SmsError, match="another account"):
        sms.request_code(second, "+91 98765-43210", "Delhi", True)

    assert len(sms.gateway.sent) == sent_before
    assert sms.subscription_for(second) is None


def test_unverified_claim_is_taken_over_by_the_next_request(sms, clock):
    """Someone who types a number they do not own must not lock its real owner out."""
    squatter = make_user("squatter@example.com")
    sms.request_code(squatter, PHONE, "Delhi", True)
    squatter_code = last_code(sms)
    clock.advance(seconds=61)  # the first code has not expired yet
    owner = make_user("owner@example.com")

    sms.request_code(owner, PHONE, "Delhi", True)

    assert sms.subscription_for(squatter) is None
    with pytest.raises(SmsError, match="No code is waiting"):
        sms.verify_code(squatter, squatter_code)
    assert sms.verify_code(owner, last_code(sms)).verified_at is not None


def test_resubmitting_your_own_verified_number_keeps_alerts_on(sms, clock):
    user = subscribe(sms)
    clock.advance(minutes=2)

    with pytest.raises(SmsError, match="already verified"):
        sms.request_code(user, PHONE, "Delhi", True)
    with pytest.raises(SmsError, match="already verified"):
        sms.resend_code(user)

    sub = sms.subscription_for(user)
    assert sub.enabled is True and sub.verified_at is not None
    assert len(sms.gateway.sent) == 1


# ---- one-time codes ------------------------------------------------------------


def test_code_is_accepted_right_up_to_expiry(sms, clock):
    user = make_user()
    sms.request_code(user, PHONE, "Delhi", True)
    clock.value += CODE_TTL

    sub = sms.verify_code(user, last_code(sms))

    assert sub.enabled is True
    assert sub.verified_at == clock.value
    assert sub.code_hash is None  # single use
    with pytest.raises(SmsError, match="No code is waiting"):
        sms.verify_code(user, last_code(sms))


def test_expired_code_is_refused(sms, clock):
    user = make_user()
    sms.request_code(user, PHONE, "Delhi", True)
    clock.value += CODE_TTL + timedelta(seconds=1)

    with pytest.raises(SmsError, match="expired"):
        sms.verify_code(user, last_code(sms))

    assert sms.subscription_for(user).verified_at is None


def test_wrong_codes_lock_the_code_even_for_the_right_answer(sms, clock):
    user = make_user()
    sms.request_code(user, PHONE, "Delhi", True)
    right, wrong = last_code(sms), wrong_code(sms)

    for _ in range(MAX_CODE_ATTEMPTS - 1):
        with pytest.raises(SmsError, match="left"):
            sms.verify_code(user, wrong)
    with pytest.raises(SmsError, match="Too many wrong codes"):
        sms.verify_code(user, wrong)
    with pytest.raises(SmsError, match="Too many wrong codes"):
        sms.verify_code(user, right)
    assert sms.subscription_for(user).verified_at is None

    clock.advance(seconds=61)
    sms.resend_code(user)
    assert sms.verify_code(user, last_code(sms)).verified_at is not None


def test_resend_waits_for_the_cooldown(sms, clock):
    user = make_user()
    sms.request_code(user, PHONE, "Delhi", True)

    clock.advance(seconds=59)
    with pytest.raises(SmsError, match="wait a minute"):
        sms.resend_code(user)
    assert len(sms.gateway.sent) == 1

    clock.advance(seconds=1)
    sms.resend_code(user)
    assert [to for to, _ in sms.gateway.sent] == [PHONE, PHONE]


def test_daily_code_limit_resets_the_next_day(sms, clock):
    user = make_user()
    for _ in range(DAILY_CODE_LIMIT):
        sms.request_code(user, PHONE, "Delhi", True)
        clock.advance(seconds=61)

    with pytest.raises(SmsError, match="Too many codes"):
        sms.request_code(user, PHONE, "Delhi", True)
    assert len(sms.gateway.sent) == DAILY_CODE_LIMIT

    clock.advance(days=1)
    sms.request_code(user, PHONE, "Delhi", True)
    assert len(sms.gateway.sent) == DAILY_CODE_LIMIT + 1


@pytest.mark.parametrize("seconds_apart, most_allowed", [(1, 1), (61, DAILY_CODE_LIMIT)], ids=["cooldown", "daily"])
def test_deleting_the_number_does_not_reset_the_code_limits(sms, clock, seconds_apart, most_allowed):
    """Otherwise request/delete/request texts any number (not necessarily yours) without limit."""
    user = make_user()
    for _ in range(DAILY_CODE_LIMIT * 2):
        try:
            sms.request_code(user, PHONE, "Delhi", True)
        except SmsError:
            pass
        sms.delete(user)
        clock.advance(seconds=seconds_apart)

    assert len(sms.gateway.sent) == most_allowed


def test_code_limits_follow_the_number_across_accounts(sms, clock):
    sms.request_code(make_user("a0@example.com"), PHONE, "Delhi", True)
    with pytest.raises(SmsError, match="wait a minute"):
        sms.request_code(make_user("a1@example.com"), PHONE, "Delhi", True)

    for n in range(1, DAILY_CODE_LIMIT):
        clock.advance(seconds=61)
        sms.request_code(make_user(f"a{n}@example.com"), PHONE, "Delhi", True)
    clock.advance(seconds=61)
    with pytest.raises(SmsError, match="Too many codes"):
        sms.request_code(make_user("one-more@example.com"), PHONE, "Delhi", True)

    assert len(sms.gateway.sent) == DAILY_CODE_LIMIT


def test_code_limits_follow_the_account_across_numbers(sms, clock):
    user = make_user()
    numbers = [PHONE, *OTHER_PHONES]
    assert len(numbers) == DAILY_CODE_LIMIT
    sms.request_code(user, numbers[0], "Delhi", True)
    with pytest.raises(SmsError, match="wait a minute"):
        sms.request_code(user, numbers[1], "Delhi", True)

    for number in numbers[1:]:
        clock.advance(seconds=61)
        sms.request_code(user, number, "Delhi", True)
    clock.advance(seconds=61)
    with pytest.raises(SmsError, match="Too many codes"):
        sms.request_code(user, "+919812345650", "Delhi", True)

    assert [to for to, _ in sms.gateway.sent] == numbers


def test_global_daily_ceiling_caps_codes_across_all_accounts(sms, clock):
    db.session.add_all(
        OtpSend(user_id=1000 + n, phone_idx=f"someone-else-{n}", created_at=NOW - timedelta(minutes=5))
        for n in range(DAILY_CODE_CEILING - 1)
    )
    db.session.commit()
    bob = make_user("bob@example.com")

    sms.request_code(make_user(), PHONE, "Delhi", True)  # the last one allowed today
    with pytest.raises(SmsError, match="paused for today"):
        sms.request_code(bob, OTHER_PHONES[0], "Delhi", True)
    assert len(sms.gateway.sent) == 1

    clock.advance(days=1)
    sms.request_code(bob, OTHER_PHONES[0], "Delhi", True)
    assert len(sms.gateway.sent) == 2


def test_resend_after_the_phone_key_changed_is_a_message_not_a_crash(sms, clock):
    user = make_user()
    sms.request_code(user, PHONE, "Delhi", True)
    clock.advance(minutes=2)
    sms.cipher = PhoneCipher(generate_fernet_key(), pepper="t")

    with pytest.raises((SmsError, PhoneError)):
        sms.resend_code(user)


@pytest.mark.parametrize("gateway_kind", ["failing", "unconfigured"])
def test_code_that_could_not_be_sent_stores_nothing(sms, gateway_kind):
    if gateway_kind == "failing":
        sms.gateway.fail_next = "carrier rejected the message"
        expected = "carrier rejected"
    else:
        sms.gateway = UnconfiguredGateway()
        expected = "not configured"

    with pytest.raises(SmsError, match=expected):
        sms.request_code(make_user(), PHONE, "Delhi", True)

    assert PhoneSubscription.query.count() == 0


def test_sign_up_is_disabled_without_a_phone_key(sms):
    sms.cipher = None
    with pytest.raises(SmsError, match="not set up"):
        sms.request_code(make_user(), PHONE, "Delhi", True)
    assert sms.gateway.sent == []


# ---- gateway configuration -----------------------------------------------------


def test_testing_mode_ignores_real_twilio_settings(monkeypatch, tmp_path):
    env = {"TWILIO_ACCOUNT_SID": "ACfake", "TWILIO_AUTH_TOKEN": "fake-token", "TWILIO_FROM_NUMBER": "+15005550006"}
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    service = create_app(testing=True, db_path=str(tmp_path / "twilio.db")).extensions["sms"]

    assert isinstance(service.gateway, UnconfiguredGateway)
    assert service.live is False
    assert isinstance(gateway_from_env(env, testing=False), TwilioGateway)  # only testing blocks it
    assert isinstance(gateway_from_env({**env, "TWILIO_AUTH_TOKEN": " "}, testing=False), DemoGateway)  # free demo


def test_invalid_phone_key_disables_sign_up_without_stopping_the_app(monkeypatch, tmp_path):
    monkeypatch.setenv("NEXTRACE_PHONE_KEY", "not-a-fernet-key")
    service = create_app(testing=True, db_path=str(tmp_path / "badkey.db")).extensions["sms"]
    assert service.enabled is False


def test_twilio_errors_never_repeat_the_phone_number(monkeypatch):
    class Rejected:
        status_code = 400

        def json(self):
            return {"code": 21211, "message": f"The 'To' number {PHONE} is not a valid phone number."}

    monkeypatch.setattr(requests, "post", lambda *a, **k: Rejected())
    result = TwilioGateway("ACfake", "fake-token", "+15005550006").send(PHONE, "hello")

    assert result.ok is False
    assert "21211" in result.error
    assert PHONE not in result.error


def test_twilio_network_error_is_a_failed_result():
    result = TwilioGateway("ACfake", "fake-token", "+15005550006").send(PHONE, "hello")
    assert result == SendResult(ok=False, error="network error (ConnectionError)")


# ---- incident alerts -----------------------------------------------------------


def test_incident_alerts_only_verified_enabled_subscribers_in_that_city_once(sms):
    subscribe(sms, "in@example.com", PHONE)
    disabled = subscribe(sms, "off@example.com", OTHER_PHONES[0])
    sms.set_enabled(disabled, False)
    deleted = subscribe(sms, "gone@example.com", OTHER_PHONES[1])
    sms.delete(deleted)
    sms.request_code(make_user("pending@example.com"), OTHER_PHONES[2], "Delhi", True)
    subscribe(sms, "mumbai@example.com", OTHER_PHONES[3], city="Mumbai")

    report, counts = sms.create_report(**report_fields())

    assert counts == {"sent": 1}
    assert [to for to, _ in alerts(sms)] == [PHONE]
    delivery = AlertDelivery.query.one()
    assert (delivery.status, delivery.kind, delivery.report_id) == ("sent", "incident", report.id)

    assert sms.publish_report(report) == {"duplicate": 1}
    assert len(alerts(sms)) == 1
    assert AlertDelivery.query.count() == 1


def test_alert_carries_every_required_field(sms):
    subscribe(sms)

    sms.create_report(**report_fields())

    _, body = alerts(sms)[0]
    for expected in (
        "HIGH CRIME ALERT",
        "Karol Bagh, Delhi",
        "Crime Type: Theft.",
        "Severity: High.",
        "Details: Phone snatched near the metro station exit.",
        "Date: 10 Mar 2026 09:15 IST.",
        f"Precautions: {messages.PRECAUTIONS['RED']}",
        "Alert status: RED.",
    ):
        assert expected in body
    assert SECRET_NOTE not in body


@pytest.mark.parametrize(
    "city, area, lat, lng, band",
    [("Bengaluru", "Koramangala", 12.9352, 77.6245, "YELLOW"), ("Mumbai", "Andheri", 19.1197, 72.8464, "GREEN")],
)
def test_alert_status_follows_the_city_band(sms, city, area, lat, lng, band):
    subscribe(sms, city=city)

    sms.create_report(**report_fields(city=city, area=area, latitude=lat, longitude=lng))

    _, body = alerts(sms)[0]
    assert f"Alert status: {band}." in body
    assert messages.PRECAUTIONS[band] in body
    assert "HIGH CRIME ALERT" not in body
    assert AlertDelivery.query.one().band == band


def test_re_enabled_number_gets_the_next_alert_only(sms):
    user = subscribe(sms)
    sms.set_enabled(user, False)
    assert sms.create_report(**report_fields())[1] == {}
    assert alerts(sms) == []

    sms.set_enabled(user, True)
    sms.create_report(**report_fields(area="Rohini", description="A second, later incident."))

    assert len(alerts(sms)) == 1
    assert "Rohini" in alerts(sms)[0][1]


def test_changing_the_number_stops_alerts_until_it_is_verified(sms, clock):
    user = subscribe(sms)
    clock.advance(minutes=2)
    sms.request_code(user, OTHER_PHONES[0], "Delhi", True)

    _, counts = sms.create_report(**report_fields())

    assert counts == {}
    assert alerts(sms) == []


def test_alerts_follow_a_city_change(sms):
    user = subscribe(sms)
    sms.change_city(user, "Mumbai")

    assert sms.create_report(**report_fields())[1] == {}
    _, counts = sms.create_report(**report_fields(city="Mumbai", area="Andheri", latitude=19.1197, longitude=72.8464))

    assert counts == {"sent": 1}


def test_deleting_the_number_erases_it_but_keeps_unlinked_history(sms):
    user = subscribe(sms)
    sms.create_report(**report_fields())

    sms.delete(user)

    assert PhoneSubscription.query.count() == 0
    delivery = AlertDelivery.query.one()
    assert delivery.subscription_id is None
    assert delivery.status == "sent"


def test_subscriber_who_opts_out_while_alerts_are_going_out_is_skipped(sms):
    subscribe(sms)
    subscribe(sms, "bob@example.com", OTHER_PHONES[0])
    real_send = sms.gateway.send

    def send_while_everyone_else_opts_out(to, body):
        PhoneSubscription.query.filter(PhoneSubscription.phone_idx != sms.cipher.index(to)).update({"enabled": False})
        db.session.commit()
        return real_send(to, body)

    sms.gateway.send = send_while_everyone_else_opts_out

    _, counts = sms.create_report(**report_fields())

    assert counts == {"sent": 1}
    assert len(alerts(sms)) == 1


def test_one_unreadable_number_does_not_stop_the_others(sms):
    broken = subscribe(sms)
    subscribe(sms, "bob@example.com", OTHER_PHONES[0])
    sms.subscription_for(broken).phone_enc = "not-a-valid-token"
    db.session.commit()

    _, counts = sms.create_report(**report_fields())

    assert counts == {"failed": 1, "sent": 1}
    assert [to for to, _ in alerts(sms)] == [OTHER_PHONES[0]]


def test_an_unexpected_error_for_one_subscriber_does_not_stop_the_others(sms):
    subscribe(sms)
    subscribe(sms, "bob@example.com", OTHER_PHONES[0])
    real_send = sms.gateway.send
    # A gateway that returns nothing for one number fails outside the gateway's own error handling.
    sms.gateway.send = lambda to, body: None if to == PHONE else real_send(to, body)

    _, counts = sms.create_report(**report_fields())

    assert counts == {"failed": 1, "sent": 1}
    assert [to for to, _ in alerts(sms)] == [OTHER_PHONES[0]]


def test_daily_sms_cap_skips_extra_alerts_until_the_next_day(sms, clock):
    subscribe(sms)
    results = [
        sms.create_report(**report_fields(incident_at=datetime(2026, 3, 10, 1, minute)))[1]
        for minute in range(DAILY_SMS_CAP + 1)
    ]

    assert results == [{"sent": 1}] * DAILY_SMS_CAP + [{"skipped": 1}]
    assert len(alerts(sms)) == DAILY_SMS_CAP
    assert "daily limit" in AlertDelivery.query.filter_by(status="skipped").one().error

    clock.advance(days=1)
    assert sms.create_report(**report_fields(incident_at=datetime(2026, 3, 11, 1, 0)))[1] == {"sent": 1}


def test_gateway_failure_is_recorded_and_the_report_is_kept(sms):
    subscribe(sms)
    sms.gateway.fail_next = "carrier unreachable"

    _, counts = sms.create_report(**report_fields())

    assert counts == {"failed": 1}
    delivery = AlertDelivery.query.one()
    assert (delivery.status, delivery.error) == ("failed", "carrier unreachable")
    assert CrimeReport.query.count() == 1


def test_gateway_that_raises_does_not_break_publishing(sms):
    subscribe(sms)

    class Exploding:
        def send(self, to, body):
            raise RuntimeError(f"boom for {to}")

    sms.gateway = Exploding()

    _, counts = sms.create_report(**report_fields())

    assert counts == {"failed": 1}
    assert AlertDelivery.query.one().error == "unexpected error (RuntimeError)"


def test_unconfigured_gateway_records_not_configured(sms):
    subscribe(sms)
    sms.gateway = UnconfiguredGateway()

    _, counts = sms.create_report(**report_fields())

    assert counts == {"not_configured": 1}
    assert AlertDelivery.query.one().status == "not_configured"


# ---- report validation ---------------------------------------------------------


def test_duplicate_incident_is_refused_and_not_alerted_again(sms):
    subscribe(sms)
    sms.create_report(**report_fields())

    with pytest.raises(SmsError, match="already recorded"):
        sms.create_report(**report_fields(area="  karol   BAGH ", description="Same thing, worded differently."))

    assert CrimeReport.query.count() == 1
    assert len(alerts(sms)) == 1


def test_database_itself_refuses_a_second_copy_of_an_incident(sms):
    """Backstop for a double submit that gets past the service's own check."""
    store_report()

    with pytest.raises(IntegrityError):
        store_report(area="KAROL BAGH")
    db.session.rollback()


@pytest.mark.parametrize(
    "overrides",
    [
        {"latitude": 19.0760, "longitude": 72.8777},  # Mumbai, filed under Delhi
        {"latitude": 29.3876, "longitude": 77.1025},  # 76 km north of the centre
        {"latitude": float("nan")},
        {"latitude": 128.65},
    ],
    ids=["other-city", "76km", "nan", "out-of-range"],
)
def test_location_far_from_the_city_is_refused(sms, overrides):
    subscribe(sms)

    with pytest.raises(SmsError, match="not within"):
        sms.create_report(**report_fields(**overrides))

    assert CrimeReport.query.count() == 0
    assert alerts(sms) == []


def test_location_just_inside_the_city_radius_is_accepted(sms):
    report, _ = sms.create_report(**report_fields(latitude=29.3696, longitude=77.1025))  # 74 km north
    assert report.id is not None


def test_future_incident_time_is_judged_in_india_time(sms):
    subscribe(sms)  # now is 11:30 IST

    with pytest.raises(SmsError, match="future"):
        sms.create_report(**report_fields(incident_at=datetime(2026, 3, 10, 11, 41)))
    assert CrimeReport.query.count() == 0

    assert sms.create_report(**report_fields(incident_at=datetime(2026, 3, 10, 11, 39)))[1] == {"sent": 1}


@pytest.mark.parametrize(
    "overrides",
    [
        {"city": "Atlantis"},
        {"crime_type": "Jaywalking"},
        {"severity": "Extreme"},
        {"area": "x"},
        {"description": "too short"},
        {"source_note": "  "},
    ],
    ids=["city", "type", "severity", "area", "description", "source"],
)
def test_incomplete_report_is_refused(sms, overrides):
    with pytest.raises(SmsError):
        sms.create_report(**report_fields(**overrides))
    assert CrimeReport.query.count() == 0


def test_a_new_report_after_a_deletion_still_alerts(sms):
    subscribe(sms)
    first, _ = sms.create_report(**report_fields())
    first_id = first.id
    db.session.delete(first)
    db.session.commit()

    second, counts = sms.create_report(**report_fields(area="Rohini"))

    assert second.id > first_id
    assert counts == {"sent": 1}
    assert len(alerts(sms)) == 2


# ---- risk bands ----------------------------------------------------------------


def test_delhi_and_jaipur_are_red():
    computed = bands.city_bands()
    assert computed["Delhi"]["band"] == "RED"
    assert computed["Jaipur"]["band"] == "RED"
    assert {city for city, info in computed.items() if info["band"] == "RED"} == {"Delhi", "Jaipur"}


@pytest.mark.parametrize("rate, band", [(600, "RED"), (599.9, "YELLOW"), (300, "YELLOW"), (299.9, "GREEN"), (0, "GREEN")])
def test_band_thresholds(rate, band):
    assert bands.band_for_rate(rate) == band


def test_every_selectable_city_has_a_band(app):
    assert app.extensions["sms"].cities <= set(bands.city_bands())


def test_band_change_alerts_once(sms, clock):
    subscribe(sms)
    subscribe(sms, "mumbai@example.com", OTHER_PHONES[0], city="Mumbai")

    assert sms.recheck_risk() == []  # first run only stores the bands
    assert alerts(sms) == []
    assert db.session.get(CityRiskState, "Delhi").band == "RED"

    db.session.get(CityRiskState, "Delhi").band = "GREEN"
    db.session.commit()
    clock.advance(minutes=1)

    assert sms.recheck_risk() == [{"city": "Delhi", "from": "GREEN", "to": "RED", "counts": {"sent": 1}}]
    assert [to for to, _ in alerts(sms)] == [PHONE]
    assert "Risk level update for Delhi: now RED" in alerts(sms)[0][1]

    clock.advance(minutes=1)
    assert sms.recheck_risk() == []
    assert len(alerts(sms)) == 1


class ProcessKilled(BaseException):
    """Not an Exception, so nothing in the service can catch and carry on."""


def test_rerunning_an_interrupted_band_recheck_texts_nobody_twice(sms, clock):
    subscribe(sms)
    subscribe(sms, "bob@example.com", OTHER_PHONES[0])
    sms.recheck_risk()
    db.session.get(CityRiskState, "Delhi").band = "GREEN"
    db.session.commit()
    real_send = sms.gateway.send

    def die_on_the_second_alert(to, body):
        if alerts(sms):
            raise ProcessKilled
        return real_send(to, body)

    sms.gateway.send = die_on_the_second_alert
    clock.advance(minutes=1)
    with pytest.raises(ProcessKilled):
        sms.recheck_risk()
    assert len(alerts(sms)) == 1
    db.session.rollback()
    assert db.session.get(CityRiskState, "Delhi").band == "GREEN"  # the new band was never saved

    sms.gateway.send = real_send
    clock.advance(minutes=5)
    sms.recheck_risk()

    numbers = [to for to, _ in alerts(sms)]
    assert len(numbers) == len(set(numbers))
    assert db.session.get(CityRiskState, "Delhi").band == "RED"


# ---- web routes: access --------------------------------------------------------

USER_POSTS = ["/alerts/phone", "/alerts/resend", "/alerts/verify", "/alerts/toggle", "/alerts/city", "/alerts/delete"]
ADMIN_POSTS = ["/admin/reports", "/admin/reports/1/delete", "/admin/risk/recheck"]


def test_anonymous_visitors_cannot_use_alerts_or_admin_routes(app, client, svc):
    app.config["WTF_CSRF_ENABLED"] = False
    with app.app_context():
        store_report()

    for path in ("/alerts", "/admin/reports"):
        response = client.get(path)
        assert response.status_code == 302, path
        assert "/login" in response.headers["Location"]
    for path in USER_POSTS + ADMIN_POSTS:
        assert client.post(path, data=admin_form()).status_code == 401, path

    assert svc.gateway.sent == []
    with app.app_context():
        assert CrimeReport.query.count() == 1
        assert PhoneSubscription.query.count() == 0
        assert CityRiskState.query.count() == 0


def test_admin_routes_are_404_for_everyone_else(app, client, svc):
    app.config["WTF_CSRF_ENABLED"] = False
    with app.app_context():
        assert store_report().id == 1
    login(app, client, "alice@example.com")

    assert client.get("/admin/reports").status_code == 404
    for path in ADMIN_POSTS:
        assert client.post(path, data=admin_form(area="Rohini")).status_code == 404, path

    with app.app_context():
        assert [r.area for r in CrimeReport.query.all()] == ["Karol Bagh"]
        assert CityRiskState.query.count() == 0


def test_csrf_token_is_required_on_every_new_post_route(app, client, svc):
    """testing=True leaves CSRF protection on, so these requests exercise the real check."""
    assert app.config["WTF_CSRF_ENABLED"] is True
    with app.app_context():
        subscribe(svc, ADMIN)
        assert store_report().id == 1
    login(app, client, ADMIN)
    codes_sent = len(svc.gateway.sent)

    for path in USER_POSTS + ADMIN_POSTS:
        data = admin_form(area="Rohini", phone=OTHER_PHONES[0], country_code="", consent="on", enabled="0")
        response = client.post(path, data=data)
        assert response.status_code == 400, path
        assert "CSRF token is missing" in response.get_data(as_text=True), path

    assert len(svc.gateway.sent) == codes_sent
    with app.app_context():
        assert PhoneSubscription.query.one().enabled is True
        assert [r.area for r in CrimeReport.query.all()] == ["Karol Bagh"]
        assert CityRiskState.query.count() == 0

    token = CSRF_RE.search(client.get("/").get_data(as_text=True)).group(1)
    assert client.post("/alerts/toggle", data={"enabled": "0", "csrf_token": token}).status_code == 302
    with app.app_context():
        assert PhoneSubscription.query.one().enabled is False


# ---- web routes: flows ---------------------------------------------------------


def test_user_can_sign_up_verify_manage_and_delete_from_the_web(app, client, svc):
    app.config["WTF_CSRF_ENABLED"] = False
    login(app, client)
    assert client.get("/alerts").status_code == 200

    response = client.post(
        "/alerts/phone", data={"country_code": "+91", "phone": "98765 43210", "city": "Delhi", "consent": "on"}
    )
    assert response.status_code == 302
    assert [to for to, _ in svc.gateway.sent] == [PHONE]

    assert client.post("/alerts/verify", data={"code": last_code(svc)}).status_code == 302
    page = client.get("/alerts")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "210" in text
    assert "9876543210" not in text and "98765 43210" not in text

    client.post("/alerts/toggle", data={"enabled": "0"})
    client.post("/alerts/city", data={"city": "Mumbai"})
    with app.app_context():
        sub = PhoneSubscription.query.one()
        assert (sub.enabled, sub.city, sub.verified_at is not None) == (False, "Mumbai", True)

    assert client.post("/alerts/delete").status_code == 302
    with app.app_context():
        assert PhoneSubscription.query.count() == 0


def test_full_international_number_overrides_the_country_code_box(app, client, svc):
    app.config["WTF_CSRF_ENABLED"] = False
    login(app, client)

    client.post("/alerts/phone", data={"country_code": "+91", "phone": "+447911123456", "city": "Delhi", "consent": "on"})

    assert [to for to, _ in svc.gateway.sent] == ["+447911123456"]


def test_web_sign_up_errors_are_shown_to_the_user(app, client, svc):
    app.config["WTF_CSRF_ENABLED"] = False
    login(app, client)

    response = client.post("/alerts/phone", data={"country_code": "", "phone": "9876543210", "city": "Delhi", "consent": "on"})

    assert response.status_code == 302
    assert "country code" in flashed(client)
    assert svc.gateway.sent == []


def test_admin_can_publish_delete_and_publish_again(app, client, svc):
    app.config["WTF_CSRF_ENABLED"] = False
    with app.app_context():
        subscribe(svc)
    login(app, client, ADMIN)

    assert client.post("/admin/reports", data=admin_form()).status_code == 302
    assert "1 sent" in flashed(client)
    page = client.get("/admin/reports")
    assert page.status_code == 200
    assert "Karol Bagh" in page.get_data(as_text=True)
    with app.app_context():
        first_id = CrimeReport.query.one().id

    assert client.post(f"/admin/reports/{first_id}/delete").status_code == 302
    assert client.post(f"/admin/reports/{first_id}/delete").status_code == 404
    assert client.post("/admin/reports", data=admin_form(area="Rohini")).status_code == 302

    assert len(alerts(svc)) == 2
    with app.app_context():
        assert CrimeReport.query.one().id > first_id


@pytest.mark.parametrize(
    "overrides",
    [{"verified": ""}, {"latitude": ""}, {"incident_at": "yesterday"}, {"latitude": "19.07", "longitude": "72.87"}],
    ids=["not-verified", "no-map-point", "bad-date", "far-away"],
)
def test_rejected_admin_submission_saves_and_sends_nothing(app, client, svc, overrides):
    app.config["WTF_CSRF_ENABLED"] = False
    with app.app_context():
        subscribe(svc)
    login(app, client, ADMIN)

    assert client.post("/admin/reports", data=admin_form(**overrides)).status_code == 400

    assert alerts(svc) == []
    with app.app_context():
        assert CrimeReport.query.count() == 0


def test_admin_risk_recheck_route_sends_one_band_change_alert(app, client, svc, clock):
    app.config["WTF_CSRF_ENABLED"] = False
    with app.app_context():
        subscribe(svc)
    login(app, client, ADMIN)
    client.post("/admin/risk/recheck")
    with app.app_context():
        db.session.get(CityRiskState, "Delhi").band = "YELLOW"
        db.session.commit()

    assert client.post("/admin/risk/recheck").status_code == 302
    clock.advance(minutes=1)
    assert client.post("/admin/risk/recheck").status_code == 302

    assert len(alerts(svc)) == 1


# ---- public crime map ----------------------------------------------------------


def incidents(client, **params):
    response = client.get("/api/incidents", query_string=params)
    assert response.status_code == 200
    return response.get_json()


@pytest.fixture()
def map_data(app):
    rows = [
        {"area": "Karol Bagh", "crime_type": "Theft", "severity": "Low", "incident_at": datetime(2026, 3, 1, 0, 0)},
        {"area": "Rohini", "crime_type": "Burglary", "severity": "High", "incident_at": datetime(2026, 3, 5, 23, 59)},
        {
            "city": "Mumbai", "area": "Andheri", "latitude": 19.1197, "longitude": 72.8464,
            "crime_type": "Theft", "severity": "Medium", "incident_at": datetime(2026, 3, 6, 0, 0),
        },
    ]
    with app.app_context():
        for row in rows:
            store_report(**row)


@pytest.mark.parametrize(
    "params, expected",
    [
        ({}, ["Andheri", "Rohini", "Karol Bagh"]),  # newest first
        ({"type": "Theft"}, ["Andheri", "Karol Bagh"]),
        ({"city": "Delhi"}, ["Rohini", "Karol Bagh"]),
        ({"severity": "High"}, ["Rohini"]),
        ({"q": "karol"}, ["Karol Bagh"]),
        ({"q": "mumb"}, ["Andheri"]),
        ({"q": "%"}, []),  # a wildcard is searched for literally
        ({"from": "2026-03-05"}, ["Andheri", "Rohini"]),
        ({"to": "2026-03-05"}, ["Rohini", "Karol Bagh"]),
        ({"from": "2026-03-01", "to": "2026-03-01"}, ["Karol Bagh"]),
        ({"type": "Theft", "city": "Delhi"}, ["Karol Bagh"]),
        ({"type": "Nonsense", "from": "not-a-date"}, ["Andheri", "Rohini", "Karol Bagh"]),
    ],
)
def test_api_filters(client, map_data, params, expected):
    assert [i["area"] for i in incidents(client, **params)["incidents"]] == expected


def test_api_accepts_a_far_future_end_date(app, client):
    with app.app_context():
        store_report()
    assert len(incidents(client, to="9999-12-31")["incidents"]) == 1


def test_source_note_never_leaves_the_server_through_the_api(app, client):
    with app.app_context():
        store_report()

    response = client.get("/api/incidents")

    assert "SECRET-SOURCE-NOTE" not in response.get_data(as_text=True)
    assert "source_note" not in response.get_json()["incidents"][0]


def test_sensitive_crime_location_is_only_approximate(app, client):
    exact = {"latitude": 28.651437, "longitude": 77.190762}
    with app.app_context():
        store_report(area="Rohini", crime_type="Crimes Against Women & Children", **exact)

    response = client.get("/api/incidents")

    item = response.get_json()["incidents"][0]
    area = response.get_json()["areas"][0]
    assert (item["lat"], item["lng"], item["approximate"]) == (28.65, 77.19, True)
    assert (area["lat"], area["lng"]) == (28.65, 77.19)
    assert "28.651437" not in response.get_data(as_text=True)
    assert "77.190762" not in response.get_data(as_text=True)


def test_other_crimes_keep_their_exact_location(app, client):
    with app.app_context():
        store_report(latitude=28.651437, longitude=77.190762)

    item = incidents(client)["incidents"][0]

    assert (item["lat"], item["lng"], item["approximate"]) == (28.651437, 77.190762, False)
    assert (item["status"], item["sample"], item["when"]) == ("RED", False, "10 Mar 2026, 09:15 IST")


def test_area_statistics_and_hotspot_flag(app, client):
    with app.app_context():
        for hour, (area, crime_type, severity) in enumerate(
            [
                ("Karol Bagh", "Theft", "High"),
                ("karol bagh", "Theft", "Low"),
                ("Karol Bagh", "Burglary", "High"),
                ("Rohini", "Assault", "Low"),
                ("Rohini", "Assault", "Medium"),
            ]
        ):
            store_report(area=area, crime_type=crime_type, severity=severity, incident_at=datetime(2026, 3, 1, hour))
        store_report(city="Mumbai", area="Rohini", latitude=19.12, longitude=72.84, severity="Low")

    payload = incidents(client)

    summary = [(a["city"], a["area"].lower(), a["count"], a["high"], a["hotspot"]) for a in payload["areas"]]
    assert summary == [
        ("Delhi", "karol bagh", 3, 2, True),
        ("Delhi", "rohini", 2, 0, False),
        ("Mumbai", "rohini", 1, 0, False),
    ]
    assert payload["areas"][0]["top_type"] == "Theft"
    assert [a["status"] for a in payload["areas"]] == ["RED", "RED", "GREEN"]
    assert payload["by_severity"] == {"Low": 3, "Medium": 1, "High": 2}
    assert payload["truncated"] is False


def test_map_page_is_public(client):
    assert client.get("/map").status_code == 200


# ---- sample data ---------------------------------------------------------------


def test_sample_data_seeds_once_is_flagged_never_texts_and_clears(app, client, sms):
    subscribe(sms)
    subscribe(sms, "blr@example.com", OTHER_PHONES[0], city="Bengaluru")
    real, _ = sms.create_report(**report_fields())
    real_id = real.id
    sent_before = len(sms.gateway.sent)

    added = crime_map.seed_samples()

    assert added > 0
    assert crime_map.seed_samples() == 0
    samples = CrimeReport.query.filter_by(is_sample=True).all()
    assert len(samples) == added
    assert all("not a real incident" in s.description for s in samples)
    assert [sms.publish_report(s) for s in samples] == [{}] * added
    assert len(sms.gateway.sent) == sent_before
    assert AlertDelivery.query.count() == 1  # only the real report's

    flags = {i["id"]: i["sample"] for i in incidents(app.test_client())["incidents"]}
    assert flags.pop(real_id) is False
    assert len(flags) == added and all(flags.values())

    assert crime_map.clear_samples() == added
    assert [r.id for r in CrimeReport.query.all()] == [real_id]


def test_sample_data_cli_commands(app):
    runner = app.test_cli_runner()

    assert "Added 14 sample incidents" in runner.invoke(args=["seed-sample-incidents"]).output
    assert "Added 0 sample incidents" in runner.invoke(args=["seed-sample-incidents"]).output
    assert "Removed 14 sample incidents" in runner.invoke(args=["clear-sample-incidents"]).output
    with app.app_context():
        assert CrimeReport.query.count() == 0
