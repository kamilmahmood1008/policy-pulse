"""TRIAGE step: portfolio allocation of the research budget across feed items.

One Claude call sees every item, the company profile and the remaining budget. Code then
ENFORCES the rules (caps, budget fit, valid triggers, score ranges); if the output is
unusable, a deterministic heuristic is used instead."""
from __future__ import annotations

import json
from pathlib import Path

import config
import llm
from contracts import Allocation, Emit, TriageResult, WatchResult, make_event

ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = ROOT / "company_profile.json"
OUTCOMES = ("research_now", "light_research", "keep_monitoring")
NEEDS_VALUE = {"vote_within_days", "social_volume_multiple", "news_count"}
DIMS = ("impact", "urgency", "uncertainty")
MIN_RESEARCH_NOW = round(config.ROUND_COST + config.DECK_COST, 2)   # at least one round + the deck


def _commit(a: dict) -> float:
    """Money a funded allocation will consume. research_now = rounds + DECK_COST (all-in, already in
    approved_usdc); light research has no deck (the brief skips the deck for light runs)."""
    if a["outcome"] == "research_now":
        return max(a["approved_usdc"], MIN_RESEARCH_NOW)
    return a["approved_usdc"]


# ------------------------------------------------------------------ validation
def _valid_condition(c) -> bool:
    if not isinstance(c, dict) or c.get("type") not in config.TRIGGER_TYPES:
        return False
    if c["type"] in NEEDS_VALUE:
        return isinstance(c.get("value"), (int, float)) and not isinstance(c.get("value"), bool)
    return True


def _default_trigger(item: dict) -> dict:
    """Sensible re-check trigger for an item (used by the heuristic and by budget downgrades)."""
    d = item.get("days_to_vote")
    if d is None:
        return {"text": "Re-evaluate when draft ordinance text is published.",
                "condition": {"type": "draft_text_published"}}
    if d <= 14:
        return {"text": "Re-evaluate if social mentions reach 3x baseline (mobilization).",
                "condition": {"type": "social_volume_multiple", "value": 3.0}}
    return {"text": "Re-evaluate when the vote is within 14 days.",
            "condition": {"type": "vote_within_days", "value": 14}}


def _clean_scores(raw) -> dict:
    out = {}
    for dim in DIMS:
        s = (raw or {}).get(dim)
        if not isinstance(s, dict) or "score" not in s:
            raise ValueError(f"missing score {dim}")
        out[dim] = {"score": max(1, min(5, int(round(float(s["score"]))))),
                    "evidence": str(s.get("evidence", ""))}
    return out


def _clean_allocation(a: dict, item: dict) -> Allocation:
    if a.get("outcome") not in OUTCOMES:
        raise ValueError(f"bad outcome {a.get('outcome')}")
    out: Allocation = {
        "item_id": item["id"], "city": item["city"], "scores": _clean_scores(a.get("scores")),
        "decision_at_stake": str(a.get("decision_at_stake", "")),
        "outcome": a["outcome"], "approved_usdc": float(a.get("approved_usdc") or 0),
        "justification": str(a.get("justification", "")),
        "feasibility": str(a.get("feasibility", "")), "recheck_trigger": a.get("recheck_trigger"),
    }
    _normalize_money(out, item)
    return out


def _normalize_money(a: Allocation, item: dict) -> None:
    """Make approved_usdc and recheck_trigger consistent with the outcome and caps."""
    if a["outcome"] == "keep_monitoring":
        a["approved_usdc"] = 0.0
        trig = a.get("recheck_trigger")
        if not (isinstance(trig, dict) and trig.get("text") and _valid_condition(trig.get("condition"))):
            a["recheck_trigger"] = _default_trigger(item)
    elif a["outcome"] == "light_research":
        amt = a["approved_usdc"]
        a["approved_usdc"] = round(min(amt, config.LIGHT_RESEARCH_BUDGET) if amt > 0
                                   else config.LIGHT_RESEARCH_BUDGET, 2)
        a["recheck_trigger"] = None
    else:
        # research_now approved_usdc is ALL-IN: screen + refine + amendment retest rounds AND the deck.
        amt = a["approved_usdc"]
        a["approved_usdc"] = round(min(max(amt, MIN_RESEARCH_NOW), config.PER_CITY_CAP) if amt > 0
                                   else config.PER_CITY_CAP, 2)
        a["recheck_trigger"] = None


def _budget_trigger(item: dict) -> dict:
    t = _default_trigger(item)
    t["text"] = t["text"].rstrip(".") + ", or when budget is replenished."
    return t


