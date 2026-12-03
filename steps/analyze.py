"""ANALYZE step: turn research rounds into frame x segment lifts, ingredient effects,
persuadable segments, top objections and robust finalists. Mostly code; Claude only words the "why".

Finalist score (documented rule, "robust winner"):
    score = lift_overall + min(worst_segment_lift, 0.5 * lift_overall)
A candidate must be above the noise floor and have positive overall lift. A message that wins
overall but is weak in one segment is penalised; the bonus term is capped at half the overall lift
so one very strong segment cannot rescue a bad one. A refined candidate replaces its parent.
All numbers are SYNTHETIC lifts relative to the neutral control, not support percentages.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

import config
import llm
from contracts import AnalysisResult, Emit, make_event

STEP = "analyze"
MIN_LIFT_PERSUADABLE = 0.25
BASELINE_MID = (2.3, 3.7)
DIMS = ("frame", "messenger", "evidence", "ask")


def _mean(xs: list[float]) -> float:
    return round(sum(xs) / len(xs), 3) if xs else 0.0


def _is_anchor(c: dict) -> bool:
    return bool(c.get("anchor"))


def _messages(research: dict) -> dict[str, dict]:
    return {c["id"]: c for c in research.get("candidates", []) if c.get("kind") == "message" and not _is_anchor(c)}


def _latest_results(research: dict) -> dict[str, dict]:
    """candidate_id -> its most recent CandidateResult (later rounds override earlier ones)."""
    out: dict[str, dict] = {}
    for rnd in research.get("rounds", []):
        for cid, res in rnd.get("results", {}).items():
            out[cid] = res
    return out


def _noise_floor(research: dict) -> float:
    vals = [r.get("anchors", {}).get("noise_floor") for r in research.get("rounds", [])]
    vals = [v for v in vals if v is not None]
    return round(max(vals), 3) if vals else 0.05


def baseline_support(research: dict) -> dict:
    """Descriptive only. Taken from round anchors['baseline_support'] if the research step supplied it."""
    for rnd in research.get("rounds", []):
        b = rnd.get("anchors", {}).get("baseline_support")
        if b:
            return {"overall": b.get("overall"), "by_segment": b.get("by_segment", {}),
                    "label": "Synthetic baseline support for the proposal (1-5). Descriptive only; "
                             "prefer the relative lifts below."}
    return {"overall": None, "by_segment": {}, "label": "Baseline not supplied by the research step."}


def frame_by_segment(research: dict) -> dict[str, dict[str, float]]:
    """frame -> segment ('all' or 'dim=value') -> mean lift over round-1 messages (anchors excluded)."""
    msgs = _messages(research)
    first = research["rounds"][0]["results"] if research.get("rounds") else {}
    acc: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for cid, res in first.items():
        if cid not in msgs:
            continue
        frame = msgs[cid].get("dims", {}).get("frame")
        if not frame:
            continue
        acc[frame]["all"].append(res["lift_overall"])
        for seg, v in res.get("lift_by_segment", {}).items():
            acc[frame][seg].append(v)
    return {f: {s: _mean(v) for s, v in segs.items()} for f, segs in acc.items()}


def ingredient_effects(research: dict) -> dict[str, dict[str, float]]:
    """dim -> value -> mean overall lift (round-1 messages, anchors excluded)."""
    msgs = _messages(research)
    first = research["rounds"][0]["results"] if research.get("rounds") else {}
    acc: dict[str, dict[str, list[float]]] = {d: defaultdict(list) for d in DIMS}
    for cid, res in first.items():
        if cid not in msgs:
            continue
        for d in DIMS:
            v = msgs[cid].get("dims", {}).get(d)
            if v:
                acc[d][v].append(res["lift_overall"])
    return {d: {v: _mean(xs) for v, xs in vals.items()} for d, vals in acc.items() if vals}


def persuadable_segments(research: dict, baseline: dict) -> list[dict]:
    """Segments where the best message lift is above the average segment's best lift (and at least
    MIN_LIFT_PERSUADABLE) and baseline support is middling (BASELINE_MID). Top 4."""
    msgs = _messages(research)
    res = _latest_results(research)
    best: dict[str, tuple[float, str]] = {}
    for cid, r in res.items():
        if cid not in msgs:
            continue
        for seg, v in r.get("lift_by_segment", {}).items():
            if seg not in best or v > best[seg][0]:
                best[seg] = (v, cid)
    out = []
    avg_best = sum(v[0] for v in best.values()) / len(best) if best else 0.0
    for seg, (lift, cid) in best.items():
        base = baseline.get("by_segment", {}).get(seg)
        mid = base is None or BASELINE_MID[0] <= base <= BASELINE_MID[1]
        if lift >= max(MIN_LIFT_PERSUADABLE, avg_best) and mid:
            why = (f"Best message ({cid}) moves this segment by {lift:+.2f} vs control"
                   + (f" and its synthetic baseline is middling ({base:.1f}/5)." if base is not None
                      else "; baseline not available."))
            out.append({"segment": seg, "best_candidate_id": cid, "best_lift": round(lift, 2),
                        "baseline": base, "why": why})
    out.sort(key=lambda d: -d["best_lift"])
    return out[:4]


def top_objections(research: dict, k: int = 3) -> list[dict]:
    """Merge objection clusters across rounds (weighted by n), return the k largest.
    `share` = share of coded objections (not % of respondents); every row carries share_basis."""
    acc: dict[str, dict] = {}
    total_n = sum(r.get("n", 0) for r in research.get("rounds", [])) or 1
    for rnd in research.get("rounds", []):
        w = rnd.get("n", 0)
        for o in rnd.get("objections", []):
            e = acc.setdefault(o["theme"], {"theme": o["theme"], "w_share": 0.0, "examples": [], "candidate_ids": []})
            e["w_share"] += o.get("share", 0.0) * w
            for ex in o.get("examples", []):
                if ex not in e["examples"]:
                    e["examples"].append(ex)
            for c in o.get("candidate_ids", []):
                if c not in e["candidate_ids"]:
                    e["candidate_ids"].append(c)
    rows = []
    for e in acc.values():
        share = round(e["w_share"] / total_n, 2)
        rows.append({"theme": e["theme"], "share": share, "share_basis": "coded_objections",
                     "examples": e["examples"][:3], "candidate_ids": e["candidate_ids"]})
    rows.sort(key=lambda r: -r["share"])
    rows = rows[:k]
    for r in rows:
        r["note"] = "Reported as measured, including where it cuts against the company's position."
    return rows


def _score(res: dict) -> tuple[float, str, float]:
    segs = res.get("lift_by_segment", {})
    worst_seg, worst = min(segs.items(), key=lambda kv: kv[1]) if segs else ("all", res["lift_overall"])
    ov = res["lift_overall"]
    return round(ov + min(worst, 0.5 * ov), 3), worst_seg, worst


def pick_finalists(research: dict, noise_floor: float, k: int = 3) -> list[dict]:
    """Robust-winner rule (see module docstring)."""
    msgs = _messages(research)
    res = _latest_results(research)
    scored = []
    for cid, r in res.items():
        if cid not in msgs or r["lift_overall"] <= 0:
            continue
        if not (abs(r["lift_overall"]) > noise_floor):
            continue
        score, ws, wl = _score(r)
        scored.append({"candidate_id": cid, "text": msgs[cid]["text"], "lift_overall": r["lift_overall"],
                       "worst_segment": ws, "worst_segment_lift": round(wl, 2), "score": score,
                       "parent_id": msgs[cid].get("parent_id"), "credibility": r.get("credibility"),
                       "backfire_share": r.get("backfire_share")})
    scored.sort(key=lambda d: -d["score"])
    chosen: list[dict] = []
    for s in scored:
        if any(s["candidate_id"] == c["parent_id"] or s["parent_id"] == c["candidate_id"] for c in chosen):
            continue  # a refined variant and its parent are not two independent finalists
        chosen.append(s)
        if len(chosen) == k:
            break
    return chosen


def _word(research: dict, facts: dict, emit: Emit) -> dict:
    """Ask Claude to word the 'why' lines. Falls back silently to code-built text.

    In LLM mock mode the canned wording is written for fixed numbers and would contradict the
    simulated results, so mock runs always use the code-built text derived from the real numbers."""
    if config.llm_mock():
        return {}
    try:
        out = llm.call_json(STEP, llm.load_prompt("analyze"), _facts_text(research, facts))
        return out if isinstance(out, dict) else {}
    except Exception as e:  # noqa: BLE001 - wording is optional
        emit(make_event(STEP, "warning", f"Claude wording unavailable ({type(e).__name__}); using plain text."))
        return {}


def _facts_text(research: dict, facts: dict) -> str:
    import json
    return json.dumps({"city": research.get("city"), **facts}, indent=1)


def _why(f: dict) -> str:
    return (f"{f['lift_overall']:+.2f} overall vs control; weakest segment {f['worst_segment']} "
            f"at {f['worst_segment_lift']:+.2f}.")


CONFIDENCE_NOTE = (
    "Confidence is limited. All respondents are synthetic (simulated), so only relative comparisons "
    "(message A vs message B vs control) are meaningful, not absolute support levels. Differences below the "
    "noise floor (measured as the gap between a message and its own paraphrase) are not reported. Segment "
    "cuts rest on small subsamples and are thin. Known limits of the synthetic panel: its composition invented "
    "some dimensions and assumes independence between demographics (marginals were matched, correlations were "
    "not modelled); renter/owner tenure is not grounded in real tenure shares; every respondent answers all "
    "messages in one fixed order, so order, position and carryover effects are possible and are not "
    "randomized away; the panel is uncalibrated against real people. Real-respondent validation has not been run."
)


def run_analysis(research: dict, emit: Emit) -> AnalysisResult:
    emit(make_event(STEP, "progress", "Analyzing round results (computing lifts by frame and segment)"))
    nf = _noise_floor(research)
    base = baseline_support(research)
    fbs = frame_by_segment(research)
    ing = ingredient_effects(research)
    pers = persuadable_segments(research, base)
    objs = top_objections(research)
    finals = pick_finalists(research, nf)

    facts = {"noise_floor": nf, "finalists": finals, "persuadable": pers, "objections": objs,
             "ingredient_effects": ing, "frame_by_segment": fbs}
    words = _word(research, facts, emit)
    fw, pw = words.get("finalist_why", {}) or {}, words.get("persuadable_why", {}) or {}
    for f in finals:
        f["why"] = fw.get(f["candidate_id"]) or _why(f)
    for p in pers:
        p["why"] = pw.get(p["segment"]) or p["why"]

    if ing:
        best_dim = {d: max(v.items(), key=lambda kv: kv[1]) for d, v in ing.items()}
        parts = [f"{d}={v} ({lift:+.2f})" for d, (v, lift) in best_dim.items()]
        emit(make_event(STEP, "result", "Ingredients with the highest mean lift: " + ", ".join(parts)))
    for f in finals:
        emit(make_event(STEP, "decision",
                        f"Claude decided to promote {f['candidate_id']} because {f['why']}", {"candidate_id": f["candidate_id"]}))
    if not finals:
        emit(make_event(STEP, "warning", "No candidate cleared the noise floor with positive lift; nothing promoted."))
    if objs:
        emit(make_event(STEP, "result", f"Top objection: {objs[0]['theme']} ({objs[0]['share']:.0%} of coded objections)"))

    note = CONFIDENCE_NOTE
    ns = [r.get("n", 0) for r in research.get("rounds", []) if r.get("n")]
    if ns and min(ns) < 60:
        note += (f" Indicative only: at least one round had fewer than 60 respondents (smallest n={min(ns)}), "
                 "so treat rankings as directional.")
    note += " Objection shares are shares of coded objections, not percentages of respondents."
    if words.get("confidence_addendum"):
        note += " " + str(words["confidence_addendum"])
    return {"baseline_support": base, "frame_by_segment": fbs, "ingredient_effects": ing,
            "persuadable_segments": pers, "top_objections": objs,
            "finalists": [{k: v for k, v in f.items() if k not in ("parent_id",)} for f in finals],
            "noise_floor": nf, "confidence_note": note, "synthetic": True,
            "llm_mock": config.llm_mock()}


# --------------------------------------------------------------------------- #
# v2: constituency view (pure function over research + analysis; works on saved runs too)
# --------------------------------------------------------------------------- #
SEG_LABELS = {"tenure=renter": "Renters", "tenure=owner": "Homeowners", "age=18-34": "Age 18-34",
              "age=35-54": "Age 35-54", "age=55+": "Age 55+", "income=<75k": "Income under $75k",
              "income=75-150k": "Income $75-150k", "income=150k+": "Income $150k+"}
CONSTITUENCY_NOTE = ("For public testimony and coalition-building, not voter-file targeting. Segments are cuts "
                     "of a synthetic panel; each cell is a fraction of the panel, so treat movability as directional.")


def constituencies(research: dict, analysis: dict) -> list[dict]:
    """Per segment: how movable it is (best message lift vs the noise floor), which message moves it most,
    and its top concern. Concerns are not coded per segment yet, so the overall top objection is used and
    labeled as such."""
    msgs = _messages(research or {})
    res = _latest_results(research or {})
    nf = float((analysis or {}).get("noise_floor") or _noise_floor(research or {}))
    base = ((analysis or {}).get("baseline_support") or {}).get("by_segment", {}) or {}
    objs = (analysis or {}).get("top_objections") or []
    concern = objs[0]["theme"] if objs else "No dominant concern coded"
    best: dict[str, tuple[float, str]] = {}
    for cid, r in res.items():
        if cid not in msgs:
            continue
        for seg, v in (r.get("lift_by_segment") or {}).items():
            if seg not in best or v > best[seg][0]:
                best[seg] = (v, cid)
    out = []
    for seg, (lift, cid) in best.items():
        mov = ("movable" if lift >= max(2 * nf, MIN_LIFT_PERSUADABLE) else
               "somewhat" if lift > nf else "hard to move")
        out.append({"segment": seg, "label": SEG_LABELS.get(seg, seg), "baseline": base.get(seg),
                    "movability": mov, "best_lift": round(lift, 2), "best_candidate_id": cid,
                    "best_message": msgs[cid].get("text", ""),
                    "best_frame": (msgs[cid].get("dims") or {}).get("frame"),
                    "top_concern": concern, "concern_basis": "overall (segment-level concerns not coded)",
                    "noise_floor": round(nf, 3), "synthetic": True})
    for c in sorted(out, key=lambda c: -c["best_lift"])[:2]:
        if c["movability"] == "movable":
            c["movability"] = "most movable"
    rank = {"most movable": 0, "movable": 1, "somewhat": 2, "hard to move": 3}
    dim_order = {"tenure": 0, "age": 1, "income": 2}
    out.sort(key=lambda c: (dim_order.get(c["segment"].split("=")[0], 9), rank[c["movability"]], -c["best_lift"]))
    return out
