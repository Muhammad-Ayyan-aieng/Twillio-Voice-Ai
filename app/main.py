"""FastAPI application: Twilio webhooks, the ConversationRelay WebSocket, and debrief pages.

Run locally:  uvicorn app.main:app --reload --port 8000
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import __version__, twiml
from .config import Settings, get_settings
from .engine.character import spoken_text
from .engine.factory import make_llm
from .engine.llm import LLMClient
from .engine.scenario import Scenario, ScenarioLibrary
from .evaluation.evaluator import Evaluator
from .notify import debrief_sms_text, send_sms
from .records import CallRecord
from .relay import protocol
from .relay.session import CallSession
from .security import FailureLimiter, call_token, hash_number, valid_twilio_signature, verify_call_token
from .storage import Storage
from .web import debrief_page, landing_page, lookup_page

log = logging.getLogger("dispatch_drill")

SETUP_TIMEOUT_SECONDS = 10.0
TICK_SECONDS = 0.5
CLOSE_AFTER_END_SECONDS = 6.0
# Debrief lookup: failed attempts allowed per 15 minutes, per client and over all clients.
LOOKUP_FAILS_PER_CLIENT = 10
LOOKUP_FAILS_TOTAL = 300
LOOKUP_WINDOW_SECONDS = 900.0
LOOPBACK = {"127.0.0.1", "::1"}


def _client_key(request: Request) -> str:
    """Client address for rate limiting.

    Behind a local tunnel (cloudflared) every request arrives from loopback, so the visitor's
    address is taken from Cloudflare's header. The header is trusted only from loopback: a
    remote client cannot use it to pick a fresh identity.
    """
    host = request.client.host if request.client else "unknown"
    if host in LOOPBACK:
        return request.headers.get("cf-connecting-ip") or host
    return host


def _xml(body: str) -> Response:
    return Response(content=body, media_type="application/xml")


def create_app(
    settings: Settings | None = None,
    llm: LLMClient | None = None,
    storage: Storage | None = None,
) -> FastAPI:
    settings = (settings or get_settings()).for_backend()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    library = ScenarioLibrary.load_dir(settings.scenarios_dir)
    if llm is None:
        llm = make_llm(settings)
    storage = storage or Storage(settings.database_path)
    evaluator = Evaluator(llm if settings.evaluator_mode == "llm" else None,
                          settings.evaluator_model, settings.evaluator_effort)

    app = FastAPI(title="Dispatch Drill", version=__version__)
    app.state.settings = settings
    app.state.library = library
    app.state.storage = storage
    app.state.active_calls = 0
    app.state.caller_numbers = {}  # CallSid -> full number, in memory only, until the SMS is sent
    app.state.after_call_tasks = set()
    app.state.lookup_limiter = FailureLimiter(LOOKUP_FAILS_PER_CLIENT, LOOKUP_FAILS_TOTAL, LOOKUP_WINDOW_SECONDS)

    # ------------------------------------------------------------ helpers

    async def twilio_params(request: Request) -> dict[str, str]:
        """Read the form body and reject requests not signed by Twilio."""
        form = await request.form()
        params = {k: str(v) for k, v in form.items()}
        if settings.validate_twilio_signature:
            url = settings.base_url + request.url.path + (f"?{request.url.query}" if request.url.query else "")
            signature = request.headers.get("X-Twilio-Signature", "")
            if not valid_twilio_signature(settings.twilio_auth_token, url, params, signature):
                log.warning("rejected request with invalid Twilio signature: %s", request.url.path)
                raise HTTPException(status_code=403, detail="invalid signature")
        return params

    def connect(params: dict[str, str], scenario: Scenario) -> Response:
        call_sid = params.get("CallSid", "")
        number = params.get("From", "")
        last4 = re.sub(r"\D", "", number)[-4:]
        storage.register_call(call_sid, scenario.id, hash_number(settings.app_secret, number), last4)
        app.state.caller_numbers[call_sid] = number
        token = call_token(settings.app_secret, call_sid, scenario.id)
        welcome = spoken_text(scenario.opening_line, settings.audio_tags_enabled)
        log.info("call %s -> scenario %s", call_sid, scenario.id)
        return _xml(twiml.connect_relay(settings, scenario, welcome, token))

    async def after_call(record: CallRecord, scenario: Scenario) -> None:
        """Evaluate, store and text the debrief. Runs after the call, off the real-time path."""
        try:
            debrief = await evaluator.evaluate(record, scenario)
            token = secrets.token_urlsafe(16)
            await asyncio.to_thread(storage.save_record, record.call_sid, record.to_dict())
            await asyncio.to_thread(storage.save_debrief, token, record.call_sid, debrief.score, debrief.to_dict())
            url = f"{settings.base_url}/debrief/{token}"
            log.info("debrief ready for %s: score=%s method=%s %s", record.call_sid, debrief.score, debrief.method, url)
            await send_sms(settings, record.caller_number, debrief_sms_text(debrief, scenario.title, url))
        except Exception:
            log.exception("after-call processing failed for %s", record.call_sid)

    # ------------------------------------------------------------ HTTP routes

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__, "active_calls": app.state.active_calls,
                "scenarios": [s.id for s in library.all()]}

    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        return landing_page(library, settings.twilio_phone_number)

    @app.post("/voice")
    async def voice(request: Request) -> Response:
        params = await twilio_params(request)
        attempt = int(request.query_params.get("attempt", "0") or 0)
        if app.state.active_calls >= settings.max_concurrent_calls:
            return _xml(twiml.say("All training lines are busy right now. Please try again in a few minutes. Goodbye."))
        number = params.get("From", "")
        since = time.time() - 86400
        if storage.calls_since(hash_number(settings.app_secret, number), since) >= settings.max_calls_per_number_per_day:
            return _xml(twiml.say("You have reached today's limit of training calls. Please try again tomorrow. Goodbye."))
        if attempt >= 2:  # no digit after two menus: start the first scenario
            return connect(params, library.all()[0])
        return _xml(twiml.menu(settings, library, attempt))

    @app.post("/voice/select")
    async def voice_select(request: Request) -> Response:
        params = await twilio_params(request)
        scenario = library.by_digit(params.get("Digits", ""))
        if scenario is None:
            return _xml(twiml.menu(settings, library, attempt=1))
        return connect(params, scenario)

    @app.post("/call-ended")
    async def call_ended(request: Request) -> Response:
        params = await twilio_params(request)
        reason = "unknown"
        try:
            reason = json.loads(params.get("HandoffData") or "{}").get("reason", "unknown")
        except (json.JSONDecodeError, AttributeError):
            pass
        code = await asyncio.to_thread(storage.debrief_code, params.get("CallSid", ""))
        return _xml(twiml.call_ended(reason, sms=settings.sms_enabled, code=code))

    @app.get("/debrief", response_class=HTMLResponse)
    async def debrief_lookup_form() -> str:
        return lookup_page()

    @app.post("/debrief", response_model=None)
    async def debrief_lookup(request: Request) -> Response:
        form = await request.form()
        code = str(form.get("code", "")).strip()
        last4 = str(form.get("last4", "")).strip()
        if not (re.fullmatch(r"\d{6}", code) and re.fullmatch(r"\d{4}", last4)):
            return HTMLResponse(lookup_page("Enter the 6-digit code and the last 4 digits of your phone."),
                                status_code=400)
        client = _client_key(request)
        limiter: FailureLimiter = app.state.lookup_limiter
        if limiter.blocked(client):
            log.warning("debrief lookup rate-limited for a client")
            return HTMLResponse(lookup_page("Too many attempts. Please wait 15 minutes and try again."),
                                status_code=429)
        found, token = await asyncio.to_thread(storage.find_debrief, code, last4)
        if not found:
            limiter.fail(client)
            return HTMLResponse(lookup_page("No call matches that code and number. Check both and try again."),
                                status_code=404)
        if token is None:
            return HTMLResponse(lookup_page("Your debrief is still being prepared. Try again in a minute.",
                                            code, last4))
        return RedirectResponse(f"/debrief/{token}", status_code=303)

    @app.get("/debrief/{token}", response_class=HTMLResponse)
    async def debrief(token: str) -> str:
        data = await asyncio.to_thread(storage.get_debrief, token)
        if data is None:
            raise HTTPException(status_code=404, detail="debrief not found")
        scenario = library.get(data["debrief"]["scenario_id"])
        return debrief_page(data, scenario.title if scenario else data["debrief"]["scenario_id"])

    @app.get("/api/debrief/{token}")
    async def debrief_json(token: str) -> JSONResponse:
        data = await asyncio.to_thread(storage.get_debrief, token)
        if data is None:
            raise HTTPException(status_code=404, detail="debrief not found")
        return JSONResponse(data)

    # ------------------------------------------------------------ WebSocket

    async def tick_loop(session: CallSession, ws: WebSocket) -> None:
        try:
            while not session.ended:
                await asyncio.sleep(TICK_SECONDS)
                await session.tick()
            # We sent "end"; Twilio normally closes the socket. Make sure it closes.
            await asyncio.sleep(CLOSE_AFTER_END_SECONDS)
            await ws.close()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("tick loop failed")

    @app.websocket("/relay")
    async def relay(ws: WebSocket) -> None:
        await ws.accept()
        try:
            setup = protocol.parse(await asyncio.wait_for(ws.receive_text(), SETUP_TIMEOUT_SECONDS))
        except (asyncio.TimeoutError, ValueError, WebSocketDisconnect) as e:
            log.warning("relay: no valid setup message (%s)", type(e).__name__)
            await ws.close(code=1008)
            return
        custom = setup.get("customParameters") or {}
        call_sid = str(setup.get("callSid", ""))
        scenario = library.get(str(custom.get("scenario", "")))
        if (setup.get("type") != "setup" or scenario is None
                or not verify_call_token(settings.app_secret, call_sid, scenario.id, str(custom.get("token", "")))):
            log.warning("relay: rejected setup for call %s", call_sid)
            await ws.close(code=1008)
            return

        async def send(msg: dict[str, Any]) -> None:
            await ws.send_text(json.dumps(msg))

        number = app.state.caller_numbers.pop(call_sid, str(setup.get("from", "")))
        session = CallSession(scenario=scenario, settings=settings, llm=llm, send=send,
                              call_sid=call_sid, caller_number=number)
        app.state.active_calls += 1
        ticker = asyncio.create_task(tick_loop(session, ws))
        log.info("relay: session started for %s (%s)", call_sid, scenario.id)
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = protocol.parse(raw)
                except ValueError:
                    log.warning("relay: ignoring malformed message")
                    continue
                kind = msg["type"]
                if kind == "prompt":
                    await session.on_prompt(str(msg.get("voicePrompt", "")), bool(msg.get("last", True)))
                elif kind == "interrupt":
                    await session.on_interrupt(str(msg.get("utteranceUntilInterrupt", "")),
                                               msg.get("durationUntilInterruptMs"))
                elif kind == "dtmf":
                    await session.on_dtmf(str(msg.get("digit", "")))
                elif kind == "error":
                    log.error("relay: Twilio error: %s", msg.get("description"))
                else:
                    log.debug("relay: unhandled message type %s", kind)
        except WebSocketDisconnect:
            pass
        finally:
            ticker.cancel()
            app.state.active_calls -= 1
            record = await session.finish()
            log.info("relay: session closed for %s reason=%s duration=%.1fs",
                     call_sid, record.end_reason, record.duration)
            task = asyncio.create_task(after_call(record, scenario))
            app.state.after_call_tasks.add(task)
            task.add_done_callback(app.state.after_call_tasks.discard)

    return app


def __getattr__(name: str) -> Any:
    # `uvicorn app.main:app` builds the app lazily, so importing this module in tests
    # does not need a .env file or touch the database.
    if name == "app":
        return create_app()
    raise AttributeError(name)
