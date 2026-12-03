"""Brief: alert text + .pptx deck + dashboard payload.

Alert text: in LLM mock mode it is a deterministic template built from the actual results (so it
always matches the numbers shown); in real mode Claude (MODEL_CHEAP) writes it from the same facts.
"""
from __future__ import annotations

import re
from pathlib import Path

import config
import llm
from contracts import BriefResult, Emit, make_event

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"

SYNTH_NOTE = ("Findings come from synthetic respondents (simulations). Compare options relatively; "
              "do not read them as exact support percentages. Real-person validation has not been run.")


DECK_LIMITS = ("Limits to state on a slide: the synthetic panel invented some dimensions and assumes independence "
               "between demographics (marginals matched, correlation not modelled); renter/owner tenure is not "
               "grounded in real tenure shares; every respondent answers all messages in a fixed order, so position "
               "and carryover effects are possible; the panel is uncalibrated; differences below the noise floor "
               "are not reported; real-respondent validation has not been run.")

_ABS_PCT = re.compile(r"\d+(\.\d+)?\s*(%|percent\b)", re.I)


def _fmt_lift(x) -> str:
    try:
        return f"{float(x):+.2f}"
    except (TypeError, ValueError):
        return "n/a"


def _facts(run: dict) -> dict:
    wi = run.get("watch_item") or {}
    alloc = run.get("allocation") or {}
    an = run.get("analysis") or {}
    imp = run.get("improve") or {}
    fins = an.get("finalists") or []
    objs = an.get("top_objections") or []
    rec = imp.get("recommendation") or {}
    return {
        "city": run.get("city"),
        "title": (wi.get("proposal") or {}).get("title"),
        "vote_date": (wi.get("proposal") or {}).get("vote_date"),
        "days_to_vote": wi.get("days_to_vote"),
        "outcome": alloc.get("outcome"),
        "decision_at_stake": alloc.get("decision_at_stake"),
        "justification": alloc.get("justification"),
        "finalists": fins[:3],
        "objections": objs[:3],
        "recommendation": rec,
        "noise_floor": an.get("noise_floor"),
        "recheck": (alloc.get("recheck_trigger") or {}).get("text"),
        "spend": run.get("spend_usdc", 0.0),
    }


def _template_alert(f: dict) -> str:
    city, title = f["city"], f["title"]
    when = (f"vote in {f['days_to_vote']} days" if f.get("days_to_vote") is not None
            else "no vote scheduled")
    if f["outcome"] == "keep_monitoring":
        lines = [f"MONITORING: {city}: {title} ({when}).",
                 f"No research spend: {f.get('justification') or 'low priority for now'}"]
        if f.get("recheck"):
            lines.append(f"Re-check trigger: {f['recheck']}")
        return "\n".join(lines)
    lines = [f"ALERT: {city}: {title} ({when}).",
             f"What you can still do: {f.get('decision_at_stake') or 'decide on position and messaging'}."]
    if f["finalists"]:
        top = f["finalists"][0]
        lines.append(f"Strongest message (synthetic test, relative lift vs neutral control "
                     f"{_fmt_lift(top.get('lift_overall'))}): \"{top.get('text', '')}\"")
        if top.get("worst_segment"):
            lines.append(f"Weakest segment for it: {top['worst_segment']} "
                         f"({_fmt_lift(top.get('worst_segment_lift'))}).")
    if f["objections"]:
        lines.append("Top objections: " + "; ".join(o.get("theme", "?") for o in f["objections"]) + ".")
    rec = f["recommendation"]
    if rec.get("text"):
        lines.append(f"Recommendation: {rec['text']}")
    if rec.get("tradeoff"):
        lines.append(f"Trade-off: {rec['tradeoff']}")
    return "\n".join(lines)


def _deck_context(f: dict, run: dict) -> str:
    an = run.get("analysis") or {}
    parts = [f"{f['city']}: {f['title']} ({f.get('vote_date')})",
             SYNTH_NOTE,
             f"Noise floor (differences below this are not reported): {f.get('noise_floor')}"]
    for i, fin in enumerate(f["finalists"], 1):
        parts.append(f"Finalist {i}: \"{fin.get('text')}\" | lift {_fmt_lift(fin.get('lift_overall'))} | "
                     f"worst segment {fin.get('worst_segment')} {_fmt_lift(fin.get('worst_segment_lift'))} | {fin.get('why', '')}")
    for o in f["objections"]:
        parts.append(f"Objection: {o.get('theme')} (share of coded objections {o.get('share')}) e.g. {', '.join(o.get('examples', [])[:2])}")
    rec = f["recommendation"]
    if rec:
        parts.append(f"Recommendation: {rec.get('text')} Trade-off: {rec.get('tradeoff')}")
    parts.append(f"Confidence: {an.get('confidence_note', '')}")
    parts.append(DECK_LIMITS)
    return "\n".join(parts)


def run_brief(run: dict, emit: Emit) -> BriefResult:
    """`run` is the partially built CityRun (watch_item, allocation, research, analysis, improve...)."""
    f = _facts(run)
    emit(make_event("brief", "progress", f"Writing the brief for {f['city']}"))

    if config.llm_mock():
        alert = _template_alert(f)
    else:
        alert = llm.call_text(
            "brief_alert",
            "You write a concise, plain-spoken alert for a corporate local-policy lead. Use only the facts "
            "given. Mention that results are from synthetic respondents and relative. No hype. "
            "Never state absolute support percentages (no '%' figures); use relative lift only.",
            str(f), key=run.get("item_id"))
        if _ABS_PCT.search(alert or ""):
            emit(make_event("brief", "warning", "Claude's alert contained absolute percentages; "
                            "replaced with the deterministic template."))
            alert = _template_alert(f)
    if SYNTH_NOTE not in alert:   # always, in any mode
        alert = alert.rstrip() + "\n" + SYNTH_NOTE

    deck = {"path": None, "status": "skipped", "spend_usdc": 0.0}
    # Deck only for research_now cities: its $0.25 is reserved in that allocation (light runs have no deck budget).
    if f["outcome"] == "research_now" and run.get("analysis"):
        try:
            import flashpoint_ops
            RESULTS.mkdir(exist_ok=True)
            deck = flashpoint_ops.make_deck(
                title=f"{f['city']}: {f['title']}: Policy Pulse brief",
                data_context=_deck_context(f, run),
                instructions=("Title, situation, what we tested, strongest messages, objections, "
                              "amendment trade-off, recommendation, confidence and limits. Label all "
                              "results synthetic and relative."),
                out_path=str(RESULTS / f"deck_{run.get('item_id')}.pptx"),
                max_slides=10, emit=emit)
        except Exception as e:  # noqa: BLE001 - the brief must survive a deck failure
            emit(make_event("brief", "warning", f"Deck not generated: {type(e).__name__}: {e}"))

    dashboard = {
        "headline": alert.splitlines()[0] if alert else "",
        "outcome": f["outcome"],
        "finalists": f["finalists"],
        "objections": f["objections"],
        "recommendation": f["recommendation"],
        "spend_usdc": f["spend"],
        "synthetic_note": SYNTH_NOTE,
    }
    res: BriefResult = {"alert_text": alert, "deck_path": deck.get("path"),
                        "deck_status": deck.get("status", "skipped"),
                        "deck_spend_usdc": deck.get("spend_usdc", 0.0),
                        "dashboard": dashboard, "synthetic": True}
    emit(make_event("brief", "result", f"Brief ready (deck: {res['deck_status']})"))
    return res
