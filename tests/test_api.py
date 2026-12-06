"""HTTP and WebSocket tests against the real FastAPI app (fake LLM, in-memory SQLite)."""

import json
import time

import pytest
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

from app.main import create_app
from app.security import call_token, hash_number
from app.storage import Storage

from .conftest import FakeLLM


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM(["Canal Road, number fourteen, please hurry!"])


@pytest.fixture
def client(settings, llm):
    app = create_app(settings=settings, llm=llm, storage=Storage(":memory:"))
    # The context manager keeps one event loop alive for the whole test, so background
    # after-call tasks are not cancelled when a WebSocket closes.
    with TestClient(app) as c:
        yield c


def test_health(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert len(r.json()["scenarios"]) == 3


def test_landing_page(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200 and "Dispatch Drill" in r.text and "Press 3" in r.text


def test_voice_returns_menu_with_disclaimer(client: TestClient) -> None:
    r = client.post("/voice", data={"CallSid": "CA1", "From": "+15550001111"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
    assert "<Gather" in r.text and "not an emergency line" in r.text
    assert "https://drill.example.com/voice/select" in r.text


def test_select_returns_conversation_relay(client: TestClient, settings) -> None:
    r = client.post("/voice/select", data={"CallSid": "CA1", "From": "+15550001111", "Digits": "1"})
    assert "<ConversationRelay" in r.text
    assert 'url="wss://drill.example.com/relay"' in r.text
    assert 'value="flood_parent"' in r.text
    assert call_token(settings.app_secret, "CA1", "flood_parent") in r.text
    assert 'action="https://drill.example.com/call-ended"' in r.text


def test_invalid_digit_repeats_menu(client: TestClient) -> None:
    r = client.post("/voice/select", data={"CallSid": "CA1", "From": "+1555", "Digits": "8"})
    assert "<Gather" in r.text and "did not get that" in r.text


def test_signature_required_when_enabled(settings, llm) -> None:
    strict = settings.model_copy(update={"validate_twilio_signature": True})
    c = TestClient(create_app(settings=strict, llm=llm, storage=Storage(":memory:")))
    params = {"CallSid": "CA1", "From": "+15550001111"}
    assert c.post("/voice", data=params).status_code == 403
    sig = RequestValidator(strict.twilio_auth_token).compute_signature("https://drill.example.com/voice", params)
    assert c.post("/voice", data=params, headers={"X-Twilio-Signature": sig}).status_code == 200


def test_daily_limit(settings, llm) -> None:
    store = Storage(":memory:")
    c = TestClient(create_app(settings=settings.model_copy(update={"max_calls_per_number_per_day": 1}),
                              llm=llm, storage=store))
    store.register_call("CAold", "flood_parent", hash_number(settings.app_secret, "+1555"), "1555")
    r = c.post("/voice", data={"CallSid": "CA2", "From": "+1555"})
    assert "limit" in r.text and "<Gather" not in r.text


def test_call_ended_message(client: TestClient) -> None:
    r = client.post("/call-ended", data={"CallSid": "CA1", "HandoffData": json.dumps({"reason": "time_limit"})})
    assert "Time is up" in r.text and "<Hangup/>" in r.text


def test_relay_rejects_bad_token(client: TestClient) -> None:
    with client.websocket_connect("/relay") as ws:
        ws.send_text(json.dumps({"type": "setup", "callSid": "CA1",
                                 "customParameters": {"scenario": "flood_parent", "token": "forged"}}))
        with pytest.raises(Exception):
            ws.receive_text()


def test_full_call_produces_debrief(client: TestClient, settings, llm) -> None:
    client.post("/voice/select", data={"CallSid": "CA9", "From": "+15550009999", "Digits": "1"})
    token = call_token(settings.app_secret, "CA9", "flood_parent")
    with client.websocket_connect("/relay") as ws:
        ws.send_text(json.dumps({"type": "setup", "callSid": "CA9", "from": "+15550009999",
                                 "customParameters": {"scenario": "flood_parent", "token": token}}))
        ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "Where are you?", "last": True}))
        tokens = []
        while True:
            msg = json.loads(ws.receive_text())
            tokens.append(msg)
            if msg["type"] == "text" and msg["last"]:
                break
        assert "Canal Road" in "".join(m["token"] for m in tokens)
        ws.send_text(json.dumps({"type": "dtmf", "digit": "*"}))
        end = json.loads(ws.receive_text())
        assert end["type"] == "end" and json.loads(end["handoffData"])["reason"] == "trainee_ended"

    # After-call processing runs in the background: wait for the debrief row.
    store: Storage = client.app.state.storage
    deadline = time.time() + 5
    row = None
    while time.time() < deadline and row is None:
        row = store._conn.execute("SELECT token, score FROM debriefs").fetchone()
        time.sleep(0.05)
    assert row is not None, "debrief was not stored"
    page = client.get(f"/debrief/{row['token']}")
    assert page.status_code == 200 and "Canal Road" in page.text and "Checklist" in page.text
    assert client.get(f"/api/debrief/{row['token']}").json()["debrief"]["method"] == "heuristic"
    assert client.get("/debrief/not-a-token").status_code == 404
    # The full phone number is never stored.
    assert "+15550009999" not in json.dumps(dict(store._conn.execute("SELECT * FROM calls").fetchone()))
