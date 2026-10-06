import re

from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import User

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Hashed once at import time so the unknown-email path in authenticate() still pays
# a real hashing cost — otherwise it returns fast enough that response latency alone
# reveals whether an email is registered, even though the response body doesn't.
_DUMMY_HASH = generate_password_hash("not-a-real-password-used-only-for-timing")


class EmailTakenError(ValueError):
    pass


class InvalidCredentialsError(ValueError):
    """Raised on bad input shape (not a login failure — that returns None, not an
    exception, to keep the generic-message path in one place at the route)."""


def validate_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise InvalidCredentialsError("Enter a valid email address.")
    return email


def validate_password(password: str) -> str:
    if not password or not (MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH):
        raise InvalidCredentialsError(
            f"Password must be {MIN_PASSWORD_LENGTH}-{MAX_PASSWORD_LENGTH} characters."
        )
    return password


def register_user(email: str, password: str) -> User:
    email = validate_email(email)
    password = validate_password(password)
    if User.query.filter_by(email=email).first() is not None:
        raise EmailTakenError("An account with that email already exists.")
    user = User(email=email, password_hash=generate_password_hash(password))
    db.session.add(user)
    db.session.commit()
    return user


def authenticate(email: str, password: str) -> User | None:
    """Returns the User on success, None on any failure (unknown email OR wrong
    password) — callers must show one generic message either way, never reveal
    which half was wrong."""
    email = (email or "").strip().lower()
    if not email or not password:
        return None
    user = User.query.filter_by(email=email).first()
    password_hash = user.password_hash if user is not None else _DUMMY_HASH
    is_valid = check_password_hash(password_hash, password)
    if user is None or not is_valid:
        return None
    return user
