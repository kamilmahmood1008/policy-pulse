"""Policy Pulse: Streamlit UI (one scrolling page, no tabs). Run with `streamlit run app.py`.

Talks to agent.py when importable; otherwise falls back to fixtures/ and says so.
Set PP_NO_AGENT=1 to force the fixture path (used by tests). Never reads secrets.
Pure view logic lives in ui_components.py (answer_view etc.).
"""
from __future__ import annotations

import html
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import ui_components as ui
import ui_live
import ui_market
import ui_v2
from steps import sweeplock
from ui_components import g

ROOT = Path(__file__).parent
FIXTURES = ROOT / "fixtures"
RESULTS = ROOT / "results"
SPEND_LOG = ROOT / "cache" / "spend_log.jsonl"
ACCENT = "#3b74c4"
SWEEP_EVERY = "4 hours"   # matches `python sweep.py --every 4h` (the scheduled loop)
try:
    import config  # type: ignore
    CEILING = float(config.TOTAL_SPEND_CEILING)
    PER_CITY_CAP = float(config.PER_CITY_CAP)
    ROUND_COST = float(config.ROUND_COST)
except Exception:  # noqa: BLE001
    CEILING, PER_CITY_CAP, ROUND_COST = 4.00, 5.05, 1.60
try:
    V2_UI = bool(config.V2_UI)  # type: ignore[name-defined]
except Exception:  # noqa: BLE001
    V2_UI = True

DISCLOSURE = ("Synthetic respondents are simulations. Compare options relatively; "
              "do not read results as exact support percentages.")
FULL_DISCLOSURE = (
    "This is a demo. The council agenda, news and social signals come from a mock feed, not live scraping. "
    "In mock mode the respondents are simulated locally and Claude's reasoning may be canned; in live mode "
    "they are Flashpoint's synthetic panel. " + DISCLOSURE + " Real-person validation has not been run.")

try:  # the UI must still load without the agent
    if os.getenv("PP_NO_AGENT") == "1":
        raise ImportError("agent disabled by PP_NO_AGENT")
    import agent  # type: ignore
except Exception:  # noqa: BLE001
    agent = None

st.set_page_config(page_title="Policy Pulse", page_icon=None, layout="wide", initial_sidebar_state="collapsed")

CSS = f"""
<style>
#MainMenu, footer, [data-testid="stToolbar"], .stAppDeployButton, [data-testid="stDecoration"] {{visibility:hidden; height:0;}}
header[data-testid="stHeader"] {{background:transparent; pointer-events:none;}}
header[data-testid="stHeader"] [data-testid="stExpandSidebarButton"], header[data-testid="stHeader"] button {{pointer-events:auto;}}
.block-container {{padding-top:1.4rem; padding-bottom:4rem; max-width:1240px;}}
.pp-bar {{display:flex; align-items:center; gap:.7rem; flex-wrap:wrap; padding:.2rem 0 .9rem 0;
  border-bottom:1px solid rgba(128,128,128,.25); margin-bottom:1.2rem;}}
.pp-brand {{font-weight:700; font-size:1.05rem; letter-spacing:.01em;}}
.pp-brand b {{color:{ACCENT};}}
.pp-persona {{color:rgba(128,128,128,1); font-size:.85rem;}}
.pp-chip {{display:inline-block; padding:2px 10px; border-radius:999px; font-size:.78rem; font-weight:600;
  border:1px solid rgba(128,128,128,.35); color:inherit; background:rgba(128,128,128,.08); white-space:nowrap;}}
.pp-chip.acc {{border-color:{ACCENT}; color:{ACCENT}; background:rgba(59,116,196,.10);}}
.pp-chip.warn {{border-color:#b45309; color:#b45309; background:rgba(180,83,9,.10);}}
.pp-eyebrow {{font-size:.72rem; letter-spacing:.09em; text-transform:uppercase; color:rgba(128,128,128,1); font-weight:600;}}
.pp-h1 {{font-size:1.95rem; line-height:1.2; font-weight:700; margin:.2rem 0 .5rem 0; max-width:60ch;}}
.pp-sub {{color:rgba(128,128,128,1); font-size:.92rem; margin-bottom:.6rem;}}
.pp-read {{max-width:68ch;}}
.pp-big {{font-size:2.9rem; font-weight:700; line-height:1.05; color:{ACCENT};}}
.pp-msg {{font-size:1.18rem; line-height:1.45; margin:.4rem 0 .8rem 0;}}
.pp-tradeoff {{font-size:1.25rem; font-weight:650; line-height:1.3; margin:.4rem 0;}}
.pp-cap {{color:rgba(128,128,128,1); font-size:.8rem; line-height:1.35;}}
.pp-sec {{font-size:1.3rem; font-weight:700; letter-spacing:-.005em; margin:2.6rem 0 .9rem 0;}}
.pp-city {{font-weight:700; font-size:1rem;}}
.pp-city.sel {{color:{ACCENT};}}
.pp-steps {{display:flex; gap:.35rem; flex-wrap:wrap; align-items:center; margin:.2rem 0 .6rem 0;}}
.pp-step {{padding:3px 12px; border-radius:999px; font-size:.82rem; border:1px solid rgba(128,128,128,.3);
  color:rgba(128,128,128,1);}}
.pp-step.done {{color:{ACCENT}; border-color:{ACCENT};}}
.pp-step.active {{background:{ACCENT}; color:#fff; border-color:{ACCENT}; font-weight:700;}}
.pp-step.failed {{background:#b91c1c; color:#fff; border-color:#b91c1c;}}
button[kind="primary"] {{background:{ACCENT}; border-color:{ACCENT}; color:#fff;}}
button[kind="primary"]:hover {{background:#2f5f9f; border-color:#2f5f9f; color:#fff;}}
[data-testid="stButtonGroup"] button[aria-checked="true"], [data-testid="stButtonGroup"] button[aria-pressed="true"] {{background:rgba(59,116,196,.22); border-color:{ACCENT}; color:inherit;}}
.pp-trust {{font-size:1.05rem; font-weight:650; line-height:1.3;}}
.pp-tier {{display:inline-block; padding:1px 9px; border-radius:999px; font-size:.75rem; font-weight:700; color:#fff;}}
.pp-alert-h {{font-weight:700; font-size:.98rem; line-height:1.3; margin:.25rem 0 .3rem 0;}}
.pp-alert ul {{margin:.1rem 0 .3rem 1.1rem; padding:0; font-size:.86rem;}}
.pp-donow {{font-size:.86rem; border-left:3px solid {ACCENT}; padding-left:.5rem; margin:.3rem 0;}}
.pp-date {{font-size:1.0rem; font-weight:700;}}
.pp-brand-lg {{font-weight:750; font-size:1.45rem; letter-spacing:-.01em;}}
.pp-brand-lg b {{color:{ACCENT};}}
div[role="radiogroup"] {{gap:.2rem;}}
/* market cards */
.pp-card {{border-left:4px solid var(--tier); padding:.15rem 0 .2rem .8rem; margin-bottom:.35rem;}}
.pp-card-top {{display:flex; justify-content:space-between; align-items:center; gap:.5rem;}}
.pp-card-city {{font-weight:750; font-size:1.08rem;}}
.pp-card.feat .pp-card-city {{font-size:1.4rem;}}
.pp-card-score {{margin:.35rem 0 .3rem 0; line-height:1;}}
.pp-card-score .n {{font-size:2rem; font-weight:750; color:var(--tier);}}
.pp-card.feat .pp-card-score .n {{font-size:2.9rem;}}
.pp-card-score .of {{font-size:.85rem; color:rgba(128,128,128,1); margin-left:.15rem;}}
.pp-card-score .d {{font-size:.85rem; font-weight:700; margin-left:.5rem; color:var(--tier);}}
.pp-meter {{height:6px; border-radius:99px; background:rgba(128,128,128,.18); overflow:hidden; margin:.2rem 0 .55rem 0;}}
.pp-meter span {{display:block; height:100%; border-radius:99px;}}
.pp-card-title {{font-size:.9rem; font-weight:600; line-height:1.3; min-height:2.4em;}}
.pp-card-facts {{font-size:.8rem; color:rgba(128,128,128,1); margin-top:.25rem;}}
.pp-card-why {{font-size:.86rem; margin-top:.45rem; line-height:1.4;}}
.pp-group {{font-size:.72rem; letter-spacing:.09em; text-transform:uppercase; color:rgba(128,128,128,1);
  font-weight:700; margin:1rem 0 .4rem 0;}}
/* recommendation */
.pp-kpi {{border:1px solid rgba(128,128,128,.25); border-radius:12px; padding:.8rem 1rem; height:100%;}}
.pp-kpi .l {{font-size:.72rem; letter-spacing:.08em; text-transform:uppercase; color:rgba(128,128,128,1); font-weight:700;}}
.pp-kpi .v {{font-size:1.65rem; font-weight:750; line-height:1.15; margin:.25rem 0 .2rem 0; color:{ACCENT};}}
.pp-kpi .s {{font-size:.82rem; color:rgba(128,128,128,1); line-height:1.35;}}
.pp-quote {{font-size:1.05rem; line-height:1.6; border-left:3px solid {ACCENT}; padding:.1rem 0 .1rem .95rem; margin:1rem 0;}}
.pp-subh {{font-size:1.02rem; font-weight:700; margin:2.2rem 0 .8rem 0;}}
.pp-tl {{position:relative; margin:.4rem 0 .2rem .2rem; border-left:2px solid rgba(128,128,128,.3);}}
.pp-tl-item {{position:relative; display:flex; gap:1.1rem; padding:0 0 1.1rem 1.3rem;}}
.pp-tl-item:before {{content:""; position:absolute; left:-7px; top:.25rem; width:12px; height:12px; border-radius:50%;
  background:{ACCENT}; box-shadow:0 0 0 3px rgba(59,116,196,.18);}}
.pp-tl-date {{min-width:5.6rem;}}
.pp-tl-date b {{display:block; font-size:1.02rem;}}
.pp-tl-date span {{font-size:.78rem; color:rgba(128,128,128,1);}}
.pp-tl-body .t {{font-weight:700; font-size:.98rem;}}
.pp-tl-body .a {{font-size:.8rem; color:{ACCENT}; font-weight:600; margin:.1rem 0 .25rem 0;}}
.pp-tl-body .x {{font-size:.9rem; line-height:1.5; max-width:95ch;}}
.pp-tl-body .d {{font-size:.75rem; color:rgba(128,128,128,1); font-style:italic; margin-top:.2rem;}}
.pp-seg {{font-weight:700; font-size:1rem;}}
/* page system: one panel style, one label style, grids with equal gaps */
.pp-panel {{border:1px solid rgba(128,128,128,.22); border-radius:12px; padding:1.15rem 1.3rem; box-sizing:border-box;}}
.pp-label {{font-size:.72rem; letter-spacing:.08em; text-transform:uppercase; color:rgba(128,128,128,1); font-weight:700;
  margin:0 0 .55rem 0;}}
.pp-grid {{display:grid; gap:1rem; align-items:stretch;}}
.pp-grid.g2 {{grid-template-columns:1.25fr 1fr;}}
.pp-grid.g3 {{grid-template-columns:repeat(3, 1fr);}}
.pp-grid.g4 {{grid-template-columns:repeat(4, 1fr);}}
.pp-grid > .pp-panel {{height:100%;}}
.pp-lead {{font-size:1.05rem; line-height:1.6; max-width:78ch; margin:0;}}
.pp-fact b {{display:block; font-size:.95rem; font-weight:600; line-height:1.45;}}
.pp-strategy {{border-left:4px solid {ACCENT}; background:rgba(59,116,196,.08); border-radius:0 12px 12px 0;
  padding:1.1rem 1.3rem; margin:0 0 1rem 0;}}
.pp-strategy .t {{font-size:1.12rem; line-height:1.55; font-weight:600; max-width:85ch;}}
.pp-strategy .c {{font-size:.8rem; color:rgba(128,128,128,1); margin-top:.6rem;}}
.pp-kv {{display:grid; grid-template-columns:6.5rem 1fr; gap:.35rem .8rem; font-size:.9rem; line-height:1.45;}}
.pp-kv span {{color:rgba(128,128,128,1);}}
.pp-body {{font-size:1rem; line-height:1.6; margin:.9rem 0;}}
.pp-result {{font-size:.84rem; line-height:1.5; color:rgba(128,128,128,1); border-top:1px solid rgba(128,128,128,.18);
  padding-top:.7rem; margin-top:auto;}}
.pp-result b {{color:inherit; font-weight:700;}}
.pp-flex {{display:flex; flex-direction:column; height:100%;}}
.pp-stats {{display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:1rem; margin-top:1.1rem;
  border-top:1px solid rgba(128,128,128,.18); padding-top:1rem;}}
.pp-stat .v {{font-size:1.75rem; font-weight:750; line-height:1.1; margin:.15rem 0 .2rem 0;}}
.pp-stat .v small {{font-size:.85rem; font-weight:600; color:rgba(128,128,128,1); margin-left:.15rem;}}
.pp-stat .s {{font-size:.82rem; color:rgba(128,128,128,1);}}
.pp-note {{font-size:.8rem; color:rgba(128,128,128,1); line-height:1.45; margin-top:.75rem;}}
/* alerts feed */
.pp-arow-top {{display:flex; align-items:center; gap:.5rem; flex-wrap:wrap;}}
.pp-arow-city {{font-weight:700; font-size:.98rem;}}
.pp-dot {{width:9px; height:9px; border-radius:50%; display:inline-block;}}
.pp-arow-note {{font-size:.86rem; line-height:1.4; margin-top:.3rem;}}
.pp-arow-ch {{font-size:.78rem; color:rgba(128,128,128,1); margin-top:.2rem;}}
/* card revenue stat */
.pp-card-stats {{display:grid; grid-template-columns:1fr 1fr; gap:.75rem; margin:.45rem 0 .35rem 0; align-items:end;}}
.pp-card-stats .l {{font-size:.68rem; letter-spacing:.07em; text-transform:uppercase; color:rgba(128,128,128,1); font-weight:700;}}
.pp-card-stats .rev {{font-size:1.6rem; font-weight:750; line-height:1.05;}}
.pp-card.feat .pp-card-stats .rev {{font-size:2.3rem;}}
.pp-card-stats .rev small {{font-size:.75rem; font-weight:600; color:rgba(128,128,128,1); margin-left:.2rem;}}
/* live indicator + map legend */
.pp-live {{border:1px solid rgba(128,128,128,.25); border-radius:12px; padding:.9rem 1.1rem;}}
.pp-live-h {{display:flex; align-items:center; gap:.55rem; font-size:.75rem; letter-spacing:.09em;
  text-transform:uppercase; font-weight:700; color:#3fb27f;}}
.pp-live-dot {{width:9px; height:9px; border-radius:50%; background:#3fb27f; box-shadow:0 0 0 0 rgba(63,178,127,.6);
  animation:pp-pulse 2s infinite;}}
.pp-live-dot.off {{background:#8b93a1; animation:none;}}
@keyframes pp-pulse {{0% {{box-shadow:0 0 0 0 rgba(63,178,127,.55);}} 70% {{box-shadow:0 0 0 9px rgba(63,178,127,0);}}
  100% {{box-shadow:0 0 0 0 rgba(63,178,127,0);}}}}
.pp-live-n {{font-size:1.6rem; font-weight:750; margin:.25rem 0 .15rem 0;}}
.pp-live-s {{font-size:.84rem; color:rgba(128,128,128,1); line-height:1.45;}}
.pp-legend {{display:flex; flex-direction:column; gap:.2rem; max-width:340px; margin:.1rem 0 0 .2rem;}}
.pp-legend-bar {{height:7px; border-radius:99px;
  background:linear-gradient(90deg,#4f5866 0%,#6a717c 29.9%,#d9a521 30%,#e5672a 55%,#c62f2f 75%,#8f1d1d 100%);}}
.pp-legend-ticks {{display:flex; justify-content:space-between; font-size:.72rem; color:rgba(128,128,128,1);}}
</style>
"""


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def esc(x) -> str:
    return html.escape(str(x if x is not None else ""))


