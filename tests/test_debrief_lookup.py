"""Debrief lookup without SMS: spoken code at call end, code + last four digits on the website (D-017)."""

import json
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import twiml
from app.main import LOOKUP_FAILS_PER_CLIENT, create_app
from app.security import FailureLimiter
from app.storage import Storage

from .conftest import FakeClock, FakeLLM


@pytest.fixture
def store() -> Storage:
    return Storage(":memory:")


@pytest.fixture
def client(settings, store):
    app = create_app(settings=settings, llm=FakeLLM(), storage=store)
    with TestClient(app) as c:
        yield c


# ------------------------------------------------------------ storage


def test_register_call_returns_stable_six_digit_code(store: Storage) -> None:
    code = store.register_call("CA1", "flood_parent", "h1", "1111")
    assert re.fullmatch(r"\d{6}", code)
    assert store.register_call("CA1", "flood_parent", "h1", "1111") == code  # Twilio retry keeps the code
    assert store.debrief_code("CA1") == code
    assert store.debrief_code("CAunknown") is None


def test_codes_are_unique(store: Storage) -> None:
    codes = {store.register_call(f"CA{i}", "flood_parent", "h", "1111") for i in range(300)}
    assert len(codes) == 300


def test_find_debrief_pending_then_ready(store: Storage) -> None:
    code = store.register_call("CA1", "flood_parent", "h1", "1111")
    assert store.find_debrief(code, "1111") == (True, None)
    store.save_debrief("tok123", "CA1", 70, {"scenario_id": "flood_parent"})
    assert store.find_debrief(code, "1111") == (True, "tok123")
    assert store.find_debrief(code, "2222") == (False, None)
    assert store.find_debrief("000000" if code != "000000" else "111111", "1111") == (False, None)


def test_old_database_is_migrated(tmp_path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE calls (call_sid TEXT PRIMARY KEY, scenario_id TEXT NOT NULL, number_hash TEXT NOT NULL,"
        " number_last4 TEXT NOT NULL, started_at REAL NOT NULL, record_json TEXT);"
        "INSERT INTO calls VALUES ('CAold', 'flood_parent', 'h', '1111', 1.0, NULL);"
    )
    conn.commit()
    conn.close()
    store = Storage(str(path))
    assert store.debrief_code("CAold") is None
    assert re.fullmatch(r"\d{6}", store.register_call("CAnew", "flood_parent", "h", "1111"))
    store.close()


# ------------------------------------------------------------ rate limiter


def test_failure_limiter_per_client_total_and_window() -> None:
    clock = FakeClock()
    lim = FailureLimiter(per_client=2, total=3, window_s=60, clock=clock)
    lim.fail("a")
    lim.fail("a")
    assert lim.blocked("a") and not lim.blocked("b")
    lim.fail("b")
    assert lim.blocked("c")  # total reached
    clock.advance(61)
    assert not lim.blocked("a") and not lim.blocked("c")


# ------------------------------------------------------------ TwiML


def test_call_end_speaks_code_twice() -> None:
    xml = twiml.call_ended("trainee_ended", sms=False, code="472913")
    assert xml.count("4, 7, 2, 9, 1, 3") == 2 and "last four digits" in xml
    assert "<Hangup/>" in xml
    # Without a code (unknown call) the old message is kept.
    assert "Dispatch Drill website" in twiml.call_ended("trainee_ended", sms=False)


# ------------------------------------------------------------ HTTP


def test_call_ended_route_speaks_code_of_the_call(client: TestClient, store: Storage) -> None:
    client.post("/voice/select", data={"CallSid": "CA7", "From": "+15550007777", "Digits": "1"})
    code = store.debrief_code("CA7")
    r = client.post("/call-ended", data={"CallSid": "CA7", "HandoffData": json.dumps({"reason": "time_limit"})})
    assert twiml.spell_digits(code) in r.text


def test_landing_page_has_lookup_form(client: TestClient) -> None:
    r = client.get("/")
    assert "action='/debrief'" in r.text and "name='code'" in r.text
    assert client.get("/debrief").status_code == 200


def test_lookup_pending_ready_and_wrong_number(client: TestClient, store: Storage) -> None:
    client.post("/voice/select", data={"CallSid": "CA8", "From": "+15550008888", "Digits": "1"})
    code = store.debrief_code("CA8")
    r = client.post("/debrief", data={"code": code, "last4": "8888"})
    assert r.status_code == 200 and "still being prepared" in r.text

    store.save_debrief("tokABC", "CA8", 80, {"scenario_id": "flood_parent"})
    r = client.post("/debrief", data={"code": code, "last4": "8888"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/debrief/tokABC"

    assert client.post("/debrief", data={"code": code, "last4": "1234"}).status_code == 404


def test_lookup_rejects_malformed_input_without_counting(client: TestClient) -> None:
    for _ in range(LOOKUP_FAILS_PER_CLIENT + 2):
        assert client.post("/debrief", data={"code": "12ab", "last4": "1"}).status_code == 400
    assert client.post("/debrief", data={"code": "123456", "last4": "1234"}).status_code == 404


def test_lookup_rate_limited_after_failures(client: TestClient) -> None:
    for _ in range(LOOKUP_FAILS_PER_CLIENT):
        assert client.post("/debrief", data={"code": "123456", "last4": "1234"}).status_code == 404
    assert client.post("/debrief", data={"code": "123456", "last4": "1234"}).status_code == 429
