"""IMPROVE step: draft 2 compromise amendments aimed at the top objection, re-test them once, and
recommend with an explicit segment trade-off.

Amendments are real policy changes a council could adopt. A truthfulness check (Claude's own flag plus
a local phrase check) refuses any amendment that misdescribes the policy. The retest is one cheap
survey round and only runs if the approved budget covers it; otherwise amendments are returned untested.
Everything is SYNTHETIC; trade-offs are relative lifts vs the neutral control (1-5 support scale).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Callable

import config
import llm
from contracts import Emit, ImproveResult, make_event
from steps.analyze import _score
from steps.redteam import lint_text
from steps.stats import compute_round

STEP = "improve"
RETEST_COST = config.ROUND_COST   # one survey ($0.50) + one panel run ($0.60)
_run_round: Callable[..., dict] | None = None  # test hook: replaces flashpoint_ops.run_survey_round

_OVERCLAIM = re.compile(r"\b(guarantee[sd]?|no impact|will not (affect|change)|zero (jobs|impact)|eliminates? (all|every)|"
                        r"bans? (all|every)|everyone)\b", re.I)
DIM_KEYS = ("frame", "messenger", "evidence", "ask")


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


# --------------------------------------------------------------------------- #
# Truthfulness
# --------------------------------------------------------------------------- #
def check_amendment(a: dict) -> tuple[bool, str]:
    """True if the amendment is a concrete policy change described without overclaiming."""
    if not a.get("text") or not a.get("policy_change"):
        return False, "missing text or a concrete policy_change"
    if a.get("truthful") is False:
        return False, a.get("truth_check") or "Claude flagged it as misdescribing the policy"
    m = _OVERCLAIM.search(a["text"]) or _OVERCLAIM.search(a.get("message_addendum") or "")
    if m:
        return False, f"overclaiming language: '{m.group(0)}'"
    lint = lint_text(a["text"]) + lint_text(a.get("message_addendum") or "")
    if lint:
        return False, f"misstates the policy: {lint[0]}"
    return True, a.get("truth_check", "")


# --------------------------------------------------------------------------- #
# Objections (cheap exact-text clustering; lifts come from steps.stats.compute_round)
# --------------------------------------------------------------------------- #
def _cluster_open_ended(records: list[dict], candidate_ids: list[str], k: int = 3) -> list[dict]:
    """Cheap objection summary: most common 'what bothered you' answers (exact normalized text)."""
    cnt: Counter = Counter()
    ex: dict[str, list[str]] = defaultdict(list)
    cids: dict[str, set] = defaultdict(set)
    total = 0
    for r in records:
        for cid, txt in r.get("open_ended", {}).items():
            if cid in candidate_ids and txt and txt.strip():
                key = txt.strip().lower()
                cnt[key] += 1
                total += 1
                cids[key].add(cid)
                if len(ex[key]) < 2:
                    ex[key].append(txt.strip())
    return [{"theme": ex[t][0], "share": round(c / total, 2), "share_basis": "coded_objections",
             "examples": ex[t], "candidate_ids": sorted(cids[t])}
            for t, c in cnt.most_common(k)]


# --------------------------------------------------------------------------- #
# Retest brief and candidates
# --------------------------------------------------------------------------- #
def build_brief(item: dict, cands: list[dict]) -> str:
    p = item.get("proposal", {})
    lines = [
        f"Survey of residents of {item.get('city')} about this proposal: {p.get('title')}. {p.get('summary')}",
        "Synthetic panel. Randomize message order. Each respondent sees 4 of the messages below plus message c00.",
        "Questions, use these exact labels:",
        "baseline: Before reading anything, how much do you support the proposal? (1-5)",
    ]
    for c in cands:
        lines.append(f"post_{c['id']}: After reading message {c['id']}, how much do you support the proposal? (1-5)")
        lines.append(f"cred_{c['id']}: How credible is message {c['id']}? (1-5)")
        lines.append(f"open_{c['id']}: What, if anything, bothered you about message {c['id']}? (free text)")
    lines += ["concern: What is your biggest concern about this policy? (free text)",
              "d_tenure: Do you rent or own your home? (renter|owner)",
              "d_age: Age band (18-34|35-54|55+)",
              "d_income: Household income (<75k|75-150k|150k+)",
              "Messages:"]
    lines += [f"{c['id']}: {c['text']}" for c in cands]
    return "\n".join(lines)


def _pair_candidates(finalist: dict, fcand: dict, amendments: list[dict], emit: Emit | None = None) -> list[dict]:
    """finalist message + amendment addendum, one per amendment. Pairs that fail the lint are dropped."""
    out = []
    for i, a in enumerate(amendments, 1):
        add = a.get("message_addendum") or f"Item 14 should be amended: {a['policy_change']}."
        bad = lint_text(f"{finalist['text']} {add}")
        if bad:
            if emit:
                emit(make_event(STEP, "warning", f"Dropped pair x0{i}: {bad[0]}"))
            continue
        out.append({"id": f"x0{i}", "kind": "message", "parent_id": finalist["candidate_id"], "anchor": None,
                    "text": f"{finalist['text']} {add}".strip(),
                    "dims": {**fcand.get("dims", {}), "ask": "amend"}, "pairs_amendment": a["id"]})
    return out


def _fmt(d: float) -> str:
    return f"{d:+.2f}"


def _tradeoff(best: dict, base: dict) -> str:
    """Segment-by-segment change of `best` vs the finalist message alone."""
    bs, ms = best["lift_by_segment"], base["lift_by_segment"]
    deltas = {s: bs[s] - ms[s] for s in bs if s in ms}
    if not deltas:
        return "Segment trade-off not available."
    ten = [(s.split("=")[1], deltas[s]) for s in ("tenure=renter", "tenure=owner") if s in deltas]
    head = ", ".join(f"{_fmt(d)} {lbl}s" for lbl, d in ten) if ten else ""
    worst = min(deltas.items(), key=lambda kv: kv[1])
    bestgain = max(deltas.items(), key=lambda kv: kv[1])
    tail = f"largest gain {bestgain[0]} ({_fmt(bestgain[1])})"
    tail += (f", largest loss {worst[0]} ({_fmt(worst[1])})" if worst[1] < 0 else ", no segment lost ground")
    return f"Versus the finalist message alone: {head + '; ' if head else ''}{tail}. Synthetic lift points on a 1-5 scale."


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def _draft(item: dict, research: dict, analysis: dict, objection: dict, finalist: dict | None, emit: Emit) -> dict:
    user = {"proposal": item.get("proposal"), "city": item.get("city"), "target_objection": objection,
            "top_objections": analysis.get("top_objections"), "finalist": finalist,
            "refused_for_dishonesty_earlier": [r.get("text") for r in research.get("refused", [])]}
    import json
    return llm.call_json(STEP, llm.load_prompt("improve"), json.dumps(user, indent=1), model=config.MODEL_MAIN)


def _assign_ids(drafts: list[dict], emit: Emit) -> tuple[list[dict], list[dict]]:
    ok, refused = [], []
    for d in drafts:
        good, why = check_amendment(d)
        if not good:
            refused.append({"text": d.get("text", ""), "reason": why})
            emit(make_event(STEP, "warning", f"Refused an amendment draft: {why}"))
            continue
        if len(ok) == 2:
            break
        ok.append({"id": f"a0{len(ok) + 1}", "kind": "amendment", "text": d["text"], "parent_id": None,
                   "anchor": None, "dims": {"ask": "amend", **{k: v for k, v in d.get("dims", {}).items() if k in DIM_KEYS}},
                   "policy_change": d["policy_change"], "message_addendum": d.get("message_addendum"),
                   "expected_tradeoff": d.get("expected_tradeoff"), "truth_check": why})
    return ok, refused


def planned_spend(research: dict) -> float:
    """Planned (not real) spend so far: mock mode spends $0 but budget gates must behave as in real mode."""
    planned = research.get("spend_planned_usdc")
    if planned is None:
        planned = len(research.get("rounds", [])) * config.ROUND_COST
    return float(planned)


def can_retest(research: dict, allocation: dict) -> tuple[bool, str]:
    """Retest runs iff planned + ROUND_COST + DECK_COST <= approved (research_now only)."""
    if allocation.get("outcome") != "research_now":
        return False, "allocation outcome is not research_now"
    planned, approved = planned_spend(research), float(allocation.get("approved_usdc", 0.0))
    need = planned + RETEST_COST + config.DECK_COST
    if round(need, 2) > round(approved, 2):
        return False, (f"budget: planned ${planned:.2f} + retest ${RETEST_COST:.2f} + deck "
                       f"${config.DECK_COST:.2f} exceeds approved ${approved:.2f}")
    return True, ""


def _panel_context(item: dict, research: dict, emit: Emit) -> tuple[str, str]:
    """Same context/objective as round 1 (segments + cached demographics); plain fallback if unavailable."""
    fallback = (f"{item.get('city')}: {item['proposal']['title']}",
                "Compare support lift for compromise amendments versus the finalist message, by segment.")
    try:
        import flashpoint_ops
        from steps.segments import build_panel_context
        zip_code = config.CITY_ZIP.get(item.get("city"), "")
        demo = flashpoint_ops.get_demographics(zip_code, emit, allow_paid=False) if zip_code else {}
        ctx, obj = build_panel_context(item, research.get("segments_defined") or [], demo or {})
        return ctx, obj + " This round compares compromise amendments with the finalist message."
    except Exception as e:  # noqa: BLE001 - context is best effort; never pay or crash for it
        emit(make_event(STEP, "warning", f"Could not rebuild the round-1 panel context ({type(e).__name__}); using a plain one."))
        return fallback


def run_improve(item: dict, research: dict, analysis: dict, allocation: dict, emit: Emit) -> ImproveResult:
    objs = analysis.get("top_objections") or []
    if not objs:
        emit(make_event(STEP, "warning", "No objections available to target; skipping improve."))
        return {"target_objection": "", "amendments": [], "retest": None, "comparison": [],
                "recommendation": {"text": "No objection data, so no amendments were drafted.", "tradeoff": "",
                                   "recommended_message_id": None, "recommended_amendment_id": None, "tested": False},
                "synthetic": True}
    target = objs[0]
    finalists = analysis.get("finalists") or []
    finalist = finalists[0] if finalists else None
    emit(make_event(STEP, "decision",
                    f"Claude decided to target the objection '{target['theme']}' because it is the largest "
                    f"({target.get('share', 0):.0%} of coded objections) and a policy change, not wording, is the only real answer."))
    draft = _draft(item, research, analysis, target, finalist, emit)
    amendments, refused = _assign_ids(draft.get("amendments", []), emit)
    for a in amendments:
        emit(make_event(STEP, "result", f"Amendment {a['id']}: {a['policy_change']}"))
    result: ImproveResult = {"target_objection": target["theme"], "amendments": amendments, "retest": None,
                             "comparison": [], "synthetic": True, "refused_amendments": refused,
                             "llm_mock": config.llm_mock()}

    can, reason = can_retest(research, allocation)
    if not amendments or finalist is None:
        reason = "no valid amendments or no finalist message to pair them with"
        can = False
    if not can:
        emit(make_event(STEP, "decision", f"Claude decided to skip the amendment retest because {reason}; amendments are untested."))
        result["recommendation"] = _untested_recommendation(amendments, finalist, reason)
        return result

    fcand = next((c for c in research.get("candidates", []) if c["id"] == finalist["candidate_id"]), {})
    control = next((c for c in research.get("candidates", []) if c["id"] == "c00"), None)
    if control is None:
        control = {"id": "c00", "kind": "message", "anchor": "control", "text": item["proposal"]["summary"], "dims": {}}
    pairs = _pair_candidates(finalist, fcand, amendments, emit)
    base_msg = {"id": finalist["candidate_id"], "kind": "message", "text": finalist["text"], "dims": fcand.get("dims", {}),
                "parent_id": fcand.get("parent_id"), "anchor": None}
    cands = [control, base_msg] + amendments + pairs
    brief = build_brief(item, cands)
    runner = _run_round
    if runner is None:
        import flashpoint_ops
        runner = flashpoint_ops.run_survey_round
    context, objective = _panel_context(item, research, emit)
    emit(make_event(STEP, "progress", f"Re-testing {len(cands) - 1} candidates (finalist, amendments, pairs) on the synthetic panel"))
    out = runner(brief=brief, candidates=cands, n=config.PANEL_SIZE, context=context, objective=objective,
                 emit=emit, messages_per_respondent=config.MESSAGES_PER_RESPONDENT)
    nf = analysis.get("noise_floor", 0.05)
    n_rounds = len(research.get("rounds", [])) + 1
    rnd = compute_round(out["records"], cands, n_rounds, noise_floor=nf)
    if not out["records"]:
        emit(make_event(STEP, "warning", "Retest returned no usable respondents; amendments are untested."))
    rnd["objections"] = _cluster_open_ended(out["records"], [c["id"] for c in cands])
    rnd.update({"spend_usdc": out.get("spend_usdc", 0.0), "spend_planned_usdc": RETEST_COST,
                "survey_id": out.get("survey_id"), "synthetic": True})
    result["retest"] = rnd
    text_of = {c["id"]: c["text"] for c in cands}
    result["comparison"] = [{"candidate_id": cid, "text": text_of[cid], "lift_overall": r["lift_overall"],
                             "lift_by_segment": r["lift_by_segment"]}
                            for cid, r in rnd["results"].items() if r.get("n")]
    result["recommendation"] = _recommend(rnd, finalist, amendments, pairs, nf, emit)
    return result


def _untested_recommendation(amendments: list[dict], finalist: dict | None, reason: str) -> dict:
    a = amendments[0] if amendments else None
    trade = (a.get("expected_tradeoff") if a else None) or "Not measured."
    return {"text": (f"NOT TESTED: amendments were drafted but not tested ({reason}). Lead with "
                     f"{finalist['candidate_id'] if finalist else 'the strongest message'} and hold "
                     f"{a['id'] if a else 'the amendments'} as a fallback offer. Expect the trade-off below, "
                     f"which is Claude's qualitative expectation, not a measurement."),
            "tradeoff": f"Untested (Claude expectation): {trade}",
            "recommended_message_id": finalist["candidate_id"] if finalist else None,
            "recommended_amendment_id": None, "tested": False}


def _recommend(rnd: dict, finalist: dict, amendments: list[dict], pairs: list[dict], nf: float, emit: Emit) -> dict:
    """Recommend an amendment only if it beats the finalist message alone by MORE than the noise floor."""
    res = {k: v for k, v in rnd["results"].items() if v.get("n")}
    fid = finalist["candidate_id"]
    base = res.get(fid)
    pair_scored = [(p, _score(res[p["id"]])) for p in pairs if p["id"] in res]
    amend_scored = [({"id": a["id"], "pairs_amendment": a["id"]}, _score(res[a["id"]])) for a in amendments if a["id"] in res]
    options = pair_scored + amend_scored
    if base is None or not options:
        return {"text": "Retest returned too little data to compare amendments.", "tradeoff": "Not measured.",
                "recommended_message_id": fid, "recommended_amendment_id": None, "tested": False}
    bscore = _score(base)[0]
    top, (tscore, _, _) = max(options, key=lambda o: o[1][0])
    best = res[top["id"]]
    aid = top.get("pairs_amendment")
    trade = _tradeoff(best, base)
    gain = best["lift_overall"] - base["lift_overall"]
    if gain > nf and tscore >= bscore - nf:
        what = f"pairing {fid} with amendment {aid} ({top['id']})" if top["id"] != aid else f"amendment {aid} as the lead position"
        txt = (f"Recommend {what}: overall {_fmt(gain)} vs the message alone (noise floor {nf:.2f}), "
               f"and it answers the top objection with a real policy change. Synthetic panel; relative lift only.")
        rec = {"text": txt, "tradeoff": trade, "recommended_message_id": fid, "recommended_amendment_id": aid, "tested": True}
        emit(make_event(STEP, "decision", f"Claude decided to recommend {top['id']} ({aid}) because it beats {fid} alone by "
                        f"{_fmt(gain)} lift, more than the {nf:.2f} noise floor."))
    else:
        # Name the amendment the trade-off numbers actually describe (the best-scoring option).
        first = aid or (amendments[0]["id"] if amendments else "an amendment")
        txt = (f"The amendments did not beat {fid} alone by more than the noise floor ({nf:.2f}; best gain {_fmt(gain)}). "
               f"Lead with {fid}; offer {first} only if the council demands a compromise, accepting the trade-off below.")
        rec = {"text": txt, "tradeoff": trade, "recommended_message_id": fid, "recommended_amendment_id": None, "tested": True}
        emit(make_event(STEP, "decision", f"Claude decided to recommend {fid} alone because amendments did not clear the noise floor."))
    emit(make_event(STEP, "result", "Trade-off: " + trade))
    return rec