def _fit_budget(allocs: list[Allocation], items: dict, budget: float) -> list[str]:
    """Downgrade lowest-ranked funded items until the sum fits (research_now counts rounds + DECK_COST).
    Returns notes on what changed."""
    notes = []
    while round(sum(_commit(a) for a in allocs), 2) > round(budget, 2):
        funded = [a for a in allocs if a["approved_usdc"] > 0]
        a = funded[-1]  # lowest ranked
        others = sum(_commit(x) for x in allocs if x is not a)
        if a["outcome"] == "research_now" and others + config.LIGHT_RESEARCH_BUDGET <= budget + 1e-9:
            a["outcome"], a["approved_usdc"] = "light_research", config.LIGHT_RESEARCH_BUDGET
            notes.append(f"{a['city']} downgraded to light research to fit the budget")
        else:
            a["outcome"], a["approved_usdc"] = "keep_monitoring", 0.0
            a["recheck_trigger"] = _budget_trigger(items[a["item_id"]])
            notes.append(f"{a['city']} moved to keep monitoring to fit the budget")
        a["justification"] += f" [Budget fit: {notes[-1]}.]"
    return notes


# ------------------------------------------------------------------ heuristic fallback
def _heuristic_scores(item: dict, profile: dict) -> tuple[dict, str]:
    listings = profile.get("cities", {}).get(item["city"], {}).get("listings", 0)
    d = item.get("days_to_vote")
    sig = item.get("signals", {})
    impact = 5 if listings >= 2000 else 3 if listings >= 1000 else 2 if listings >= 30 else 1
    urgency = 1 if d is None else 5 if d <= 7 else 4 if d <= 14 else 2
    unc = 5 if d is None else 4 if sig.get("news", {}).get("count", 0) >= 10 else 3 if listings >= 1000 else 2
    ev = {
        "impact": f"{listings} Hosthaven listings in {item['city']}.",
        "urgency": "No vote date." if d is None else f"Vote in {d} days.",
        "uncertainty": f"{sig.get('news', {}).get('count', 0)} news stories; social "
                       f"{sig.get('social', {}).get('volume_multiple', 1.0)}x.",
    }
    scores = {k: {"score": s, "evidence": ev[k]}
              for k, s in (("impact", impact), ("urgency", urgency), ("uncertainty", unc))}
    return scores, f"{listings} listings"


def _heuristic_triage(items: list[dict], profile: dict, remaining_budget: float) -> list[Allocation]:
    """Deterministic fallback: spend on big exposure with an open, reachable decision."""
    allocs: list[Allocation] = []
    for item in items:
        scores, fp = _heuristic_scores(item, profile)
        imp, d = scores["impact"]["score"], item.get("days_to_vote")
        if imp >= 4 and d is not None and d >= 2:
            outcome, usd = "research_now", config.PER_CITY_CAP
        elif imp >= 3 and d is not None and d >= 7:
            outcome, usd = "light_research", config.LIGHT_RESEARCH_BUDGET
        else:
            outcome, usd = "keep_monitoring", 0.0
        a: Allocation = {
            "item_id": item["id"], "city": item["city"], "scores": scores,
            "decision_at_stake": "Heuristic: whether research could change a decision before the vote.",
            "outcome": outcome, "approved_usdc": usd,
            "justification": f"Heuristic fallback: {fp}, "
                             + ("no vote date." if d is None else f"vote in {d} days."),
            "feasibility": "Not assessed (heuristic fallback).",
            "recheck_trigger": _default_trigger(item) if outcome == "keep_monitoring" else None,
        }
        allocs.append(a)
    allocs.sort(key=lambda a: -(a["scores"]["impact"]["score"] * 2 + a["scores"]["urgency"]["score"]))
    return allocs


# ------------------------------------------------------------------ main
def _build(raw: dict, items: list[dict], profile: dict, budget: float) -> tuple[list[Allocation], list[str]]:
    by_id = {i["id"]: i for i in items}
    raw_list = raw.get("allocations") if isinstance(raw, dict) else None
    if not isinstance(raw_list, list) or not raw_list:
        raise ValueError("no allocations")
    allocs, seen = [], set()
    for a in raw_list:
        if isinstance(a, dict) and a.get("item_id") in by_id and a["item_id"] not in seen:
            allocs.append(_clean_allocation(a, by_id[a["item_id"]]))
            seen.add(a["item_id"])
    if not allocs:
        raise ValueError("no allocation matched a feed item")
    missing = [i for i in items if i["id"] not in seen]
    if missing:  # Claude skipped an item: fill from the heuristic, ranked last
        allocs += [m for m in _heuristic_triage(missing, profile, budget)]
    notes = _fit_budget(allocs, by_id, budget)
    return allocs, notes


# ------------------------------------------------------------------ risk-driven triage (code-built)
def _trigger_for(item: dict) -> dict:
    stage = (item.get("proposal") or {}).get("stage")
    if item.get("days_to_vote") is None and stage in ("drafted", "hearing_scheduled"):
        return {"text": "Re-evaluate as soon as it is placed on an agenda with a vote date.",
                "condition": {"type": "vote_date_set"}}
    return _default_trigger(item)


