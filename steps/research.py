"""Research step: the messaging funnel (demographics -> segments -> generate -> red-team -> survey -> stats -> refine)."""
from __future__ import annotations

import json

import config
import llm
from contracts import Allocation, Candidate, Emit, ResearchResult, RoundResult, make_event
from steps import segments as seg_mod
from steps.generate import generate_candidates
from steps.redteam import red_team
from steps.stats import cluster_objections, compute_round, worst_segment
from steps.survey import build_brief

ROUND_COST_ESTIMATE = config.ROUND_COST   # survey 0.50 + create_and_run 0.60
N_PROMOTE = 3
N_REFINED = 4
LIGHT = {"n_candidates": 6, "panel": 40, "mpr": 3}


def _ops():
    import flashpoint_ops   # imported lazily so tests can stub it
    return flashpoint_ops


def _is_mock() -> bool:
    try:
        import flashpoint_client as fp
        return bool(fp.is_mock_mode())
    except Exception:  # noqa: BLE001
        return False


def _promotion_score(res: dict) -> float:
    """Robust-winner score: half average lift, half worst-segment lift, minus a backfire penalty."""
    _, worst = worst_segment(res)
    return 0.5 * res["lift_overall"] + 0.5 * worst - 0.5 * max(0.0, res["backfire_share"] - 0.30)


def promote(round1: RoundResult, candidates: list[Candidate], k: int = N_PROMOTE) -> list[tuple[str, dict]]:
    """Top-k non-anchor candidates by promotion_score among those with positive lift above the noise floor.
    Returns [] when none qualify: no paid refine round is spent on noise."""
    pool = [c["id"] for c in candidates if not c.get("anchor") and c["id"] in round1["results"]]
    ranked = sorted(pool, key=lambda i: -_promotion_score(round1["results"][i]))
    above = [i for i in ranked if round1["results"][i]["above_noise_floor"] and round1["results"][i]["lift_overall"] > 0]
    return [(i, round1["results"][i]) for i in above[:k]]


def _run_round(*, ops, brief, cands, n, context, objective, mpr, emit, round_n, seed, allow_paid=None, noise_floor=None):
    emit(make_event("research", "progress", f"Round {round_n}: running survey on {len(cands)} messages with {n} synthetic respondents"))
    out = ops.run_survey_round(brief=brief, candidates=cands, n=n, context=context, objective=objective, emit=emit,
                               messages_per_respondent=mpr, seed=seed, allow_paid=allow_paid)
    rr = compute_round(out["records"], cands, round_n, noise_floor=noise_floor)
    rr["spend_usdc"] = float(out.get("spend_usdc", 0.0))
    rr["survey_id"] = out.get("survey_id")
    rr["objections"] = cluster_objections(out["records"], emit, candidate_ids=[c["id"] for c in cands])
    rr["mock"] = bool(out.get("mock", False))
    rr["spend_planned_usdc"] = config.ROUND_COST   # budget logic counts a round at full price even in mock mode
    emit(make_event("research", "spend", f"Round {round_n} spend: ${rr['spend_usdc']:.2f}" + (" (mock)" if rr["mock"] else ""),
                    {"round": round_n, "spend_usdc": rr["spend_usdc"]}))
    return rr, out["records"]


def _refine(item, round1, promoted, candidates, records, emit) -> list[Candidate]:
    """Claude rewrites improved variants (r01..) of top candidates that address respondents' objections."""
    by_id = {c["id"]: c for c in candidates}
    top = []
    for cid, res in promoted:
        quotes = [r["open_ended"][cid] for r in records if cid in r.get("open_ended", {})][:6]
        wk, wl = worst_segment(res)
        top.append({"id": cid, "text": by_id[cid]["text"], "dims": by_id[cid]["dims"], "lift_overall": res["lift_overall"],
                    "worst_segment": wk, "worst_segment_lift": wl, "backfire_share": res["backfire_share"],
                    "credibility": res["credibility"], "open_ended_samples": quotes})
    user = json.dumps({"proposal": item["proposal"], "city": item["city"], "top_candidates": top,
                       "objections": round1["objections"][:5], "n_to_write": N_REFINED}, indent=1)
    out = llm.call_json("refine", llm.load_prompt("refine"), user, key=item["id"], model=config.MODEL_MAIN, max_tokens=4000)
    default_parent = promoted[0][0]
    refined: list[Candidate] = []
    for r in out.get("refined", [])[:N_REFINED]:
        text = (r.get("text") or "").strip()
        if not text:
            continue
        parent = r.get("parent_id")
        if parent not in by_id or by_id[parent].get("anchor"):
            parent = promoted[len(refined) % len(promoted)][0] if promoted else default_parent
        dims = r.get("dims") or by_id[parent]["dims"]
        refined.append({"id": f"r{len(refined)+1:02d}", "kind": "message", "text": text, "dims": dims,
                        "parent_id": parent, "anchor": None, "addresses": r.get("addresses", []),
                        "rationale": r.get("rationale", "")})
    return refined


