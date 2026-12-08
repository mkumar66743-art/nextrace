"""SMS gateways, called over their REST APIs with requests (no SDK): textbee (free,
sends from your own Android phone) or Twilio (paid). Without either the app runs in
"not configured" mode: nothing is sent and every attempt is recorded as not_configured."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

import requests

TEXTBEE_URL = "https://api.textbee.dev/api/v1/gateway/send-sms"
TWILIO_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
NOT_CONFIGURED = "SMS is not configured on this server."


@dataclass
class SendResult:
    ok: bool
    provider_id: str | None = None
    error: str | None = None
    not_configured: bool = False


class SmsGateway(Protocol):
    def send(self, to: str, body: str) -> SendResult: ...


class UnconfiguredGateway:
    def send(self, to: str, body: str) -> SendResult:
        return SendResult(ok=False, error=NOT_CONFIGURED, not_configured=True)


class FakeGateway:
    """Test double: records messages, never touches the network."""

    def __init__(self):
        self.sent: list[tuple[str, str]] = []
        self.fail_next: str | None = None

    def send(self, to: str, body: str) -> SendResult:
        if self.fail_next:
            error, self.fail_next = self.fail_next, None
            return SendResult(ok=False, error=error)
        self.sent.append((to, body))
        return SendResult(ok=True, provider_id=f"FAKE{len(self.sent):06d}")


class TextbeeGateway:
    """"ok" means textbee queued the message; the Android phone then sends it."""

    def __init__(self, api_key: str, timeout: float = 15):
        self._key = api_key
        self._timeout = timeout

    def send(self, to: str, body: str) -> SendResult:
        try:
            response = requests.post(
                TEXTBEE_URL,
                json={"recipients": [to], "message": body},
                headers={"x-api-key": self._key},
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            return SendResult(ok=False, error=f"network error ({type(exc).__name__})")
        try:
            payload = response.json()
        except ValueError:
            payload = None
        payload = payload if isinstance(payload, dict) else {}
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        if response.status_code in (200, 201) and data.get("success") is not False:
            return SendResult(ok=True, provider_id=data.get("smsBatchId"))
        message = str(payload.get("error") or payload.get("message") or "").replace(to, "[number]")
        return SendResult(ok=False, error=f"textbee {response.status_code}: {message}"[:300])


class TwilioGateway:
    def __init__(self, account_sid: str, auth_token: str, from_number: str, timeout: float = 15):
        self._sid = account_sid
        self._token = auth_token
        self._from = from_number
        self._timeout = timeout

    def send(self, to: str, body: str) -> SendResult:
        url = TWILIO_URL.format(sid=self._sid)
        try:
            response = requests.post(
                url,
                data={"To": to, "From": self._from, "Body": body},
                auth=(self._sid, self._token),
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            return SendResult(ok=False, error=f"network error ({type(exc).__name__})")
        if response.status_code in (200, 201):
            return SendResult(ok=True, provider_id=response.json().get("sid"))
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        message = str(payload.get("message", "")).replace(to, "[number]")
        code = payload.get("code")
        return SendResult(ok=False, error=f"Twilio {response.status_code} {code or ''}: {message}".strip()[:300])


def gateway_from_env(env: Mapping, testing: bool) -> SmsGateway:
    """Tests never send, even when a real .env is loaded."""
    if testing:
        return UnconfiguredGateway()
    textbee_key = env.get("TEXTBEE_API_KEY", "").strip()
    if textbee_key:
        return TextbeeGateway(textbee_key)
    sid = env.get("TWILIO_ACCOUNT_SID", "").strip()
    token = env.get("TWILIO_AUTH_TOKEN", "").strip()
    sender = env.get("TWILIO_FROM_NUMBER", "").strip()
    if sid and token and sender:
        return TwilioGateway(sid, token, sender)
    return UnconfiguredGateway()