def _risk_triage(items: list[dict], risk_by_id: dict, budget: float) -> list[Allocation]:
    """Mock-mode triage once the simulated clock has moved away from the canned scenario: the risk
    index is the single source for severity and urgency; this only decides what to fund."""
    allocs: list[Allocation] = []
    for item in items:
        r = risk_by_id[item["id"]]
        f, d, tier = r["factors"], item.get("days_to_vote"), r["tier"]
        stakes = f["severity"] * f["exposure"]
        impact = max(1, min(5, int(round(1 + stakes * 5))))
        urgency = max(1, min(5, int(round(1 + 4 * f["timing"]))))
        unc = 4 if d is None else (4 if f["momentum"] >= 0.4 else 3)
        drv = "; ".join(x.rsplit(" (+", 1)[0] for x in r["drivers"][:3])
        if tier == "Critical" and (d is None or d >= 1):
            outcome, usd = "research_now", config.PER_CITY_CAP
            why = ("The decision (which message and which compromise amendment to bring) is still open and a "
                   "synthetic panel round finishes in minutes, so I am approving the full per-city budget "
                   f"(${config.PER_CITY_CAP:.2f}: three survey rounds plus the deck).")
        elif tier == "High" and (d is None or d >= 2):
            outcome, usd = "light_research", config.LIGHT_RESEARCH_BUDGET
            why = "Worth one small survey round to learn which argument lands before committing more."
        else:
            outcome, usd = "keep_monitoring", 0.0
            why = "Not worth research spend yet; a re-check trigger will bring it back."
        a: Allocation = {
            "item_id": item["id"], "city": item["city"],
            "scores": {"impact": {"score": impact, "evidence": r["drivers"][0].rsplit(" (+", 1)[0] + "."},
                       "urgency": {"score": urgency, "evidence": ("No vote date." if d is None else f"Vote in {d} days.")
                                   + f" Stage: {(item.get('proposal') or {}).get('stage', 'unknown')}."},
                       "uncertainty": {"score": unc, "evidence": "Signals show attention, not opinion; how residents "
                                       "respond to our arguments is unknown."}},
            "decision_at_stake": "Which message and which compromise amendment to bring before the vote, "
                                 "or whether to stay out.",
            "outcome": outcome, "approved_usdc": usd,
            "justification": f"Risk index {r['score']} ({tier}): {drv}. {why}",
            "feasibility": ("Yes: a synthetic round finishes in minutes." if d is None or d >= 1
                            else "No: the vote is today or past."),
            "recheck_trigger": _trigger_for(item) if outcome == "keep_monitoring" else None,
        }
        _normalize_money(a, item)
        allocs.append(a)
    allocs.sort(key=lambda a: -risk_by_id[a["item_id"]]["score"])
    return allocs


