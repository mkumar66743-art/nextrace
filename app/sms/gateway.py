"""SMS gateways. Twilio is called over its REST API with requests (no SDK).
Without Twilio settings the app runs in free demo mode: nothing is sent to any phone,
and each message is shown on the SMS alerts page and printed in the server terminal."""

import logging
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import requests

from app.sms.phone import mask

logger = logging.getLogger("nextrace.sms.demo")

TWILIO_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
NOT_CONFIGURED = "SMS is not configured on this server."


@dataclass
class SendResult:
    ok: bool
    provider_id: str | None = None
    error: str | None = None
    not_configured: bool = False
    demo: bool = False


class SmsGateway(Protocol):
    def send(self, to: str, body: str) -> SendResult: ...


class UnconfiguredGateway:
    def send(self, to: str, body: str) -> SendResult:
        return SendResult(ok=False, error=NOT_CONFIGURED, not_configured=True)


class DemoGateway:
    """Free demo: keeps the latest messages in memory (gone after a restart)."""

    def __init__(self, keep: int = 100):
        self._messages: deque = deque(maxlen=keep)
        self._count = 0

    def send(self, to: str, body: str) -> SendResult:
        self._count += 1
        self._messages.appendleft({"to": to, "body": body, "at": datetime.now()})
        # ASCII only in the terminal: some Windows consoles cannot print the emoji.
        logger.info("DEMO SMS (not sent) to %s: %s", mask(to), body.encode("ascii", "ignore").decode().strip())
        return SendResult(ok=True, provider_id=f"DEMO{self._count:06d}", demo=True)

    def inbox(self, to: str) -> list[dict]:
        return [m for m in self._messages if m["to"] == to]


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
    sid = env.get("TWILIO_ACCOUNT_SID", "").strip()
    token = env.get("TWILIO_AUTH_TOKEN", "").strip()
    sender = env.get("TWILIO_FROM_NUMBER", "").strip()
    if sid and token and sender:
        return TwilioGateway(sid, token, sender)
    return DemoGateway()
