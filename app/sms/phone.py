"""Phone validation and at-rest protection. Numbers are E.164 mobile numbers only."""

import base64
import hashlib
import hmac
import os

import phonenumbers
from cryptography.fernet import Fernet
from phonenumbers import PhoneNumberFormat, PhoneNumberType


class PhoneError(ValueError):
    """Shown to the user as-is."""


def normalize_mobile(raw: str) -> str:
    cleaned = "".join(ch for ch in (raw or "") if ch.isdigit() or ch == "+")
    if not cleaned.startswith("+"):
        raise PhoneError("Include the country code, starting with + (for example +91 98765 43210).")
    try:
        number = phonenumbers.parse(cleaned, None)
    except phonenumbers.NumberParseException:
        raise PhoneError("That phone number isn't valid.")
    if not phonenumbers.is_valid_number(number):
        raise PhoneError("That phone number isn't valid for its country.")
    if phonenumbers.number_type(number) not in (PhoneNumberType.MOBILE, PhoneNumberType.FIXED_LINE_OR_MOBILE):
        raise PhoneError("Enter a mobile number, not a landline.")
    return phonenumbers.format_number(number, PhoneNumberFormat.E164)


def mask(e164: str) -> str:
    return f"{e164[:3]} ••••• {e164[-3:]}"


class PhoneCipher:
    """Fernet encryption for the number, plus a keyed HMAC index for uniqueness.
    Raises ValueError if the key is not a valid Fernet key."""

    def __init__(self, fernet_key: str, pepper: str):
        self._fernet = Fernet(fernet_key.encode())
        self._pepper = pepper.encode()

    def encrypt(self, e164: str) -> str:
        return self._fernet.encrypt(e164.encode()).decode()

    def decrypt(self, token: str) -> str:
        return self._fernet.decrypt(token.encode()).decode()

    def index(self, e164: str) -> str:
        return hmac.new(self._pepper, e164.encode(), hashlib.sha256).hexdigest()


def generate_fernet_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()
