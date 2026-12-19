"""Request authentication.

- HTTP webhooks: Twilio signs every request (X-Twilio-Signature). We validate it with the
  auth token against the public URL, so nobody can fake calls into /voice.
- WebSocket: instead of relying on handshake headers, /voice/select puts a per-call HMAC
  token in a <Parameter>. Twilio sends it back in the `setup` message; we recompute it from
  the CallSid. A random client cannot open a relay session without a real Twilio call.
- Phone numbers are stored only as keyed hashes (rate limiting without keeping numbers).
- Debrief lookup (code + last four digits): failed attempts are limited per client and in
  total, so the 10^6 codes cannot be guessed.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from collections import deque
from collections.abc import Callable

from twilio.request_validator import RequestValidator


def call_token(secret: str, call_sid: str, scenario_id: str) -> str:
    msg = f"{call_sid}|{scenario_id}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def verify_call_token(secret: str, call_sid: str, scenario_id: str, token: str) -> bool:
    return bool(token) and hmac.compare_digest(call_token(secret, call_sid, scenario_id), token)


def hash_number(secret: str, number: str) -> str:
    return hmac.new(secret.encode(), ("num|" + number).encode(), hashlib.sha256).hexdigest()[:32]


def mask_number(number: str) -> str:
    return ("•" * max(0, len(number) - 4)) + number[-4:] if number else ""


class FailureLimiter:
    """Counts failed attempts in a sliding window, per client and over all clients.

    In memory only: a restart clears it, which is acceptable for a single small server.
    """

    def __init__(self, per_client: int, total: int, window_s: float,
                 clock: Callable[[], float] = time.monotonic):
        self.per_client, self.total, self.window_s, self.clock = per_client, total, window_s, clock
        self._by_client: dict[str, deque[float]] = {}
        self._all: deque[float] = deque()

    def _trim(self, q: deque[float], now: float) -> None:
        while q and q[0] <= now - self.window_s:
            q.popleft()

    def blocked(self, client: str) -> bool:
        now = self.clock()
        self._trim(self._all, now)
        q = self._by_client.get(client)
        if q is not None:
            self._trim(q, now)
            if not q:
                del self._by_client[client]
                q = None
        return len(self._all) >= self.total or (q is not None and len(q) >= self.per_client)

    def fail(self, client: str) -> None:
        now = self.clock()
        self._all.append(now)
        self._by_client.setdefault(client, deque()).append(now)


def valid_twilio_signature(auth_token: str, url: str, params: dict[str, str], signature: str) -> bool:
    if not auth_token or not signature:
        return False
    return RequestValidator(auth_token).validate(url, params, signature)
