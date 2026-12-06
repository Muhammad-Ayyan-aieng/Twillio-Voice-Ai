"""Request authentication.

- HTTP webhooks: Twilio signs every request (X-Twilio-Signature). We validate it with the
  auth token against the public URL, so nobody can fake calls into /voice.
- WebSocket: instead of relying on handshake headers, /voice/select puts a per-call HMAC
  token in a <Parameter>. Twilio sends it back in the `setup` message; we recompute it from
  the CallSid. A random client cannot open a relay session without a real Twilio call.
- Phone numbers are stored only as keyed hashes (rate limiting without keeping numbers).
"""

from __future__ import annotations

import hashlib
import hmac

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


def valid_twilio_signature(auth_token: str, url: str, params: dict[str, str], signature: str) -> bool:
    if not auth_token or not signature:
        return False
    return RequestValidator(auth_token).validate(url, params, signature)