def read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except Exception:  # noqa: BLE001
        return None


def local_spend() -> float:
    total = 0.0
    try:
        for line in SPEND_LOG.read_text().splitlines():
            if line.strip():
                total += float(json.loads(line).get("cost_usdc", 0.0))
    except Exception:  # noqa: BLE001
        pass
    return round(total, 4)


def current_spend() -> float:
    if agent is not None:
        try:
            return float(agent.total_spend())
        except Exception:  # noqa: BLE001
            pass
    return local_spend()


def real_remaining() -> float:
    return max(0.0, round(CEILING - current_spend(), 2))


def is_mock() -> bool:
    """MOCK_MODE defaults ON; only MOCK_MODE=0 means live paid calls."""
    return os.getenv("MOCK_MODE", "1") != "0"


def money(x, default: str = "$0.00") -> str:
    try:
        return f"${float(x):.2f}"
    except Exception:  # noqa: BLE001
        return default


def chip(text: str, cls: str = "", title: str = "") -> str:
    t = f" title='{esc(title)}'" if title else ""
    return f"<span class='pp-chip {cls}'{t}>{esc(text)}</span>"


OUTCOME_LABEL = {"research_now": "Research now", "light_research": "Light", "keep_monitoring": "Monitoring"}
OUTCOME_CLS = {"research_now": "acc", "light_research": "acc", "keep_monitoring": ""}


def outcome_chip(o: str) -> str:
    return chip(OUTCOME_LABEL.get(o, str(o)), OUTCOME_CLS.get(o, ""))


def cap(text: str) -> None:
    st.markdown(f"<div class='pp-cap'>{esc(text)}</div>", unsafe_allow_html=True)


def city_short(city: str) -> str:
    return str(city or "").split(",")[0]


def pretty_date(s) -> str:
    try:
        d = datetime.strptime(str(s)[:10], "%Y-%m-%d")
        return f"{d:%a %b} {d.day}, {d.year}"
    except Exception:  # noqa: BLE001
        return ""


def company_profile() -> dict:
    return read_json(ROOT / "company_profile.json") or {}


# --------------------------------------------------------------------------- #
# Data access with fixture fallback
# --------------------------------------------------------------------------- #
def fixture_triage() -> dict:
    return read_json(FIXTURES / "sample_triage.json") or {"allocations": [], "budget": {}, "summary": ""}


def fixture_run(item_id: str | None = None) -> dict | None:
    run = read_json(FIXTURES / "sample_city_run.json")
    if run and (item_id is None or run.get("item_id") == item_id):
        return run
    return None


def fixture_feed() -> list[dict]:
    items = (read_json(ROOT / "mock_feed.json") or {}).get("items", [])
    run = fixture_run()
    if run:
        for it in items:
            if it.get("id") == run.get("item_id"):
                it.update({"digest": g(run, "watch_item", "digest", default=""),
                           "days_to_vote": g(run, "watch_item", "days_to_vote")})
    return items


def init_state() -> None:
    ss = st.session_state
    for k, v in (("notices", []), ("triage", None), ("feed", None), ("runs", {}), ("fired", []),
                 ("triage_source", None), ("used_fixture", agent is None), ("mode", ui_live.LIVE if live_enabled() else ui_live.SCENARIO)):
        ss.setdefault(k, v)
    if ss["triage"] is None:
        saved = None
        if agent is not None:
            try:
                from steps import learn  # type: ignore
                saved = learn.load_triage()
                if not saved and is_mock():  # mock triage is free: run it on first load
                    with st.spinner("Triaging the feed..."):
                        saved = agent.run_triage()
            except Exception:  # noqa: BLE001
                saved = None
        ss["triage"] = saved or fixture_triage()
        ss["triage_source"] = "agent" if saved else "fixture"
        if not saved:
            ss["used_fixture"] = True
    if ss["feed"] is None:
        feed = None
        if agent is not None:
            try:
                feed = agent.list_feed()
            except Exception:  # noqa: BLE001
                feed = None
        ss["feed"] = feed or fixture_feed()
        if not feed:
            ss["used_fixture"] = True
        try:
            from steps import learn  # type: ignore
            ss["fired"] = list((learn.load_state() or {}).get("fired", []) or []) if agent is not None else []
        except Exception:  # noqa: BLE001
            pass
    if not ss.get("city"):
        ids = [i.get("id") for i in ss["feed"]]
        ss["city"] = "austin-str-cap" if "austin-str-cap" in ids else (ids[0] if ids else None)


def get_run(item_id: str | None) -> dict | None:
    """Session cache -> agent saved result -> fixture."""
    ss = st.session_state
    if not item_id:
        return None
    if item_id in ss["runs"]:
        return ss["runs"][item_id]
    run = None
    if agent is not None:
        try:
            run = agent.load_city_run(item_id)
        except Exception:  # noqa: BLE001
            run = None
        if run and V2_UI and _before_reset(run) and item_id not in ss.setdefault("show_prev", set()):
            ss.setdefault("hidden_prev", {})[item_id] = run.get("saved_at")
            return None   # a fresh demo starts clean; the saved (possibly paid) result is kept on disk
    if not run and (agent is None or not V2_UI):   # v2 + live agent: no answer until the agent investigates
        run = fixture_run(item_id)
        if run:
            ss["used_fixture"] = True
            run = {**run, "_fixture": True}
    if run:
        ss["runs"][item_id] = run
    return run


def _before_reset(run: dict) -> bool:
    try:
        from steps import learn  # type: ignore
        reset_at = learn.load_reset_at()
    except Exception:  # noqa: BLE001
        return False
    return bool(reset_at) and str(run.get("saved_at") or "") < str(reset_at)


def alloc_for(item_id: str | None) -> dict:
    for a in (st.session_state.get("triage") or {}).get("allocations", []):
        if a.get("item_id") == item_id:
            return a
    return {}


def item_for(item_id: str | None) -> dict:
    for i in st.session_state.get("feed") or []:
        if i.get("id") == item_id:
            return i
    return {}


