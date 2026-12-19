"""Server-rendered HTML pages: landing page and the debrief page.

Plain HTML and inline SVG, no JavaScript and no template engine. Every value from a call
(transcript, model feedback) is HTML-escaped: it is untrusted text.
"""

from __future__ import annotations

from html import escape
from typing import Any

from .engine.scenario import ScenarioLibrary

_CSS = """
:root{--bg:#f7f7f5;--fg:#1d1d1f;--muted:#6b6b70;--card:#fff;--line:#e3e3e0;--pass:#1f7a4d;--partial:#a86b00;--fail:#b3261e;--accent:#2457c5}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--fg:#ececef;--muted:#9a9aa2;--card:#1d1d21;--line:#2c2c31;--pass:#4cc38a;--partial:#e0a43a;--fail:#ff6b61;--accent:#7aa2ff}}
*{box-sizing:border-box}body{margin:0;font:16px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--fg)}
main{max-width:860px;margin:0 auto;padding:32px 20px 64px}h1{font-size:28px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 12px}
.muted{color:var(--muted)}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 20px;margin:12px 0}
.score{font-size:56px;font-weight:700;line-height:1}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}
.stat b{display:block;font-size:20px}.v{font-weight:600;text-transform:uppercase;font-size:12px;letter-spacing:.04em}
.v.pass{color:var(--pass)}.v.partial{color:var(--partial)}.v.fail{color:var(--fail)}.v.not_applicable{color:var(--muted)}
table{width:100%;border-collapse:collapse}td{padding:10px 8px;border-top:1px solid var(--line);vertical-align:top}
blockquote{margin:6px 0 0;padding-left:10px;border-left:3px solid var(--line);color:var(--muted)}
.t{font-variant-numeric:tabular-nums;color:var(--muted);white-space:nowrap}.who{font-weight:600;white-space:nowrap}
.note{font-size:13px;color:var(--muted)}svg text{fill:var(--muted);font-size:11px}
form.lookup{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-end}form.lookup label{display:flex;flex-direction:column;font-size:13px;color:var(--muted)}
form.lookup input{font:inherit;font-size:20px;letter-spacing:.12em;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);width:9em}
form.lookup button{font:inherit;padding:10px 18px;border:0;border-radius:8px;background:var(--accent);color:#fff;cursor:pointer}
.msg{margin:0 0 12px;font-weight:600}
"""


def _page(title: str, body: str) -> str:
    return (
        f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<meta name='robots' content='noindex'><title>{escape(title)}</title><style>{_CSS}</style></head>"
        f"<body><main>{body}</main></body></html>"
    )


def landing_page(library: ScenarioLibrary, phone_number: str) -> str:
    items = "".join(
        f"<div class='card'><b>Press {s.dtmf_digit}: {escape(s.title)}</b><div class='muted'>{escape(s.summary)}</div></div>"
        for s in library.all()
    )
    number = escape(phone_number) if phone_number else "(number not configured)"
    return _page("Dispatch Drill", f"""
<h1>Dispatch Drill</h1>
<p class='muted'>A voice-first training simulator for emergency dispatchers. Call the number, pick a scenario,
and take a call from an AI caller in crisis who reacts to how you handle it. You get a scored debrief afterwards.</p>
<div class='card'><div class='muted'>Call</div><div class='score' style='font-size:32px'>{number}</div>
<p class='note'>Training simulation only. Not an emergency line. In a real emergency, call your local emergency number.</p></div>
<h2>Scenarios</h2>{items}
<h2>Already called? Find your debrief</h2>{_lookup_card()}""")


def _lookup_card(message: str = "", code: str = "", last4: str = "") -> str:
    msg = f"<p class='msg'>{escape(message)}</p>" if message else ""
    return f"""<div class='card'>{msg}
<form class='lookup' method='post' action='/debrief'>
<label>Debrief code (heard at the end of the call)<input name='code' inputmode='numeric' pattern='[0-9]{{6}}'
 maxlength='6' required autocomplete='off' value='{escape(code)}'></label>
<label>Last 4 digits of your phone<input name='last4' inputmode='numeric' pattern='[0-9]{{4}}'
 maxlength='4' required autocomplete='off' value='{escape(last4)}'></label>
<button type='submit'>Show debrief</button></form></div>"""


def lookup_page(message: str = "", code: str = "", last4: str = "") -> str:
    return _page("Find your debrief", f"""
<p class='muted'><a href='/'>Dispatch Drill</a></p>
<h1>Find your debrief</h1>
<p class='muted'>Enter the 6-digit code you heard at the end of your call and the last four digits of the
phone number you called from.</p>{_lookup_card(message, code, last4)}""")