def run_research(item: dict, allocation: Allocation, emit: Emit) -> ResearchResult:
    """Run the full messaging funnel for one proposal. `allocation.outcome` picks full vs light mode."""
    ops = _ops()
    light = allocation.get("outcome") == "light_research"
    mode = "light" if light else "full"
    budget = float(allocation.get("approved_usdc", config.LIGHT_RESEARCH_BUDGET if light else config.PER_CITY_CAP))
    n_cand = LIGHT["n_candidates"] if light else config.N_CANDIDATES
    panel_n = LIGHT["panel"] if light else config.PANEL_SIZE
    mpr = LIGHT["mpr"] if light else config.MESSAGES_PER_RESPONDENT
    city = item["city"]
    emit(make_event("research", "progress", f"Research started for {city} ({mode} mode, budget ${budget:.2f})"))

    if budget + 1e-9 < config.ROUND_COST:
        msg = (f"Research refused: approved ${budget:.2f} is below the cost of one survey round (${config.ROUND_COST:.2f}); no paid call made")
        emit(make_event("research", "warning", msg))
        return _result(item, mode, [], [], [], [], [], "", 0.0, 0.0, {"warning": msg, "stopped_reason": "budget_below_round_cost"}, [])

    zip_code = config.CITY_ZIP.get(city, "")
    if zip_code:
        demographics = ops.get_demographics(zip_code, emit)
    else:
        demographics = {}
        emit(make_event("research", "warning", f"No zip code known for {city}: skipped the demographics call; using generic priors"))
    segments = seg_mod.define_segments(demographics, emit, mock=_is_mock())
    context, objective = seg_mod.build_panel_context(item, segments, demographics)

    all_cands = generate_candidates(item, segments, None, n_cand, emit)
    kept, verdicts, refused = red_team(item, all_cands, emit)
    brief = build_brief(item, kept, segments, mpr, purpose="screen")

    rounds: list[RoundResult] = []
    spend = 0.0
    planned = 0.0
    extra: dict = {}
    r1, records1 = _run_round(ops=ops, brief=brief, cands=kept, n=panel_n, context=context, objective=objective,
                              mpr=mpr, emit=emit, round_n=1, seed=7)
    rounds.append(r1)
    spend += r1["spend_usdc"]
    planned += r1["spend_planned_usdc"]
    if not records1:
        msg = "The panel returned zero usable respondent records: stopping all further paid calls (no refinement)"
        emit(make_event("research", "warning", msg))
        extra = {"warning": msg, "stopped_reason": "zero_records"}

    refine_rounds = 0 if (light or extra) else config.MAX_REFINE_ROUNDS
    for rn in range(2, 2 + refine_rounds):
        # budget priority: refine only if it still leaves room for the amendment retest and the deck
        need = planned + 2 * config.ROUND_COST + config.DECK_COST
        if need > budget + 1e-9:
            emit(make_event("research", "decision", f"Claude decided to skip refinement because planned spend ${planned:.2f} + refine round "
                            f"${config.ROUND_COST:.2f} + retest reserve ${config.ROUND_COST:.2f} + deck ${config.DECK_COST:.2f} = ${need:.2f} "
                            f"would exceed the ${budget:.2f} allocation"))
            break
        promoted = promote(rounds[-1], kept)
        if not promoted:
            emit(make_event("research", "decision", "Claude decided to skip refinement because no message showed positive lift above the "
                            f"noise floor ({r1['anchors']['noise_floor']:.2f}); a second paid round would only chase noise"))
            break
        why = "; ".join(f"{cid} (overall {r['lift_overall']:+.2f}, worst segment {worst_segment(r)[0]} {worst_segment(r)[1]:+.2f})"
                        for cid, r in promoted)
        emit(make_event("research", "decision",
                        f"Claude decided to refine {', '.join(c for c, _ in promoted)} because they rank best on a score of average lift and worst-segment lift "
                        f"(not just the average), above the noise floor {r1['anchors']['noise_floor']:.2f}: {why}",
                        {"promoted": [c for c, _ in promoted]}))
        refined = _refine(item, rounds[-1], promoted, kept, records1, emit)
        if not refined:
            emit(make_event("research", "warning", "Refinement produced no variants; stopping"))
            break
        emit(make_event("research", "progress", f"Wrote {len(refined)} refined variants addressing: "
                        + ", ".join(sorted({a for r in refined for a in r.get('addresses', [])})) , {"refined": refined}))
        rkept, rverd, rref = red_team(item, refined, emit)
        verdicts += rverd
        refused += rref
        if not rkept:
            emit(make_event("research", "warning", "All refined variants were refused by the red-team; no refine round run"))
            break
        control = next(c for c in kept if c["id"] == "c00")
        round_cands = [control] + [c for c in kept if c["id"] in {i for i, _ in promoted}] + rkept
        brief2 = build_brief(item, round_cands, segments, min(mpr, len(round_cands) - 1), purpose="refine")
        rr, recs2 = _run_round(ops=ops, brief=brief2, cands=round_cands, n=panel_n, context=context, objective=objective,
                               mpr=min(mpr, len(round_cands) - 1), emit=emit, round_n=rn, seed=7 + rn,
                               noise_floor=r1["anchors"]["noise_floor"])
        rounds.append(rr)
        spend += rr["spend_usdc"]
        planned += rr["spend_planned_usdc"]
        kept = kept + rkept
        if not recs2:
            msg = "The refine round returned zero usable respondent records"
            emit(make_event("research", "warning", msg))
            extra = {"warning": msg, "stopped_reason": "zero_records"}

    emit(make_event("research", "result", f"Research complete: {len(rounds)} round(s), {len(refused)} messages refused, spend ${spend:.2f} "
                    f"(planned ${planned:.2f}; synthetic respondents)"))
    return _result(item, mode, segments, kept, verdicts, refused, rounds, brief, spend, planned, extra, seg_mod.assumptions(segments))


def _result(item, mode, segments, kept, verdicts, refused, rounds, brief, spend, planned, extra, assumptions) -> ResearchResult:
    res = {"item_id": item["id"], "city": item["city"], "mode": mode, "segments_defined": segments,
           "assumptions": assumptions,
           "candidates": kept,   # tested candidates only; refused ones are listed in `refused`
           "redteam": verdicts, "refused": refused, "rounds": rounds, "survey_brief": brief,
           "spend_usdc": round(spend, 2), "spend_planned_usdc": round(planned, 2), "synthetic": True,
           "llm_mock": config.llm_mock()}
    res.update(extra)
    return res