# --------------------------------------------------------------------------- #
# Section 0: bar
# --------------------------------------------------------------------------- #
def top_bar(run: dict | None, live: bool = False) -> None:
    """Brand, the Live | Scenario switch, and the date (scenario) or source chip (live)."""
    chips = []
    if not live:
        if not is_mock():
            chips.append(chip(f"{money(current_spend())} / {money(CEILING)} real USDC", "acc"))
        if st.session_state.get("used_fixture"):
            chips.append(chip("Sample data", "", "Agent output was not available; showing bundled sample data"))
        if V2_UI and agent is not None:
            try:
                chips.append(chip(pretty_date(agent.current_as_of()), "acc"))
            except Exception:  # noqa: BLE001
                pass
    c1, c2, c3 = st.columns([2.2, 3, 4], vertical_alignment="center")
    c1.markdown("<div class='pp-brand-lg'>Policy <b>Pulse</b></div>", unsafe_allow_html=True)
    with c2:
        if live_enabled():
            mode_toggle()
    c3.markdown(f"<div style='text-align:right'>{' '.join(chips)}</div>", unsafe_allow_html=True)
    st.markdown("<div class='pp-bar' style='padding:0;margin:.5rem 0 1.2rem 0'></div>", unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# Run plumbing
# --------------------------------------------------------------------------- #
def paid_gate(item_id: str, key: str = "confirm_paid") -> bool:
    """Live paid mode safety: red banner, estimated cost, budget warning and a confirm checkbox."""
    if is_mock():
        return True
    a = alloc_for(item_id)
    est = a.get("approved_usdc") if a.get("outcome") not in (None, "keep_monitoring") else None
    est = est if isinstance(est, (int, float)) and est > 0 else PER_CITY_CAP
    st.error(f"LIVE PAID MODE: this run spends real USDC on Flashpoint. Estimated cost up to ${est:.2f} "
             f"(approved budget for this city; a full run is up to ${PER_CITY_CAP:.2f}; each survey round costs "
             f"${ROUND_COST:.2f}). Current spend ${current_spend():.2f} of ${CEILING:.2f} ceiling; "
             f"real budget remaining ${real_remaining():.2f}. Cached Flashpoint responses are reused and cost nothing.")
    if real_remaining() + 1e-9 < est:
        st.warning(f"Real remaining budget (${real_remaining():.2f}) is below the approved amount (${est:.2f}). "
                   "The agent downgrades the plan to fit what is left (fewer rounds or light research), "
                   "so this run will cost less than shown. Re-run triage to see the fitted allocation.")
    return st.checkbox(f"I confirm spending up to ${est:.2f} USDC on this run", key=key)


def stepper_html(state: dict) -> str:
    names = {"watch": "Watch", "triage": "Triage", "research": "Research", "analyze": "Analyze",
             "improve": "Improve", "brief": "Brief"}
    return "<div class='pp-steps'>" + " <span class='pp-cap'>&rsaquo;</span> ".join(
        f"<span class='pp-step {state.get(s, 'todo')}'>{names[s]}</span>" for s in ui.STEPS) + "</div>"


def log_text(events: list[dict]) -> str:
    return "\n".join(f"- **{e.get('step', '?')}**: {e.get('message', '')}" for e in events or [])


def plain(text: str, idx: dict | None = None) -> str:
    """Replace candidate ids (m05, r01, a01) in agent text with a short quote of the message."""
    import re
    idx = idx or {}

    def sub(m):
        c = idx.get(m.group(1))
        return f'"{ui.short_label(c.get("text", ""), 4)}"' if c else "a message"
    return re.sub(r"\b([mare]\d{2})\b", sub, str(text))


def latest_decision(events: list[dict]) -> str:
    for e in reversed(events or []):
        if e.get("kind") == "decision" and e.get("step") not in ("recruit", "learn"):
            return str(e.get("message", ""))
    return str((events or [{}])[-1].get("message", "")) if events else ""


def stream_run(item_id: str) -> None:
    """Run the agent for one city with a live stepper; then rerun so the answer renders by itself."""
    ss = st.session_state
    if agent is None:
        st.warning("Agent not available: showing the bundled sample result instead (sample data).")
        return
    planned = alloc_for(item_id).get("approved_usdc") or 0.0
    events: list[dict] = []
    spent = {"v": 0.0}
    with st.container(border=True):
        st.markdown("<div class='pp-eyebrow'>Agent at work</div>", unsafe_allow_html=True)
        step_ph, line_ph, prog_ph, spend_ph = st.empty(), st.empty(), st.empty(), st.empty()
        with st.expander("Show agent log", expanded=False):
            log_ph = st.empty()
    step_ph.markdown(stepper_html(ui.step_state([])), unsafe_allow_html=True)

    def emit(ev: dict) -> None:
        events.append(ev)
        step_ph.markdown(stepper_html(ui.step_state(events)), unsafe_allow_html=True)
        if ev.get("kind") == "decision":
            line_ph.markdown(f"**{esc(plain(ev.get('message', '')))}**")
        else:
            prog_ph.markdown(f"<div class='pp-cap'>{esc(ev.get('message', ''))}</div>", unsafe_allow_html=True)
        if ev.get("kind") == "spend" and g(ev, "data", "tool"):
            try:
                spent["v"] += float(g(ev, "data", "spend_usdc", default=g(ev, "data", "cost", default=0.0)))
            except Exception:  # noqa: BLE001
                pass
        spend_ph.markdown(f"<div class='pp-cap'>Spent {money(spent['v'])} so far. "
                          f"Planned for this city: {money(planned)}.</div>", unsafe_allow_html=True)
        log_ph.markdown(log_text(events))

    try:
        tri = ss.get("triage") if ss.get("triage_source") == "agent" else None
        run = agent.run_city(item_id, emit, triage=tri)
        if run:
            ss["runs"][item_id] = run
    except Exception as e:  # noqa: BLE001
        st.warning(f"The run stopped ({type(e).__name__}: {str(e)[:200]}). Saved results, if any, are shown below.")
        ss["runs"].pop(item_id, None)
        return
    st.rerun()


def finished_agent_card(run: dict) -> None:
    """Compact, collapsed record of the last run: stepper (all done), last decision, spend, log."""
    events = run.get("events") or []
    if not events:
        return
    err = g(run, "error", "step")
    with st.container(border=True):
        st.markdown("<div class='pp-eyebrow'>Agent at work</div>", unsafe_allow_html=True)
        st.markdown(stepper_html(ui.step_state(events, finished=True, error_step=err)), unsafe_allow_html=True)
        d = latest_decision(events)
        if d:
            st.markdown(f"**{esc(plain(d, ui.candidate_index(run)))}**")
        cap(f"Finished. Real spend {money(run.get('spend_usdc'))}; planned if run for real "
            f"{money(run.get('spend_planned_usdc'))}.")
        with st.expander("Show agent log", expanded=False):
            st.markdown(log_text(events))


# --------------------------------------------------------------------------- #
# Section 1: alert hero + portfolio strip
# --------------------------------------------------------------------------- #
def headline(item: dict) -> str:
    city = city_short(item.get("city"))
    title = str(g(item, "proposal", "title", default="a proposal")).strip()
    title = title[:1].lower() + title[1:] if title else title
    days = item.get("days_to_vote")
    hearing = "hearing" in str(g(item, "proposal", "status", default="")).lower()
    if isinstance(days, int):
        verb = f"has a hearing in {days} days" if hearing else f"votes in {days} day{'s' if days != 1 else ''}"
        return f"{city} {verb} on the {title}"
    return f"{city}: {g(item, 'proposal', 'title', default='proposal on the agenda')}"


def exposure_line(city: str) -> str:
    c = (company_profile().get("cities") or {}).get(city) or {}
    if not c:
        return ""
    bits = []
    if c.get("listings"):
        bits.append(f"About {int(c['listings']):,} listings")
    if c.get("share_of_company_listings") is not None:
        bits.append(f"{float(c['share_of_company_listings']) * 100:.1f}% of the company")
    if c.get("annual_revenue_usd"):
        bits.append(f"${float(c['annual_revenue_usd']) / 1e6:.1f}M annual revenue")
    return " · ".join(bits)


def signal_chips(item: dict) -> str:
    out = []
    for key, name in (("agenda", "Agenda"), ("news", "News"), ("social", "Social")):
        s = g(item, "signals", key, default={}) or {}
        if not s:
            continue
        inten = s.get("intensity")
        label = f"{name} {inten}/5" if inten is not None else name
        if s.get("direction"):
            label += f" · {s['direction']}"
        out.append(chip(label, "acc" if (inten or 0) >= 4 else "", s.get("summary", "")))
    return " ".join(out)


def monitoring_alert_draft(item: dict, a: dict, run: dict | None) -> str:
    txt = g(run, "brief", "alert_text") if run else None
    if txt:
        return str(txt)
    trg = (a.get("recheck_trigger") or {}).get("text", "")
    return (f"WATCH: {item.get('city', '')}: {g(item, 'proposal', 'title', default='')}. "
            f"No research spend yet. {a.get('justification', '')}" + (f" Re-check: {trg}" if trg else ""))


def alert_hero(item_id: str, run: dict | None) -> bool:
    """The alert card for the selected city. Returns True when the user pressed a run button."""
    item, a = item_for(item_id), alloc_for(item_id)
    go = False
    monitoring = a.get("outcome") == "keep_monitoring"
    with st.container(border=True):
        eyebrow = f"Alert · {esc(item.get('city', ''))}"
        st.markdown(f"<div class='pp-eyebrow'>{eyebrow}</div><div class='pp-h1'>{esc(headline(item))}</div>",
                    unsafe_allow_html=True)
        meta = " · ".join(x for x in (
            f"Vote date {pretty_date(g(item, 'proposal', 'vote_date'))}" if g(item, "proposal", "vote_date") else "",
            exposure_line(item.get("city", ""))) if x)
        if meta:
            st.markdown(f"<div class='pp-sub'>{esc(meta)}</div>", unsafe_allow_html=True)
        st.markdown(signal_chips(item), unsafe_allow_html=True)
        dh = item.get("digest_headline") or item.get("digest")
        if dh:
            st.markdown(f"<div class='pp-read' style='margin:.8rem 0 .4rem 0'>{esc(dh)}</div>", unsafe_allow_html=True)
        if not monitoring:
            ok = paid_gate(item_id)
            c1, c2 = st.columns([1.2, 4], vertical_alignment="center")
            go = c1.button("Run research", type="primary", disabled=not ok, key="run_btn")
            if run and run.get("events"):
                c2.markdown("<div class='pp-cap'>A saved result is shown below. Run again to replay the agent live "
                            "(cached Flashpoint data is reused).</div>", unsafe_allow_html=True)
            elif not ok:
                c2.markdown("<div class='pp-cap'>Tick the confirmation to enable the Run button.</div>",
                            unsafe_allow_html=True)
        else:
            st.markdown(f"<div class='pp-eyebrow' style='margin-top:.6rem'>Triage decision</div>"
                        f"<div>{outcome_chip('keep_monitoring')} &nbsp; Claude is not spending research budget here yet.</div>",
                        unsafe_allow_html=True)
            with st.expander("See why"):
                st.markdown(f"**Why:** {a.get('justification', 'No justification recorded.')}")
                if a.get("decision_at_stake"):
                    st.markdown(f"**Decision at stake:** {a['decision_at_stake']}")
                trg = a.get("recheck_trigger") or {}
                if trg.get("text"):
                    st.markdown(f"**Re-check trigger:** {trg['text']}")
            st.markdown("<div class='pp-eyebrow' style='margin-top:.4rem'>Alert draft</div>", unsafe_allow_html=True)
            st.code(monitoring_alert_draft(item, a, run), language=None, wrap_lines=True)
            with st.expander("Run anyway"):
                cap("Spends research budget on a city Claude chose to monitor.")
                ok = paid_gate(item_id)
                go = st.button("Run research anyway", disabled=not ok, key="run_anyway")
    return go


def _pick(item_id: str) -> None:
    st.session_state["city"] = item_id


def portfolio_strip() -> None:
    ss = st.session_state
    allocs = (ss.get("triage") or {}).get("allocations", [])
    if not allocs:
        return
    fired = {f.get("item_id"): f for f in ss.get("fired", []) if isinstance(f, dict)}
    st.markdown("<div class='pp-eyebrow' style='margin:1.2rem 0 .4rem 0'>Portfolio · cities Claude is watching</div>",
                unsafe_allow_html=True)
    if fired:
        names = ", ".join(city_short(item_for(i).get("city") or i) for i in fired)
        st.markdown(f"<div class='pp-cap' style='margin-bottom:.5rem'>Time moved on. Re-check triggers fired for: "
                    f"<b>{esc(names)}</b>. Run triage again to reallocate budget.</div>", unsafe_allow_html=True)
    cols = st.columns(len(allocs))
    for col, a in zip(cols, allocs):
        iid = a.get("item_id")
        sel = iid == ss.get("city")
        reason = ui.first_sentence(a.get("justification", ""), 95)
        with col.container(border=True):
            st.markdown(f"<div class='pp-city {'sel' if sel else ''}'>{esc(a.get('city'))}</div>"
                        f"{outcome_chip(a.get('outcome', ''))} "
                        + (chip("Re-check now", "warn", fired[iid].get("trigger_text", "")) if iid in fired else "")
                        + f"<div class='pp-cap' style='margin-top:.3rem' title='{esc(a.get('justification', ''))}'>"
                        f"{money(a.get('approved_usdc', 0))} approved</div>"
                        f"<div class='pp-cap' title='{esc(a.get('justification', ''))}'>{esc(reason)}</div>",
                        unsafe_allow_html=True)
            st.button("Selected" if sel else "Open", key=f"pick_{iid}", on_click=_pick, args=(iid,),
                      disabled=sel, width="stretch")


# --------------------------------------------------------------------------- #
# v2: portfolio risk map + alert feed (above the classic page; V2_UI=0 hides it)
# --------------------------------------------------------------------------- #
def tier_badge(tier: str) -> str:
    return f"<span class='pp-tier' style='background:{ui_v2.TIER_COLORS.get(tier, '#64748b')}'>{esc(tier)}</span>"


def _open_city(item_id: str) -> None:
    st.session_state["city"] = item_id
    st.session_state["view"] = "market"


def _back_to_portfolio() -> None:
    st.session_state["view"] = "portfolio"


def _investigate(item_id: str, alert_id: str | None = None) -> None:
    ss = st.session_state
    ss["city"] = item_id
    ss["view"] = "market"
    ss["auto_run"] = item_id
    if alert_id and agent is not None:
        try:
            agent.update_alert(alert_id, status="investigating")
        except Exception:  # noqa: BLE001
            pass


def _approve(item_id: str, alert_id: str) -> None:
    ss = st.session_state
    try:
        out = agent.approve_alert(alert_id)
    except Exception as e:  # noqa: BLE001
        out = {"ok": False, "reason": f"{type(e).__name__}"}
    if out.get("ok"):
        if out.get("reason"):
            ss.setdefault("notices", []).append(out["reason"])
        ss["city"], ss["auto_run"], ss["view"] = item_id, item_id, "market"
    else:
        ss.setdefault("notices", []).append("Not approved: " + str(out.get("reason", "")))


def _dismiss(alert_id: str) -> None:
    try:
        agent.update_alert(alert_id, status="dismissed")
    except Exception:  # noqa: BLE001
        pass


def risk_map(risk: list[dict], height: int = 330) -> None:
    df = ui_v2.map_frame(risk, company_profile())
    if df.empty:
        st.markdown("No market coordinates available.")
        return
    try:
        st.altair_chart(ui_v2.heat_map(df, height), width="stretch")
        st.markdown(ui_v2.heat_legend(), unsafe_allow_html=True)
    except Exception as e:  # noqa: BLE001 - never let the map break the demo
        st.caption(f"Map unavailable ({type(e).__name__}).")


def ranked_list(risk: list[dict], live: bool = False) -> None:
    sel = None if live else st.session_state.get("city")
    for r in risk:
        c1, c2 = st.columns([5, 1.2], vertical_alignment="center")
        name = esc(ui_v2.short_city(r["city"]))
        d = ui_v2.delta_text(r)
        extra = []
        if r.get("label"):
            extra.append(esc(r["label"]))
        if not live and not r.get("investigable", True):
            extra.append("monitoring only")
        c1.markdown(f"<div>{tier_badge(r['tier'])} <b{' style=color:' + ACCENT if r['item_id'] == sel else ''}>"
                    f"{name}</b> &nbsp;<b>{r['score']}</b> <span class='pp-cap'>{esc(d)}</span>"
                    + (f" <span class='pp-cap'>· {' · '.join(extra)}</span>" if extra else "")
                    + f"<div class='pp-cap'>{esc(r['drivers'][0].rsplit(' (+', 1)[0]) if r.get('drivers') else ''}"
                    + (f"<br>{esc(r['why_not_next'])}" if r.get("why_not_next") else "") + "</div></div>",
                    unsafe_allow_html=True)
        if r.get("investigable", True):
            c2.button("Open", key=f"open_{r['item_id']}", on_click=_open_city, args=(r["item_id"],),
                      disabled=r["item_id"] == sel, width="stretch")


def _card_html(r: dict, featured: bool = False) -> str:
    """One market as a card: tier stripe, risk score and revenue at stake side by side, meter, proposal, timing."""
    color = ui_v2.TIER_COLORS.get(r["tier"], "#64748b")
    d = r.get("delta")
    delta = f"▲ {d}" if isinstance(d, int) and d > 0 else (f"▼ {abs(d)}" if isinstance(d, int) and d < 0 else "")
    days = r.get("days_to_vote")
    when = (f"Vote {ui_v2.when_text(days)}" if isinstance(days, int) and days >= 0 else "No vote scheduled")
    c = (company_profile().get("cities") or {}).get(r["city"]) or {}
    rev = c.get("annual_revenue_usd")
    rev_html = (f"<div class='rev'>${float(rev) / 1e6:.1f}M<small>/yr</small></div>" if rev else "<div class='rev'>-</div>")
    facts = when + (f" · {int(c['listings']):,} listings" if c.get("listings") else "")
    return (f"<div class='pp-card{' feat' if featured else ''}' style='--tier:{color}'>"
            f"<div class='pp-card-top'><span class='pp-card-city'>{esc(ui_v2.short_city(r['city']))}</span>"
            f"{tier_badge(r['tier'])}</div>"
            f"<div class='pp-card-stats'><div><div class='l'>Risk</div><div class='pp-card-score' style='margin:0'>"
            f"<span class='n'>{r['score']}</span><span class='of'>/100</span><span class='d'>{delta}</span></div></div>"
            f"<div><div class='l'>{'Revenue at stake' if featured else 'Revenue'}</div>{rev_html}</div></div>"
            f"<div class='pp-meter'><span style='width:{max(2, min(100, int(r['score'])))}%;background:{color}'></span></div>"
            f"<div class='pp-card-title'>{esc(r.get('title', ''))}</div>"
            f"<div class='pp-card-facts'>{esc(facts)}</div></div>")


def _card(r: dict, featured: bool = False) -> None:
    with st.container(border=True):
        st.markdown(_card_html(r, featured), unsafe_allow_html=True)
        if r.get("investigable", True):
            st.button(f"Open {ui_v2.short_city(r['city'])} →", key=f"card_{r['item_id']}", on_click=_open_city,
                      args=(r["item_id"],), width="stretch", type="primary" if featured else "secondary")
        else:
            st.button("Monitoring only", key=f"mon_{r['item_id']}", disabled=True, width="stretch")


def market_cards(risk: list[dict]) -> None:
    """Markets by risk: Critical/High markets as large featured cards, the rest in a compact grid."""
    st.markdown("<div class='pp-sec'>Markets by risk</div>", unsafe_allow_html=True)
    cap("Risk index 0-100 from policy severity, revenue exposure, process stage, time to vote and news momentum. "
        "Revenue at stake is the company's annual revenue in that market.")
    hot = [r for r in risk if r["tier"] in ("Critical", "High")]
    rest = [r for r in risk if r not in hot]
    if hot:
        st.markdown("<div class='pp-group'>Needs action</div>", unsafe_allow_html=True)
        cols = st.columns(max(2, min(3, len(hot))))
        for col, r in zip(cols, hot):
            with col:
                _card(r, featured=True)
    if rest:
        st.markdown("<div class='pp-group'>Watching</div>", unsafe_allow_html=True)
        per_row = 4
        for i in range(0, len(rest), per_row):
            cols = st.columns(per_row)
            for col, r in zip(cols, rest[i:i + per_row]):
                with col:
                    _card(r)


def alert_card(a: dict) -> None:
    """Single alert (market page / classic view)."""
    _alert_row(a.get("item_id"), [a])


def _alert_status(group: list[dict]) -> tuple[str, str]:
    types = {a.get("type") for a in group}
    status = {a.get("status") for a in group}
    if "research_ready" in types:
        return "Research ready", "acc"
    if "investigating" in status:
        return "Investigating", ""
    if "approval_needed" in status:
        return "Needs approval", "warn"
    if status & {"new", "auto_investigate"} and any(a.get("action") == "investigate" for a in group):
        return "New", "warn"
    return "Watching", ""


def _alert_row(item_id: str | None, group: list[dict]) -> None:
    """One market in the alert feed: what is about to hit (proposal + vote date) and what is ready."""
    item = item_for(item_id) if item_id else {}
    r = next((x for x in st.session_state.get("risk") or [] if x.get("item_id") == item_id), {}) or {}
    color = ui_v2.TIER_COLORS.get(r.get("tier"), "#7d8796")
    city = ui_v2.short_city(item.get("city") or r.get("city") or "")
    title = g(item, "proposal", "title") or r.get("title") or ""
    vote = g(item, "proposal", "vote_date")
    days = r.get("days_to_vote")
    note = title + (f" · vote {_short_date(vote)}" + (f" ({ui_v2.when_text(days)})" if isinstance(days, int) else "")
                    if vote else "")
    types = {a.get("type") for a in group}
    changes = ([f"Risk rose to {r.get('tier')} ({r.get('score')})"] if "tier_change" in types and r else []) \
        + (["recommendation and action plan ready"] if "research_ready" in types else [])
    if changes:
        changes[0] = changes[0][:1].upper() + changes[0][1:]
    label, cls = _alert_status(group)
    with st.container(border=True):
        c1, c2 = st.columns([3.2, 1], vertical_alignment="center")
        c1.markdown(f"<div class='pp-arow-top'><span class='pp-dot' style='background:{color}'></span>"
                    f"<span class='pp-arow-city'>{esc(city)}</span>{chip(label, cls)}</div>"
                    f"<div class='pp-arow-note'>{esc(note)}</div>"
                    + (f"<div class='pp-arow-ch'>{esc(' · '.join(dict.fromkeys(changes)))}</div>" if changes else ""),
                    unsafe_allow_html=True)
        appr = next((a for a in group if a.get("status") == "approval_needed"), None)
        inv = next((a for a in group if a.get("action") == "investigate"
                    and a.get("status") in ("new", "auto_investigate")), None)
        if appr and label == "Needs approval":
            c2.button(f"Approve {money(appr.get('cost_usdc'))}", key=f"appr_{appr['id']}", type="primary",
                      on_click=_approve, args=(item_id, appr["id"]), width="stretch")
        elif inv and label == "New":
            c2.button("Investigate", key=f"inv_{inv['id']}", type="primary", on_click=_investigate,
                      args=(item_id, inv["id"]), width="stretch")
        elif item_id and r.get("investigable", True):
            c2.button("Open", key=f"opn_{group[0].get('id')}", on_click=_open_city, args=(item_id,), width="stretch")


def alert_feed(alerts: list[dict]) -> None:
    """One row per market: needs-action first, then research ready, then the rest (highest risk first)."""
    groups: dict = {}
    for a in alerts:
        groups.setdefault(a.get("item_id"), []).append(a)
    score = {x.get("item_id"): x.get("score", 0) for x in st.session_state.get("risk") or []}
    rank = {"Needs approval": 0, "New": 0, "Investigating": 1, "Research ready": 2, "Watching": 3}
    for iid, grp in sorted(groups.items(), key=lambda kv: (rank[_alert_status(kv[1])[0]], -score.get(kv[0], 0))):
        _alert_row(iid, grp)


def risk_overview() -> None:
    """Scenario portfolio: map with the alert feed beside it, then the markets as cards."""
    if agent is None or not hasattr(agent, "portfolio_risk"):
        cap("Portfolio risk map needs the agent (sample data mode).")
        return
    try:
        risk = agent.portfolio_risk()
        alerts = [a for a in agent.list_alerts() if a.get("status") != "dismissed"]
    except Exception as e:  # noqa: BLE001
        st.warning(f"Risk overview unavailable ({type(e).__name__}).")
        return
    st.session_state["risk"] = risk
    n_hot = sum(1 for r in risk if r["tier"] in ("Critical", "High"))
    left, right = st.columns([1.75, 1], gap="medium")
    with left:
        st.markdown(f"<div class='pp-eyebrow'>Portfolio risk · {len(risk)} markets watched · "
                    f"{n_hot} need{'s' if n_hot == 1 else ''} action</div>", unsafe_allow_html=True)
        risk_map(risk, height=430)
    with right:
        c1, c2 = st.columns([1.3, 1], vertical_alignment="center")
        c1.markdown(f"<div class='pp-date'>{esc(pretty_date(agent.current_as_of()))}</div>", unsafe_allow_html=True)
        if c2.button("Advance 1 day", key="advance_main_btn", width="stretch"):
            advance_day()
        n_mk = len({a.get("item_id") for a in alerts})
        st.markdown(f"<div class='pp-eyebrow' style='margin-top:.5rem'>Alerts · {n_mk} market{'s' if n_mk != 1 else ''}"
                    "</div>", unsafe_allow_html=True)
        if not alerts:
            st.markdown("<div class='pp-cap'>No alerts. The agent is watching every market and will raise one when "
                        "risk jumps or a deadline nears.</div>", unsafe_allow_html=True)
        with st.container(height=405 if n_mk > 3 else "content", border=False):
            alert_feed(alerts)
    market_cards(risk)
    with st.expander("What drives each score", expanded=False):
        st.altair_chart(ui_v2.factor_chart(risk), width="stretch")
        cap("Risk index = stakes (policy severity x revenue exposure) + pressure (process stage, time to vote, "
            "news and social momentum). Weights are analyst-tunable defaults in config.py, not a calibrated "
            "probability.")


def advance_day() -> None:
    """Move the simulated clock one day (watch, risk, triggers, triage, alerts), then rerun the page."""
    ss = st.session_state
    try:
        with st.spinner("Watching the feed, re-scoring risk, triaging..."):
            out = agent.advance_time(1)
        ss["triage"], ss["triage_source"] = out["triage"], "agent"
        ss["fired"] = list(out.get("fired", []))
        ss["feed"] = agent.list_feed()
        ss.pop("risk", None)   # re-scored today: the market page must not show yesterday's tier
        st.rerun()
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ in ("RerunException", "StopException"):
            raise
        st.warning(f"Could not advance time ({type(e).__name__}: {str(e)[:120]}).")


def _pending_auto_run() -> str | None:
    """Mock mode: start the investigation an alert queued (on this render, not inside a button handler)."""
    ss = st.session_state
    auto = ss.pop("auto_run", None)
    if auto or agent is None or not is_mock() or not hasattr(agent, "list_alerts"):
        return auto
    for a in reversed(agent.list_alerts()):          # oldest first
        if a.get("status") == "auto_investigate":
            agent.update_alert(a["id"], status="investigating")
            return a.get("item_id")
    return None


# --------------------------------------------------------------------------- #
# Scenario market page: what happened -> recommendations -> how the agent got here
# --------------------------------------------------------------------------- #
def _entry_points(item_id: str, run: dict) -> list[dict]:
    try:
        from steps.analyze import constituencies  # type: ignore
        from steps.entrypoints import plan  # type: ignore
        item = item_for(item_id)
        as_of = agent.current_as_of() if agent is not None and hasattr(agent, "current_as_of") else \
            str(g(item, "proposal", "vote_date", default="2026-12-02"))
        eps = plan(item, run, constituencies(run.get("research") or {}, run.get("analysis") or {}), as_of)
    except Exception:  # noqa: BLE001
        return []
    return [{**e, "when_text": f"{ui_v2.when_text(e.get('days_left'))} ({pretty_date(e.get('when'))})"
             if e.get("when") else ui_v2.when_text(e.get("days_left"))} for e in eps]


def _risk_row(item_id: str) -> dict | None:
    risk = st.session_state.get("risk")
    if not risk and agent is not None and hasattr(agent, "portfolio_risk"):
        try:
            risk = agent.portfolio_risk()
        except Exception:  # noqa: BLE001
            risk = []
    return next((r for r in risk or [] if r.get("item_id") == item_id), None)


def market_header(item_id: str, risk_row: dict | None) -> None:
    """Title plus three numbers: risk, revenue at stake, vote date."""
    item = item_for(item_id)
    c = (company_profile().get("cities") or {}).get(item.get("city", "")) or {}
    body = g(item, "proposal", "process", "body") or ""
    vote = g(item, "proposal", "vote_date")
    days = item.get("days_to_vote") if item.get("days_to_vote") is not None else (risk_row or {}).get("days_to_vote")
    stats = []
    if risk_row:
        color = ui_v2.TIER_COLORS.get(risk_row["tier"], "#7d8796")
        stats.append(f"<div class='pp-stat'><div class='pp-label'>Risk</div><div class='v' style='color:{color}'>"
                     f"{risk_row['score']}<small>/100</small></div><div class='s'>{esc(risk_row['tier'])}"
                     + (f" · {esc(ui_v2.delta_text(risk_row))} today" if ui_v2.delta_text(risk_row) else "")
                     + "</div></div>")
    if c.get("annual_revenue_usd"):
        sub = " · ".join(x for x in (f"{int(c['listings']):,} listings" if c.get("listings") else "",
                                     f"{float(c['share_of_company_listings']) * 100:.1f}% of the company"
                                     if c.get("share_of_company_listings") is not None else "") if x)
        stats.append(f"<div class='pp-stat'><div class='pp-label'>Revenue at stake</div>"
                     f"<div class='v'>${float(c['annual_revenue_usd']) / 1e6:.1f}M<small>/yr</small></div>"
                     f"<div class='s'>{esc(sub)}</div></div>")
    stats.append(f"<div class='pp-stat'><div class='pp-label'>Council vote</div>"
                 f"<div class='v'>{esc(_short_date(vote)) if vote else 'Not set'}</div>"
                 f"<div class='s'>{esc(ui_v2.when_text(days)) if isinstance(days, int) else 'no date yet'}</div></div>")
    st.markdown(f"<div class='pp-panel'><div class='pp-label'>{esc(item.get('city', ''))}"
                f"{' · ' + esc(body) if body else ''}</div><div class='pp-h1' style='margin:0'>{esc(headline(item))}</div>"
                f"<div class='pp-stats'>{''.join(stats)}</div></div>", unsafe_allow_html=True)


def what_happened(item_id: str, risk_row: dict | None) -> None:
    """The proposal in one paragraph, then status, key dates and why it scores high."""
    item = item_for(item_id)
    p, proc = item.get("proposal") or {}, g(item, "proposal", "process", default={}) or {}
    dates = [f"{lab} {_short_date(proc.get(k) or p.get(k))}" for lab, k in
             (("Hearing", "hearing_date"), ("Comments due", "public_comment_deadline"), ("Vote", "vote_date"))
             if proc.get(k) or p.get(k)]
    why = [d.rsplit(" (+", 1)[0] for d in (risk_row or {}).get("drivers", [])[:2]]
    facts = [("Status", p.get("status") or "Not on an agenda yet"), ("Key dates", " · ".join(dates) or "None set"),
             (f"Why it is {risk_row['tier']}" if risk_row else "Risk",
              ("; ".join(why)[:1].upper() + "; ".join(why)[1:]) if why else "-")]
    st.markdown("<div class='pp-sec'>What happened</div>"
                f"<p class='pp-lead'>{esc(p.get('summary', ''))}</p>"
                "<div class='pp-grid g3' style='margin-top:1.1rem'>"
                + "".join(f"<div class='pp-panel pp-fact'><div class='pp-label'>{esc(k)}</div><b>{esc(v)}</b></div>"
                          for k, v in facts) + "</div>", unsafe_allow_html=True)


def no_answer_actions(item_id: str, run: dict | None) -> bool:
    """When there is no recommendation yet: the triage call and the button to run research. True = run now."""
    a = alloc_for(item_id)
    if a.get("outcome") == "keep_monitoring":
        st.markdown(f"<div class='pp-sec'>Recommendation</div><div>{outcome_chip('keep_monitoring')} &nbsp; "
                    "The agent is watching this market and not spending research budget yet.</div>",
                    unsafe_allow_html=True)
        trg = (a.get("recheck_trigger") or {}).get("text")
        if trg:
            st.markdown(f"**It will look again when:** {trg}")
        with st.expander("Run research anyway"):
            cap("Spends research budget on a market the agent chose to monitor.")
            ok = paid_gate(item_id)
            return st.button("Run research anyway", disabled=not ok, key="run_anyway")
    ok = paid_gate(item_id)
    go = st.button("Run research", type="primary", disabled=not ok, key="run_btn")
    if run and g(run, "error", "step"):
        st.warning(f"The last run stopped at the {run['error']['step']} step.")
    return go


def _kpi(label: str, value: str, sub: str) -> str:
    return (f"<div class='pp-kpi'><div class='l'>{esc(label)}</div><div class='v'>{esc(value)}</div>"
            f"<div class='s'>{esc(sub)}</div></div>")


def _short_date(iso) -> str:
    try:
        d = datetime.strptime(str(iso)[:10], "%Y-%m-%d")
        return f"{d:%b} {d.day}"
    except Exception:  # noqa: BLE001
        return "Anytime"


def recommendations(item_id: str, run: dict) -> None:
    """The plan in one sentence, the lead message (who says it, where, tested how), the fallback compromise,
    the dated action plan and the groups to win over."""
    view = ui.answer_view(run)
    if not view["available"]:
        st.info("The research for this market has not produced a recommendation yet.")
        return
    try:
        from steps.analyze import CONSTITUENCY_NOTE, constituencies  # type: ignore
        cons = constituencies(run.get("research") or {}, run.get("analysis") or {})
    except Exception:  # noqa: BLE001
        cons, CONSTITUENCY_NOTE = [], ""
    item = item_for(item_id)
    eps = _entry_points(item_id, run)
    rec, am = view["recommended"], view["amendment"]
    n_tested = len([c for c in (g(run, "research", "rounds", 0, "candidate_ids", default=[]) or [])
                    if c not in ("c00", "n00", "p01")])
    n_panel = g(run, "research", "rounds", 0, "n")
    top = sorted(cons, key=lambda c: -(c.get("best_lift") or 0))

    # 1. the plan in one line
    plan_html = (f"<div class='pp-strategy'><div class='pp-label'>The plan</div>"
                 f"<div class='t'>{esc(ui_market.strategy(run, item, view, eps, _short_date))}</div>"
                 f"<div class='c'>Based on {n_tested} messages tested on {n_panel or 'a panel of'} synthetic respondents "
                 "(simulated people: compare options, don't read the numbers as polls).</div></div>")

    # 2. lead message + fallback
    where = " · ".join(f"{ui_market.CHANNEL.get(e.get('kind'), e.get('title', '')).capitalize()} ({_short_date(e.get('when'))})"
                       for e in ui_market.channels(eps)) or "Public comment and meetings"
    best = top[0] if top else None
    result = (f"<b>{esc(rec.get('lift_label', ''))}</b> support vs a neutral description of the proposal; "
              f"best of {n_tested} tested" + (f"; strongest with {esc(best['label'].lower())} "
                                              f"({esc(ui.pts(best['best_lift']))})" if best else "") + ".")
    msg = (f"<div class='pp-panel pp-flex'><div class='pp-label'>Lead message</div>"
           f"<div class='pp-kv'><span>Who says it</span><b>{esc(ui_market.messenger(run, rec.get('id')))}, "
           "in their own words</b><span>Where</span><b>" + esc(where) + "</b></div>"
           f"<div class='pp-quote'>{esc(rec['text'])}</div><div class='pp-result'>{result}</div></div>")
    if am:
        better = am["status"] == "better"
        fb = (f"<div class='pp-panel pp-flex'><div class='pp-label'>If the council wants a compromise</div>"
              f"<div>{chip(am['status_label'], 'acc' if better else 'warn')}</div>"
              f"<div class='pp-body'>{esc(am['text'])}</div>"
              f"<div class='pp-result'><b>Trade-off:</b> {esc(am.get('tradeoff') or '')}"
              + ("" if better else ". Offer it only if a compromise is demanded.") + "</div></div>")
    else:
        fb = ("<div class='pp-panel pp-flex'><div class='pp-label'>If the council wants a compromise</div>"
              "<div class='pp-body'>No compromise amendment was drafted.</div></div>")
    st.markdown("<div class='pp-sec'>Recommendation</div>" + plan_html
                + f"<div class='pp-grid g2'>{msg}{fb}</div>"
                + "<div class='pp-note'>Speakers must be real people who hold this view and say who they are; the "
                  "message is a talking point, not a script.</div>", unsafe_allow_html=True)

    # 3. action plan
    if eps:
        vote = g(item, "proposal", "vote_date")
        items = "".join(
            f"<div class='pp-tl-item'><div class='pp-tl-date'><b>{esc(_short_date(e.get('when')))}</b>"
            f"<span>{esc(ui_v2.when_text(e.get('days_left')))}</span></div>"
            f"<div class='pp-tl-body'><div class='t'>{esc(e['title'])}</div><div class='a'>{esc(e['audience'])}</div>"
            f"<div class='x'>{esc(e['ask'])}</div></div></div>" for e in eps)
        disc = eps[0].get("disclosure") or ""
        st.markdown("<div class='pp-subh'>Action plan" + (f" before the {_short_date(vote)} vote" if vote else "")
                    + f"</div><div class='pp-tl'>{items}</div><div class='pp-note'>Legitimate advocacy only: public "
                    "comment, testimony, meetings with offices, coalitions and data. Audiences are roles, not named "
                    f"officials. {esc(disc)}</div>", unsafe_allow_html=True)

    # 4. who to win over
    if cons:
        cards = "".join(
            f"<div class='pp-panel'><div class='pp-seg'>{esc(c['label'])}</div>"
            f"<div style='margin:.45rem 0 .55rem 0'>{chip(c['movability'], ui_v2.movability_class(c['movability']))}</div>"
            f"<div class='pp-cap'>{esc(ui_v2.constituency_line(c))}</div></div>" for c in top[:4])
        st.markdown(f"<div class='pp-subh'>Who to win over</div><div class='pp-grid g4'>{cards}</div>"
                    f"<div class='pp-note'>{esc(CONSTITUENCY_NOTE)}</div>", unsafe_allow_html=True)
        with st.expander("All audience segments"):
            constituency_section(item_id, run)


def agent_trace(item_id: str, run: dict, risk_row: dict | None) -> None:
    st.markdown("<div class='pp-sec'>How the agent got here</div>", unsafe_allow_html=True)
    cap("Every step the agent took for this market, with the numbers behind it. Open a step for detail.")
    support_section(item_id, run, title="What the panel said", cls="pp-subh")
    st.markdown("<div class='pp-subh'>Steps</div>", unsafe_allow_html=True)
    for i, s in enumerate(ui_market.trace(run, item_for(item_id), risk_row), 1):
        with st.expander(f"**{i}. {s['title']}** · {s['headline']}"):
            for d in s["detail"] or ["No further detail recorded."]:
                st.markdown(f"- {esc(d)}")
    finished_agent_card(run)
    detail_section(item_id, run, cls="pp-subh")


def market_page(item_id: str, auto: bool = False) -> None:
    st.button("← All markets", key="back_btn", on_click=_back_to_portfolio)
    risk_row = _risk_row(item_id)
    market_header(item_id, risk_row)
    what_happened(item_id, risk_row)
    run = get_run(item_id)
    has_answer = bool(run) and bool(run.get("analysis"))
    go = auto or (False if has_answer else no_answer_actions(item_id, run))
    if go:
        stream_run(item_id)  # reruns the page when done
        run = get_run(item_id)
        has_answer = bool(run) and bool(run.get("analysis"))
    if has_answer:
        recommendations(item_id, run)
        agent_trace(item_id, run, risk_row)
        if alloc_for(item_id).get("outcome") != "keep_monitoring":
            with st.expander("Run the research again"):
                cap("Replays the agent live; cached results are reused, so it costs nothing extra.")
                if st.button("Run again", key="rerun_btn", disabled=not paid_gate(item_id, key="confirm_rerun")):
                    stream_run(item_id)


# --------------------------------------------------------------------------- #
# Live mode: real public sources. Reads saved sweep files only; never researches or spends Flashpoint money.
# --------------------------------------------------------------------------- #
def live_enabled() -> bool:
    return V2_UI and agent is not None and hasattr(agent, "live_state")


def mode_toggle() -> None:
    st.radio("Mode", [ui_live.LIVE, ui_live.SCENARIO], key="mode", horizontal=True, label_visibility="collapsed")


def _queue_sweep() -> None:
    st.session_state["do_sweep"] = True


def _open_market(item_id: str) -> None:
    st.session_state["live_open"] = item_id


def sweep_button(key: str, latest: dict | None) -> None:
    snap = bool(st.session_state.get("use_snapshot"))
    wait = ui_live.wait_minutes((latest or {}).get("sweep"))
    st.button("Sweep now", key=key, type="primary", on_click=_queue_sweep, disabled=snap or wait > 0,
              width="stretch")
    if snap:
        cap("Turn off Use snapshot to sweep.")
    elif wait:
        cap(f"Next sweep available in {wait} min.")


def run_sweep_now() -> None:
    use_llm = bool(st.session_state.get("live_llm"))
    with st.status("Sweeping real sources...", expanded=True) as status:
        try:
            agent.run_live_sweep(emit=lambda m: status.write(ui_live.md_escape(m)), use_llm=use_llm)
            status.update(label="Sweep finished", state="complete", expanded=False)
        except sweeplock.SweepBusy:
            status.update(label="A sweep is already running. Showing the last finished one.", state="complete")
        except Exception as e:  # noqa: BLE001 - keep showing the last good sweep
            status.update(label=f"Sweep failed ({type(e).__name__}). Showing the last good sweep.", state="error")


def live_indicator(sweep: dict, n_markets: int, snapshot: bool = False) -> str:
    """'Live' status card: what is being watched, when it last checked and that checks run on a schedule."""
    last = ui_live.relative_time(sweep.get("finished"))
    dot = "<span class='pp-live-dot'></span>" if not snapshot else "<span class='pp-live-dot off'></span>"
    head = "Live monitoring" if not snapshot else "Saved snapshot"
    return (f"<div class='pp-live'><div class='pp-live-h'>{dot}{head}</div>"
            f"<div class='pp-live-n'>{n_markets} markets</div>"
            f"<div class='pp-live-s'>City council agendas and local news, checked every {SWEEP_EVERY}.<br>"
            f"Last check {esc(last)} · {int(sweep.get('n_docs') or 0)} documents read, "
            f"{int(sweep.get('n_relevant') or 0)} relevant.</div></div>")


def live_top_bar() -> None:
    top_bar(None, live=True)


def live_sidebar() -> None:
    ss = st.session_state
    with st.sidebar:
        st.markdown("### Live controls")
        ss.setdefault("use_snapshot", bool(os.getenv("LIVE_SNAPSHOT")))
        ss.setdefault("live_llm", bool(config.classify_llm()))
        st.toggle("Use snapshot", key="use_snapshot", disabled=agent.snapshot_path() is None,
                  help="Show a frozen sweep (python sweep.py --snapshot), for when the network is unreliable.")
        st.toggle("Label new documents with Claude Haiku", key="live_llm", help="About a cent or less per sweep.")
        latest = agent.live_state(False)
        sweep_button("sweep_btn", latest)
        info = (agent.live_state(ss["use_snapshot"]) or {}).get("sweep")
        if info:
            cap(f"Last sweep: {ui_live.relative_time(info.get('finished'))}, {info.get('new_docs', 0)} new documents.")
            cap(ui_live.error_summary(info.get("errors")))
            cap(f"Claude Haiku cost of that sweep: ${float(info.get('llm_cost_usd') or 0):.4f}")
        st.markdown("---")
        st.markdown(ui_live.DISCLOSURE)


def live_alert_card(a: dict) -> None:
    with st.container(border=True):
        st.markdown(f"{chip(a.get('priority', '').upper(), 'acc')} <span class='pp-cap'>"
                    f"{esc(pretty_date(a.get('sim_date')))} · real public sources</span>", unsafe_allow_html=True)
        st.markdown(f"**{ui_live.md_escape(a.get('headline'))}**\n\n"
                    + "\n".join(f"- {ui_live.md_escape(b)}" for b in a.get("bullets", [])))
        st.caption(a.get("do_now", ""))
        st.button("Open market", key=f"mkt_{a.get('id')}", on_click=_open_market, args=(a.get("item_id"),))


def live_market(item: dict, r: dict, sweep: dict) -> None:
    opened = st.session_state.get("live_open") == item["id"]
    with st.expander(ui_live.market_label(item, r), expanded=opened):
        prop, lead = item.get("proposal") or {}, item.get("lead")
        st.markdown(f"**{ui_live.md_escape(prop.get('title'))}**")
        st.markdown(ui_live.md_escape(ui_live.process_line(item)))
        chips = [chip(t, c) for t, c in ui_live.coverage_chips(item)]
        if item.get("method"):
            chips.append(chip(ui_live.METHOD.get(item["method"], item["method"])))
        st.markdown(" ".join(chips), unsafe_allow_html=True)
        note = (item.get("coverage") or {}).get("agenda_note")
        if note:
            cap(note)
        news = (item.get("signals") or {}).get("news") or {}
        cap(f"{news.get('summary', '')}" + (f"; {news['baseline_note']}" if news.get("baseline_note") else "")
            + f". Risk index {r['score']}: {ui_live.computed_at(sweep.get('finished'))}.")
        if item.get("evidence"):
            st.markdown("**Evidence**" + (" (summary above is from: " + ui_live.link(lead) + ")" if lead else ""))
            st.markdown("\n".join(ui_live.evidence_line(e) for e in item["evidence"]))
            methods = sorted({ui_live.METHOD.get(e.get("method"), "unlabelled") for e in item["evidence"]})
            cap("Relevance labels: " + ", ".join(methods) + ".")
        else:
            st.markdown("No relevant documents found.")
        st.button("Investigate", key=f"liveinv_{item['id']}", disabled=True)
        cap(ui_live.NO_RESEARCH)


def live_page() -> None:
    ss = st.session_state
    if ss.pop("do_sweep", False):
        run_sweep_now()
    snap = bool(ss.get("use_snapshot"))
    try:
        data, alerts = agent.live_state(snap), agent.live_alerts(snap)
    except Exception as e:  # noqa: BLE001
        st.warning(f"Could not read the saved sweep ({type(e).__name__}).")
        return
    if not data:
        st.info(ui_live.NO_SWEEP)
        sweep_button("sweep_main_btn", None)
        return
    sweep, risk = data.get("sweep") or {}, data.get("risk") or []
    items = {i["id"]: i for i in data.get("items") or []}
    left, right = st.columns([1.55, 1])
    with left:
        st.markdown(f"<div class='pp-eyebrow'>Portfolio risk · {len(risk)} markets</div>", unsafe_allow_html=True)
        risk_map(risk, height=400)
        with st.expander("Ranked markets and why", expanded=True):
            ranked_list(risk, live=True)
        with st.expander("What drives each score", expanded=False):
            st.altair_chart(ui_v2.factor_chart(risk, live=True), width="stretch")
            cap("Risk index = stakes (policy severity x revenue exposure; the company profile is fictional) + "
                "pressure (process stage, time to vote, news momentum). It is a triage index, not a probability. "
                "Social media is not monitored.")
    with right:
        st.markdown(live_indicator(sweep, len(risk), snap), unsafe_allow_html=True)
        st.markdown(f"<div class='pp-eyebrow' style='margin-top:1rem'>Alerts · {len(alerts)}</div>",
                    unsafe_allow_html=True)
        if not alerts:
            cap("No alerts: no market has risen to High and no vote deadline was found in these sources.")
        with st.container(height=470 if len(alerts) > 2 else "content", border=False):
            for a in alerts[:12]:
                live_alert_card(a)
    st.markdown("<div class='pp-sec'>Markets and sources</div>", unsafe_allow_html=True)
    for r in risk:
        if r["item_id"] in items:
            live_market(items[r["item_id"]], r, sweep)


# --------------------------------------------------------------------------- #
# v2: who can be moved + where to push (below the answer)
# --------------------------------------------------------------------------- #
def constituency_section(item_id: str, run: dict) -> None:
    try:
        from steps.analyze import CONSTITUENCY_NOTE, constituencies  # type: ignore
        cons = constituencies(run.get("research") or {}, run.get("analysis") or {})
    except Exception:  # noqa: BLE001
        return
    if not cons:
        return
    st.markdown("<div class='pp-sec'>Who can be moved, and by what</div>", unsafe_allow_html=True)
    cap(CONSTITUENCY_NOTE + f" Noise floor ±{cons[0]['noise_floor']:.2f} pts.")
    groups = [("tenure", "Renters vs homeowners"), ("age", "By age"), ("income", "By income")]
    for dim, title in groups:
        row = [c for c in cons if c["segment"].startswith(dim + "=")]
        if not row:
            continue
        st.markdown(f"<div class='pp-eyebrow' style='margin-top:.6rem'>{esc(title)}</div>", unsafe_allow_html=True)
        cols = st.columns(len(row))
        for col, c in zip(cols, row):
            with col.container(border=True):
                base = c.get("baseline")
                st.markdown(f"<div class='pp-city'>{esc(c['label'])}</div>"
                            f"{chip(c['movability'], ui_v2.movability_class(c['movability']))}"
                            f"<div class='pp-cap' style='margin-top:.35rem'>{esc(ui_v2.constituency_line(c))}</div>"
                            + (f"<div class='pp-cap'>Baseline support for the proposal {base:.1f}/5</div>"
                               if isinstance(base, (int, float)) else ""),
                            unsafe_allow_html=True)
                with st.popover("Best message", width="stretch"):
                    st.markdown(c["best_message"])
                    cap(f"Top concern ({c['concern_basis']}): {c['top_concern']}")


def entrypoints_section(item_id: str, run: dict) -> None:
    try:
        from steps.analyze import constituencies  # type: ignore
        from steps.entrypoints import plan  # type: ignore
        item = item_for(item_id)
        as_of = agent.current_as_of() if agent is not None and hasattr(agent, "current_as_of") else \
            str(g(item, "proposal", "vote_date", default="2026-12-02"))
        eps = plan(item, run, constituencies(run.get("research") or {}, run.get("analysis") or {}), as_of)
    except Exception as e:  # noqa: BLE001
        cap(f"Entry points unavailable ({type(e).__name__}).")
        return
    if not eps:
        return
    st.markdown("<div class='pp-sec'>Where to push</div>", unsafe_allow_html=True)
    cap("Legitimate advocacy only: public comment, testimony, meetings with offices, coalitions and data. "
        "Audiences are roles, not named officials.")
    for e in eps:
        with st.container(border=True):
            c1, c2 = st.columns([1, 5])
            c1.markdown(f"<div class='pp-date'>{esc(ui_v2.when_text(e.get('days_left')))}</div>"
                        f"<div class='pp-cap'>{esc(pretty_date(e.get('when')))}</div>", unsafe_allow_html=True)
            c2.markdown(f"<b>{e['rank']}. {esc(e['title'])}</b> <span class='pp-cap'>· {esc(e['audience'])}</span>"
                        f"<div style='margin:.2rem 0'>{esc(e['ask'])}</div>"
                        f"<div class='pp-cap'>{esc(e['why'])}</div>"
                        f"<div class='pp-cap'><i>{esc(e['disclosure'])}</i></div>", unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# Section 3: the answer
# --------------------------------------------------------------------------- #
def support_chart(rows: list[dict], nf: float):
    df = pd.DataFrame(rows)
    order = list(df["label"])
    domain = ["Message", "Amendment", "Reference", "Below noise floor"]
    colors = [ACCENT, "#9cc0f0", "#9aa3ad", "#d3d7dc"]   # message, amendment, reference, below noise floor
    band = alt.Chart(pd.DataFrame({"lo": [-nf], "hi": [nf]})).mark_rect(opacity=0.14, color="#888").encode(
        x="lo:Q", x2="hi:Q")
    y = alt.Y("label:N", sort=order, title=None, axis=alt.Axis(labelLimit=360))
    bars = alt.Chart(df).mark_bar(cornerRadiusEnd=3, size=18).encode(
        y=y, x=alt.X("lift:Q", title="Shift in support vs the neutral message (points, 1-5 scale)"),
        color=alt.Color("group:N", scale=alt.Scale(domain=domain, range=colors),
                        legend=alt.Legend(orient="bottom", title=None)),
        tooltip=[alt.Tooltip("text:N", title="Message"), alt.Tooltip("lift:Q", title="Shift (pts)", format="+.2f")])
    pos = alt.Chart(df).transform_filter(alt.datum.lift >= 0).mark_text(align="left", dx=4, fontSize=11, color="#9aa3ad").encode(
        y=y, x="lift:Q", text=alt.Text("lift:Q", format="+.1f"))
    neg = alt.Chart(df).transform_filter(alt.datum.lift < 0).mark_text(align="right", dx=-4, fontSize=11, color="#9aa3ad").encode(
        y=y, x="lift:Q", text=alt.Text("lift:Q", format="+.1f"))
    zero = alt.Chart(pd.DataFrame({"z": [0]})).mark_rule(color="#666").encode(x="z:Q")
    return (band + bars + pos + neg + zero).properties(height=max(180, 32 * len(df) + 60))


def answer_section(item_id: str, run: dict, mock_label: bool = True) -> None:
    if g(run, "error", "step"):
        st.warning(f"Research stopped at the {run['error']['step']} step ({run['error'].get('type', 'error')}). "
                   "Showing everything that finished before that.")
    seg_opts = ui.segment_options(run)
    view = ui.answer_view(run)
    if not view["available"]:
        st.info("The research for this city has not produced a recommendation yet. "
                "Press Run research to generate one.")
        return
    st.markdown("<div class='pp-sec'>The answer</div>", unsafe_allow_html=True)
    rp = run.get("replay_of_real_run")
    if rp or run.get("mock_mode") is False:
        st.markdown(chip("Real Flashpoint synthetic panel" + (" · replayed, $0 now" if rp else ""), "acc",
                         "Respondents are Flashpoint's synthetic panel grounded in Austin demographics. Message "
                         "wording was pre-generated by Claude during the build."), unsafe_allow_html=True)
    cap("All shifts below come from synthetic respondents, measured against the neutral description of "
        "the policy, in points on a 1-5 support scale.")
    left, right = st.columns(2)
    rec, am = view["recommended"], view["amendment"]
    with left.container(border=True):
        st.markdown("<div class='pp-eyebrow'>Lead with this</div>", unsafe_allow_html=True)
        st.markdown(f"<div class='pp-msg'>{esc(rec['text'])}</div>", unsafe_allow_html=True)
        st.markdown(f"<div class='pp-big'>{esc(rec['lift_label'])}</div>"
                    f"<div class='pp-cap'>shift in support vs the neutral message (synthetic respondents)</div>",
                    unsafe_allow_html=True)
        if rec.get("reason"):
            st.markdown(f"<div class='pp-read' style='margin-top:.6rem'>{esc(rec['reason'])}</div>", unsafe_allow_html=True)
        if rec.get("worst_note"):
            cap("Why this one: " + rec["worst_note"] + f" Backfire share {rec['backfire_share']:.0%}."
                if rec.get("backfire_share") is not None else "Why this one: " + rec["worst_note"])
    with right.container(border=True):
        st.markdown("<div class='pp-eyebrow'>If the council demands a compromise</div>", unsafe_allow_html=True)
        if am:
            st.markdown(f"{chip(am['status_label'], 'acc' if am['status'] == 'better' else 'warn')}",
                        unsafe_allow_html=True)
            st.markdown(f"<div class='pp-msg'>{esc(am['text'])}</div>", unsafe_allow_html=True)
            if am["tradeoff"]:
                st.markdown(f"<div class='pp-tradeoff'>{esc(am['tradeoff'])}</div>", unsafe_allow_html=True)
            if am["status"] == "not_tested":
                cap("The follow-up round was skipped, so there are no measured numbers for this amendment.")
            else:
                cap(f"Overall {am['lift_label']} vs the neutral message; {pts_gain(am)} "
                    "(synthetic respondents, tested in a follow-up round).")
        else:
            st.markdown("<div class='pp-msg'>No compromise amendment was drafted for this run.</div>",
                        unsafe_allow_html=True)

    support_section(item_id, run)


def support_section(item_id: str, run: dict, title: str = "What moves support", cls: str = "pp-sec") -> None:
    """Every tested message and amendment vs the neutral message, with a segment switch and noise band."""
    view = ui.answer_view(run)
    if not view["available"]:
        return
    seg_opts = ui.segment_options(run)
    st.markdown(f"<div class='{cls}'>{esc(title)}</div>", unsafe_allow_html=True)
    seg = st.segmented_control("Segment", seg_opts, default="all", format_func=ui.seg_label,
                               key=f"seg_{item_id}", label_visibility="collapsed") or "all"
    rows = ui.chart_rows(run, seg)
    st.altair_chart(support_chart(rows, view["noise_floor"]), width="stretch")
    cap(f"Shaded band: the noise floor (about ±{view['noise_floor']:.1f} pts). Bars inside it are not real "
        "differences and are greyed. Refused messages are not charted. Amendments were tested in a follow-up round. "
        "Synthetic respondents: compare bars to each other, not to real-world support.")


def pts_gain(am: dict) -> str:
    g_ = am.get("gain")
    return "no overall comparison available" if g_ is None else f"{ui.pts(g_)} overall vs the message alone"


# --------------------------------------------------------------------------- #
# Section 4: why trust it
# --------------------------------------------------------------------------- #
def validation_card(run: dict, item_id: str) -> None:
    plan = run.get("recruitment")
    if not plan:
        st.markdown("No real-people validation plan was drafted for this city.")
        return
    st.markdown("Real-respondent validation was **not run**. This is a plan awaiting human approval; "
                "everything above is synthetic" + (" and mock." if run.get("mock_mode", True) else "."))
    spec = plan.get("cohort_spec") or {}
    cost = plan.get("estimated_cost_usdc")
    c1, c2 = st.columns(2)
    c1.markdown(f"**Cohort:** {spec.get('size', '?')} people via {spec.get('provider', 'a panel provider')}, "
                f"{spec.get('us_state', spec.get('country', ''))}")
    c2.markdown(f"**Estimated cost:** {money(cost, 'unknown')}")
    cap("Cost basis: " + str(plan.get("cost_basis", "unknown")))
    for c in (plan.get("caveats") or [])[:4]:
        cap("• " + str(c))
    if spec.get("targeting_caveats"):
        cap("Targeting: " + str(spec["targeting_caveats"]))
    marker = RESULTS / f"validation_approved_{run.get('item_id', item_id)}.json"
    if marker.exists():
        st.success(f"Intent already recorded in {marker.name}. Nothing was purchased.")
    if st.button("Approve validation plan (records intent only; nothing is purchased)", key="approve_val"):
        try:
            RESULTS.mkdir(exist_ok=True)
            marker.write_text(json.dumps({
                "item_id": run.get("item_id", item_id), "finalists": plan.get("finalists", []),
                "estimated_cost_usdc": cost, "approved_at": datetime.now(timezone.utc).isoformat(),
                "note": "Intent only. No panel was recruited and no payment was made."}, indent=2))
            st.success(f"Intent recorded in {marker.name}. Nothing was purchased.")
        except Exception as e:  # noqa: BLE001
            st.error(f"Could not write the marker file ({type(e).__name__}).")


def trust_section(item_id: str, run: dict) -> None:
    st.markdown("<div class='pp-sec'>Why trust it</div>", unsafe_allow_html=True)
    refused = g(run, "research", "refused", default=[]) or []
    nf = ui.noise_floor(run)
    rt = {r.get("candidate_id"): r for r in (g(run, "research", "redteam", default=[]) or [])}
    anchors = g(run, "research", "rounds", 0, "anchors", default={}) or {}
    c1, c2, c3 = st.columns(3)
    with c1.container(border=True):
        n = len(refused)
        head = f"{n} message{'s' if n != 1 else ''} refused for misstating the policy" if n else "No messages refused"
        st.markdown(f"<div class='pp-trust'>{head}</div>", unsafe_allow_html=True)
        with st.expander("What was refused and why"):
            if not refused:
                st.markdown("Every drafted message passed the truthfulness check.")
            for r in refused:
                st.markdown(f"**Refused:** \"{r.get('text', '')}\"")
                cap("Why: " + str(r.get("reason", "")))
                crit = g(rt, r.get("candidate_id"), "critiques", default={}) or {}
                if crit:
                    k = next(iter(crit))
                    cap(f"Red-team ({k.replace('_', ' ')}): {crit[k]}")
    with c2.container(border=True):
        st.markdown("<div class='pp-trust'>Differences below the noise floor are not reported</div>",
                    unsafe_allow_html=True)
        with st.expander("How the noise floor works"):
            st.markdown(f"The noise floor is about **{nf:.1f} pts**: the gap you get just from rewording the same "
                        "message. Smaller differences are treated as no difference. Each test includes anchors:")
            st.markdown("- **Control:** a neutral description of the policy. It defines zero.")
            neg = anchors.get("negative_control_lift")
            st.markdown("- **Negative control:** a deliberately weak message that should land below zero"
                        + (f" (it measured {ui.pts(neg)})." if neg is not None else "."))
            st.markdown("- **Paraphrase:** the same message reworded. Its gap to the original sets the noise floor.")
    with c3.container(border=True):
        st.markdown("<div class='pp-trust'>Synthetic respondents; real-people validation plan ready</div>",
                    unsafe_allow_html=True)
        with st.expander("Validation plan"):
            validation_card(run, item_id)
    note = g(run, "analysis", "confidence_note")
    if note:
        # Essential on the page: one line. The full confidence note is one click away.
        st.markdown("<div class='pp-cap' style='margin-top:.7rem'>Synthetic panel, relative comparisons only. "
                    "Real-people validation has not been run.</div>", unsafe_allow_html=True)
        with st.expander("Confidence and limits (full note)"):
            st.markdown(f"<div class='pp-read pp-cap'>{esc(note)}</div>", unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# Section 5: more detail
# --------------------------------------------------------------------------- #
FRAME_NAMES = {"economic": "Economic", "housing": "Housing", "local_control": "Local control",
               "neighborhood": "Neighborhood", "fairness": "Fairness"}
DIM_NAMES = {"frame": "Angle", "messenger": "Who says it", "evidence": "Type of evidence", "ask": "What we ask for"}


def heatmap(an: dict) -> None:
    fbs = an.get("frame_by_segment") or {}
    rows = [{"Angle": FRAME_NAMES.get(f, f), "Group": ui.seg_label(s), "shift": v}
            for f, d in fbs.items() for s, v in d.items() if s != "all" and isinstance(v, (int, float))]
    if not rows:
        st.markdown("No frame-by-segment data for this run.")
        return
    df = pd.DataFrame(rows)
    order = [ui.seg_label(s) for s in ui.SEGMENT_ORDER if ui.seg_label(s) in set(df["Group"])]
    base = alt.Chart(df).encode(x=alt.X("Group:N", sort=order, title=None, axis=alt.Axis(labelAngle=-30)),
                                y=alt.Y("Angle:N", title=None))
    rect = base.mark_rect().encode(color=alt.Color("shift:Q", title="Shift (pts)",
                                                   scale=alt.Scale(scheme="tealblues")))
    txt = base.mark_text(fontSize=11).encode(text=alt.Text("shift:Q", format="+.1f"),
                                             color=alt.condition(alt.datum.shift > 0.4, alt.value("white"),
                                                                 alt.value("#222")))
    st.altair_chart((rect + txt).properties(height=230), width="stretch")
    cap("Average shift vs the neutral message for each angle, by group (synthetic respondents, points on a 1-5 scale).")


def detail_section(item_id: str, run: dict, cls: str = "pp-sec") -> None:
    st.markdown(f"<div class='{cls}'>More detail</div>", unsafe_allow_html=True)
    an = run.get("analysis") or {}
    with st.expander("Which ingredients work"):
        ing = an.get("ingredient_effects") or {}
        if not ing:
            st.markdown("No ingredient breakdown for this run.")
        cols = st.columns(max(1, len(ing)))
        for col, (dim, vals) in zip(cols, ing.items()):
            col.markdown(f"**{DIM_NAMES.get(dim, dim)}**")
            df = pd.DataFrame({"Option": [FRAME_NAMES.get(k, str(k).replace("_", " ")) for k in vals],
                               "Shift (pts)": [round(float(v), 2) for v in vals.values()]}).sort_values(
                "Shift (pts)", ascending=False)
            col.dataframe(df, hide_index=True, width="stretch")
        cap("Average shift vs the neutral message across all messages that use each ingredient (synthetic).")
    with st.expander("Support by segment"):
        heatmap(an)
    with st.expander("What people object to"):
        objs = an.get("top_objections") or []
        if not objs:
            st.markdown("No objections were coded for this run.")
        for o in objs[:3]:
            st.markdown(f"**{o.get('theme', '')}** · {float(o.get('share', 0)):.0%} share of objections")
            for ex in (o.get("examples") or [])[:2]:
                cap(f"\"{ex}\"")
        cap("Objections are reported as measured, including where they cut against the company's position "
            "(synthetic respondents).")
    with st.expander("All tested messages"):
        rows = ui.all_tested_rows(run)
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.markdown("No tested messages in this run.")
    with st.expander("Triage scores and budget"):
        triage_detail()
    with st.expander("Alert draft and deck"):
        b = run.get("brief") or {}
        if b.get("alert_text"):
            st.code(b["alert_text"], language=None, wrap_lines=True)
        else:
            st.markdown("No alert text for this run.")
        dp = b.get("deck_path")
        if dp and Path(dp).exists():
            st.download_button("Download deck (.pptx)", Path(dp).read_bytes(), file_name=Path(dp).name,
                               key="dl_deck")
        else:
            cap(f"Deck status: {b.get('deck_status', 'not generated')}. No .pptx file is available for this run.")
            md = RESULTS / f"deck_{item_id}.md"
            if md.exists():
                st.download_button("Download deck outline (Markdown)", md.read_bytes(), file_name=md.name,
                                   key="dl_deck_md")
    with st.expander("Agent log"):
        ev = run.get("events") or []
        st.markdown(log_text(ev) if ev else "No agent log saved for this run.")


def triage_detail() -> None:
    ss = st.session_state
    tri = ss.get("triage") or {}
    allocs = tri.get("allocations", [])
    bud = tri.get("budget", {}) or {}
    c1, c2, c3 = st.columns(3)
    c1.metric("Allocated by Claude", money(bud.get("allocated", sum(a.get("approved_usdc", 0) or 0 for a in allocs))))
    c2.metric("Available", money(bud.get("available", 0)))
    c3.metric("Remaining", money(bud.get("remaining", 0)))
    label = None
    if agent is not None:
        try:
            label = agent.budget_label()
        except Exception:  # noqa: BLE001
            label = None
    cap("Budget source: " + (label or ("test wallet, no real money" if is_mock() else "real wallet")))
    if tri.get("summary"):
        st.markdown(tri["summary"])
    rows = []
    for a in allocs:
        s = a.get("scores", {})
        rows.append({"City": a.get("city"), "Outcome": OUTCOME_LABEL.get(a.get("outcome"), a.get("outcome")),
                     "Approved (USDC)": a.get("approved_usdc", 0.0), "Impact": g(s, "impact", "score"),
                     "Urgency": g(s, "urgency", "score"), "Uncertainty": g(s, "uncertainty", "score")})
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    for a in allocs:
        st.markdown(f"**{a.get('city')}** · {OUTCOME_LABEL.get(a.get('outcome'), '')}")
        if a.get("decision_at_stake"):
            cap("Decision at stake: " + a["decision_at_stake"])
        for k in ("impact", "urgency", "uncertainty"):
            sc = g(a, "scores", k, default={})
            if sc:
                cap(f"{k.title()} {sc.get('score', '?')}/5: {sc.get('evidence', '')}")
        trg = a.get("recheck_trigger")
        if trg:
            cap("Re-check trigger: " + str(trg.get("text", "")))


# --------------------------------------------------------------------------- #
# Sidebar: demo controls
# --------------------------------------------------------------------------- #
def _do_reset() -> None:
    ss = st.session_state
    fn = getattr(agent, "reset_demo", None) if agent else None
    msg = "Reset."
    if fn is not None:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            msg = f"Demo reset partly failed ({type(e).__name__}); session cleared."
    else:
        msg = "Session cleared (agent.reset_demo is not available)."
    for k in ("triage", "feed", "runs", "fired", "notices", "triage_source", "city", "auto_run", "risk",
              "show_prev", "hidden_prev", "view"):
        ss.pop(k, None)
    ss["reset_msg"] = msg


def prepare_demo() -> None:
    """Reset, move to the morning Austin flips to Critical, and finish its investigation offline,
    so the demo opens on a portfolio with a researched high-risk market (mock mode, $0)."""
    ss = st.session_state
    try:
        with st.spinner("Resetting, advancing one day, running the Austin investigation..."):
            _do_reset()
            ss.pop("reset_msg", None)
            out = agent.advance_time(1)
            ss["triage"], ss["triage_source"] = out["triage"], "agent"
            for a in agent.list_alerts():
                if a.get("status") == "auto_investigate":
                    agent.update_alert(a["id"], status="investigating")
                    agent.run_city(a["item_id"], triage=out["triage"])
            ss["feed"] = agent.list_feed()
            ss["view"] = "portfolio"
            ss["reset_msg"] = "Ready: Austin is Critical and already investigated."
        st.rerun()
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ in ("RerunException", "StopException"):
            raise
        st.warning(f"Could not prepare the demo ({type(e).__name__}: {str(e)[:120]}).")


def sidebar(run: dict | None) -> None:
    ss = st.session_state
    with st.sidebar:
        st.markdown("### Controls")
        st.button("Reset demo", on_click=_do_reset, key="reset_btn")
        if V2_UI and agent is not None and hasattr(agent, "advance_time") and is_mock():
            if st.button("Pre-run Austin", key="prep_btn", type="primary"):
                prepare_demo()
        if ss.get("reset_msg"):
            st.success(ss.pop("reset_msg"))
        if V2_UI and agent is not None and hasattr(agent, "advance_time"):
            try:
                st.markdown(f"<div class='pp-date'>{esc(pretty_date(agent.current_as_of()))}</div>"
                            "<div class='pp-cap'>agent clock</div>", unsafe_allow_html=True)
            except Exception:  # noqa: BLE001
                pass
            if st.button("Advance 1 day", key="advance_day_btn", type="primary"):
                advance_day()
            hidden = ss.get("hidden_prev") or {}
            if hidden:
                if st.button("Show results saved before the reset", key="show_prev_btn"):
                    ss.setdefault("show_prev", set()).update(hidden)
                    ss["runs"] = {}
                    st.rerun()
            st.markdown("---")
        if st.button("Simulate time passing", key="advance_btn"):
            if agent is None or not hasattr(agent, "apply_later_events"):
                st.warning("Time simulation is not available without the agent (sample data mode).")
            else:
                try:
                    out = agent.apply_later_events()
                    ss["fired"] = list(out.get("fired", []))
                    ss["feed"] = agent.list_feed()
                    st.rerun()
                except Exception as e:  # noqa: BLE001
                    if type(e).__name__ in ("RerunException", "StopException"):
                        raise
                    st.warning(f"Could not advance time ({type(e).__name__}).")
        if st.button("Run triage again", key="triage_btn"):
            if agent is None:
                st.warning("Agent not available: showing the sample triage.")
            else:
                try:
                    with st.spinner("Triaging..."):
                        ss["triage"] = agent.run_triage()
                    ss["triage_source"] = "agent"
                    ss["feed"] = agent.list_feed()
                    st.rerun()
                except Exception as e:  # noqa: BLE001
                    if type(e).__name__ in ("RerunException", "StopException"):
                        raise
                    st.warning(f"Triage failed ({type(e).__name__}).")
        st.markdown("---")
        st.markdown("**Spend**")
        bud = (ss.get("triage") or {}).get("budget", {}) or {}
        cap(f"Real USDC spent so far: {money(current_spend())} of {money(CEILING)} ceiling.")
        cap(f"Mode: {'mock (virtual wallet)' if is_mock() else 'LIVE PAID'}. Triage budget remaining: "
            f"{money(bud.get('remaining', 0))}.")
        if run:
            cap(f"This city's run: spent {money(run.get('spend_usdc'))}, planned if real {money(run.get('spend_planned_usdc'))}.")



# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    init_state()
    ss = st.session_state
    if live_enabled() and ss.get("mode") == ui_live.LIVE:
        live_top_bar()
        live_sidebar()
        live_page()
        return
    item_id = ss.get("city")
    run = get_run(item_id)
    sidebar(run)
    top_bar(run)
    for n in ss.pop("notices", []) or []:
        st.warning(n)

    auto = _pending_auto_run() if V2_UI else None
    if auto:
        ss["city"] = item_id = auto
        ss["view"] = "market"
        run = get_run(item_id)
    if V2_UI and agent is not None and hasattr(agent, "portfolio_risk"):
        # Scenario: portfolio (map, alerts, markets by risk) or one market's page.
        if ss.get("view") == "market" and item_id:
            market_page(item_id, auto=bool(auto))
        else:
            risk_overview()
        return
    if V2_UI:
        risk_overview()
        st.markdown("<div style='height:.8rem'></div>", unsafe_allow_html=True)
    go = alert_hero(item_id, run) if item_id else False
    go = go or bool(auto)
    if not V2_UI or agent is None:
        portfolio_strip()

    if go:
        stream_run(item_id)  # reruns the page when done
        run = get_run(item_id)

    monitoring = alloc_for(item_id).get("outcome") == "keep_monitoring"
    has_answer = bool(run) and bool(run.get("analysis"))
    if run and not go and (has_answer or not monitoring):
        finished_agent_card(run)
    if has_answer:
        answer_section(item_id, run)
        if V2_UI:
            constituency_section(item_id, run)
            entrypoints_section(item_id, run)
        trust_section(item_id, run)
        detail_section(item_id, run)
    elif monitoring:
        st.markdown("<div class='pp-sec'>Nothing to decide yet</div>", unsafe_allow_html=True)
        st.markdown("<div class='pp-read'>Claude chose to keep watching this city rather than spend research "
                    "budget. Open See why above for the reasoning and the trigger that will bring it back.</div>",
                    unsafe_allow_html=True)
        with st.expander("Triage scores and budget"):
            triage_detail()
    else:
        city = item_for(item_id).get("city", "this city")
        st.info(f"No results yet for {city}. Press Run research to run the agent."
                if not go else "Running...")
        if run and g(run, "error", "step"):
            st.warning(f"The last run stopped at the {run['error']['step']} step.")


main()