def _distress_svg(history: list[dict[str, Any]], duration: float) -> str:
    if not history:
        return ""
    w, h, pad = 800, 180, 28
    span = max(duration, history[-1]["t"], 1.0)

    def x(t: float) -> float:
        return pad + (w - 2 * pad) * t / span

    def y(v: float) -> float:
        return h - pad - (h - 2 * pad) * v / 10

    # Step line: distress holds its value until the next change.
    pts: list[str] = []
    prev = None
    for p in history:
        if prev is not None:
            pts.append(f"{x(p['t']):.1f},{y(prev):.1f}")
        pts.append(f"{x(p['t']):.1f},{y(p['value']):.1f}")
        prev = p["value"]
    pts.append(f"{x(span):.1f},{y(prev):.1f}")
    grid = "".join(
        f"<line x1='{pad}' x2='{w - pad}' y1='{y(v):.1f}' y2='{y(v):.1f}' stroke='currentColor' opacity='.12'/>"
        f"<text x='4' y='{y(v) + 4:.1f}'>{v}</text>"
        for v in (0, 5, 10)
    )
    return (
        f"<svg viewBox='0 0 {w} {h}' width='100%' role='img' aria-label='Caller distress over time' style='color:var(--fg)'>"
        f"{grid}<polyline fill='none' stroke='var(--accent)' stroke-width='2.5' points='{' '.join(pts)}'/>"
        f"<text x='{pad}' y='{h - 6}'>0 s</text><text x='{w - pad - 30}' y='{h - 6}'>{int(span)} s</text></svg>"
    )


def debrief_page(data: dict[str, Any], scenario_title: str) -> str:
    d = data["debrief"]
    rec = data.get("record") or {}
    m = d["metrics"]

    def stat(label: str, value: Any) -> str:
        return f"<div class='card stat'><span class='muted'>{escape(label)}</span><b>{escape(str(value))}</b></div>"

    loc = m.get("time_to_location_question_s")
    lat = m.get("median_response_latency_ms")
    stats = "".join([
        stat("Duration", f"{m['duration_s']:.0f} s"),
        stat("First location question", "never" if loc is None else f"{loc:.0f} s"),
        stat("Caller distress", f"{m['start_distress']:.0f} → {m['final_distress']:.0f} (peak {m['peak_distress']:.0f})"),
        stat("You interrupted the caller", m["interruptions_by_trainee"]),
        stat("Median caller response", "n/a" if lat is None else f"{lat:.0f} ms"),
        stat("Call ended", m["end_reason"].replace("_", " ")),
    ])
    rows = ""
    for it in d["items"]:
        quote = ""
        if it.get("evidence_quote"):
            tag = "" if it.get("evidence_verified") else " <span class='note'>(quote not found in transcript)</span>"
            quote = f"<blockquote>“{escape(it['evidence_quote'])}”{tag}</blockquote>"
        rows += (
            f"<tr><td><b>{escape(it['label'])}</b><div class='muted'>{escape(it['feedback'])}</div>{quote}</td>"
            f"<td><span class='v {escape(it['verdict'])}'>{escape(it['verdict'].replace('_', ' '))}</span></td></tr>"
        )
    transcript = "".join(
        f"<tr><td class='t'>{e['t']:.0f}s</td><td class='who'>{'You' if e['speaker'] == 'trainee' else 'Caller'}</td>"
        f"<td>{escape(e['text'])}{' <span class=note>(you cut in)</span>' if e.get('interrupted') else ''}"
        f"{' <span class=note>(unprompted)</span>' if e.get('unprompted') else ''}</td></tr>"
        for e in rec.get("transcript", [])
    )
    warning = ""
    if m.get("promised_help_before_location"):
        warning = "<div class='card'><b>Note:</b> you promised help before you asked where the caller was.</div>"
    method = "AI judge with evidence checks" if d["method"] == "llm" else "automatic heuristic checks"
    return _page(f"Debrief: {scenario_title}", f"""
<p class='muted'>Dispatch Drill debrief</p>
<h1>{escape(scenario_title)}</h1>
<div class='card'><div class='score'>{d['score']}<span class='muted' style='font-size:24px'>/100</span></div>
<p>{escape(d['summary'])}</p>
<p><b>Strength:</b> {escape(d['top_strength'])}<br><b>Work on:</b> {escape(d['top_improvement'])}</p></div>
{warning}
<h2>Call metrics</h2><div class='grid'>{stats}</div>
<h2>Caller distress over the call</h2><div class='card'>{_distress_svg(rec.get('distress_history', []), m['duration_s'])}</div>
<h2>Checklist</h2><div class='card'><table>{rows}</table></div>
<h2>Transcript</h2><div class='card'><table>{transcript}</table></div>
<p class='note'>Graded by {method}. {escape(d['disclaimer'])}</p>""")
