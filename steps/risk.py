"""RISK: a transparent 0-100 "triage index" per market. Fully code-built (no LLM), so mock and real
mode give identical scores. It is a ranking aid with analyst-tunable weights (config.py), NOT a
calibrated probability that the policy passes.

    stakes   = severity(policy type) x exposure(log10 revenue)            -> what we could lose
    pressure = stage + timing (days to vote) + momentum (social/news)     -> how close and how hot
    score    = 100 * (W_STAKES * stakes + W_PRESSURE * pressure)

`components` are the four point contributions (stakes, stage, timing, momentum); they sum to the score.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import config
from contracts import RiskScore
from steps import sources

ROOT = Path(__file__).resolve().parent.parent
MARKETS_PATH = ROOT / "mock_markets.json"
PROFILE_PATH = ROOT / "company_profile.json"
TIER_ORDER = ["Low", "Watch", "High", "Critical"]
COMPONENT_LABELS = {"stakes": "Stakes (severity x exposure)", "stage": "Process stage",
                    "timing": "Time to vote", "momentum": "Momentum (news + social)"}


def _clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def load_markets() -> dict:
    return json.loads(MARKETS_PATH.read_text()) if MARKETS_PATH.exists() else {"coords": {}, "watchlist_items": []}


def tier_for(score: float) -> str:
    for name, thr in config.TIERS:
        if score >= thr:
            return name
    return "Low"


def _next_tier(tier: str) -> tuple[str, int] | None:
    i = TIER_ORDER.index(tier)
    if i == len(TIER_ORDER) - 1:
        return None
    nxt = TIER_ORDER[i + 1]
    return nxt, dict(config.TIERS)[nxt]


def timing_factor(days: int | None) -> float:
    if days is None:
        return 0.10
    if days < 0:
        return 0.0
    for limit, f in ((3, 1.0), (7, 0.90), (14, 0.70), (30, 0.45), (60, 0.25)):
        if days <= limit:
            return f
    return 0.10


def exposure_factor(revenue_usd: float | None) -> float:
    lo, hi = config.EXPOSURE_LOG_RANGE
    if not revenue_usd or revenue_usd <= 0:
        return 0.05
    return round(_clip((math.log10(revenue_usd) - lo) / (hi - lo), 0.05, 1.0), 3)


def momentum_factor(signals: dict) -> float:
    vm = (signals.get("social") or {}).get("volume_multiple") or 1.0
    news = (signals.get("news") or {}).get("count") or 0
    return round(0.6 * _clip((float(vm) - 1.0) / 3.0) + 0.4 * _clip(float(news) / 15.0), 3)


def _days(item: dict, as_of: str) -> int | None:
    from steps.watch import days_to_vote
    d = item.get("days_to_vote")
    return d if d is not None else days_to_vote((item.get("proposal") or {}).get("vote_date"), as_of)


def score_item(item: dict, profile: dict, as_of: str, coords: dict | None = None,
               prev: dict | None = None) -> RiskScore:
    """prev: this market's RiskScore (or {"score", "tier"}) from the previous simulated day, if any."""
    prop = item.get("proposal") or {}
    sig = sources.to_item_signals(sources.collect(item, as_of)) or item.get("signals") or {}
    city_prof = (profile.get("cities") or {}).get(item.get("city"), {})
    days = _days(item, as_of)

    f = {"severity": config.SEVERITY.get(prop.get("type", ""), 0.5),
         "exposure": exposure_factor(city_prof.get("annual_revenue_usd")),
         "stage": config.STAGE.get(prop.get("stage", ""), 0.2),
         "timing": timing_factor(days),
         "momentum": momentum_factor(sig)}
    pw = config.PRESSURE_WEIGHTS
    comp = {"stakes": 100 * config.W_STAKES * f["severity"] * f["exposure"],
            "stage": 100 * config.W_PRESSURE * pw["stage"] * f["stage"],
            "timing": 100 * config.W_PRESSURE * pw["timing"] * f["timing"],
            "momentum": 100 * config.W_PRESSURE * pw["momentum"] * f["momentum"]}
    comp = {k: round(v, 1) for k, v in comp.items()}
    raw = sum(comp.values())
    score = int(round(raw))
    tier = tier_for(score)

    drivers = _drivers(item, f, comp, days, sig, city_prof)
    stakes = f["severity"] * f["exposure"]
    pressure = (pw["stage"] * f["stage"] + pw["timing"] * f["timing"] + pw["momentum"] * f["momentum"])
    label = None
    if pressure >= 0.6 and stakes < 0.3:
        label = "high urgency, low stakes"
    elif stakes >= 0.6 and pressure < 0.35:
        label = "high stakes, early stage"
    why_not = None
    nxt = _next_tier(tier)
    if nxt and nxt[1] - score <= 8:
        biggest_gap = min(("stage", "timing", "momentum"), key=lambda k: f[k])
        gap_txt = {"stage": "it is not on an agenda yet", "timing": "no vote is scheduled soon",
                   "momentum": "news and social activity are still near normal"}[biggest_gap]
        why_not = f"Why not {nxt[0]}: {nxt[1] - score} points short; mainly because {gap_txt}."

    lat, lon = (coords or {}).get(item.get("city"), (None, None))
    out: RiskScore = {
        "item_id": item.get("id"), "city": item.get("city"), "as_of": as_of, "score": score, "tier": tier,
        "delta": (score - int(prev["score"])) if prev and prev.get("score") is not None else None,
        "prev_tier": (prev or {}).get("tier"),
        "components": comp, "factors": f, "drivers": drivers, "label": label, "why_not_next": why_not,
        "investigable": not item.get("watchlist_only", False), "lat": lat, "lon": lon,
        "days_to_vote": days, "title": prop.get("title", ""), "stage": prop.get("stage"),
        "policy_type": prop.get("type"), "simulated": not item.get("live", False),
    }
    return out


