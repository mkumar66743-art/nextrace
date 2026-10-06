import re

from app.extensions import db
from app.models import Notification, SavedCity, User

CSRF_RE = re.compile(r'name="csrf-token" content="([^"]+)"')


def _csrf_token(client):
    page = client.get("/")
    match = CSRF_RE.search(page.get_data(as_text=True))
    assert match, "csrf-token meta tag not found on /"
    return match.group(1)


def _signup(client, email="alice@example.com", password="correct-horse-battery"):
    token = _csrf_token(client)
    return client.post("/signup", data={"email": email, "password": password, "csrf_token": token})


def _login(client, email="alice@example.com", password="correct-horse-battery"):
    token = _csrf_token(client)
    return client.post("/login", data={"email": email, "password": password, "csrf_token": token})


def _logout(client):
    token = _csrf_token(client)
    return client.post("/logout", data={"csrf_token": token})


def _post_with_csrf(client, path, data=None):
    token = _csrf_token(client)
    return client.post(path, data={**(data or {}), "csrf_token": token})


def test_signup_hashes_password_and_logs_in(client, app):
    response = _signup(client)
    assert response.status_code == 302

    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        assert user is not None
        assert user.password_hash != "correct-horse-battery"
        assert ":" in user.password_hash  # werkzeug's "<method>:<salt>:<hash>" format

    index = client.get("/")
    assert "Your cities" in index.get_data(as_text=True)


def test_signup_fires_exactly_one_welcome_notification(client, app):
    _signup(client)
    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        assert Notification.query.filter_by(user_id=user.id, type="welcome").count() == 1


def test_signup_duplicate_email_rejected(client):
    _signup(client)
    _logout(client)
    response = _signup(client)
    assert response.status_code == 409
    assert "already exists" in response.get_data(as_text=True)


def test_signup_rejects_bad_email_and_short_password(client):
    token = _csrf_token(client)
    response = client.post("/signup", data={"email": "not-an-email", "password": "longenough123", "csrf_token": token})
    assert response.status_code == 400

    token = _csrf_token(client)
    response = client.post("/signup", data={"email": "bob@example.com", "password": "short", "csrf_token": token})
    assert response.status_code == 400


def test_login_wrong_password_and_unknown_email_give_same_message(client):
    _signup(client)
    _logout(client)

    token = _csrf_token(client)
    wrong_password = client.post("/login", data={"email": "alice@example.com", "password": "nope-nope-nope", "csrf_token": token})
    token = _csrf_token(client)
    unknown_email = client.post("/login", data={"email": "nobody@example.com", "password": "whatever123", "csrf_token": token})

    assert wrong_password.status_code == unknown_email.status_code == 400
    assert "Invalid email or password" in wrong_password.get_data(as_text=True)
    assert "Invalid email or password" in unknown_email.get_data(as_text=True)


def test_logout_then_save_requires_login(client):
    _signup(client)
    _logout(client)
    response = _post_with_csrf(client, "/cities/Mumbai/save")
    assert response.status_code == 401  # POST -> unauthorized_handler's JSON branch


def test_anonymous_access_is_unchanged(client):
    """The regression guard: accounts must not gate any existing anonymous route."""
    assert client.get("/").status_code == 200
    assert client.post("/predict", data={"city": "Bengaluru"}).status_code == 200
    assert client.get("/api/predict", query_string={"city": "Bengaluru"}).status_code == 200
    assert client.get("/explorer").status_code == 200
    assert client.get("/compare", query_string=[("city", "Delhi"), ("city", "Mumbai")]).status_code == 200
    assert client.get("/categories/Theft").status_code == 200


def test_predict_and_api_predict_work_without_csrf_token(client):
    """Regression guard for the CSRF exemption: these predate accounts and have
    no token mechanism — if the exemption is ever removed, this must fail loudly."""
    assert client.post("/predict", data={"city": "Delhi"}).status_code == 200
    assert client.post("/api/predict", data={"city": "Delhi"}).status_code == 200


def test_save_unsave_city_flow(client, app):
    _signup(client)

    save_response = _post_with_csrf(client, "/cities/Mumbai/save")
    assert save_response.status_code == 302

    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        rows = SavedCity.query.filter_by(user_id=user.id).all()
        assert len(rows) == 1
        assert rows[0].city == "Mumbai"
        assert Notification.query.filter_by(user_id=user.id, type="save_confirmation").count() == 1

    # idempotent: saving again does not duplicate the row or the notification
    _post_with_csrf(client, "/cities/Mumbai/save")
    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        assert SavedCity.query.filter_by(user_id=user.id).count() == 1
        assert Notification.query.filter_by(user_id=user.id, type="save_confirmation").count() == 1

    unsave_response = _post_with_csrf(client, "/cities/Mumbai/unsave")
    assert unsave_response.status_code == 302
    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        assert SavedCity.query.filter_by(user_id=user.id).count() == 0


def test_save_city_rejects_invalid_city(client):
    _signup(client)
    response = _post_with_csrf(client, "/cities/NotARealCity/save")
    assert response.status_code == 404


def test_save_requires_login(client):
    response = _post_with_csrf(client, "/cities/Mumbai/save")
    assert response.status_code == 401


def test_notifications_get_requires_login(client):
    response = client.get("/notifications")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_notifications_page_lists_and_marks_read(client, app):
    _signup(client)
    _post_with_csrf(client, "/cities/Mumbai/save")

    page = client.get("/notifications")
    assert page.status_code == 200
    assert "Mumbai saved" in page.get_data(as_text=True)

    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        assert Notification.query.filter_by(user_id=user.id, is_read=False).count() > 0

    token = _csrf_token(client)
    mark_read = client.post("/notifications/mark-read", headers={"X-CSRFToken": token})
    assert mark_read.status_code == 204

    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        assert Notification.query.filter_by(user_id=user.id, is_read=False).count() == 0


def test_data_updated_notification_fires_once_on_stale_save(client, app):
    _signup(client)
    _post_with_csrf(client, "/cities/Mumbai/save")

    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        saved = SavedCity.query.filter_by(user_id=user.id, city="Mumbai").first()
        saved.saved_at_data_version = "stale-version"
        db.session.commit()

    _logout(client)
    _login(client)

    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        assert Notification.query.filter_by(user_id=user.id, type="data_updated").count() == 1
        saved = SavedCity.query.filter_by(user_id=user.id, city="Mumbai").first()
        assert saved.saved_at_data_version != "stale-version"

    _logout(client)
    _login(client)
    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        # stored version was advanced after the first login, so it must not repeat
        assert Notification.query.filter_by(user_id=user.id, type="data_updated").count() == 1


def test_signup_without_csrf_token_rejected(client):
    """Proves CSRFProtect is actually enforcing on the non-exempted auth routes."""
    response = client.post("/signup", data={"email": "nobody@example.com", "password": "whatever123"})
    assert response.status_code == 400