def run_triage(watch: WatchResult, remaining_budget: float, emit: Emit, profile_path=None,
               wallet: str = "", risk: list[dict] | None = None) -> TriageResult:
    items = watch["items"]
    profile = json.loads(Path(profile_path or PROFILE_PATH).read_text())
    if risk is None:
        from steps.risk import score_portfolio
        risk = score_portfolio(items, watch.get("as_of") or "", include_watchlist=False, profile_path=profile_path)
    risk_by_id = {r["item_id"]: r for r in risk}
    if config.llm_mock() and watch.get("scenario", "canonical") != "canonical" \
            and all(i["id"] in risk_by_id for i in items):
        return _finish_risk_triage(items, risk_by_id, remaining_budget, emit, wallet)
    emit(make_event("triage", "progress",
                    f"Triage: weighing {len(items)} proposals against ${remaining_budget:.2f} remaining budget"
                    + (f" ({wallet})." if wallet else ".")))
    user = json.dumps({"as_of": watch.get("as_of"), "remaining_budget_usdc": remaining_budget, "wallet": wallet or "unspecified",
                       "per_city_cap_usdc": config.PER_CITY_CAP, "deck_cost_usdc": config.DECK_COST,
                       "round_cost_usdc": config.ROUND_COST,
                       "light_research_budget_usdc": config.LIGHT_RESEARCH_BUDGET,
                       "trigger_types": list(config.TRIGGER_TYPES),
                       "company_profile": profile, "items": items,
                       "risk_index": {k: {"score": v["score"], "tier": v["tier"], "drivers": v["drivers"]}
                                      for k, v in risk_by_id.items()}}, indent=2)
    source = "claude"
    try:
        raw = llm.call_json("triage", llm.load_prompt("triage"), user, model=config.MODEL_MAIN,
                            max_tokens=4000)
        allocs, notes = _build(raw, items, profile, remaining_budget)
        summary = str(raw.get("summary", ""))
    except Exception as e:  # noqa: BLE001 - fall back rather than break the demo
        emit(make_event("triage", "warning",
                        f"Claude's triage output was unusable ({type(e).__name__}); using heuristic fallback."))
        source = "heuristic"
        allocs = _heuristic_triage(items, profile, remaining_budget)
        notes = _fit_budget(allocs, {i["id"]: i for i in items}, remaining_budget)
        summary = "Heuristic fallback allocation (Claude output was invalid)."

    for n in notes:
        emit(make_event("triage", "warning", n))
    for a in allocs:
        first = (a["justification"].split(". ")[0]).rstrip(".")
        verb = {"research_now": f"to run full research (${a['approved_usdc']:.2f})",
                "light_research": f"to run light research (${a['approved_usdc']:.2f})",
                "keep_monitoring": "to keep monitoring ($0.00)"}[a["outcome"]]
        emit(make_event("triage", "decision", f"Claude decided {a['city']}: {verb} because {first}.",
                        {"item_id": a["item_id"], "outcome": a["outcome"],
                         "approved_usdc": a["approved_usdc"], "source": source}))
    allocated = round(sum(_commit(a) for a in allocs), 2)
    budget = {"available": round(remaining_budget, 2), "allocated": allocated,
              "remaining": round(remaining_budget - allocated, 2)}
    if notes:   # the plan was cut to fit: the summary must say so plainly (canned/Claude text may predate the cut)
        funded = [f"{a['city']} {a['outcome'].replace('_', ' ')} (${_commit(a):.2f})" for a in allocs if _commit(a) > 0]
        summary = (f"Budget is the constraint: only ${remaining_budget:.2f} is available"
                   + (f" ({wallet})" if wallet else "") + ", less than the plan needed. "
                   + "; ".join(n[0].upper() + n[1:] for n in notes) + ". "
                   + (f"Funded: {', '.join(funded)}. " if funded else "Nothing is funded. ")
                   + f"Allocated ${allocated:.2f}, ${budget['remaining']:.2f} held in reserve.")
    emit(make_event("triage", "result",
                    f"Allocated ${allocated:.2f} of ${remaining_budget:.2f}; ${budget['remaining']:.2f} held in reserve"
                    + (f" ({wallet})." if wallet else "."),
                    budget))
    return {"allocations": allocs, "budget": budget, "summary": summary}


def _finish_risk_triage(items, risk_by_id, remaining_budget, emit, wallet) -> TriageResult:
    emit(make_event("triage", "progress",
                    f"Triage: weighing {len(items)} proposals by risk index against ${remaining_budget:.2f}"
                    + (f" ({wallet})." if wallet else ".") + " Rule-based (mock): the simulated clock moved past the "
                    "canned scenario."))
    allocs = _risk_triage(items, risk_by_id, remaining_budget)
    notes = _fit_budget(allocs, {i["id"]: i for i in items}, remaining_budget)
    for n in notes:
        emit(make_event("triage", "warning", n))
    for a in allocs:
        verb = {"research_now": f"to run full research (${a['approved_usdc']:.2f})",
                "light_research": f"to run light research (${a['approved_usdc']:.2f})",
                "keep_monitoring": "to keep monitoring ($0.00)"}[a["outcome"]]
        r = risk_by_id[a["item_id"]]
        emit(make_event("triage", "decision",
                        f"Triage decided {a['city']}: {verb} because its risk index is {r['score']} ({r['tier']}).",
                        {"item_id": a["item_id"], "outcome": a["outcome"], "approved_usdc": a["approved_usdc"],
                         "source": "risk_rules"}))
    allocated = round(sum(_commit(a) for a in allocs), 2)
    budget = {"available": round(remaining_budget, 2), "allocated": allocated,
              "remaining": round(remaining_budget - allocated, 2)}
    funded = [f"{a['city']} {a['outcome'].replace('_', ' ')} (${_commit(a):.2f})" for a in allocs if _commit(a) > 0]
    summary = ("Rule-based triage from the risk index (mock mode). "
               + (f"Funded: {', '.join(funded)}. " if funded else "Nothing funded yet; every market is on monitoring. ")
               + (" ".join(n[0].upper() + n[1:] + "." for n in notes) + " " if notes else "")
               + f"Allocated ${allocated:.2f}, ${budget['remaining']:.2f} held in reserve.")
    emit(make_event("triage", "result", f"Allocated ${allocated:.2f} of ${remaining_budget:.2f}; "
                    f"${budget['remaining']:.2f} held in reserve.", budget))
    return {"allocations": allocs, "budget": budget, "summary": summary, "source": "risk_rules"}