def _drivers(item: dict, f: dict, comp: dict, days, sig: dict, city_prof: dict) -> list[str]:
    prop = item.get("proposal") or {}
    txt = {
        "stakes": (f"{prop.get('type', 'policy')} proposal; about {int(city_prof.get('listings', 0)):,} listings "
                   f"(${float(city_prof.get('annual_revenue_usd', 0)) / 1e6:.1f}M revenue) exposed"),
        "stage": {"on_agenda": "on a council agenda", "hearing_scheduled": "hearing scheduled",
                  "drafted": "draft text circulating", "floated": "only floated, no text"}.get(
                      prop.get("stage", ""), "stage unknown"),
        "timing": ("no vote date" if days is None
                   else f"vote was {-days} day{'s' if days != -1 else ''} ago" if days < 0
                   else f"vote in {days} day{'s' if days != 1 else ''}"),
        "momentum": (f"social {float((sig.get('social') or {}).get('volume_multiple') or 1.0):.1f}x normal, "
                     f"{int((sig.get('news') or {}).get('count') or 0)} news stories"),
    }
    order = sorted(comp, key=lambda k: -comp[k])
    return [f"{txt[k]} (+{comp[k]:.0f})" for k in order]


def score_portfolio(items: list[dict], as_of: str, prev_scores: dict | None = None,
                    include_watchlist: bool = True, profile_path=None) -> list[RiskScore]:
    """Score the feed items plus the watchlist-only demo markets. Sorted highest first."""
    profile = json.loads(Path(profile_path or PROFILE_PATH).read_text())
    markets = load_markets()
    coords = {k: tuple(v) for k, v in markets.get("coords", {}).items()}
    all_items = list(items) + (list(markets.get("watchlist_items", [])) if include_watchlist else [])
    prev_scores = prev_scores or {}
    out = [score_item(i, profile, as_of, coords, prev_scores.get(i.get("id"))) for i in all_items]
    out.sort(key=lambda r: -r["score"])
    return out


def tier_rank(tier: str | None) -> int:
    return TIER_ORDER.index(tier) if tier in TIER_ORDER else -1
